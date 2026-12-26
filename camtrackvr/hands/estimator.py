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
from .slots import HandSlotTracker
from .smoothing import HandSmoother

log = logging.getLogger(__name__)

MCP_INDICES = (5, 9, 13, 17)  # index, middle, ring, pinky metacarpals
PALM_LENGTH_M = 0.09
# Focal length as a fraction of the image width for the phone's hand camera
# (Redmi Note 8, camera ID 21, ultra-wide): focal 1.66 mm / sensor width
# 3.656 mm = 0.454, i.e. ~95.6 deg horizontal FOV. The default of 1.0 assumes a
# ~53 deg lens, which pushes the hands ~2.2x too far away and squeezes their
# angular spread.
ULTRAWIDE_21_FOCAL_SCALE = 0.454
# Camera ID 20 (Redmi Note 8, 2 MP, fixed focus): focal 1.94 mm / sensor width
# 2.8 mm = 0.693, i.e. ~71.6 deg horizontal FOV. Cleaner image than ID 21 (whose
# inner lens is dirty on this phone), narrower field of view.
CAMERA_20_FOCAL_SCALE = 0.693
# Fraction of the palm that MediaPipe's world landmarks keep in the image plane for a
# flat palm facing the camera (measured 0.89-0.95 on real phone frames).
FLAT_PALM_PLANE_RATIO = 0.93
# Below this the world-landmark depth is too unreliable to trust.
MIN_TILT_FACTOR = 0.75
HAND_CAMERA_FOCAL_SCALES = {"20": CAMERA_20_FOCAL_SCALE, "21": ULTRAWIDE_21_FOCAL_SCALE}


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
    # Tilting the hand (e.g. to click) shortens the palm in the image, which would
    # read as "farther away". The world landmarks tell how much of the palm is
    # still in the image plane; that fraction (only the ratio, their absolute scale
    # is not reliable) is used to correct the apparent palm size.
    tilt_compensation: bool = True
    focal_scale: float = 1.0
    # MediaPipe labels Left/Right assuming a mirrored (selfie) image. With the
    # phone's rear camera on this setup the labels were validated as-is, so
    # they are used unchanged; enable this only if the hands come out swapped.
    swap_handedness: bool = False
    # MediaPipe's Left/Right label flips from frame to frame for the same hand.
    # When enabled, the slot is chosen by wrist continuity instead of the label.
    stabilize_handedness: bool = True
    slot_max_jump_m: float = 0.15
    slot_max_age_s: float = 0.8
    # Diagnostic only: append one JSON line per frame with detections (label, score, wrist) and
    # the slot each one was assigned to, to study left/right swaps. None = off.
    trace_path: str | None = None
    # One Euro smoothing of the landmarks (removes the frame-to-frame shake).
    smoothing_enabled: bool = True
    smooth_min_cutoff_hz: float = 0.8
    smooth_beta: float = 8.0
    smooth_depth_scale: float = 0.6

    def resolved_model_path(self) -> Path:
        path = Path(self.model_path)
        if path.is_absolute():
            return path
        return models_dir() / path


def palm_size_px(image_landmarks: np.ndarray, width: int, height: int) -> float:
    """Mean wrist-to-MCP distance in pixels (0.0 for unusable landmarks)."""

    image = _landmark_points(image_landmarks).reshape(-1, 3)
    if len(image) < HAND_LANDMARKS:
        return 0.0
    sizes = []
    for index in MCP_INDICES:
        dx = (image[0, 0] - image[index, 0]) * width
        dy = (image[0, 1] - image[index, 1]) * height
        sizes.append(float(np.hypot(dx, dy)))
    return float(np.mean(sizes))


