"""Threaded PC-side hand tracking pipeline.

    image source (phone UDP 5505 or local webcam)
        -> decode JPEG
        -> MediaPipe HandLandmarker
        -> HandPacket.encode()
        -> UDP 5504 to monado-service

The source already keeps only the newest frame, so a slow inference step drops
old frames instead of accumulating latency. UDP publication is fire-and-forget:
the phone HMD driver keeps the latest hand packet, like it did before.
"""

from __future__ import annotations

import logging
import math
import socket
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field

import numpy as np

from .estimator import HandEstimator, HandEstimatorConfig
from .protocol import HandPacket
from .receiver import LocalCameraSource, PhoneFrameReceiver, SourceStats

log = logging.getLogger(__name__)


def _mean(samples) -> float:
    return sum(samples) / len(samples) if samples else 0.0


def _p95(samples) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    rank = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return float(ordered[rank])


@dataclass
class HandPipelineConfig:
    source: str = "phone"  # "phone" or "local"
    host: str = "0.0.0.0"
    frame_port: int = 5505
    hands_host: str = "127.0.0.1"
    hands_port: int = 5504
    camera_index: int = 0
    camera_width: int = 640
    camera_height: int = 360
    camera_fps: float = 30.0
    # Phone frames arrive in the camera's own orientation. With the phone in
    # reverse landscape (cameras on the right) they are upside down: rotate back.
    phone_image_rotation: int = 0
    estimator: HandEstimatorConfig = field(default_factory=HandEstimatorConfig)


@dataclass
class HandPipelineStats:
    running: bool = False
    source: str = ""
    frames_in: int = 0
    frames_out: int = 0
    decode_errors: int = 0
    inference_errors: int = 0
    send_errors: int = 0
    inference_ms: float = 0.0
    gpu_inference_ms: float = 0.0
    decode_ms: float = 0.0
    frame_ms: float = 0.0
    frame_mean_ms: float = 0.0
    frame_p95_ms: float = 0.0
    gpu_inference_mean_ms: float = 0.0
    gpu_inference_p95_ms: float = 0.0
    decode_mean_ms: float = 0.0
    decode_p95_ms: float = 0.0
    slot_losses: int = 0
    slot_swaps: int = 0
    fps: float = 0.0
    source_stats: dict = field(default_factory=dict)
    last_error: str = ""
    preview_bgr: np.ndarray | None = None
    image_landmarks: dict[str, np.ndarray] = field(default_factory=dict)
    hand_positions: dict[str, np.ndarray] = field(default_factory=dict)
    last_frame_monotonic: float = 0.0


