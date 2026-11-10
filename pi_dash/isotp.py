"""Minimal ISO 15765-2 client for single-frame requests.

Mode 01/03/07/0A/04 requests fit in one classic CAN frame. Responses may
span several frames; this client sends a flow-control Clear-To-Send and
reassembles them.
"""

from __future__ import annotations

import time

from pi_dash.frame import Frame


def split_response(payload: bytes) -> list[bytes]:
    """Build classic CAN data bytes for a response payload (tests and demo)."""
    payload = bytes(payload)
    if len(payload) <= 7:
        return [bytes([len(payload)]) + payload]
    length = len(payload)
    frames = [bytes([0x10 | ((length >> 8) & 0x0F), length & 0xFF]) + payload[:6]]
    rest = payload[6:]
    seq = 1
    while rest:
        chunk = rest[:7]
        rest = rest[7:]
        frames.append(bytes([0x20 | (seq & 0x0F)]) + chunk)
        seq += 1
    return frames


class IsoTpClient:
    def __init__(self, bus, tx_id: int = 0x7E0, rx_id: int = 0x7E8):
        self.bus = bus
        self.tx_id = tx_id
        self.rx_id = rx_id

    def request(self, payload: bytes, timeout: float = 0.5) -> bytes | None:
        payload = bytes(payload)
        if len(payload) > 7:
            raise ValueError("request payload must fit in a single frame")
        data = bytes([len(payload)]) + payload
        self.bus.send(Frame(self.tx_id, data))
        return self.receive(timeout)

    def receive(self, timeout: float = 0.5) -> bytes | None:
        """Read the next ISO-TP reply. Sends flow control when a reply spans frames."""
        deadline = time.monotonic() + timeout
        expected: int | None = None
        buf = bytearray()
        next_seq = 1
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            frame = self.bus.recv(timeout=remaining)
            if frame is None:
                break
            if frame.is_extended_id or frame.arbitration_id != self.rx_id:
                continue
            raw = frame.pad()
            kind = raw[0] >> 4
            if kind == 0 and expected is None:
                length = raw[0] & 0x0F
                return raw[1 : 1 + length]
            if kind == 1 and expected is None:
                expected = ((raw[0] & 0x0F) << 8) | raw[1]
                buf.extend(raw[2:8])
                self.bus.send(Frame(self.tx_id, bytes([0x30, 0x00, 0x00])))
                next_seq = 1
                if len(buf) >= expected:
                    return bytes(buf[:expected])
                continue
            if kind == 2 and expected is not None:
                seq = raw[0] & 0x0F
                if seq != (next_seq & 0x0F):
                    return None
                buf.extend(raw[1:8])
                next_seq += 1
                if len(buf) >= expected:
                    return bytes(buf[:expected])
        return None
