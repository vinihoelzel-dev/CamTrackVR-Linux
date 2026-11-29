"""Landmark validation and body measurement.

This module is the boundary between "raw MediaPipe output" and "geometry the
rest of the app can trust".  It never converts axes and never talks to VRChat;
it only answers:

* is a person present?
* are the landmarks required for 3-tracker FBT present and trustworthy?
* is the whole body inside the frame?
* what are the body measurements in MediaPipe's metric hip-origin frame?

Everything here operates on *world* landmarks (metres).  Normalised image
landmarks are used only to decide whether the body is inside the camera frame.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import types as T
from .math3d import distance, norm

# Landmarks required to produce a hip + two feet tracker set.
CORE_LANDMARKS: tuple[int, ...] = (
    T.LEFT_SHOULDER,
    T.RIGHT_SHOULDER,
    T.LEFT_HIP,
    T.RIGHT_HIP,
    T.LEFT_ANKLE,
    T.RIGHT_ANKLE,
)

# Landmarks used for orientation when confidence allows.
FOOT_LANDMARKS: tuple[int, ...] = (
    T.LEFT_HEEL,
    T.RIGHT_HEEL,
    T.LEFT_FOOT_INDEX,
    T.RIGHT_FOOT_INDEX,
)

# Landmarks that must be inside the frame for a "full body visible" verdict.
FRAME_LANDMARKS: tuple[int, ...] = (
    T.NOSE,
    T.LEFT_SHOULDER,
    T.RIGHT_SHOULDER,
    T.LEFT_HIP,
    T.RIGHT_HIP,
    T.LEFT_ANKLE,
    T.RIGHT_ANKLE,
    T.LEFT_FOOT_INDEX,
    T.RIGHT_FOOT_INDEX,
)

# Subset of the MediaPipe pose topology used by the preview overlay.
POSE_CONNECTIONS: tuple[tuple[int, int], ...] = (
    (0, 1), (1, 2), (2, 3), (3, 7), (0, 4), (4, 5), (5, 6), (6, 8),
    (9, 10), (0, 9), (0, 10),
    (11, 12), (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (27, 29), (29, 31), (27, 31),
    (24, 26), (26, 28), (28, 30), (30, 32), (28, 32),
)


def _midpoint(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return (np.asarray(a, dtype=float) + np.asarray(b, dtype=float)) * 0.5


def _vis(frame: T.PoseFrame, indices: tuple[int, ...]) -> float:
    values = [float(frame.world_visibility[i]) for i in indices]
    return float(min(values)) if values else 0.0


@dataclass
class LandmarkProcessor:
    """Validates pose frames and builds :class:`BodyPose` objects."""

    min_visibility: float = 0.5
    min_presence: float = 0.5
    frame_margin: float = 0.01
    min_hip_width: float = 0.05
    max_hip_width: float = 0.50

    # -- validation ---------------------------------------------------------
    def validate(self, frame: T.PoseFrame | None) -> T.ValidationResult:
        if frame is None or not frame.detected:
            return T.ValidationResult(detected=False, issues=("no person detected",))

        world = np.asarray(frame.world_landmarks, dtype=float)
        if world.ndim != 2 or world.shape[0] < T.NUM_LANDMARKS:
            return T.ValidationResult(detected=False, issues=("incomplete landmark array",))

        if not np.all(np.isfinite(world)):
            bad = tuple(
                int(i) for i in range(T.NUM_LANDMARKS) if not np.all(np.isfinite(world[i]))
            )
            return T.ValidationResult(
                detected=True,
                missing=bad,
                issues=("non-finite world landmark coordinates",),
            )

        missing: list[int] = []
        low: list[int] = []
        for idx in CORE_LANDMARKS:
            if float(frame.world_visibility[idx]) < self.min_visibility:
                low.append(idx)
            if float(frame.world_presence[idx]) < self.min_presence:
                missing.append(idx)

        hip_mid = _midpoint(world[T.LEFT_HIP], world[T.RIGHT_HIP])
        sh_mid = _midpoint(world[T.LEFT_SHOULDER], world[T.RIGHT_SHOULDER])
        ankle_mid = _midpoint(world[T.LEFT_ANKLE], world[T.RIGHT_ANKLE])

        issues: list[str] = []
        geometry_issues: list[str] = []
        hip_width = distance(world[T.LEFT_HIP], world[T.RIGHT_HIP])
        if hip_width < self.min_hip_width:
            geometry_issues.append(f"hip width too small ({hip_width * 100:.1f} cm)")
        if hip_width > self.max_hip_width:
            geometry_issues.append(f"hip width implausible ({hip_width * 100:.1f} cm)")

        # MediaPipe Y is down: shoulders must be above (smaller y) the hips.
        if sh_mid[1] > hip_mid[1] - 0.10:
            geometry_issues.append("shoulders are not above the hips")
        if ankle_mid[1] < hip_mid[1] + 0.20:
            geometry_issues.append("ankles are not below the hips")

        out_of_frame: list[int] = []
        image = np.asarray(frame.image_landmarks, dtype=float)
        if image.ndim == 2 and image.shape[0] >= T.NUM_LANDMARKS:
            lo, hi = self.frame_margin, 1.0 - self.frame_margin
            for idx in FRAME_LANDMARKS:
                x, y = float(image[idx, 0]), float(image[idx, 1])
                if not (lo <= x <= hi and lo <= y <= hi):
                    out_of_frame.append(idx)

        full_body = not out_of_frame and not missing
        if out_of_frame:
            names = ", ".join(T.LANDMARK_NAMES.get(i, str(i)) for i in out_of_frame[:4])
            issues.append(f"landmarks outside the frame: {names}")
        issues = geometry_issues + issues

        ok = not missing and not low and not geometry_issues
        confidence = float(min(float(frame.world_visibility[i]) for i in CORE_LANDMARKS))

        return T.ValidationResult(
            detected=True,
            ok=ok,
            full_body_visible=full_body,
            confidence=float(confidence),
            missing=tuple(missing),
            low_confidence=tuple(low),
            issues=tuple(issues),
        )

    # -- body construction --------------------------------------------------
    def build_body(self, frame: T.PoseFrame) -> T.BodyPose | None:
        world = np.asarray(frame.world_landmarks, dtype=float)
        if world.ndim != 2 or world.shape[0] < T.NUM_LANDMARKS:
            return None
        if not np.all(np.isfinite(world)):
            return None

        hip_mid = _midpoint(world[T.LEFT_HIP], world[T.RIGHT_HIP])
        # Exact hip-origin normalisation: the hip midpoint is bit-for-bit zero.
        centered = world - hip_mid

        def w(idx: int) -> np.ndarray:
            return centered[idx]

        joints: dict[str, np.ndarray] = {
            "hip_mid": np.zeros(3, dtype=float),
            "hip_left": w(T.LEFT_HIP),
            "hip_right": w(T.RIGHT_HIP),
            "shoulder_mid": _midpoint(w(T.LEFT_SHOULDER), w(T.RIGHT_SHOULDER)),
            "shoulder_left": w(T.LEFT_SHOULDER),
            "shoulder_right": w(T.RIGHT_SHOULDER),
            "nose": w(T.NOSE),
            "head_mid": _midpoint(w(T.LEFT_EAR), w(T.RIGHT_EAR)),
            "ankle_left": w(T.LEFT_ANKLE),
            "ankle_right": w(T.RIGHT_ANKLE),
            "ankle_mid": _midpoint(w(T.LEFT_ANKLE), w(T.RIGHT_ANKLE)),
            "heel_left": w(T.LEFT_HEEL),
            "heel_right": w(T.RIGHT_HEEL),
            "toe_left": w(T.LEFT_FOOT_INDEX),
            "toe_right": w(T.RIGHT_FOOT_INDEX),
            "knee_left": w(T.LEFT_KNEE),
            "knee_right": w(T.RIGHT_KNEE),
            "elbow_left": w(T.LEFT_ELBOW),
            "elbow_right": w(T.RIGHT_ELBOW),
            "wrist_left": w(T.LEFT_WRIST),
            "wrist_right": w(T.RIGHT_WRIST),
        }

        visibility = {
            "hip": _vis(frame, (T.LEFT_HIP, T.RIGHT_HIP)),
            "shoulder": _vis(frame, (T.LEFT_SHOULDER, T.RIGHT_SHOULDER)),
            "ankle_left": _vis(frame, (T.LEFT_ANKLE,)),
            "ankle_right": _vis(frame, (T.RIGHT_ANKLE,)),
            "foot_left": _vis(frame, (T.LEFT_HEEL, T.LEFT_FOOT_INDEX)),
            "foot_right": _vis(frame, (T.RIGHT_HEEL, T.RIGHT_FOOT_INDEX)),
            "nose": _vis(frame, (T.NOSE,)),
            "knee_left": _vis(frame, (T.LEFT_KNEE,)),
            "knee_right": _vis(frame, (T.RIGHT_KNEE,)),
            "elbow_left": _vis(frame, (T.LEFT_ELBOW,)),
            "elbow_right": _vis(frame, (T.RIGHT_ELBOW,)),
            "wrist_left": _vis(frame, (T.LEFT_WRIST,)),
            "wrist_right": _vis(frame, (T.RIGHT_WRIST,)),
        }

        hip_width = distance(joints["hip_left"], joints["hip_right"])
        shoulder_width = distance(joints["shoulder_left"], joints["shoulder_right"])
        torso_len = distance(joints["shoulder_mid"], joints["hip_mid"])
        leg_len = float(
            np.mean(
                [
                    distance(joints["hip_left"], joints["ankle_left"]),
                    distance(joints["hip_right"], joints["ankle_right"]),
                ]
            )
        )
        # Vertical nose-to-ankle distance in MediaPipe units (Y is down, so this
        # is positive when standing upright).
        nose_to_ankle = float(joints["ankle_mid"][1] - joints["nose"][1])

        confidence = float(np.mean(list(visibility.values())))
        return T.BodyPose(
            joints=joints,
            landmarks=centered,
            visibility=visibility,
            confidence=confidence,
            hip_width=hip_width,
            shoulder_width=shoulder_width,
            torso_len=torso_len,
            leg_len=leg_len,
            nose_to_ankle=nose_to_ankle,
            timestamp=frame.timestamp,
            seq=frame.seq,
        )

    # -- derived measurements ----------------------------------------------
    @staticmethod
    def estimate_stature(body: T.BodyPose, nose_height_ratio: float = 0.93) -> float:
        """Estimate standing height from nose-to-ankle distance.

        ``nose_height_ratio`` is the population average ratio of nose-tip height
        to stature.  It is an anthropometric approximation and the reason the
        calibration wizard asks for the user's real height: MediaPipe's absolute
        metric scale is a model estimate, not a measurement.
        """
        ratio = float(nose_height_ratio)
        if not (0.80 <= ratio <= 1.0) or body.nose_to_ankle <= 0.1:
            return 0.0
        return float(body.nose_to_ankle / ratio)

    @staticmethod
    def landmark_table(frame: T.PoseFrame, indices: tuple[int, ...] = CORE_LANDMARKS) -> list[dict]:
        rows = []
        for idx in indices:
            rows.append(
                {
                    "index": idx,
                    "name": T.LANDMARK_NAMES.get(idx, str(idx)),
                    "x": float(frame.world_landmarks[idx][0]),
                    "y": float(frame.world_landmarks[idx][1]),
                    "z": float(frame.world_landmarks[idx][2]),
                    "visibility": float(frame.world_visibility[idx]),
                    "presence": float(frame.world_presence[idx]),
                }
            )
        return rows


def horizontal_extent(points: list[np.ndarray]) -> float:
    """Largest XZ distance between points (used by sanity checks)."""
    best = 0.0
    for i, a in enumerate(points):
        for b in points[i + 1 :]:
            d = norm(np.asarray(a)[[0, 2]] - np.asarray(b)[[0, 2]])
            best = max(best, float(d))
    return best