def tilt_factor(world_landmarks: np.ndarray) -> float:
    """Fraction (``MIN_TILT_FACTOR``..1) of the palm length visible in the image plane.

    1.0 for a palm facing the camera; smaller as the hand tilts and the palm
    foreshortens. Normalised so that the usual flat-palm ratio maps to 1.0.
    """

    world = _landmark_points(world_landmarks).reshape(-1, 3)
    if len(world) < HAND_LANDMARKS:
        return 1.0
    vectors = np.array([world[i] - world[0] for i in MCP_INDICES])
    full = float(np.mean(np.linalg.norm(vectors, axis=1)))
    if full < 1e-6:
        return 1.0
    in_plane = float(np.mean(np.hypot(vectors[:, 0], vectors[:, 1])))
    ratio = in_plane / full
    return float(min(1.0, max(MIN_TILT_FACTOR, ratio / FLAT_PALM_PLANE_RATIO)))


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
    palm_px = palm_size_px(image, width, height)
    if palm_px < 1e-6:
        return None

    palm_length = float(cfg.palm_length_m)
    if cfg.tilt_compensation:
        palm_length *= tilt_factor(world)
    depth = focal_length * palm_length / palm_px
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
        self.last_inference_ms = 0.0
        self._landmarker = None
        self._mp = None
        self._last_timestamp_ms = -1

        self.last_image_landmarks: dict[str, np.ndarray] = {}
        self._slots = HandSlotTracker(
            max_jump_m=float(self.config.slot_max_jump_m),
            max_age_s=float(self.config.slot_max_age_s),
        )
        self._smoother = HandSmoother(
            min_cutoff_hz=float(self.config.smooth_min_cutoff_hz),
            beta=float(self.config.smooth_beta),
            depth_scale=float(self.config.smooth_depth_scale),
        )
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
        now_s = timestamp_ns / 1e9

        packet = HandPacket(timestamp_ns=int(timestamp_ns))
        self.last_image_landmarks = {}

        self._trace_scores = []
        detections = self._full_frame_detections(rgb, timestamp_ns, w, h)

        if self.config.stabilize_handedness:
            assigned = self._slots.assign(detections, now_s)
        else:
            assigned = {label: (converted, image_points) for label, converted, image_points in detections}

        if self.config.trace_path and detections:
            self._write_trace(now_s, detections, assigned)

        for slot, (converted, image_points) in assigned.items():
            self.last_image_landmarks[slot] = image_points
            if self.config.smoothing_enabled:
                converted = self._smoother.smooth(slot, converted, now_s)
            if slot == "Left":
                packet.left = converted
            else:
                packet.right = converted
        return packet

    def _full_frame_detections(self, rgb: np.ndarray, timestamp_ns: int, w: int, h: int) -> list:
        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)

        ts_ms = int(timestamp_ns // 1_000_000)
        if ts_ms <= self._last_timestamp_ms:
            ts_ms = self._last_timestamp_ms + 1
        self._last_timestamp_ms = ts_ms

        started = time.perf_counter()
        result = self._landmarker.detect_for_video(mp_image, ts_ms)
        self.last_inference_ms = (time.perf_counter() - started) * 1000.0
        landmarks = getattr(result, "hand_landmarks", None) or []
        worlds = getattr(result, "hand_world_landmarks", None) or []
        handedness = getattr(result, "handedness", None) or []

        detections = []
        for index, hand in enumerate(landmarks):
            if index >= len(worlds) or index >= len(handedness):
                break
            label = handedness[index][0].category_name
            self._trace_scores.append(float(getattr(handedness[index][0], "score", 0.0)))
            if self.config.swap_handedness:
                label = {"Left": "Right", "Right": "Left"}.get(label, label)
            converted = convert_landmarks(hand, worlds[index], label, w, h, self.config)
            if converted is None:
                continue
            image_points = _landmark_points(hand)[:HAND_LANDMARKS].astype(np.float32, copy=True)
            detections.append((label, converted, image_points))
        return detections

    def _write_trace(self, now_s: float, detections: list, assigned: dict) -> None:
        import json

        def wrist(points) -> list:
            return [round(float(v), 3) for v in np.asarray(points, dtype=float).reshape(-1, 3)[0]]

        scores = getattr(self, "_trace_scores", [])
        by_id = {id(d[1]): i for i, d in enumerate(detections)}
        row = {
            "t": round(now_s, 3),
            # PC wall clock when the result is ready: lets tools/analyze_pose_hands.py align this
            # trace with tools/record_pose.py (``t`` is the phone's frame timestamp).
            "wall": round(time.time(), 3),
            "det": [
                {"label": d[0], "score": round(scores[i], 3) if i < len(scores) else None, "wrist": wrist(d[1])}
                for i, d in enumerate(detections)
            ],
            "slot": {slot: by_id.get(id(conv)) for slot, (conv, _img) in assigned.items()},
        }
        if getattr(self, "_trace_file", None) is None:
            self._trace_file = open(self.config.trace_path, "a", encoding="utf-8")
        self._trace_file.write(json.dumps(row) + "\n")
        self._trace_file.flush()

    @property
    def slot_losses(self) -> int:
        return self._slots.losses

    @property
    def slot_swaps(self) -> int:
        return self._slots.swaps

    def reset_tracking(self) -> None:
        """Recreate the landmarker so temporal tracking state does not leak."""
        self.close()
        self._last_timestamp_ms = -1
        self._slots.reset()
        self._smoother.reset()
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
