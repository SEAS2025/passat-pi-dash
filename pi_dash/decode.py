"""SAE J1979 mode 01 decoders used by the Passat dashboard.

Values are metric. The window converts them for display.
Formulas follow the public OBD-II PID definitions (SAE J1979 / ISO 15031-5).
"""

from __future__ import annotations

# PIDs the dashboard knows how to show, in poll priority.
FAST_PIDS: tuple[int, ...] = (0x0C, 0x0D, 0x42, 0x05, 0x0B)
SLOW_PIDS: tuple[int, ...] = (
    0x04,
    0x0F,
    0x10,
    0x11,
    0x2F,
    0x33,
    0x46,
    0x5C,
    0x23,
    0x5E,
    0x2C,
    0x1F,
    0x69,
    0x6B,
    0x78,
    0x7A,
    0x7C,
    0x83,
    0x85,
    0x88,
)
DASH_PIDS: tuple[int, ...] = FAST_PIDS + SLOW_PIDS

SUPPORT_BASES: tuple[int, ...] = (0x00, 0x20, 0x40, 0x60, 0x80)

# Keys each PID can produce. The window uses this to show "not supported"
# instead of an endless dash when the ECU never advertised the PID.
PID_KEYS: dict[int, tuple[str, ...]] = {
    0x04: ("load_pct",),
    0x05: ("coolant_c",),
    0x0B: ("map_kpa",),
    0x0C: ("rpm",),
    0x0D: ("speed_kmh",),
    0x0F: ("iat_c",),
    0x10: ("maf_gs",),
    0x11: ("throttle_pct",),
    0x1F: ("runtime_s",),
    0x23: ("rail_kpa",),
    0x2C: ("egr_pct",),
    0x2F: ("fuel_pct",),
    0x33: ("baro_kpa",),
    0x42: ("module_v",),
    0x46: ("ambient_c",),
    0x5C: ("oil_c",),
    0x5E: ("fuel_lph",),
    0x69: ("egr_cmd_pct", "egr_act_pct", "egr_err_pct"),
    0x6B: ("egr_temp_c",),
    0x78: ("egt1_c", "egt2_c", "egt3_c", "egt4_c"),
    0x7A: ("dpf_delta_kpa", "dpf_in_kpa", "dpf_out_kpa"),
    0x7C: ("dpf_in_c", "dpf_out_c", "dpf_b2_in_c", "dpf_b2_out_c"),
    0x83: ("nox_ppm",),
    0x85: ("def_pct",),
    0x88: ("scr_level_low", "scr_reagent_bad", "scr_consumption_off", "scr_nox_high", "scr_inducement"),
}


def pids_from_support(base: int, data: bytes) -> set[int]:
    """Return PIDs advertised by a 4-byte support bitmap.

    Bit 7 of byte 0 is PID base+1. Bit 0 of byte 3 is PID base+0x20.
    """
    if len(data) < 4:
        return set()
    bits = int.from_bytes(data[:4], "big")
    found: set[int] = set()
    for index in range(32):
        if bits & (1 << (31 - index)):
            found.add(base + 1 + index)
    return found


def format_dtc(hi: int, lo: int) -> str:
    letter = "PCBU"[(hi >> 6) & 0x3]
    digit = (hi >> 4) & 0x3
    rest = ((hi & 0x0F) << 8) | lo
    return f"{letter}{digit}{rest:03X}"


def parse_dtcs(payload: bytes, service: int) -> list[str]:
    """Parse a mode 03, 07, or 0A response into DTC strings.

    `payload` is the ISO-TP body, starting with the positive response id
    (0x43, 0x47, or 0x4A). Empty and 0000 padding codes are dropped.
    """
    expected = service + 0x40
    if not payload or payload[0] != expected:
        return []
    body = payload[1:]
    if len(body) % 2 == 1:
        body = body[1:]
    codes: list[str] = []
    for index in range(0, len(body) - 1, 2):
        hi, lo = body[index], body[index + 1]
        if hi == 0 and lo == 0:
            continue
        codes.append(format_dtc(hi, lo))
    return codes


def _u16(data: bytes, offset: int) -> int | None:
    if offset + 1 >= len(data):
        return None
    return (data[offset] << 8) | data[offset + 1]


def _fixed_sensors(
    data: bytes,
    slots: tuple[tuple[int, str, int], ...],
    transform,
    signed: bool = False,
) -> dict[str, float]:
    """Decode a support-bit PID with fixed 16-bit slots.

    `slots` is (support bit, key, byte offset of the high byte).
    """
    if not data:
        return {}
    flags = data[0]
    out: dict[str, float] = {}
    for bit, key, offset in slots:
        if not flags & (1 << bit):
            continue
        raw = _u16(data, offset)
        if raw is None:
            continue
        if signed and raw & 0x8000:
            raw -= 0x10000
        out[key] = transform(raw)
    return out


def _temp_c(raw: int) -> float:
    return raw / 10.0 - 40.0


def _egr_position(data: bytes) -> dict[str, float]:
    """PID 0x69. Each value is used only when its support bit is set."""
    flags = data[0]
    out: dict[str, float] = {}
    fields = (
        (0x01, 1, "egr_cmd_pct", False),
        (0x02, 2, "egr_act_pct", False),
        (0x04, 3, "egr_err_pct", True),
        (0x08, 4, "egr_b_cmd_pct", False),
        (0x10, 5, "egr_b_act_pct", False),
        (0x20, 6, "egr_b_err_pct", True),
    )
    for bit, index, key, error in fields:
        if flags & bit and len(data) > index:
            raw = data[index]
            out[key] = (raw / 1.28 - 100.0) if error else (raw / 2.55)
    return out


