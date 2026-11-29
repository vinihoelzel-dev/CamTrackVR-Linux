"""Robust webcam capture with explicit backend selection and reconnection.

Design notes
------------
* The capture thread owns the ``cv2.VideoCapture`` object exclusively.
* Consumers read a single "latest frame" slot (bounded memory, no queue): if
  inference is slower than the camera, old frames are dropped instead of adding
  latency.
* A process-wide registry prevents two components (or two app instances) from
  opening the same camera index at the same time.
* Requested resolution is *not* trusted: the actual width/height/fps reported by
  the driver are read back and surfaced to the UI.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

import numpy as np

from . import types as T
from ..platform_support import (
    BACKEND_LABELS,
    default_backend,
    normalize_backend,
)

try:  # pragma: no cover - import failure is handled at runtime
    import cv2 as _cv2
except Exception:  # pragma: no cover
    _cv2 = None


class CameraBackend(str, Enum):
    DSHOW = "dshow"
    MSMF = "msmf"
    V4L2 = "v4l2"
    ANY = "any"

    @property
    def label(self) -> str:
        return BACKEND_LABELS[self.value]


_BACKEND_ATTRS = {
    "dshow": "CAP_DSHOW",
    "msmf": "CAP_MSMF",
    "v4l2": "CAP_V4L2",
    "any": "CAP_ANY",
}


def backend_flag(name: str, cv2_module: Any = None) -> int:
    cv2m = cv2_module or _cv2
    if cv2m is None:
        return 0
    key = normalize_backend(name)
    attr = _BACKEND_ATTRS.get(key, "CAP_ANY")
    return int(getattr(cv2m, attr, getattr(cv2m, "CAP_ANY", 0)))


def fourcc_code(text: str, cv2_module: Any = None) -> int:
    cv2m = cv2_module or _cv2
    text = (text or "").strip()
    if cv2m is None or not text:
        return 0
    try:
        return int(cv2m.VideoWriter_fourcc(*text[:4].ljust(4)))
    except Exception:
        return 0


class CameraBusyError(RuntimeError):
    pass


class CameraRegistry:
    """Process-wide set of camera indices currently owned by CamTrackVR."""

    _lock = threading.Lock()
    _open: set[int] = set()

    @classmethod
    def acquire(cls, index: int) -> None:
        with cls._lock:
            if index in cls._open:
                raise CameraBusyError(f"camera {index} is already open in this process")
            cls._open.add(index)

    @classmethod
    def release(cls, index: int) -> None:
        with cls._lock:
            cls._open.discard(index)

    @classmethod
    def is_open(cls, index: int) -> bool:
        with cls._lock:
            return index in cls._open

    @classmethod
    def snapshot(cls) -> set[int]:
        with cls._lock:
            return set(cls._open)


@dataclass
class CameraConfig:
    index: int = 0
    backend: str = field(default_factory=default_backend)
    width: int = 640
    height: int = 360
    fps: float = 30.0
    fourcc: str = "MJPG"
    buffer_size: int = 1
    auto_reconnect: bool = True
    reconnect_interval_s: float = 2.0
    max_read_failures: int = 15
    warmup_frames: int = 4


@dataclass
class CameraInfo:
    index: int
    backend: str
    name: str
    width: int = 0
    height: int = 0
    fps: float = 0.0
    available: bool = False
    busy: bool = False
    error: str = ""

    @property
    def display_name(self) -> str:
        if self.busy:
            return f"{self.name} (in use)"
        if not self.available:
            return f"{self.name} (unavailable)"
        return f"{self.name} - {self.width}x{self.height} @ {self.fps:.0f} fps"


@dataclass(frozen=True)
class FramePacket:
    frame: np.ndarray
    seq: int
    timestamp: float
    width: int
    height: int
    fps: float


def enumerate_cameras(
    backend: str | None = None,
    max_index: int = 8,
    cv2_module: Any = None,
    probe_size: tuple[int, int] = (640, 360),
) -> list[CameraInfo]:
    """Probe camera indices and report the *actual* supported resolution.

    This is intentionally a blocking call; the UI runs it in a worker thread.
    """
    cv2m = cv2_module or _cv2
    backend = normalize_backend(backend or default_backend())
    results: list[CameraInfo] = []
    if cv2m is None:
        return [
            CameraInfo(
                index=-1,
                backend=backend,
                name="OpenCV",
                error="OpenCV (cv2) is unavailable. Run ./install.sh to install the app dependencies.",
            )
        ]

    for index in range(max_index + 1):
        name = f"Camera {index}"
        if CameraRegistry.is_open(index):
            results.append(CameraInfo(index, backend, name, busy=True))
            continue
        cap = None
        try:
            cap = cv2m.VideoCapture(index, backend_flag(backend, cv2m))
            if not cap or not cap.isOpened():
                continue
            cap.set(getattr(cv2m, "CAP_PROP_FRAME_WIDTH", 3), float(probe_size[0]))
            cap.set(getattr(cv2m, "CAP_PROP_FRAME_HEIGHT", 4), float(probe_size[1]))
            ok = False
            for _ in range(5):
                ok, frame = cap.read()
                if ok and frame is not None:
                    break
                time.sleep(0.05)
            if not ok:
                continue
            width = int(cap.get(getattr(cv2m, "CAP_PROP_FRAME_WIDTH", 3)) or 0)
            height = int(cap.get(getattr(cv2m, "CAP_PROP_FRAME_HEIGHT", 4)) or 0)
            fps = float(cap.get(getattr(cv2m, "CAP_PROP_FPS", 5)) or 0.0)
            results.append(
                CameraInfo(
                    index=index,
                    backend=backend,
                    name=name,
                    width=width or int(frame.shape[1]),
                    height=height or int(frame.shape[0]),
                    fps=fps,
                    available=True,
                )
            )
        except Exception as exc:  # pragma: no cover - driver specific
            results.append(CameraInfo(index, backend, name, error=str(exc)))
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
    return results


class CameraCapture:
    """Threaded camera reader with a single-slot frame handoff."""

    def __init__(
        self,
        config: CameraConfig | None = None,
        cv2_module: Any = None,
        on_status: Callable[[T.CameraStatus], None] | None = None,
    ) -> None:
        self.config = config or CameraConfig()
        self._cv2 = cv2_module or _cv2
        self._on_status = on_status
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._reconnect_event = threading.Event()
        self._condition = threading.Condition()
        self._cap: Any = None
        self._latest: FramePacket | None = None
        self._served_seq = -1
        self._seq = 0
        self._dropped = 0
        self._frames_in_window = 0
        self._window_start = 0.0
        self._measured_fps = 0.0
        self._registered = False
        self._status = T.CameraStatus(
            requested_width=self.config.width,
            requested_height=self.config.height,
            requested_fps=self.config.fps,
            backend=self.config.backend,
            index=self.config.index,
        )

    # -- lifecycle ----------------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def status(self) -> T.CameraStatus:
        with self._condition:
            return T.CameraStatus(**vars(self._status))

    def start(self) -> None:
        if self.running:
            return
        if self._cv2 is None:
            raise RuntimeError("OpenCV (cv2) is not available")
        CameraRegistry.acquire(self.config.index)
        self._registered = True
        self._stop_event.clear()
        self._reconnect_event.clear()
        self._thread = threading.Thread(target=self._loop, name="CamTrackVR-Capture", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self._reconnect_event.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        self._release_capture()
        if self._registered:
            CameraRegistry.release(self.config.index)
            self._registered = False
        self._set_status(connected=False, message="stopped")

    def reconnect(self) -> None:
        self._reconnect_event.set()
        with self._condition:
            self._condition.notify_all()

    # -- frame access -------------------------------------------------------
    def latest(self) -> FramePacket | None:
        with self._condition:
            packet = self._latest
            if packet is not None:
                self._served_seq = packet.seq
            return packet

    def wait_for_new(self, last_seq: int, timeout: float = 0.1) -> FramePacket | None:
        with self._condition:
            packet = self._latest
            if packet is not None and packet.seq != last_seq:
                self._served_seq = packet.seq
                return packet
            self._condition.wait(timeout)
            packet = self._latest
            if packet is not None and packet.seq != last_seq:
                self._served_seq = packet.seq
                return packet
            return None

    # -- internals ----------------------------------------------------------
    def _set_status(self, **kwargs) -> None:
        with self._condition:
            for key, value in kwargs.items():
                if hasattr(self._status, key):
                    setattr(self._status, key, value)
            snapshot = T.CameraStatus(**vars(self._status))
        if self._on_status:
            try:
                self._on_status(snapshot)
            except Exception:
                pass

    def _release_capture(self) -> None:
        cap = self._cap
        self._cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

    def _try_open(self) -> bool:
        cv2m = self._cv2
        cfg = self.config
        self._set_status(connected=False, message="opening camera")
        try:
            cap = cv2m.VideoCapture(cfg.index, backend_flag(cfg.backend, cv2m))
        except Exception as exc:
            self._set_status(connected=False, message=f"open failed: {exc}")
            return False
        if not cap or not cap.isOpened():
            self._set_status(connected=False, message="camera not available")
            try:
                if cap:
                    cap.release()
            except Exception:
                pass
            return False

        try:
            code = fourcc_code(cfg.fourcc, cv2m)
            if code:
                cap.set(getattr(cv2m, "CAP_PROP_FOURCC", 6), float(code))
            cap.set(getattr(cv2m, "CAP_PROP_FRAME_WIDTH", 3), float(cfg.width))
            cap.set(getattr(cv2m, "CAP_PROP_FRAME_HEIGHT", 4), float(cfg.height))
            cap.set(getattr(cv2m, "CAP_PROP_FPS", 5), float(cfg.fps))
            cap.set(getattr(cv2m, "CAP_PROP_BUFFERSIZE", 38), float(max(1, cfg.buffer_size)))

            # Warm-up: the first frames from DirectShow are often empty or dark.
            frame = None
            for _ in range(max(1, cfg.warmup_frames)):
                ok, candidate = cap.read()
                if ok and candidate is not None and candidate.size:
                    frame = candidate
                    break
                time.sleep(0.02)
            if frame is None:
                self._set_status(connected=False, message="camera opened but produced no frames")
                cap.release()
                return False

            actual_w = int(cap.get(getattr(cv2m, "CAP_PROP_FRAME_WIDTH", 3)) or frame.shape[1])
            actual_h = int(cap.get(getattr(cv2m, "CAP_PROP_FRAME_HEIGHT", 4)) or frame.shape[0])
            reported_fps = float(cap.get(getattr(cv2m, "CAP_PROP_FPS", 5)) or 0.0)
        except Exception as exc:  # pragma: no cover - driver specific
            self._set_status(connected=False, message=f"camera configuration failed: {exc}")
            try:
                cap.release()
            except Exception:
                pass
            return False

        self._cap = cap
        self._window_start = time.monotonic()
        self._frames_in_window = 0
        self._measured_fps = reported_fps
        message = f"connected {actual_w}x{actual_h}"
        if (actual_w, actual_h) != (cfg.width, cfg.height):
            message += f" (requested {cfg.width}x{cfg.height})"
        self._set_status(
            connected=True,
            width=actual_w,
            height=actual_h,
            fps=reported_fps,
            message=message,
        )
        return True

    def _loop(self) -> None:
        cfg = self.config
        failures = 0
        last_log = 0.0
        while not self._stop_event.is_set():
            if self._reconnect_event.is_set():
                self._reconnect_event.clear()
                self._release_capture()
                failures = 0

            if self._cap is None:
                if not self._try_open():
                    if not cfg.auto_reconnect:
                        self._stop_event.wait(0.25)
                        continue
                    self._stop_event.wait(max(0.25, cfg.reconnect_interval_s))
                continue

            try:
                ok, frame = self._cap.read()
            except Exception as exc:  # pragma: no cover - driver specific
                ok, frame = False, None
                self._set_status(message=f"read failed: {exc}")

            if not ok or frame is None or getattr(frame, "size", 0) == 0:
                failures += 1
                if failures >= cfg.max_read_failures:
                    self._release_capture()
                    failures = 0
                    self._set_status(connected=False, message="camera disconnected")
                else:
                    time.sleep(0.005)
                continue

            failures = 0
            now = time.monotonic()
            self._seq += 1
            self._frames_in_window += 1
            elapsed = now - self._window_start
            if elapsed >= 1.0:
                self._measured_fps = self._frames_in_window / elapsed
                self._frames_in_window = 0
                self._window_start = now

            packet = FramePacket(
                frame=frame,
                seq=self._seq,
                timestamp=now,
                width=int(frame.shape[1]),
                height=int(frame.shape[0]),
                fps=self._measured_fps,
            )
            with self._condition:
                if self._latest is not None and self._latest.seq > self._served_seq:
                    self._dropped += 1
                self._latest = packet
                self._status.frames = self._seq
                self._status.dropped = self._dropped
                self._status.last_frame_time = now
                self._status.fps = self._measured_fps
                self._condition.notify_all()

        self._release_capture()
