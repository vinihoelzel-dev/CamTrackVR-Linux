"""Wire format of the webcam arm packets read by ``phone_arms.c`` in the Monado fork.

One 72-byte little-endian datagram (UDP 5507 by default)::

    magic "CTVA" | u8 version (1) | u8 flags | u16 reserved | i64 timestamp_ns
    left:  f32 wrist[3] | f32 elbow[3] | f32 confidence
    right: f32 wrist[3] | f32 elbow[3] | f32 confidence

``flags`` bit 0 = left valid, bit 1 = right valid. Positions are metres relative to the
head, in an upright frame aligned with the webcam: +X to the right of a user facing the
webcam, +Y up, +Z away from the webcam (a user facing it looks along -Z, like OpenXR).
The driver rotates this frame into its tracking space by itself.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

ARM_MAGIC = b"CTVA"
ARM_VERSION = 1
ARM_HEADER = struct.Struct("<4sBBHq")
ARM_SIDE = struct.Struct("<7f")
ARM_PACKET_SIZE = ARM_HEADER.size + 2 * ARM_SIDE.size  # 72
FLAG_LEFT = 1 << 0
FLAG_RIGHT = 1 << 1


@dataclass
class ArmSide:
    wrist: np.ndarray = field(default_factory=lambda: np.zeros(3))
    elbow: np.ndarray = field(default_factory=lambda: np.zeros(3))
    confidence: float = 0.0
    valid: bool = False


@dataclass
class ArmPacket:
    timestamp_ns: int
    left: ArmSide = field(default_factory=ArmSide)
    right: ArmSide = field(default_factory=ArmSide)

    def encode(self) -> bytes:
        flags = (FLAG_LEFT if self.left.valid else 0) | (FLAG_RIGHT if self.right.valid else 0)
        out = [ARM_HEADER.pack(ARM_MAGIC, ARM_VERSION, flags, 0, int(self.timestamp_ns))]
        for side in (self.left, self.right):
            w = np.asarray(side.wrist, dtype=float).reshape(3)
            e = np.asarray(side.elbow, dtype=float).reshape(3)
            out.append(ARM_SIDE.pack(*w, *e, float(side.confidence)))
        return b"".join(out)

    @classmethod
    def decode(cls, data: bytes) -> "ArmPacket | None":
        if len(data) != ARM_PACKET_SIZE:
            return None
        magic, version, flags, _reserved, ts = ARM_HEADER.unpack_from(data)
        if magic != ARM_MAGIC or version != ARM_VERSION:
            return None
        sides = []
        for i in range(2):
            v = ARM_SIDE.unpack_from(data, ARM_HEADER.size + i * ARM_SIDE.size)
            sides.append(ArmSide(np.array(v[0:3]), np.array(v[3:6]), float(v[6]), bool(flags & (1 << i))))
        return cls(ts, sides[0], sides[1])