def _egr_temperature(data: bytes) -> dict[str, float]:
    """PID 0x6B. Wide-range sensors use a 4 degree step."""
    flags = data[0]
    found: list[float] = []
    for bit, wide_bit, index in ((0, 4, 1), (1, 5, 2), (2, 6, 3), (3, 7, 4)):
        if index >= len(data):
            continue
        if flags & (1 << wide_bit):
            found.append(float(data[index] * 4 - 40))
        elif flags & (1 << bit):
            found.append(float(data[index] - 40))
    if len(found) == 1:
        return {"egr_temp_c": found[0]}
    return {f"egr_temp{index}_c": value for index, value in enumerate(found, start=1)}


def _nox(data: bytes) -> dict[str, float]:
    """PID 0x83, bank 1 sensor 1 when that sensor is marked present."""
    if len(data) < 3 or not data[0] & 0x01:
        return {}
    return {"nox_ppm": float((data[1] << 8) | data[2])}


def _def_fluid(data: bytes) -> dict[str, float]:
    """PID 0x85 reagent data. Tank level is the DEF percentage."""
    if not data:
        return {}
    flags = data[0]
    out: dict[str, float] = {}
    if flags & 0x01 and len(data) >= 3:
        out["def_lph"] = ((data[1] << 8) | data[2]) / 200.0
    if flags & 0x04 and len(data) >= 6:
        out["def_pct"] = data[5] / 2.55
    return out


def _scr_inducement(data: bytes) -> dict[str, float]:
    """PID 0x88 current SCR warning flags. One means the warning is set."""
    if not data:
        return {}
    flags = data[0]
    return {
        "scr_inducement": float(bool(flags & 0x80)),
        "scr_nox_high": float(bool(flags & 0x08)),
        "scr_consumption_off": float(bool(flags & 0x04)),
        "scr_reagent_bad": float(bool(flags & 0x02)),
        "scr_level_low": float(bool(flags & 0x01)),
    }


def decode_mode01(pid: int, data: bytes) -> dict[str, float]:
    """Decode one mode 01 PID payload (bytes after the pid echo)."""
    if not data:
        return {}

    if pid == 0x04:
        return {"load_pct": data[0] * 100.0 / 255.0}
    if pid == 0x05:
        return {"coolant_c": float(data[0] - 40)}
    if pid == 0x0B:
        return {"map_kpa": float(data[0])}
    if pid == 0x0C and len(data) >= 2:
        return {"rpm": ((data[0] << 8) | data[1]) / 4.0}
    if pid == 0x0D:
        return {"speed_kmh": float(data[0])}
    if pid == 0x0F:
        return {"iat_c": float(data[0] - 40)}
    if pid == 0x10 and len(data) >= 2:
        return {"maf_gs": ((data[0] << 8) | data[1]) / 100.0}
    if pid == 0x11:
        return {"throttle_pct": data[0] * 100.0 / 255.0}
    if pid == 0x1F and len(data) >= 2:
        return {"runtime_s": float((data[0] << 8) | data[1])}
    if pid == 0x23 and len(data) >= 2:
        return {"rail_kpa": 10.0 * ((data[0] << 8) | data[1])}
    if pid == 0x2C:
        return {"egr_pct": data[0] * 100.0 / 255.0}
    if pid == 0x69:
        return _egr_position(data)
    if pid == 0x6B:
        return _egr_temperature(data)
    if pid == 0x83:
        return _nox(data)
    if pid == 0x85:
        return _def_fluid(data)
    if pid == 0x88:
        return _scr_inducement(data)
    if pid == 0x2F:
        return {"fuel_pct": data[0] * 100.0 / 255.0}
    if pid == 0x30:
        return {"warmups": float(data[0])}
    if pid == 0x31 and len(data) >= 2:
        return {"distance_km": float((data[0] << 8) | data[1])}
    if pid == 0x33:
        return {"baro_kpa": float(data[0])}
    if pid == 0x42 and len(data) >= 2:
        return {"module_v": ((data[0] << 8) | data[1]) / 1000.0}
    if pid == 0x49:
        return {"pedal_pct": data[0] * 100.0 / 255.0}
    if pid == 0x46:
        return {"ambient_c": float(data[0] - 40)}
    if pid == 0x5C:
        return {"oil_c": float(data[0] - 40)}
    if pid == 0x5E and len(data) >= 2:
        return {"fuel_lph": ((data[0] << 8) | data[1]) / 20.0}
    if pid == 0x78:
        return _fixed_sensors(
            data,
            (
                (0, "egt1_c", 1),
                (1, "egt2_c", 3),
                (2, "egt3_c", 5),
                (3, "egt4_c", 7),
            ),
            _temp_c,
        )
    if pid == 0x7A:
        out = _fixed_sensors(
            data,
            ((0, "dpf_delta_kpa", 1),),
            lambda raw: raw / 100.0,
            signed=True,
        )
        out.update(
            _fixed_sensors(
                data,
                (
                    (1, "dpf_in_kpa", 3),
                    (2, "dpf_out_kpa", 5),
                ),
                lambda raw: raw / 100.0,
            )
        )
        return out
    if pid == 0x7C:
        return _fixed_sensors(
            data,
            (
                (0, "dpf_in_c", 1),
                (1, "dpf_out_c", 3),
                (2, "dpf_b2_in_c", 5),
                (3, "dpf_b2_out_c", 7),
            ),
            _temp_c,
        )
    return {}
