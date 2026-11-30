"""Wire formats shared with the Monado Phone HMD fork.

Two protocols live here:

* ``PHF1`` datagrams carry one JPEG frame from the phone to the PC (port 5505).
* Hand packets carry 21 landmarks per hand to ``monado-service`` (port 5504),
  exactly as ``HandsPacket.encode()`` does on the Android side.

Both use little-endian fields, matching the C structs in the fork.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

FRAME_MAGIC = b"PHF1"
FRAME_HEADER = struct.Struct("<4sIqHH")  # magic, seq, timestamp_ns, width, height
FRAME_HEADER_SIZE = FRAME_HEADER.size

HAND_LANDMARKS = 21
HAND_FLOATS = HAND_LANDMARKS * 3
HAND_HEADER = struct.Struct("<qb")  # timestamp_ns, flags
HAND_HEADER_SIZE = HAND_HEADER.size
HAND_SIZE = HAND_FLOATS * 4

FLAG_LEFT = 1 << 0
FLAG_RIGHT = 1 << 1
FLAG_EXTERNAL = 1 << 2


@dataclass
class PhoneFrame:
    """One image delivered by the phone (or by the local test camera)."""

    seq: int
    timestamp_ns: int
    width: int
    height: int
    jpeg: bytes = b""
    address: tuple[str, int] = ("", 0)
    received_ns: int = 0
    image_bgr: np.ndarray | None = None


def encode_frame(
    seq: int,
    timestamp_ns: int,
    width: int,
    height: int,
    jpeg: bytes,
) -> bytes:
    """Build a ``PHF1`` datagram payload."""
    return FRAME_HEADER.pack(FRAME_MAGIC, seq & 0xFFFFFFFF, int(timestamp_ns), width, height) + bytes(jpeg)


def parse_frame(data: bytes, address: tuple[str, int] = ("", 0)) -> PhoneFrame | None:
    """Parse a ``PHF1`` datagram. Returns ``None`` for malformed packets."""
    if len(data) < FRAME_HEADER_SIZE:
        return None
    magic, seq, timestamp_ns, width, height = FRAME_HEADER.unpack_from(data)
    if magic != FRAME_MAGIC or width < 1 or height < 1:
        return None
    jpeg = data[FRAME_HEADER_SIZE:]
    if not jpeg:
        return None
    return PhoneFrame(
        seq=int(seq),
        timestamp_ns=int(timestamp_ns),
        width=int(width),
        height=int(height),
        jpeg=jpeg,
        address=address,
    )


@dataclass
class HandPacket:
    """Metric hand landmarks ready for ``monado-service``.

    Landmarks are (21, 3) float arrays in the same space the Android app sends:
    X right, Y up, Z away from the user (negative in front).
    """

    timestamp_ns: int
    left: np.ndarray | None = None
    right: np.ndarray | None = None

    @property
    def flags(self) -> int:
        flags = 0
        if self.left is not None:
            flags |= FLAG_LEFT
        if self.right is not None:
            flags |= FLAG_RIGHT
        return flags

    def encode(self) -> bytes:
        """Serialise with the exact layout expected by ``net_hand_thread()``."""
        parts = [HAND_HEADER.pack(int(self.timestamp_ns), self.flags)]
        for hand in (self.left, self.right):
            if hand is not None:
                array = np.asarray(hand, dtype="<f4").reshape(HAND_FLOATS)
                parts.append(array.tobytes())
        return b"".join(parts)

    @classmethod
    def decode(cls, data: bytes) -> "HandPacket | None":
        """Decode a hand packet. Mirrors the length checks in the C driver."""
        if len(data) < HAND_HEADER_SIZE:
            return None
        timestamp_ns, flags = HAND_HEADER.unpack_from(data)
        expected = HAND_HEADER_SIZE
        if flags & FLAG_LEFT:
            expected += HAND_SIZE
        if flags & FLAG_RIGHT:
            expected += HAND_SIZE
        if len(data) != expected:
            return None

        offset = HAND_HEADER_SIZE
        left = right = None
        if flags & FLAG_LEFT:
            left = np.frombuffer(data, dtype="<f4", count=HAND_FLOATS, offset=offset).reshape(
                HAND_LANDMARKS, 3
            )
            offset += HAND_SIZE
        if flags & FLAG_RIGHT:
            right = np.frombuffer(data, dtype="<f4", count=HAND_FLOATS, offset=offset).reshape(
                HAND_LANDMARKS, 3
            )
        return cls(timestamp_ns=int(timestamp_ns), left=left, right=right)
