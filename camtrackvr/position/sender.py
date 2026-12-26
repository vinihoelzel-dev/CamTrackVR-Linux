"""Rate-limited UDP sender for ``CTVX`` head-position packets."""

from __future__ import annotations

import socket

import numpy as np

from .protocol import HOST, PORT, PositionPacket


class HeadPositionSender:
    """Send at most ``send_hz`` packets per second to the Monado driver."""

    def __init__(self, host: str = HOST, port: int = PORT, send_hz: float = 30.0) -> None:
        self._address = (host, int(port))
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._interval = 1.0 / max(1.0, float(send_hz))
        self._last_send = -1e9
        self._seq = 0

    def send(self, position: np.ndarray, now: float, confidence: float = 1.0) -> bool:
        """Send one sample if the rate limit allows; return whether it was sent."""
        if now - self._last_send < self._interval:
            return False
        p = np.asarray(position, dtype=float).reshape(3)
        if not np.all(np.isfinite(p)):
            return False
        self._seq = (self._seq + 1) & 0xFFFF
        packet = PositionPacket(
            seq=self._seq,
            timestamp_ns=int(now * 1e9),
            x=float(p[0]),
            y=float(p[1]),
            z=float(p[2]),
            confidence=float(min(1.0, max(0.0, confidence))),
        )
        self._sock.sendto(packet.encode(), self._address)
        self._last_send = now
        return True

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass
