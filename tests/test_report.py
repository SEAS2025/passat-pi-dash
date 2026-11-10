"""Fuel report math, without a car or a network."""

from __future__ import annotations

import unittest

from pi_dash.report import analyze


def row(second: int, speed_kmh: float, fuel_lph: float, load: float, coolant: float = 90) -> dict:
    return {
        "timestamp": f"2026-11-06 16:{20 + second // 60:02d}:{second % 60:02d}",
        "when": 1_700_000_000 + second,
        "dt": 1.0,
        "rpm": 1500,
        "speed_kmh": speed_kmh,
        "load_pct": load,
        "fuel_lph": fuel_lph,
        "coolant_c": coolant,
        "egt1_c": 200,
        "egr_act_pct": 20,
    }


class ReportTests(unittest.TestCase):
    def test_cruise_beats_a_hard_pull(self) -> None:
        rows = []
        for second in range(600):
            rows.append(row(second, 80, 3.0, 40))
        for second in range(600, 720):
            rows.append(row(second, 40, 14.0, 85))
        report = analyze(rows)
        self.assertGreater(report["mpg"], 30)
        cruise = next(band for band in report["speed_bands"] if band["label"] == "40–55 mph")
        hard = next(band for band in report["load_bands"] if band["label"] == "70–100%")
        self.assertGreater(cruise["mpg"], hard["mpg"])
        self.assertTrue(any("70%" in line for line in report["advice"]))

    def test_empty_log(self) -> None:
        report = analyze([])
        self.assertTrue(report["empty"])


if __name__ == "__main__":
    unittest.main()