class PhoneHandsPipeline:
    """Runs inference on the newest frame and publishes hand landmarks."""

    def __init__(self, config: HandPipelineConfig | None = None) -> None:
        self.config = config or HandPipelineConfig()
        self._estimator: HandEstimator | None = None
        self._source: PhoneFrameReceiver | LocalCameraSource | None = None
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._stats = HandPipelineStats(source=self.config.source)
        self._window_start = 0.0
        self._window_frames = 0
        self._frame_samples: deque[float] = deque(maxlen=4096)
        self._gpu_samples: deque[float] = deque(maxlen=4096)
        self._decode_samples: deque[float] = deque(maxlen=4096)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def snapshot(self) -> HandPipelineStats:
        with self._lock:
            stats = HandPipelineStats(
                **{
                    **vars(self._stats),
                    "image_landmarks": {
                        label: points.copy() for label, points in self._stats.image_landmarks.items()
                    },
                    "hand_positions": {
                        label: points.copy() for label, points in self._stats.hand_positions.items()
                    },
                }
            )
            if self._stats.preview_bgr is not None:
                stats.preview_bgr = self._stats.preview_bgr.copy()
        if self._source is not None:
            stats.source_stats = asdict(self._source.stats)
        return stats

    def start(self) -> None:
        if self.running:
            return
        cfg = self.config
        self._estimator = HandEstimator(cfg.estimator)
        if cfg.source == "local":
            self._source = LocalCameraSource(
                index=cfg.camera_index,
                width=cfg.camera_width,
                height=cfg.camera_height,
                fps=cfg.camera_fps,
            )
        elif cfg.source == "phone":
            self._source = PhoneFrameReceiver(host=cfg.host, port=cfg.frame_port)
        else:
            raise ValueError(f"unknown hand image source: {cfg.source}")

        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._source.start()
        self._stop.clear()
        self._window_start = time.monotonic()
        self._window_frames = 0
        with self._lock:
            self._stats.running = True
            self._stats.last_error = ""
            self._frame_samples.clear()
            self._gpu_samples.clear()
            self._decode_samples.clear()
        self._thread = threading.Thread(
            target=self._loop, name="CamTrackVR-HandInference", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        if self._source is not None:
            try:
                self._source.stop()
            except Exception:
                pass
        self._source = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
        self._socket = None
        if self._estimator is not None:
            self._estimator.close()
        self._estimator = None
        with self._lock:
            self._stats.running = False

    def _refresh_summary(self) -> None:
        with self._lock:
            self._stats.frame_mean_ms = _mean(self._frame_samples)
            self._stats.frame_p95_ms = _p95(self._frame_samples)
            self._stats.gpu_inference_mean_ms = _mean(self._gpu_samples)
            self._stats.gpu_inference_p95_ms = _p95(self._gpu_samples)
            self._stats.decode_mean_ms = _mean(self._decode_samples)
            self._stats.decode_p95_ms = _p95(self._decode_samples)

    def run(self, report_interval_s: float = 2.0) -> None:
        """Block until interrupted, printing a compact status line."""
        self.start()
        try:
            next_report = time.monotonic() + report_interval_s
            while self.running:
                if time.monotonic() >= next_report:
                    self._refresh_summary()
                    stats = self.snapshot()
                    source = stats.source_stats
                    log.info(
                        "hands in=%d out=%d fps=%.1f inference=%.1fms gpu=%.1fms decode=%.1fms "
                        "frame_mean=%.1fms frame_p95=%.1fms gpu_p95=%.1fms decode_p95=%.1fms "
                        "recv_interval=%.1fms recv_interval_p95=%.1fms slot_losses=%d slot_swaps=%d "
                        "errors=%d/%d/%d",
                        stats.frames_in,
                        stats.frames_out,
                        stats.fps,
                        stats.inference_ms,
                        stats.gpu_inference_ms,
                        stats.decode_ms,
                        stats.frame_mean_ms,
                        stats.frame_p95_ms,
                        stats.gpu_inference_p95_ms,
                        stats.decode_p95_ms,
                        source.get("interval_mean_ms", 0.0),
                        source.get("interval_p95_ms", 0.0),
                        stats.slot_losses,
                        stats.slot_swaps,
                        stats.decode_errors,
                        stats.inference_errors,
                        stats.send_errors,
                    )
                    next_report = time.monotonic() + report_interval_s
                self._stop.wait(0.25)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def _loop(self) -> None:
        import cv2

        rotate_code = None
        if self.config.source == "phone":
            rotate_code = {
                90: cv2.ROTATE_90_CLOCKWISE,
                180: cv2.ROTATE_180,
                270: cv2.ROTATE_90_COUNTERCLOCKWISE,
            }.get(self.config.phone_image_rotation % 360)

        source = self._source
        estimator = self._estimator
        sock = self._socket
        if source is None or estimator is None or sock is None:
            return

        last_seq = -1
        while not self._stop.is_set():
            frame = source.wait_for_new(last_seq, 0.1)
            if frame is None:
                continue
            last_seq = frame.seq

            with self._lock:
                self._stats.frames_in += 1

            frame_started = time.perf_counter()
            decode_started = time.perf_counter()
            try:
                if frame.image_bgr is not None:
                    image = frame.image_bgr
                else:
                    buffer = np.frombuffer(frame.jpeg, dtype=np.uint8)
                    image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
                if image is None or getattr(image, "size", 0) == 0:
                    raise ValueError("empty frame")
                if rotate_code is not None:
                    image = cv2.rotate(image, rotate_code)
            except Exception as exc:
                with self._lock:
                    self._stats.decode_errors += 1
                    self._stats.last_error = f"decode: {exc}"
                continue
            decode_ms = (time.perf_counter() - decode_started) * 1000.0

            started = time.perf_counter()
            try:
                packet = estimator.detect(image, frame.timestamp_ns)
                gpu_inference_ms = float(estimator.last_inference_ms)
                preview = image.copy()
                image_landmarks = {
                    label: points.copy()
                    for label, points in estimator.last_image_landmarks.items()
                }
                hand_positions = {
                    "Left": packet.left.copy() if packet.left is not None else None,
                    "Right": packet.right.copy() if packet.right is not None else None,
                }
                hand_positions = {
                    label: points for label, points in hand_positions.items() if points is not None
                }
            except Exception as exc:
                with self._lock:
                    self._stats.inference_errors += 1
                    self._stats.last_error = f"inference: {exc}"
                log.warning("event=hand_inference_failed error=%s", exc)
                continue

            with self._lock:
                self._stats.preview_bgr = preview
                self._stats.image_landmarks = image_landmarks
                self._stats.hand_positions = hand_positions
                self._stats.last_frame_monotonic = time.monotonic()

            try:
                sock.sendto(
                    packet.encode(),
                    (self.config.hands_host, self.config.hands_port),
                )
            except OSError as exc:
                with self._lock:
                    self._stats.send_errors += 1
                    self._stats.last_error = f"send: {exc}"
                continue

            inference_ms = (time.perf_counter() - started) * 1000.0
            frame_ms = (time.perf_counter() - frame_started) * 1000.0
            with self._lock:
                self._stats.frames_out += 1
                self._stats.inference_ms = inference_ms
                self._stats.gpu_inference_ms = gpu_inference_ms
                self._stats.decode_ms = decode_ms
                self._stats.frame_ms = frame_ms
                self._stats.slot_losses = estimator.slot_losses
                self._stats.slot_swaps = estimator.slot_swaps
                self._frame_samples.append(frame_ms)
                self._gpu_samples.append(gpu_inference_ms)
                self._decode_samples.append(decode_ms)
                self._stats.fps = self._measure_fps()
                self._stats.preview_bgr = preview
                self._stats.image_landmarks = image_landmarks
                self._stats.hand_positions = hand_positions

    def _measure_fps(self) -> float:
        self._window_frames += 1
        now = time.monotonic()
        elapsed = now - self._window_start
        if elapsed < 1.0:
            return self._stats.fps
        fps = self._window_frames / elapsed
        self._window_start = now
        self._window_frames = 0
        return fps
