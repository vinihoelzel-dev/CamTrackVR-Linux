"""Coordinate transformation engine.

This is the heart of CamTrackVR.  It performs an explicit, inspectable pipeline:

    MediaPipe world landmarks (Y down, Z away from camera, hip origin)
        -> body-origin normalisation (exact, hip midpoint == 0)
        -> axis convention conversion (X right, Y up, Z forward)
        -> optional depth scaling (monocular depth is compressed)
        -> global yaw
        -> uniform body scale
        -> root translation (floor reference + hip height + user offset)
        -> VRChat tracking space

No stage uses a hidden fudge factor.  Every intermediate value is captured in a
:class:`TransformTrace` so the UI can show exactly where a bad coordinate came
from.

MediaPipe convention notes (verified empirically, see tools/probe_conventions.py):

    up    = shoulder_mid - hip_mid  has a NEGATIVE Y component
    left  = left_hip - right_hip    has a POSITIVE X component
    front = nose - shoulder_mid     has a NEGATIVE Z component (nose is closer)

Therefore the default conversion to "X right, Y up, Z forward, user facing the
camera" is simply ``(-x, -y, -z)``.  The result was validated against a real
detection: the left hip ends up at -X, the ankles below the hips, and the toes
at +Z.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import types as T
from .math3d import clamp, rotate_about_y


@dataclass(frozen=True)
class TransformSettings:
    """All user-visible coordinate settings (persisted in calibration JSON)."""

    invert_x: bool = False
    invert_y: bool = False
    invert_z: bool = False
    mirror_horizontal: bool = False
    yaw_deg: float = 0.0
    scale: float = 1.0
    depth_scale: float = 1.0
    hip_height_m: float = 0.95
    ankle_ref_m: float = 0.07
    position_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    ground_contact: bool = True
    hip_height_min: float = 0.05
    hip_height_max: float = 2.10

    @property
    def effective_invert_x(self) -> bool:
        # "Horizontal mirroring" is the same geometric reflection as invert_x;
        # exposing both switches is user friendly, XOR keeps them unambiguous.
        return bool(self.invert_x) ^ bool(self.mirror_horizontal)

    def with_updates(self, **kwargs) -> "TransformSettings":
        from dataclasses import replace

        return replace(self, **kwargs)


class CoordinateTransformer:
    """Stateless transformation engine (safe to share between threads)."""

    def __init__(self, settings: TransformSettings | None = None) -> None:
        self.settings = settings or TransformSettings()
        self._validate()

    def _validate(self) -> None:
        s = self.settings
        if not np.isfinite(s.scale) or not (0.2 <= s.scale <= 3.0):
            raise ValueError(f"body scale out of range: {s.scale}")
        if not np.isfinite(s.depth_scale) or not (0.2 <= s.depth_scale <= 3.0):
            raise ValueError(f"depth scale out of range: {s.depth_scale}")
        if not np.isfinite(s.yaw_deg):
            raise ValueError("yaw is not finite")
        if not np.all(np.isfinite(np.asarray(s.position_offset, dtype=float))):
            raise ValueError("position offset is not finite")

    def with_settings(self, settings: TransformSettings) -> "CoordinateTransformer":
        return CoordinateTransformer(settings)

    # -- stage 1: axis convention ------------------------------------------
    def to_axis_frame(self, points_mp: np.ndarray) -> np.ndarray:
        """Convert hip-origin MediaPipe points to X-right / Y-up / Z-forward.

        Accepts (3,) or (N,3).  Depth scaling is applied here, before yaw, so
        that it always acts along the camera's optical axis.
        """
        p = np.asarray(points_mp, dtype=float)
        out = np.empty_like(p)
        s = self.settings
        out[..., 0] = -p[..., 0]
        out[..., 1] = -p[..., 1]
        out[..., 2] = -p[..., 2] * float(s.depth_scale)
        if s.effective_invert_x:
            out[..., 0] = -out[..., 0]
        if s.invert_y:
            out[..., 1] = -out[..., 1]
        if s.invert_z:
            out[..., 2] = -out[..., 2]
        return out

    # -- stage 2: yaw + uniform scale --------------------------------------
    def to_scaled_frame(self, axis_points: np.ndarray) -> np.ndarray:
        p = rotate_about_y(np.asarray(axis_points, dtype=float), self.settings.yaw_deg)
        return p * float(self.settings.scale)

    # -- stage 3: root translation -----------------------------------------
    def root_offset(self, scaled_joints: dict[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
        """Compute the translation that puts the body in VRChat tracking space.

        ``ground_contact`` keeps the lowest ankle at the calibrated ankle height
        above the floor.  This is what makes squats and sitting physically
        plausible even though MediaPipe's hip-origin coordinates discard global
        translation.  ``fixed`` keeps the hip at the calibrated hip height.
        """
        s = self.settings
        warnings: list[str] = []
        offset = np.asarray(s.position_offset, dtype=float)

        if s.ground_contact:
            ankles = [scaled_joints["ankle_left"], scaled_joints["ankle_right"]]
            lowest = min(float(a[1]) for a in ankles)
            root_y = -lowest + float(s.ankle_ref_m)
            if not np.isfinite(root_y):
                root_y = float(s.hip_height_m)
                warnings.append("non-finite ground contact estimate; using calibrated hip height")
            clamped = clamp(root_y, float(s.hip_height_min), float(s.hip_height_max))
            if abs(clamped - root_y) > 1e-6:
                warnings.append(
                    f"ground-contact hip height {root_y:.2f} m clamped to {clamped:.2f} m"
                )
                root_y = clamped
        else:
            root_y = float(s.hip_height_m)

        return np.array([offset[0], root_y + offset[1], offset[2]], dtype=float), warnings

    # -- full body ----------------------------------------------------------
    def transform_body(self, body: T.BodyPose) -> T.TransformedBody:
        joints = body.joints
        axis = {name: self.to_axis_frame(vec) for name, vec in joints.items()}
        scaled = {name: self.to_scaled_frame(vec) for name, vec in axis.items()}
        offset, warnings = self.root_offset(scaled)
        final = {name: vec + offset for name, vec in scaled.items()}

        axis_landmarks = self.to_axis_frame(body.landmarks)
        scaled_landmarks = self.to_scaled_frame(axis_landmarks)
        final_landmarks = scaled_landmarks + offset

        trace = T.TransformTrace(
            axis_hip=axis["hip_mid"].copy(),
            axis_ankle_left=axis["ankle_left"].copy(),
            axis_ankle_right=axis["ankle_right"].copy(),
            scaled_hip=scaled["hip_mid"].copy(),
            scaled_ankle_left=scaled["ankle_left"].copy(),
            scaled_ankle_right=scaled["ankle_right"].copy(),
            final_hip=final["hip_mid"].copy(),
            final_ankle_left=final["ankle_left"].copy(),
            final_ankle_right=final["ankle_right"].copy(),
            root_offset=offset.copy(),
            yaw_deg=float(self.settings.yaw_deg),
            scale=float(self.settings.scale),
            depth_scale=float(self.settings.depth_scale),
            ground_contact=bool(self.settings.ground_contact),
            hip_height_m=float(self.settings.hip_height_m),
            ankle_ref_m=float(self.settings.ankle_ref_m),
        )

        return T.TransformedBody(
            joints=final,
            landmarks=final_landmarks,
            root_offset=offset,
            hip_height=float(offset[1]),
            ankle_ref=float(self.settings.ankle_ref_m),
            scale=float(self.settings.scale),
            yaw_deg=float(self.settings.yaw_deg),
            depth_scale=float(self.settings.depth_scale),
            ground_contact=bool(self.settings.ground_contact),
            trace=trace,
            warnings=tuple(warnings),
        )

    # -- diagnostics --------------------------------------------------------
    def describe(self) -> dict[str, object]:
        s = self.settings
        return {
            "mediapipe_to_body": "X_vr=-X_mp, Y_vr=-Y_mp, Z_vr=-Z_mp",
            "invert_x": bool(s.effective_invert_x),
            "invert_y": bool(s.invert_y),
            "invert_z": bool(s.invert_z),
            "mirror_horizontal": bool(s.mirror_horizontal),
            "yaw_deg": float(s.yaw_deg),
            "scale": float(s.scale),
            "depth_scale": float(s.depth_scale),
            "hip_height_m": float(s.hip_height_m),
            "ankle_ref_m": float(s.ankle_ref_m),
            "position_offset": [float(v) for v in s.position_offset],
            "ground_contact": bool(s.ground_contact),
        }
