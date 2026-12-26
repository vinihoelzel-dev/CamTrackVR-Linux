"""Head position from MediaPipe Pose landmarks.

The webcam sees the user from the front, so a pinhole model gives the metric
position: the apparent shoulder width sets the depth (``z``) and the head
anchor (nose, or the shoulder midpoint when the face is not visible) gives
``x``/``y``. The result is converted to the OpenXR tracking convention and
made relative to the first valid sample ("set origin"), then smoothed with the
same One Euro filter used by the body pipeline.

This is a lean/peek source, not a replacement for real 6DOF: monocular depth is
approximate and the user must stay in front of the webcam.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..core import types as T
from ..core.filtering import VectorOneEuroFilter

NOSE = 0
LEFT_SHOULDER = 11
RIGHT_SHOULDER = 12

# A rough adult shoulder width; the depth is proportional to it.
SHOULDER_WIDTH_M = 0.40


@dataclass(frozen=True)
class HeadPositionSettings:
    """Where to send the position and how to estimate it."""

    host: str = "127.0.0.1"
    port: int = 5506
    focal_scale: float = 1.0
    shoulder_width_m: float = SHOULDER_WIDTH_M
    min_visibility: float = 0.5
    min_depth_m: float = 0.30
    max_depth_m: float = 5.0
    min_cutoff: float = 0.8
    beta: float = 0.05
    max_speed_mps: float = 4.0
    send_hz: float = 30.0


def _visible(frame: T.PoseFrame, index: int, minimum: float) -> bool:
    return bool(frame.image_visibility[index] >= minimum)


def estimate_head_position(
    frame: T.PoseFrame,
    *,
    focal_scale: float = 1.0,
    shoulder_width_m: float = SHOULDER_WIDTH_M,
    min_visibility: float = 0.5,
    min_depth_m: float = 0.30,
    max_depth_m: float = 5.0,
) -> np.ndarray | None:
    """Return the head position in metres (OpenXR axes) or ``None``.

    Axes: X right, Y up, Z towards the user (forward is -Z), matching the
    tracking space the phone driver publishes.
    """
    width = int(frame.image_width)
    height = int(frame.image_height)
    if width <= 0 or height <= 0:
        return None
    landmarks = np.asarray(frame.image_landmarks, dtype=float)
    if landmarks.shape[0] <= RIGHT_SHOULDER:
        return None
    if not _visible(frame, LEFT_SHOULDER, min_visibility) or not _visible(
        frame, RIGHT_SHOULDER, min_visibility
    ):
        return None

    left = landmarks[LEFT_SHOULDER]
    right = landmarks[RIGHT_SHOULDER]
    if not (np.all(np.isfinite(left)) and np.all(np.isfinite(right))):
        return None

    shoulder_px = abs(float(left[0]) - float(right[0])) * width
    if shoulder_px < 4.0:
        return None

    focal_px = max(1.0, float(focal_scale)) * width
    depth = focal_px * float(shoulder_width_m) / shoulder_px
    if not np.isfinite(depth) or depth < min_depth_m or depth > max_depth_m:
        return None

    if _visible(frame, NOSE, min_visibility):
        anchor_x = float(landmarks[NOSE][0])
        anchor_y = float(landmarks[NOSE][1])
        confidence = float(min(frame.image_visibility[LEFT_SHOULDER],
                               frame.image_visibility[RIGHT_SHOULDER],
                               frame.image_visibility[NOSE]))
    else:
        anchor_x = (float(left[0]) + float(right[0])) * 0.5
        # The head sits above the shoulders; shift up by 10% of the image.
        anchor_y = (float(left[1]) + float(right[1])) * 0.5 - 0.10
        confidence = float(min(frame.image_visibility[LEFT_SHOULDER],
                               frame.image_visibility[RIGHT_SHOULDER]))

    x_cam = (anchor_x - 0.5) * width * depth / focal_px
    y_cam = (anchor_y - 0.5) * height * depth / focal_px
    # Camera (x right in the image = user's left, y down, z away) -> OpenXR.
    return np.array([-x_cam, -y_cam, depth], dtype=float)


class HeadPositionEstimator:
    """Offset ("set origin"), plausibility and One Euro filtering."""

    def __init__(self, settings: HeadPositionSettings | None = None) -> None:
        self.settings = settings or HeadPositionSettings()
        self._filter = VectorOneEuroFilter(
            self.settings.min_cutoff, self.settings.beta, freq=max(1.0, self.settings.send_hz)
        )
        self._offset: np.ndarray | None = None
        self._recenter_pending = False
        self._last_raw: np.ndarray | None = None
        self._last_out: np.ndarray | None = None
        self._last_time: float | None = None
        self.confidence = 0.0
    def reset(self) -> None:
        self._filter.reset()
        self._offset = None
        self._recenter_pending = False
        self._last_raw = None
        self._last_out = None
        self._last_time = None
        self.confidence = 0.0

    def recenter(self) -> None:
        """Make the next valid sample the new origin."""
        self._recenter_pending = True
        self._filter.reset()

    def update(self, frame: T.PoseFrame, now: float) -> np.ndarray | None:
        s = self.settings
        raw = estimate_head_position(
            frame,
            focal_scale=s.focal_scale,
            shoulder_width_m=s.shoulder_width_m,
            min_visibility=s.min_visibility,
            min_depth_m=s.min_depth_m,
            max_depth_m=s.max_depth_m,
        )
        if raw is None:
            return None
        if self._offset is None or self._recenter_pending:
            self._offset = raw.copy()
            self._recenter_pending = False
            self._filter.reset()
        relative = raw - self._offset

        dt = None if self._last_time is None else now - self._last_time
        if dt is not None and (dt <= 0.0 or dt > 0.5):
            # Long gap or clock issue: restart the filter instead of lagging.
            self._filter.reset()
            dt = None
        filtered = self._filter(relative, dt)

        if self._last_out is not None and dt is not None and dt > 0.0:
            max_step = s.max_speed_mps * dt
            delta = filtered - self._last_out
            distance = float(np.linalg.norm(delta))
            if distance > max_step > 0.0:
                filtered = self._last_out + delta * (max_step / distance)

        self._last_raw = raw
        self._last_out = filtered
        self._last_time = now
        self.confidence = float(
            np.clip(min(frame.image_visibility[LEFT_SHOULDER], frame.image_visibility[RIGHT_SHOULDER]), 0.0, 1.0)
        )
        return filtered
