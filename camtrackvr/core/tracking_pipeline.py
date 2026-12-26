"""Threaded tracking pipeline.

Thread layout (one job per thread, bounded hand-offs):

    capture thread   (core.camera.CameraCapture)   camera -> single latest frame
    inference thread (this module)                 frame -> pose -> geometry -> trackers
    OSC thread       (osc.osc_client.OscTransmitter) newest tracker set -> UDP
    render thread    (Qt main thread)              newest snapshot -> screen

Every hand-off is a *single slot*, never an unbounded queue.  If a consumer is
slower than its producer the old value is overwritten and counted as dropped, so
latency cannot grow without bound.  The UI therefore never blocks on inference.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Callable

import numpy as np

from . import types as T
from .camera import CameraCapture, CameraConfig, FramePacket
from .coordinate_transform import TransformSettings
from .engine import TrackingEngine
from .filtering import FilterSettings
from .pose_estimator import MediaPipePoseEstimator, PoseEstimatorConfig
from .synthetic import SyntheticPoseSource
from .tracker_generator import TrackerConfig
from ..osc.osc_client import OscSettings, OscTransmitter, OscTransport
from ..position.head_position import HeadPositionEstimator, HeadPositionSettings
from ..position.sender import HeadPositionSender

log = logging.getLogger(__name__)

PREVIEW_QUEUE_FRAMES = 180


@dataclass
class PipelineSettings:
    camera: CameraConfig = field(default_factory=CameraConfig)
    pose: PoseEstimatorConfig = field(default_factory=PoseEstimatorConfig)
    transform: TransformSettings = field(default_factory=TransformSettings)
    trackers: TrackerConfig = field(default_factory=TrackerConfig)
    filters: FilterSettings = field(default_factory=FilterSettings)
    osc: OscSettings = field(default_factory=OscSettings)
    # Optional: send the head position estimated from the webcam to the
    # Monado phone driver (CTVX on UDP 5506). None keeps the feature off.
    position: HeadPositionSettings | None = None
    synthetic: bool = False
    # Calibration is optional for OSC.  It remains available as geometry tuning,
    # but it must never prevent the live UDP path from being tested.
    require_calibration: bool = False


class TrackingPipeline:
    """Owns the worker threads and publishes immutable UI snapshots."""

    def __init__(
        self,
        settings: PipelineSettings | None = None,
        osc_transport: OscTransport | None = None,
    ) -> None:
        self.settings = settings or PipelineSettings()
        from .engine import EngineSettings

        self.engine = TrackingEngine(
            EngineSettings(
                transform=self.settings.transform,
                trackers=self.settings.trackers,
                filters=self.settings.filters,
            )
        )

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._camera: CameraCapture | None = None
        self._camera_status = T.CameraStatus(
            requested_width=self.settings.camera.width,
            requested_height=self.settings.camera.height,
            requested_fps=self.settings.camera.fps,
            backend=self.settings.camera.backend,
            index=self.settings.camera.index,
        )
        self._estimator: MediaPipePoseEstimator | None = None
        self._estimator_error = ""
        self._reload_estimator = False
        self._synthetic = SyntheticPoseSource()
        self._frame_history: deque[T.PoseFrame] = deque(maxlen=PREVIEW_QUEUE_FRAMES)
        self._snapshot = T.PipelineSnapshot()
        self._seq = 0
        self._loop_fps = 0.0
        self._loop_count = 0
        self._loop_window_start = time.monotonic()
        self._last_pose_time = 0.0
        self._inference_errors = 0
        self._profile_ready = False
        self._profile_summary: dict = {}
        self._calibration_required = bool(self.settings.require_calibration)
        self._started_at = 0.0

        self.transmitter = OscTransmitter(
            settings=self.settings.osc,
            transport=osc_transport,
        )

        # Optional webcam -> Monado head position (CTVX 5506).
        position = self.settings.position
        self._head_position = HeadPositionEstimator(position) if position is not None else None
        self._position_sender = (
            HeadPositionSender(position.host, position.port, position.send_hz)
            if position is not None
            else None
        )

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.running:
            return
        self._stop_event.clear()
        self._started_at = time.monotonic()
        self._loop_window_start = self._started_at
        self._loop_count = 0

        if not self.settings.synthetic:
            self._camera = CameraCapture(
                config=self.settings.camera,
                on_status=self._on_camera_status,
            )
            try:
                self._camera.start()
            except Exception as exc:
                log.error("event=camera_start_failed error=%s", exc)
                self._camera = None
                self._estimator_error = f"camera failed to start: {exc}"

        self.transmitter.start()
        self._thread = threading.Thread(
            target=self._inference_loop, name="CamTrackVR-Inference", daemon=True
        )
        self._thread.start()
        log.info(
            "event=pipeline_start synthetic=%s require_calibration=%s",
            self.settings.synthetic,
            self._calibration_required,
        )

    def stop(self, timeout: float = 4.0) -> None:
        self._stop_event.set()
        camera = self._camera
        self._camera = None
        if camera is not None:
            camera.stop(timeout=2.0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._thread = None
        self.transmitter.stop()
        estimator = self._estimator
        self._estimator = None
        if estimator is not None:
            estimator.close()
        if self._position_sender is not None:
            self._position_sender.close()
            self._position_sender = None
        log.info("event=pipeline_stop")

    # ------------------------------------------------------------------
    # configuration
    # ------------------------------------------------------------------
    def update_settings(
        self,
        camera: CameraConfig | None = None,
        pose: PoseEstimatorConfig | None = None,
        transform: TransformSettings | None = None,
        trackers: TrackerConfig | None = None,
        filters: FilterSettings | None = None,
        osc: OscSettings | None = None,
        synthetic: bool | None = None,
        require_calibration: bool | None = None,
    ) -> None:
        camera_changed = False
        if camera is not None and camera != self.settings.camera:
            self.settings.camera = camera
            camera_changed = True
        if pose is not None and pose != self.settings.pose:
            self.settings.pose = pose
            self._reload_estimator = True
        if synthetic is not None and synthetic != self.settings.synthetic:
            self.settings.synthetic = bool(synthetic)
            camera_changed = True
        if require_calibration is not None:
            self._calibration_required = bool(require_calibration)
            self.settings.require_calibration = bool(require_calibration)

        self.engine.apply_settings(transform=transform, trackers=trackers, filters=filters)
        if transform is not None:
            self.settings.transform = transform
        if trackers is not None:
            self.settings.trackers = trackers
        if filters is not None:
            self.settings.filters = filters
        if osc is not None:
            self.settings.osc = osc
            self.transmitter.apply_settings(osc)

        if camera_changed and self.running:
            self._restart_camera()

    def _restart_camera(self) -> None:
        old = self._camera
        self._camera = None
        if old is not None:
            old.stop(timeout=2.0)
        if self.settings.synthetic:
            return
        camera = CameraCapture(config=self.settings.camera, on_status=self._on_camera_status)
        try:
            camera.start()
            self._camera = camera
        except Exception as exc:
            log.error("event=camera_restart_failed error=%s", exc)
            self._estimator_error = f"camera failed to start: {exc}"

    def set_calibration(self, profile, ready: bool) -> None:
        """Apply a calibration profile and allow/deny live OSC transmission."""
        profile_ready = bool(profile is not None and ready and profile.is_ready())
        with self._lock:
            self._profile_ready = profile_ready
            self._profile_summary = profile.summary() if profile is not None else {}
            self._calibration_required = bool(self.settings.require_calibration)
        if profile is not None and profile_ready:
            transform = profile.to_transform_settings()
            trackers = replace(self.settings.trackers, swap_lr=bool(profile.swap_lr))
            self.update_settings(transform=transform, trackers=trackers)
        log.info("event=calibration_applied ready=%s applied=%s", profile_ready, profile_ready)

    @property
    def calibration_ready(self) -> bool:
        return self._profile_ready

    def emergency_stop(self) -> None:
        self.transmitter.emergency_stop()

    def resume(self) -> None:
        self.transmitter.resume()

    def set_test_mode(self, enabled: bool) -> None:
        self.transmitter.set_test_mode(enabled)

    def set_osc_enabled(self, enabled: bool) -> None:
        self.transmitter.set_enabled(enabled)

    # ------------------------------------------------------------------
    # UI read model
    # ------------------------------------------------------------------
    def snapshot(self) -> T.PipelineSnapshot:
        with self._lock:
            snap = self._snapshot
            # Hand out a shallow copy so the caller cannot mutate shared state.
            return replace(
                snap,
                statuses=snap.statuses.copy(),
                trackers=self._copy_tracker_set(snap.trackers),
                metrics=dict(snap.metrics),
                osc=dict(snap.osc),
                calibration=dict(snap.calibration),
            )

    @staticmethod
    def _copy_tracker_set(trackers: T.TrackerSet | None) -> T.TrackerSet | None:
        if trackers is None:
            return None
        return T.TrackerSet(
            samples={k: v.copy() for k, v in trackers.samples.items()},
            timestamp=trackers.timestamp,
            hip_height=trackers.hip_height,
            ankle_ref=trackers.ankle_ref,
            ground_contact=trackers.ground_contact,
        )

    def recent_pose_frames(self, max_age_s: float = 3.0) -> list[T.PoseFrame]:
        cutoff = time.monotonic() - max(0.0, max_age_s)
        with self._lock:
            return [f for f in self._frame_history if f.timestamp >= cutoff]

    def latest_pose_frame(self) -> T.PoseFrame | None:
        with self._lock:
            return self._frame_history[-1] if self._frame_history else None

    # ------------------------------------------------------------------
    # inference thread
    # ------------------------------------------------------------------
    def _on_camera_status(self, status: T.CameraStatus) -> None:
        with self._lock:
            self._camera_status = status

    def _ensure_estimator(self) -> bool:
        if self._estimator is not None and not self._reload_estimator:
            return True
        self._reload_estimator = False
        old = self._estimator
        self._estimator = None
        if old is not None:
            old.close()
        try:
            self._estimator = MediaPipePoseEstimator(self.settings.pose)
            self._estimator_error = ""
            return True
        except Exception as exc:
            self._estimator_error = str(exc)
            log.error("event=estimator_init_failed error=%s", exc)
            return False

    def _inference_loop(self) -> None:
        last_seq = -1
        period = 1.0 / max(1.0, float(self.settings.camera.fps))
        while not self._stop_event.is_set():
            loop_started = time.monotonic()
            frame: T.PoseFrame | None = None
            preview: np.ndarray | None = None
            packet: FramePacket | None = None

            if self.settings.synthetic:
                self._seq += 1
                frame = self._synthetic.next_frame(self._seq, loop_started)
                preview = self._synthetic.render_preview(frame)
            else:
                if not self._ensure_estimator():
                    self._publish_error(self._estimator_error or "pose estimator unavailable")
                    self._stop_event.wait(0.5)
                    continue
                camera = self._camera
                if camera is None:
                    self._publish_error("camera not started")
                    self._stop_event.wait(0.25)
                    continue
                packet = camera.wait_for_new(last_seq, timeout=0.15)
                if packet is None:
                    self._publish_idle()
                    continue
                last_seq = packet.seq
                try:
                    frame = self._estimator.estimate(  # type: ignore[union-attr]
                        packet.frame, packet.timestamp, packet.seq
                    )
                except Exception as exc:
                    self._inference_errors += 1
                    log.exception("event=inference_failed error=%s", exc)
                    self._publish_error(f"pose inference failed: {exc}")
                    self._stop_event.wait(0.1)
                    continue
                preview = packet.frame

            if frame is None:
                continue

            now = time.monotonic()
            try:
                result = self.engine.process(frame, now=now)
            except Exception as exc:
                self._inference_errors += 1
                log.exception("event=engine_failed error=%s", exc)
                self._publish_error(f"tracking engine failed: {exc}")
                continue

            with self._lock:
                self._frame_history.append(frame)
                self._last_pose_time = frame.timestamp
                self._loop_count += 1
                elapsed = now - self._loop_window_start
                if elapsed >= 1.0:
                    self._loop_fps = self._loop_count / elapsed
                    self._loop_count = 0
                    self._loop_window_start = now

            # OSC transmission is independent from optional calibration checks.
            allowed = True
            if result.trackers is not None:
                self.transmitter.submit(result.trackers, now)

            # Optional: same webcam landmarks -> head position for Monado.
            if (
                self._head_position is not None
                and self._position_sender is not None
                and not self.settings.synthetic
            ):
                position = self._head_position.update(frame, now)
                if position is not None:
                    self._position_sender.send(position, now, self._head_position.confidence)

            self._publish(result, frame, preview, now, allowed)

            if self.settings.synthetic:
                remaining = period - (time.monotonic() - loop_started)
                if remaining > 0:
                    self._stop_event.wait(remaining)

    # ------------------------------------------------------------------
    # snapshot building
    # ------------------------------------------------------------------
    def _base_statuses(self, result: T.EngineResult | None) -> T.StatusReport:
        statuses = T.StatusReport()
        camera = self._camera_status
        if self.settings.synthetic:
            statuses.add(T.StatusFlag.CAMERA_CONNECTED)
        elif camera.connected:
            statuses.add(T.StatusFlag.CAMERA_CONNECTED)
        else:
            statuses.add(T.StatusFlag.CAMERA_DISCONNECTED)
        if self._estimator_error:
            statuses.add(T.StatusFlag.POSE_ERROR)
        if result is not None:
            statuses.add(*result.statuses.flags)

        osc_settings = self.transmitter.settings
        if self.transmitter.emergency:
            statuses.add(T.StatusFlag.EMERGENCY_STOP)
        if osc_settings.test_mode:
            statuses.add(T.StatusFlag.OSC_TEST_MODE)
        if not osc_settings.enabled:
            statuses.add(T.StatusFlag.OSC_DISABLED)

        if self._profile_ready:
            statuses.add(T.StatusFlag.CALIBRATION_COMPLETE)
        elif self._calibration_required:
            statuses.add(T.StatusFlag.CALIBRATION_INCOMPLETE)

        diag = self.transmitter.diagnostics_snapshot()
        if diag.get("errors", 0) > 0:
            statuses.add(T.StatusFlag.OSC_ERROR)
        if (
            osc_settings.enabled
            and not self.transmitter.emergency
            and diag.get("sent_messages", 0) > 0
        ):
            statuses.add(T.StatusFlag.OSC_TRANSMITTING)
        return statuses

    def _pose_status(self) -> tuple[str, str]:
        estimator = self._estimator
        if estimator is None:
            return "not initialized", f"{self.settings.pose.delegate} requested / not initialized"
        return (
            estimator.model_path.name,
            f"{self.settings.pose.delegate} requested / {estimator.delegate_used} active",
        )

    def _metrics(self, result: T.EngineResult | None, now: float) -> dict[str, float]:
        camera = self._camera_status
        diag = self.transmitter.diagnostics_snapshot()
        latency_ms = 0.0
        if self._last_pose_time:
            latency_ms = max(0.0, (now - self._last_pose_time) * 1000.0)
        metrics: dict[str, float] = {
            "loop_fps": float(self._loop_fps),
            "capture_fps": float(camera.fps),
            "latency_ms": latency_ms,
            "dropped_frames": float(camera.dropped),
            "inference_errors": float(self._inference_errors),
            "osc_rate": float(diag.get("effective_rate", 0.0)),
            "osc_sent": float(diag.get("sent_messages", 0)),
            "osc_dropped": float(diag.get("dropped_updates", 0)),
            "uptime_s": max(0.0, now - self._started_at) if self._started_at else 0.0,
        }
        if result is not None:
            metrics["inference_ms"] = float(result.pose_frame.inference_ms)
            metrics["engine_ms"] = float(result.timings.get("total_ms", 0.0))
            metrics["transform_ms"] = float(result.timings.get("transform_ms", 0.0))
            metrics["filter_ms"] = float(result.timings.get("filter_ms", 0.0))
            metrics["confidence"] = float(result.validation.confidence)
        return metrics

    def _publish(
        self,
        result: T.EngineResult,
        frame: T.PoseFrame,
        preview: np.ndarray | None,
        now: float,
        allowed: bool,
    ) -> None:
        statuses = self._base_statuses(result)
        pose_model, pose_delegate = self._pose_status()
        snapshot = T.PipelineSnapshot(
            timestamp=now,
            seq=frame.seq,
            statuses=statuses,
            camera=self._camera_status,
            pose_frame=frame,
            preview_bgr=preview,
            validation=result.validation,
            body=result.body,
            transformed=result.transformed,
            trackers=result.trackers,
            metrics=self._metrics(result, now),
            pose_model=pose_model,
            pose_delegate=pose_delegate,
            osc=self.transmitter.diagnostics_snapshot(),
            calibration={
                "ready": bool(self._profile_ready),
                "required": bool(self._calibration_required),
                "allowed": bool(allowed),
                "summary": dict(self._profile_summary),
            },
            error=result.error,
        )
        with self._lock:
            self._snapshot = snapshot

    def _publish_error(self, message: str) -> None:
        with self._lock:
            statuses = T.StatusReport()
            statuses.add(T.StatusFlag.POSE_ERROR)
            pose_model, pose_delegate = self._pose_status()
            self._snapshot = T.PipelineSnapshot(
                timestamp=time.monotonic(),
                seq=self._seq,
                statuses=statuses,
                camera=self._camera_status,
                metrics=self._metrics(None, time.monotonic()),
                pose_model=pose_model,
                pose_delegate=pose_delegate,
                osc=self.transmitter.diagnostics_snapshot(),
                calibration={
                    "ready": bool(self._profile_ready),
                    "required": bool(self._calibration_required),
                    "allowed": False,
                    "summary": dict(self._profile_summary),
                },
                error=message,
            )

    def _publish_idle(self) -> None:
        """Refresh camera/OSC status while no new frame is available."""
        with self._lock:
            snap = self._snapshot
            self._snapshot = replace(
                snap,
                timestamp=time.monotonic(),
                statuses=self._base_statuses(None),
                camera=self._camera_status,
                metrics=self._metrics(None, time.monotonic()),
                pose_model=self._pose_status()[0],
                pose_delegate=self._pose_status()[1],
                osc=self.transmitter.diagnostics_snapshot(),
            )
