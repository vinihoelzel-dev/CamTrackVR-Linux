"""MediaPipe Pose Landmarker wrapper.

Uses the current Tasks API (``mediapipe.tasks.python.vision``) with
``RunningMode.VIDEO`` and a single pose.  The estimator converts the MediaPipe
result into CamTrackVR's :class:`PoseFrame`, keeping normalised image landmarks
and metric world landmarks strictly separate.

MediaPipe is imported lazily so that geometry/OSC tests do not require the
native runtime.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import types as T
from ..paths import models_dir

log = logging.getLogger(__name__)

MODEL_FILES = {
    "lite": "pose_landmarker_lite.task",
    "full": "pose_landmarker_full.task",
    "heavy": "pose_landmarker_heavy.task",
}


def resolve_model_path(model: str = "lite", explicit_path: str = "") -> Path:
    if explicit_path:
        path = Path(explicit_path)
        if not path.is_absolute():
            path = models_dir() / path
        return path
    key = (model or "lite").strip().lower()
    filename = MODEL_FILES.get(key, key if key.endswith(".task") else MODEL_FILES["lite"])
    return models_dir() / filename


def available_models() -> dict[str, bool]:
    return {model: resolve_model_path(model).is_file() for model in MODEL_FILES}


@dataclass
class PoseEstimatorConfig:
    model: str = "lite"
    model_path: str = ""
    delegate: str = "cpu"
    min_detection_confidence: float = 0.5
    min_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.5
    num_poses: int = 1

    def resolved_model_path(self) -> Path:
        return resolve_model_path(self.model, self.model_path)


def _empty_frame(
    seq: int,
    timestamp: float,
    width: int,
    height: int,
    inference_ms: float,
    luma: float,
) -> T.PoseFrame:
    return T.PoseFrame(
        seq=seq,
        timestamp=timestamp,
        image_landmarks=np.zeros((T.NUM_LANDMARKS, 3), dtype=float),
        world_landmarks=np.zeros((T.NUM_LANDMARKS, 3), dtype=float),
        image_visibility=np.zeros(T.NUM_LANDMARKS, dtype=float),
        image_presence=np.zeros(T.NUM_LANDMARKS, dtype=float),
        world_visibility=np.zeros(T.NUM_LANDMARKS, dtype=float),
        world_presence=np.zeros(T.NUM_LANDMARKS, dtype=float),
        image_width=width,
        image_height=height,
        inference_ms=inference_ms,
        luma=luma,
        detected=False,
    )


class MediaPipePoseEstimator:
    """Synchronous pose estimator for use inside the pipeline worker thread."""

    def __init__(self, config: PoseEstimatorConfig | None = None) -> None:
        self.config = config or PoseEstimatorConfig()
        self.model_path = self.config.resolved_model_path()
        if not self.model_path.exists():
            raise FileNotFoundError(
                f"MediaPipe model not found: {self.model_path}. "
                "Run install.ps1 or tools/download_models.py."
            )
        self.delegate_used = "cpu"
        self.load_ms = 0.0
        self._landmarker = None
        self._mp = None
        self._last_timestamp_ms = -1
        self._create()

    # -- setup --------------------------------------------------------------
    def _create(self) -> None:
        started = time.perf_counter()
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        mp_vision = vision
        delegate = BaseOptions.Delegate.CPU
        if str(self.config.delegate).lower() == "gpu":
            delegate = BaseOptions.Delegate.GPU

        def build(selected_delegate) -> object:
            options = mp_vision.PoseLandmarkerOptions(
                base_options=BaseOptions(
                    model_asset_path=str(self.model_path),
                    delegate=selected_delegate,
                ),
                running_mode=mp_vision.RunningMode.VIDEO,
                num_poses=max(1, int(self.config.num_poses)),
                min_pose_detection_confidence=float(self.config.min_detection_confidence),
                min_pose_presence_confidence=float(self.config.min_presence_confidence),
                min_tracking_confidence=float(self.config.min_tracking_confidence),
                output_segmentation_masks=False,
            )
            return mp_vision.PoseLandmarker.create_from_options(options)

        try:
            self._landmarker = build(delegate)
            self.delegate_used = "gpu" if delegate == BaseOptions.Delegate.GPU else "cpu"
        except Exception as exc:
            if delegate == BaseOptions.Delegate.GPU:
                log.warning("event=pose_gpu_failed error=%s; falling back to CPU", exc)
                self._landmarker = build(BaseOptions.Delegate.CPU)
                self.delegate_used = "cpu"
            else:
                raise
        self.load_ms = (time.perf_counter() - started) * 1000.0
        log.info(
            "event=pose_estimator_ready model=%s delegate=%s load_ms=%.1f",
            self.model_path.name,
            self.delegate_used,
            self.load_ms,
        )

    # -- inference ----------------------------------------------------------
    def estimate(self, frame_bgr: np.ndarray, timestamp: float, seq: int) -> T.PoseFrame:
        import cv2

        h, w = frame_bgr.shape[:2]
        step_y = max(1, h // 32)
        step_x = max(1, w // 32)
        luma = float(np.mean(frame_bgr[::step_y, ::step_x]))

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)

        ts_ms = int(timestamp * 1000.0)
        if ts_ms <= self._last_timestamp_ms:
            ts_ms = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts_ms

        started = time.perf_counter()
        result = self._landmarker.detect_for_video(mp_image, ts_ms)
        inference_ms = (time.perf_counter() - started) * 1000.0

        if not result.pose_world_landmarks:
            return _empty_frame(seq, timestamp, w, h, inference_ms, luma)

        world = result.pose_world_landmarks[0]
        image = result.pose_landmarks[0] if result.pose_landmarks else []
        if len(world) < T.NUM_LANDMARKS or len(image) < T.NUM_LANDMARKS:
            return _empty_frame(seq, timestamp, w, h, inference_ms, luma)

        world_arr = np.array([[p.x, p.y, p.z] for p in world], dtype=float)
        image_arr = np.array([[p.x, p.y, p.z] for p in image], dtype=float)
        world_vis = np.array([p.visibility for p in world], dtype=float)
        world_pres = np.array([p.presence for p in world], dtype=float)
        image_vis = np.array([p.visibility for p in image], dtype=float)
        image_pres = np.array([p.presence for p in image], dtype=float)

        return T.PoseFrame(
            seq=seq,
            timestamp=timestamp,
            image_landmarks=image_arr,
            world_landmarks=world_arr,
            image_visibility=image_vis,
            image_presence=image_pres,
            world_visibility=world_vis,
            world_presence=world_pres,
            image_width=w,
            image_height=h,
            inference_ms=inference_ms,
            luma=luma,
            detected=True,
        )

    def reset_tracking(self) -> None:
        """Recreate the landmarker so temporal tracking state does not leak."""
        self.close()
        self._last_timestamp_ms = -1
        self._create()

    def close(self) -> None:
        landmarker = self._landmarker
        self._landmarker = None
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

    def __enter__(self) -> "MediaPipePoseEstimator":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
