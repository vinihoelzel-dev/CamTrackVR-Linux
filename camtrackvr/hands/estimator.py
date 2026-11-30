"""MediaPipe HandLandmarker running on the PC.

The conversion mirrors ``MonadoDriver.processHandsResult()`` in the phone fork:
a rough metric depth is estimated from the apparent palm size, then image
landmarks are back-projected with the image width as focal length. MediaPipe's
world landmarks only supply the relative Z offset. The result is packed into
the same UDP format the phone used to send.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..paths import models_dir
from .protocol import HAND_LANDMARKS, HandPacket

log = logging.getLogger(__name__)

MCP_INDICES = (5, 9, 13, 17)  # index, middle, ring, pinky metacarpals
PALM_LENGTH_M = 0.09


def _landmark_points(value) -> np.ndarray:
    """Accept numpy arrays or MediaPipe landmark containers.

    ``np.asarray(NormalizedLandmarkList, dtype=float)`` tries to call
    ``float()`` on each landmark object and fails. Extract x/y/z explicitly
    when the input is a MediaPipe container.
    """
    try:
        array = np.asarray(value, dtype=float)
        if array.ndim >= 2:
            return array
    except (TypeError, ValueError):
        pass
    return np.asarray(
        [
            [float(getattr(point, "x", 0.0)), float(getattr(point, "y", 0.0)), float(getattr(point, "z", 0.0))]
            for point in value
        ],
        dtype=float,
    )


@dataclass
class HandEstimatorConfig:
    model_path: str = "hand_landmarker.task"
    delegate: str = "cpu"
    num_hands: int = 2
    min_detection_confidence: float = 0.5
    min_hand_presence_confidence: float = 0.5
    min_tracking_confidence: float = 0.3
    palm_length_m: float = PALM_LENGTH_M
    focal_scale: float = 1.0

    def resolved_model_path(self) -> Path:
        path = Path(self.model_path)
        if path.is_absolute():
            return path
        return models_dir() / path


def convert_landmarks(
    image_landmarks: np.ndarray,
    world_landmarks: np.ndarray,
    label: str,
    width: int,
    height: int,
    config: HandEstimatorConfig | None = None,
) -> np.ndarray | None:
    """Convert one hand to the Monado metric space.

    ``image_landmarks`` are normalised (x,y in [0,1]); ``world_landmarks`` are
    MediaPipe's hand-local metric landmarks. Returns a (21, 3) float array, or
    ``None`` for an unrecognised handedness or short landmark list.
    """
    cfg = config or HandEstimatorConfig()
    image = _landmark_points(image_landmarks).reshape(-1, 3)
    world = _landmark_points(world_landmarks).reshape(-1, 3)
    if len(image) < HAND_LANDMARKS or len(world) < HAND_LANDMARKS:
        return None
    if label not in ("Left", "Right"):
        return None

    focal_length = max(1.0, float(width) * float(cfg.focal_scale))
    palm_px = []
    for index in MCP_INDICES:
        dx = (image[0, 0] - image[index, 0]) * width
        dy = (image[0, 1] - image[index, 1]) * height
        palm_px.append(float(np.hypot(dx, dy)))
    palm_size_px = float(np.mean(palm_px))
    if palm_size_px < 1e-6:
        return None

    depth = focal_length * float(cfg.palm_length_m) / palm_size_px
    points = image[:HAND_LANDMARKS]
    z = depth + world[:HAND_LANDMARKS, 2]
    x = (points[:, 0] * width - width / 2.0) * z / focal_length
    y = (points[:, 1] * height - height / 2.0) * z / focal_length

    result = np.empty((HAND_LANDMARKS, 3), dtype=np.float32)
    result[:, 0] = x
    result[:, 1] = -y
    result[:, 2] = -z
    return result


class HandEstimator:
    """Synchronous HandLandmarker for use inside the pipeline worker thread."""

    def __init__(self, config: HandEstimatorConfig | None = None) -> None:
        self.config = config or HandEstimatorConfig()
        self.model_path = self.config.resolved_model_path()
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"MediaPipe hand model not found: {self.model_path}. "
                "Copy hand_landmarker.task from the Monado phone fork into models/."
            )
        self.delegate_used = "cpu"
        self.load_ms = 0.0
        self._landmarker = None
        self._mp = None
        self._last_timestamp_ms = -1
        self._create()

    def _create(self) -> None:
        started = time.perf_counter()
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        delegate = BaseOptions.Delegate.CPU
        if str(self.config.delegate).lower() == "gpu":
            delegate = BaseOptions.Delegate.GPU

        def build(selected_delegate) -> object:
            options = vision.HandLandmarkerOptions(
                base_options=BaseOptions(
                    model_asset_path=str(self.model_path),
                    delegate=selected_delegate,
                ),
                running_mode=vision.RunningMode.VIDEO,
                num_hands=max(1, int(self.config.num_hands)),
                min_hand_detection_confidence=float(self.config.min_detection_confidence),
                min_hand_presence_confidence=float(self.config.min_hand_presence_confidence),
                min_tracking_confidence=float(self.config.min_tracking_confidence),
            )
            return vision.HandLandmarker.create_from_options(options)

        try:
            self._landmarker = build(delegate)
            self.delegate_used = "gpu" if delegate == BaseOptions.Delegate.GPU else "cpu"
        except Exception as exc:
            if delegate == BaseOptions.Delegate.GPU:
                log.warning("event=hand_gpu_failed error=%s; falling back to CPU", exc)
                self._landmarker = build(BaseOptions.Delegate.CPU)
                self.delegate_used = "cpu"
            else:
                raise
        self.load_ms = (time.perf_counter() - started) * 1000.0
        log.info(
            "event=hand_estimator_ready model=%s delegate=%s load_ms=%.1f",
            self.model_path.name,
            self.delegate_used,
            self.load_ms,
        )

    def detect(self, frame_bgr: np.ndarray, timestamp_ns: int) -> HandPacket:
        """Run inference on one BGR frame and return the encoded hand packet."""
        import cv2

        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)

        ts_ms = int(timestamp_ns // 1_000_000)
        if ts_ms <= self._last_timestamp_ms:
            ts_ms = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts_ms

        result = self._landmarker.detect_for_video(mp_image, ts_ms)
        packet = HandPacket(timestamp_ns=int(timestamp_ns))

        landmarks = getattr(result, "hand_landmarks", None) or []
        worlds = getattr(result, "hand_world_landmarks", None) or []
        handedness = getattr(result, "handedness", None) or []

        for index, hand in enumerate(landmarks):
            if index >= len(worlds) or index >= len(handedness):
                break
            label = handedness[index][0].category_name
            converted = convert_landmarks(hand, worlds[index], label, w, h, self.config)
            if converted is None:
                continue
            if label == "Left":
                packet.left = converted
            else:
                packet.right = converted
        return packet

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

    def __enter__(self) -> "HandEstimator":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
