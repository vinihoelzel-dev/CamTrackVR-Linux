"""Versioned wire packet for phone HMD orientation samples.

The packet is intentionally small and independent of the existing CTV1
controller-input protocol on UDP 9002 and VRChat OSC on UDP 9000.
Quaternion order on the wire is w, x, y, z (OpenVR convention).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

MAGIC = b"CTHP"
VERSION = 1
FLAG_CONNECTED = 1 << 0
KNOWN_FLAGS = FLAG_CONNECTED
DEFAULT_PORT = 9003
PACKET = struct.Struct("!4sBBIQ4f")


@dataclass(frozen=True)
class HeadPoseSample:
    sequence: int
    timestamp_ns: int
    quaternion_wxyz: tuple[float, float, float, float]
    connected: bool = True


def encode_pose(sample: HeadPoseSample) -> bytes:
    """Serialize one orientation sample; timestamps use the sender's monotonic clock."""
    if not 0 <= int(sample.sequence) <= 0xFFFFFFFF:
        raise ValueError("sequence must fit in uint32")
    if not 0 <= int(sample.timestamp_ns) <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("timestamp_ns must fit in uint64")
    if len(sample.quaternion_wxyz) != 4:
        raise ValueError("quaternion must contain w, x, y, z")
    q = tuple(float(value) for value in sample.quaternion_wxyz)
    if not all(math.isfinite(value) for value in q):
        raise ValueError("quaternion values must be finite")
    norm = math.sqrt(sum(value * value for value in q))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=0.02):
        raise ValueError("quaternion must be normalized (unit length)")
    flags = FLAG_CONNECTED if sample.connected else 0
    try:
        return PACKET.pack(MAGIC, VERSION, flags, int(sample.sequence),
                           int(sample.timestamp_ns), *q)
    except struct.error as exc:
        raise ValueError(f"invalid head pose packet: {exc}") from exc


def decode_pose(packet: bytes) -> HeadPoseSample:
    """Parse and validate a complete pose datagram."""
    if len(packet) != PACKET.size:
        raise ValueError(f"expected {PACKET.size}-byte packet, received {len(packet)}")
    magic, version, flags, sequence, timestamp_ns, *values = PACKET.unpack(packet)
    if magic != MAGIC:
        raise ValueError("invalid head pose packet magic")
    if version != VERSION:
        raise ValueError(f"unsupported head pose packet version {version}")
    if flags & ~KNOWN_FLAGS:
        raise ValueError("head pose packet contains unknown flags")
    q = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in q):
        raise ValueError("quaternion values must be finite")
    norm = math.sqrt(sum(value * value for value in q))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=0.02):
        raise ValueError("quaternion must be normalized (unit length)")
    return HeadPoseSample(sequence, timestamp_ns, q, bool(flags & FLAG_CONNECTED))
