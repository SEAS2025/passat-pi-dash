"""Poll the Passat engine and write a drive CSV. No actuators."""

from __future__ import annotations

import csv
import os
import time
from datetime import datetime
from pathlib import Path

from pi_dash.decode import FAST_PIDS, SLOW_PIDS, decode_mode01
from pi_dash.frame import Frame
from pi_dash.isotp import IsoTpClient

FIELDS = (
    "timestamp",
    "rpm",
    "speed_kmh",
    "coolant_c",
    "module_v",
    "map_kpa",
    "baro_kpa",
    "rail_kpa",
    "oil_c",
    "egt1_c",
    "dpf_delta_kpa",
    "dpf_in_c",
    "maf_gs",
    "load_pct",
    "iat_c",
    "fuel_lph",
    "egr_act_pct",
    "egr_cmd_pct",
    "egr_temp_c",
    "def_pct",
    "nox_ppm",
)


class Bus:
    def __init__(self, raw) -> None:
        self.raw = raw

    def send(self, frame: Frame) -> None:
        import can

        self.raw.send(can.Message(arbitration_id=frame.arbitration_id, data=frame.pad(), is_extended_id=False))

    def recv(self, timeout: float | None = None):
        msg = self.raw.recv(timeout=0.05 if timeout is None else timeout)
        if msg is None:
            return None
        return Frame(msg.arbitration_id, bytes(msg.data), bool(msg.is_extended_id))

    def shutdown(self) -> None:
        self.raw.shutdown()


def open_bus(interface: str, channel: str):
    import can

    if interface == "socketcan":
        raw = can.Bus(interface="socketcan", channel=channel, bitrate=500000)
    else:
        raw = can.Bus(
            interface="slcan",
            channel=channel,
            bitrate=500000,
            tty_baudrate=115200,
            sleep_after_open=0.3,
        )
    return Bus(raw)


def _schedule() -> list[int]:
    fast = list(FAST_PIDS)
    slow = [pid for pid in SLOW_PIDS if pid in {
        0x04, 0x0F, 0x10, 0x5E, 0x23, 0x33, 0x46, 0x5C, 0x69, 0x6B, 0x78, 0x7A, 0x7C, 0x83, 0x85,
    }]
    plan: list[int] = []
    for pid in slow:
        plan.extend(fast)
        plan.append(pid)
    return plan


def run_log(bus: Bus, log_dir: Path, stop) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"drive_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    handle = path.open("w", newline="", encoding="utf-8")
    writer = csv.DictWriter(handle, fieldnames=FIELDS)
    writer.writeheader()
    handle.flush()
    client = IsoTpClient(bus, 0x7E0, 0x7E8)
    values: dict[str, float] = {}
    plan = _schedule()
    cursor = 0
    next_write = 0.0
    try:
        while not stop():
            pid = plan[cursor % len(plan)]
            cursor += 1
            payload = client.request(bytes([0x01, pid]), timeout=0.25)
            if payload and len(payload) >= 2 and payload[0] == 0x41 and payload[1] == pid:
                values.update(decode_mode01(pid, payload[2:]))
            now = time.monotonic()
            if now >= next_write and values:
                row = {key: "" for key in FIELDS}
                row["timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")
                for key, value in values.items():
                    if key in row:
                        row[key] = f"{value:.3f}"
                writer.writerow(row)
                handle.flush()
                os.fsync(handle.fileno())
                next_write = now + 0.5
            time.sleep(0.02)
    finally:
        handle.close()
        bus.shutdown()
    return path
