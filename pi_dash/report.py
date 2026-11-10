"""Turn a drive CSV into a fuel report.

The CSV is the one the laptop monitor and this Pi logger both write:
one row about twice a second, fuel rate in liters per hour, speed in km/h.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

MPH = 0.621371
L_PER_GAL = 0.264172

SPEED_BANDS = (
    (0, 1, "Stopped"),
    (1, 25, "1–25 mph"),
    (25, 40, "25–40 mph"),
    (40, 55, "40–55 mph"),
    (55, 65, "55–65 mph"),
    (65, 200, "65 mph and up"),
)
LOAD_BANDS = (
    (0, 30, "0–30%"),
    (30, 50, "30–50%"),
    (50, 70, "50–70%"),
    (70, 101, "70–100%"),
)


def _num(row: dict, key: str) -> float | None:
    raw = row.get(key) or ""
    if raw == "":
        return None
    return float(raw)


def load_csv(path: Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    parsed: list[dict] = []
    for row in rows:
        stamp = row.get("timestamp") or ""
        try:
            when = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            when = None
        parsed.append(
            {
                "timestamp": stamp,
                "when": when,
                "rpm": _num(row, "rpm"),
                "speed_kmh": _num(row, "speed_kmh"),
                "load_pct": _num(row, "load_pct"),
                "fuel_lph": _num(row, "fuel_lph"),
                "coolant_c": _num(row, "coolant_c"),
                "egt1_c": _num(row, "egt1_c"),
                "egr_act_pct": _num(row, "egr_act_pct"),
            }
        )
    for index in range(len(parsed) - 1):
        left, right = parsed[index]["when"], parsed[index + 1]["when"]
        delta = (right - left) if left is not None and right is not None and right > left else 0.5
        parsed[index]["dt"] = min(delta, 2.0)
    if parsed:
        parsed[-1]["dt"] = 0.5
    return parsed


def _mpg(miles: float, liters: float) -> float | None:
    gallons = liters * L_PER_GAL
    if miles <= 0.05 or gallons <= 0.0001:
        return None
    return miles / gallons


def _band(rows: list[dict], predicate) -> dict:
    chosen = [row for row in rows if predicate(row) and row.get("fuel_lph") is not None and row.get("speed_kmh") is not None]
    seconds = sum(row["dt"] for row in chosen)
    liters = sum(row["fuel_lph"] * row["dt"] / 3600.0 for row in chosen)
    miles = sum(row["speed_kmh"] * MPH * row["dt"] / 3600.0 for row in chosen)
    return {
        "seconds": seconds,
        "minutes": seconds / 60.0,
        "liters": liters,
        "miles": miles,
        "mpg": _mpg(miles, liters),
    }


def analyze(rows: list[dict]) -> dict:
    if not rows:
        return {"empty": True, "advice": ["No drive has been logged yet."]}
    total_seconds = sum(row["dt"] for row in rows)
    total_liters = sum((row.get("fuel_lph") or 0.0) * row["dt"] / 3600.0 for row in rows)
    total_miles = sum((row.get("speed_kmh") or 0.0) * MPH * row["dt"] / 3600.0 for row in rows)
    speeds = [row["speed_kmh"] * MPH for row in rows if row.get("speed_kmh") is not None]
    peak = max(speeds) if speeds else 0.0

    speed_rows = []
    for low, high, label in SPEED_BANDS:
        stats = _band(
            rows,
            lambda row, low=low, high=high: row.get("speed_kmh") is not None and low <= row["speed_kmh"] * MPH < high,
        )
        stats["label"] = label
        speed_rows.append(stats)

    moving = [row for row in rows if (row.get("speed_kmh") or 0) * MPH > 1]
    load_rows = []
    moving_liters = sum((row.get("fuel_lph") or 0.0) * row["dt"] / 3600.0 for row in moving) or 1.0
    for low, high, label in LOAD_BANDS:
        stats = _band(
            moving,
            lambda row, low=low, high=high: low <= (row.get("load_pct") or 0) < high,
        )
        stats["label"] = label
        stats["fuel_share"] = stats["liters"] / moving_liters if moving_liters else 0.0
        load_rows.append(stats)

    stops = 0
    was_moving = False
    for row in rows:
        going = (row.get("speed_kmh") or 0) > 1.6
        if was_moving and not going:
            stops += 1
        was_moving = going

    advice = _advice(speed_rows, load_rows, total_liters, stops, rows)
    return {
        "empty": False,
        "started": rows[0]["timestamp"],
        "ended": rows[-1]["timestamp"],
        "minutes": total_seconds / 60.0,
        "liters": total_liters,
        "miles": total_miles,
        "mpg": _mpg(total_miles, total_liters),
        "peak_mph": peak,
        "stops": stops,
        "speed_bands": speed_rows,
        "load_bands": load_rows,
        "advice": advice,
    }


def _advice(speed_rows, load_rows, total_liters, stops, rows) -> list[str]:
    notes: list[str] = []
    hard = next(band for band in load_rows if band["label"] == "70–100%")
    if hard["liters"] > 0.05 and total_liters > 0 and hard["liters"] / total_liters >= 0.2:
        mpg = f"{hard['mpg']:.0f} mpg" if hard["mpg"] else "a low mpg"
        notes.append(
            f"Load above 70% used {hard['liters']:.2f} L, about {hard['liters'] / total_liters:.0%} of the fuel, at {mpg}. "
            "Roll onto speed and let the transmission take the tall gear."
        )
    cruising = [band for band in speed_rows if band["miles"] >= 1 and band["mpg"]]
    if cruising:
        best = max(cruising, key=lambda band: band["mpg"])
        notes.append(
            f"The easiest pace with real distance was {best['label']} at {best['mpg']:.0f} mpg."
        )
    fast = next(band for band in speed_rows if band["label"] == "65 mph and up")
    if fast["mpg"] and cruising and fast["mpg"] + 3 >= max(band["mpg"] for band in cruising):
        notes.append(
            f"At 65 mph and up the car still did {fast['mpg']:.0f} mpg. The pulls that get up to speed cost more than staying there."
        )
    slow = next(band for band in speed_rows if band["label"] == "1–25 mph")
    if slow["miles"] >= 0.5 and slow["mpg"] and slow["mpg"] < 30:
        notes.append(
            f"Under 25 mph was {slow['mpg']:.0f} mpg across {slow['miles']:.1f} miles and {stops} stops. "
            "Longer gaps between stops save more than shutting off at a short light."
        )
    idle = next(band for band in speed_rows if band["label"] == "Stopped")
    if idle["minutes"] >= 2:
        notes.append(f"Stopped time was {idle['minutes']:.0f} minutes and {idle['liters']:.2f} L.")
    cold = [row for row in rows if row.get("coolant_c") is not None and row["coolant_c"] < 80]
    if cold:
        cold_liters = sum((row.get("fuel_lph") or 0) * row["dt"] / 3600.0 for row in cold)
        if cold_liters > 0.05:
            notes.append(
                f"While the coolant was under 176°F the engine used {cold_liters:.2f} L. Drive off gently. Idling in place does not finish the warm-up."
            )
    return notes or ["This drive did not show a single habit that dominated the fuel use."]
