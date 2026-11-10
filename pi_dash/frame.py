"""CAN frame type shared by SocketCAN, SLCAN, and the demo bus."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Frame:
    arbitration_id: int
    data: bytes
    is_extended_id: bool = False

    def pad(self) -> bytes:
        return bytes(self.data).ljust(8, b"\x00")[:8]
