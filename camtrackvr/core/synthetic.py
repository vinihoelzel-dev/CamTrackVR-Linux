"""Deterministic synthetic pose source.

Purpose: exercise the *entire* geometric chain (validation -> hip origin ->
axis conversion -> scale -> filtering -> trackers -> OSC) with no webcam and no
VRChat.  The skeleton is authored directly in MediaPipe world convention
(+X image right / anatomical left, +Y down, +Z away from camera, hip origin,
metres) so it also acts as an executable specification of the input format.

The animation is deliberately simple and repeatable: breathing sway, a slow
squat, alternating foot lifts and a gentle arm swing.  It is not a motion
capture reference; it is a plumbing test.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from . import types as T

# Base skeleton in MediaPipe world convention (hip midpoint at the origin).
# Values are a plausible 1.75 m adult, in metres.
_BASE_POINTS: dict[int, tuple[float, float, float]] = {
    T.NOSE: (0.0, -0.615, -0.105),
    T.LEFT_EYE_INNER: (0.025, -0.635, -0.085),
    T.LEFT_EYE: (0.032, -0.638, -0.080),
    T.LEFT_EYE_OUTER: (0.040, -0.635, -0.075),
    T.RIGHT_EYE_INNER: (-0.025, -0.635, -0.085),
    T.RIGHT_EYE: (-0.032, -0.638, -0.080),
    T.RIGHT_EYE_OUTER: (-0.040, -0.635, -0.075),
    T.LEFT_EAR: (0.070, -0.610, -0.010),
    T.RIGHT_EAR: (-0.070, -0.610, -0.010),
    T.MOUTH_LEFT: (0.022, -0.575, -0.095),
    T.MOUTH_RIGHT: (-0.022, -0.575, -0.095),
    T.LEFT_SHOULDER: (0.175, -0.455, -0.020),
    T.RIGHT_SHOULDER: (-0.175, -0.455, -0.020),
    T.LEFT_ELBOW: (0.225, -0.185, -0.010),
    T.RIGHT_ELBOW: (-0.225, -0.185, -0.010),
    T.LEFT_WRIST: (0.240, 0.060, 0.000),
    T.RIGHT_WRIST: (-0.240, 0.060, 0.000),
    T.LEFT_PINKY: (0.255, 0.105, 0.010),
    T.RIGHT_PINKY: (-0.255, 0.105, 0.010),
    T.LEFT_INDEX: (0.258, 0.095, -0.020),
    T.RIGHT_INDEX: (-0.258, 0.095, -0.020),
    T.LEFT_THUMB: (0.225, 0.085, -0.030),
    T.RIGHT_THUMB: (-0.225, 0.085, -0.030),
    T.LEFT_HIP: (0.100, 0.000, 0.000),
    T.RIGHT_HIP: (-0.100, 0.000, 0.000),
    T.LEFT_KNEE: (0.100, 0.395, -0.010),
    T.RIGHT_KNEE: (-0.100, 0.395, -0.010),
    T.LEFT_ANKLE: (0.100, 0.720, 0.000),
    T.RIGHT_ANKLE: (-0.100, 0.720, 0.000),
    T.LEFT_HEEL: (0.100, 0.750, 0.055),
    T.RIGHT_HEEL: (-0.100, 0.750, 0.055),
    T.LEFT_FOOT_INDEX: (0.100, 0.760, -0.110),
    T.RIGHT_FOOT_INDEX: (-0.100, 0.760, -0.110),
}


def _rotate_y(points: np.ndarray, deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    out = points.copy()
    out[:, 0] = points[:, 0] * c + points[:, 2] * s
    out[:, 2] = -points[:, 0] * s + points[:, 2] * c
    return out


@dataclass
class SyntheticPoseSource:
    """Generates animated :class:`PoseFrame` objects at a fixed rate."""

    width: int = 640
    height: int = 360
    period_s: float = 8.0
    noise_m: float = 0.0015
    seed: int = 1234
    luma: float = 118.0
    _rng: np.random.Generator = field(init=False, repr=False)
    _start: float = field(default_factory=time.monotonic, repr=False)
    _last: float = field(default=0.0, repr=False)

    def __post_init__(self) -> None:
        self._rng = np.random.default_rng(self.seed)

    # -- geometry -----------------------------------------------------------
    def world_landmarks(self, t: float) -> np.ndarray:
        phase = (t % self.period_s) / self.period_s
        breathe = math.sin(phase * 2.0 * math.pi * 2.0) * 0.008
        sway = math.sin(phase * 2.0 * math.pi) * 0.012
        squat = 0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)
        squat = squat**2 * 0.55  # 0 .. 0.55, smooth
        # Alternate foot lifts, 2 lifts per period.
        lift = max(0.0, math.sin(phase * 2.0 * math.pi * 2.0))
        lift_side = "left" if math.sin(phase * 2.0 * math.pi) >= 0.0 else "right"
        arm_swing = math.sin(phase * 2.0 * math.pi * 2.0) * 0.05
        yaw = math.sin(phase * 2.0 * math.pi) * 6.0

        points = np.array([_BASE_POINTS[i] for i in range(T.NUM_LANDMARKS)], dtype=float)

        # Breathing: shoulders rise slightly (negative Y is up).
        points[T.LEFT_SHOULDER, 1] -= breathe
        points[T.RIGHT_SHOULDER, 1] -= breathe
        # Sway left/right.
        points[:, 0] += sway
        # Squat: knees bend forward and the whole lower body compresses toward
        # the hips (the hip is the origin, so the ankles rise).
        for side, hip, knee, ankle, heel, toe in (
            ("left", T.LEFT_HIP, T.LEFT_KNEE, T.LEFT_ANKLE, T.LEFT_HEEL, T.LEFT_FOOT_INDEX),
            ("right", T.RIGHT_HIP, T.RIGHT_KNEE, T.RIGHT_ANKLE, T.RIGHT_HEEL, T.RIGHT_FOOT_INDEX),
        ):
            drop = squat * 0.20
            knee_z = -squat * 0.16
            for idx in (knee, ankle, heel, toe):
                points[idx, 1] -= drop
            points[knee, 2] += knee_z
        # Foot lift.
        if lift_side == "left":
            foot = (T.LEFT_ANKLE, T.LEFT_HEEL, T.LEFT_FOOT_INDEX)
        else:
            foot = (T.RIGHT_ANKLE, T.RIGHT_HEEL, T.RIGHT_FOOT_INDEX)
        for idx in foot:
            points[idx, 1] -= lift * 0.16
            points[idx, 2] -= lift * 0.10
        # Arm swing (opposite arms, like walking).
        points[T.LEFT_WRIST, 2] += arm_swing
        points[T.RIGHT_WRIST, 2] -= arm_swing
        points[T.LEFT_ELBOW, 2] += arm_swing * 0.5
        points[T.RIGHT_ELBOW, 2] -= arm_swing * 0.5

        points = _rotate_y(points, yaw)
        if self.noise_m > 0.0:
            points += self._rng.normal(0.0, self.noise_m, points.shape)
        # Re-assert the hip-origin contract exactly.
        points -= (points[T.LEFT_HIP] + points[T.RIGHT_HIP]) * 0.5
        return points

    def image_landmarks(self, world: np.ndarray) -> np.ndarray:
        depth = world[:, 2] + 3.2
        depth = np.where(depth < 0.5, 0.5, depth)
        u = 0.5 + (world[:, 0] / depth) * 1.55
        v = 0.5 + (world[:, 1] / depth) * 1.55
        z = world[:, 2] / depth
        return np.stack([u, v, z], axis=1)

    # -- frames -------------------------------------------------------------
    def frame_at(self, seq: int, elapsed_s: float, timestamp: float | None = None) -> T.PoseFrame:
        """Build a frame for an explicit elapsed time (deterministic, for tests)."""
        t = float(elapsed_s)
        world = self.world_landmarks(t)
        image = self.image_landmarks(world)
        visibility = np.full(T.NUM_LANDMARKS, 0.96, dtype=float)
        # Ankles/toes are slightly less certain, like a real model.
        for idx in (
            T.LEFT_ANKLE, T.RIGHT_ANKLE, T.LEFT_HEEL, T.RIGHT_HEEL,
            T.LEFT_FOOT_INDEX, T.RIGHT_FOOT_INDEX,
        ):
            visibility[idx] = 0.86
        presence = np.full(T.NUM_LANDMARKS, 0.98, dtype=float)
        return T.PoseFrame(
            seq=seq,
            timestamp=time.monotonic() if timestamp is None else float(timestamp),
            image_landmarks=image,
            world_landmarks=world,
            image_visibility=visibility,
            image_presence=presence,
            world_visibility=visibility.copy(),
            world_presence=presence.copy(),
            image_width=self.width,
            image_height=self.height,
            inference_ms=6.0,
            luma=self.luma,
            detected=True,
        )

    def next_frame(self, seq: int, now: float | None = None) -> T.PoseFrame:
        now = time.monotonic() if now is None else float(now)
        self._last = now
        return self.frame_at(seq, now - self._start, timestamp=now)

    # -- preview ------------------------------------------------------------
    def render_preview(self, frame: T.PoseFrame) -> np.ndarray:
        """Draw a fake camera image so the UI has something to show."""
        h, w = self.height, self.width
        y = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        bg = np.zeros((h, w, 3), dtype=np.float32)
        bg[:, :, 0] = 34.0 + 26.0 * y
        bg[:, :, 1] = 38.0 + 30.0 * y
        bg[:, :, 2] = 46.0 + 34.0 * y
        # Floor line and a subtle vignette-free grid.
        floor_y = int(h * 0.92)
        bg[floor_y:, :, :] *= 0.72
        for x in range(0, w, max(8, w // 16)):
            bg[floor_y:, x : x + 1, :] *= 0.86
        image = bg.astype(np.uint8)

        pts = frame.image_landmarks
        px = np.clip(pts[:, 0] * w, -10, w + 10)
        py = np.clip(pts[:, 1] * h, -10, h + 10)
        # Draw the skeleton with cv2 if available, otherwise a simple blob.
        try:
            import cv2

            from .landmark_processor import POSE_CONNECTIONS

            for a, b in POSE_CONNECTIONS:
                cv2.line(
                    image,
                    (int(px[a]), int(py[a])),
                    (int(px[b]), int(py[b])),
                    (90, 200, 120),
                    2,
                    cv2.LINE_AA,
                )
            for i in range(T.NUM_LANDMARKS):
                cv2.circle(image, (int(px[i]), int(py[i])), 3, (60, 230, 255), -1, cv2.LINE_AA)
            cv2.putText(
                image,
                "SYNTHETIC POSE (no camera)",
                (12, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (40, 220, 255),
                1,
                cv2.LINE_AA,
            )
        except Exception:  # pragma: no cover - preview is optional
            pass
        return image
