"""Image sources for PC-side hand tracking.

``PhoneFrameReceiver`` listens for ``PHF1`` JPEG datagrams. ``LocalCameraSource``
wraps the existing webcam capture so the whole pipeline can be tested without
the phone. Both expose the same ``wait_for_new()`` single-slot interface.
"""

from __future__ import annotations

import socket
import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

from ..core.camera import CameraCapture, CameraConfig
from .protocol import PhoneFrame, parse_frame


# A sequence number this far below the latest one is not a late/duplicated
# datagram: the phone app restarted (its counter starts again at 0) or the
# 32-bit counter wrapped around.
SENDER_RESTART_SEQ_GAP = 64

# Rolling window for the receive-interval diagnostics. Keeping only the last
# minute prevents a single pause (app in background, camera restart) from
# distorting the mean for the rest of the session.
INTERVAL_WINDOW_NS = 60_000_000_000


@dataclass
class SourceStats:
    received: int = 0
    dropped: int = 0
    invalid: int = 0
    duplicates: int = 0
    restarts: int = 0
    last_seq: int = -1
    last_width: int = 0
    last_height: int = 0
    # Intervals between accepted PHF1 frames on the UDP socket.
    interval_mean_ms: float = 0.0
    interval_p95_ms: float = 0.0


class PhoneFrameReceiver:
    """UDP receiver with a single latest-frame slot (no growing queue)."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 5505,
        recv_buffer: int = 4 * 1024 * 1024,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.recv_buffer = int(recv_buffer)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._condition = threading.Condition()
        self._latest: PhoneFrame | None = None
        self._stats = SourceStats()
        self._last_received_ns = 0
        # (received_ns, interval_ms), accepted frames only.
        self._intervals_ms: deque[tuple[int, float]] = deque(maxlen=4096)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def stats(self) -> SourceStats:
        with self._condition:
            stats = SourceStats(**vars(self._stats))
            cutoff_ns = time.time_ns() - INTERVAL_WINDOW_NS
            while self._intervals_ms and self._intervals_ms[0][0] < cutoff_ns:
                self._intervals_ms.popleft()
            intervals = sorted(value for _, value in self._intervals_ms)
        if intervals:
            stats.interval_mean_ms = sum(intervals) / len(intervals)
            rank = max(0, min(len(intervals) - 1, int(0.95 * len(intervals) + 0.999999) - 1))
            stats.interval_p95_ms = intervals[rank]
        return stats

    def start(self) -> None:
        if self.running:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.recv_buffer)
        except OSError:
            pass
        sock.bind((self.host, self.port))
        sock.settimeout(0.25)
        self._socket = sock
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="CamTrackVR-PhoneFrames", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._socket
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        with self._condition:
            self._condition.notify_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._socket = None

    def wait_for_new(self, last_seq: int, timeout: float = 0.1) -> PhoneFrame | None:
        with self._condition:
            frame = self._latest
            if frame is not None and frame.seq != last_seq:
                return frame
            self._condition.wait(timeout)
            frame = self._latest
            if frame is not None and frame.seq != last_seq:
                return frame
            return None

    def _loop(self) -> None:
        sock = self._socket
        if sock is None:
            return
        while not self._stop.is_set():
            try:
                data, address = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                if not self._stop.is_set():
                    continue
                break
            frame = parse_frame(data, (address[0], int(address[1])))
            if frame is None:
                with self._condition:
                    self._stats.invalid += 1
                continue
            frame.received_ns = time.time_ns()
            with self._condition:
                if self._latest is not None and frame.seq <= self._latest.seq:
                    if self._latest.seq - frame.seq <= SENDER_RESTART_SEQ_GAP:
                        self._stats.duplicates += 1
                        continue
                    # The sender restarted: follow its new numbering instead of
                    # ignoring it until it climbs past the old counter.
                    self._stats.restarts += 1
                if self._latest is not None:
                    self._stats.dropped += 1
                if self._last_received_ns:
                    self._intervals_ms.append(
                        (frame.received_ns, (frame.received_ns - self._last_received_ns) / 1e6)
                    )
                self._last_received_ns = frame.received_ns
                self._latest = frame
                self._stats.received += 1
                self._stats.last_seq = frame.seq
                self._stats.last_width = frame.width
                self._stats.last_height = frame.height
                self._condition.notify_all()


class LocalCameraSource:
    """Webcam adapter used for local testing of the PC pipeline."""

    def __init__(
        self,
        index: int = 0,
        width: int = 640,
        height: int = 360,
        fps: float = 30.0,
    ) -> None:
        self._capture = CameraCapture(
            CameraConfig(index=index, width=width, height=height, fps=fps)
        )

    @property
    def running(self) -> bool:
        return self._capture.running

    @property
    def stats(self) -> SourceStats:
        status = self._capture.status
        return SourceStats(
            received=status.frames,
            dropped=status.dropped,
            last_width=status.width,
            last_height=status.height,
        )

    def start(self) -> None:
        self._capture.start()

    def stop(self) -> None:
        self._capture.stop()

    def wait_for_new(self, last_seq: int, timeout: float = 0.1) -> PhoneFrame | None:
        packet = self._capture.wait_for_new(last_seq, timeout)
        if packet is None:
            return None
        return PhoneFrame(
            seq=packet.seq,
            timestamp_ns=time.time_ns(),
            width=packet.width,
            height=packet.height,
            image_bgr=np.asarray(packet.frame),
        )
