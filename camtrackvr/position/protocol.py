"""``CTVX`` wire format: webcam head position to the Monado phone driver.

Layout (little-endian, 32 bytes, mirrors ``phone_position.c`` in the fork)::

    magic        4s   "CTVX"
    version      B    1
    flags        B    bit 0 = position valid
    seq          H
    timestamp_ns q    PC monotonic clock
    x, y, z      3f   metres, OpenXR tracking space
    confidence   f    0..1

The driver listens on 127.0.0.1:5506 and only the IP-less loopback socket is
used: the sender runs on the same PC as ``monado-service``.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

MAGIC = b"CTVX"
VERSION = 1
FLAG_VALID = 1 << 0

PORT = 5506
HOST = "127.0.0.1"

HEADER = struct.Struct("<4sBBHq3ff")
PACKET_SIZE = HEADER.size


@dataclass(frozen=True)
class PositionPacket:
    """One head-position sample."""

    seq: int
    timestamp_ns: int
    x: float
    y: float
    z: float
    confidence: float = 1.0
    valid: bool = True

    def encode(self) -> bytes:
        return HEADER.pack(
            MAGIC,
            VERSION,
            FLAG_VALID if self.valid else 0,
            self.seq & 0xFFFF,
            int(self.timestamp_ns),
            float(self.x),
            float(self.y),
            float(self.z),
            float(self.confidence),
        )

    @classmethod
    def decode(cls, data: bytes) -> "PositionPacket | None":
        """Parse a packet, rejecting anything the driver would reject."""
        if len(data) != PACKET_SIZE:
            return None
        magic, version, flags, seq, timestamp_ns, x, y, z, confidence = HEADER.unpack(data)
        if magic != MAGIC or version != VERSION:
            return None
        if not all(math.isfinite(value) for value in (x, y, z, confidence)):
            return None
        if not 0.0 <= confidence <= 1.0:
            return None
        return cls(
            seq=int(seq),
            timestamp_ns=int(timestamp_ns),
            x=float(x),
            y=float(y),
            z=float(z),
            confidence=float(confidence),
            valid=bool(flags & FLAG_VALID),
        )
