"""Calibration engine and persistent calibration profile.

The wizard UI is a thin layer over this module: everything that can be tested
without a GUI lives here.

Calibration stages map to methods:

1. camera checks        -> :func:`camera_checks`
2. neutral pose         -> :meth:`CalibrationSession.capture_neutral`
3. orientation          -> :meth:`CalibrationSession.analyze_orientation`
4. body scale           -> :meth:`CalibrationSession.compute_scale`
5. floor / feet         -> :meth:`CalibrationSession.compute_floor`
6. VRChat alignment     -> guidance only (see README) + :meth:`save`

The profile is deliberately explicit about *why* a value was chosen so that a
future reader cannot mistake a scale problem for an axis problem.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import types as T
from .coordinate_transform import CoordinateTransformer, TransformSettings
from .landmark_processor import CORE_LANDMARKS, LandmarkProcessor
from .math3d import clamp, distance, norm, wrap_deg_180

PROFILE_VERSION = 1
ANKLE_JOINT_HEIGHT_M = 0.07
NOSE_HEIGHT_RATIO = 0.93


# ---------------------------------------------------------------------------
# Result value types
# ---------------------------------------------------------------------------
@dataclass
class CheckResult:
    name: str
    passed: bool
    message: str
    value: float | None = None
    critical: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CheckResult":
        return cls(
            name=str(data.get("name", "check")),
            passed=bool(data.get("passed", False)),
            message=str(data.get("message", "")),
            value=(None if data.get("value") is None else float(data["value"])),
            critical=bool(data.get("critical", True)),
        )


@dataclass
class OrientationAnalysis:
    up_ok: bool
    up_y: float
    up_tilt_deg: float
    facing_camera: bool
    left_right_ok: bool
    left_x: float
    recommended_yaw_deg: float
    recommended_invert_x: bool
    stance_yaw_deg: float
    confidence: float
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ScaleAnalysis:
    method: str
    input_height_m: float
    measured_stature_m: float
    hip_above_ankle_m: float
    scale: float
    resulting_hip_height_m: float
    resulting_leg_length_m: float
    warnings: list[str] = field(default_factory=list)

    @property
    def plausible(self) -> bool:
        return 0.6 <= self.scale <= 1.8 and not any("out of" in w for w in self.warnings)


@dataclass
class FloorAnalysis:
    ankle_y_m: float
    ankle_ref_m: float
    hip_height_m: float
    sole_y_m: float
    warnings: list[str] = field(default_factory=list)


@dataclass
class NeutralCapture:
    body: T.BodyPose
    frame: T.PoseFrame
    frames_used: int
    frames_seen: int
    stability_mm: float
    duration_s: float
    timestamp: float
    warnings: list[str] = field(default_factory=list)


@dataclass
class MotionCheck:
    expected_side: str
    moved_side: str
    left_displacement_m: float
    right_displacement_m: float
    passed: bool
    message: str
    recommend_swap: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@dataclass
class CalibrationProfile:
    version: int = PROFILE_VERSION
    completed: bool = False
    created_at: str = ""
    height_cm: float = 0.0
    hip_height_cm: float = 0.0
    scale: float = 1.0
    depth_scale: float = 1.0
    yaw_deg: float = 0.0
    invert_x: bool = False
    invert_y: bool = False
    invert_z: bool = False
    mirror_horizontal: bool = False
    swap_lr: bool = False
    ground_contact: bool = True
    ankle_ref_m: float = ANKLE_JOINT_HEIGHT_M
    hip_height_m: float = 0.95
    nose_height_ratio: float = NOSE_HEIGHT_RATIO
    position_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    neutral: dict = field(default_factory=dict)
    checks: dict[str, dict] = field(default_factory=dict)
    notes: str = ""

    # -- serialisation ------------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CalibrationProfile":
        def f(key: str, default: float) -> float:
            try:
                value = float(data.get(key, default))
                return value if math.isfinite(value) else default
            except (TypeError, ValueError):
                return default

        def b(key: str, default: bool) -> bool:
            value = data.get(key, default)
            return bool(value)

        profile = cls(
            version=int(data.get("version", PROFILE_VERSION)),
            completed=b("completed", False),
            created_at=str(data.get("created_at", "")),
            height_cm=f("height_cm", 0.0),
            hip_height_cm=f("hip_height_cm", 0.0),
            scale=f("scale", 1.0),
            depth_scale=f("depth_scale", 1.0),
            yaw_deg=f("yaw_deg", 0.0),
            invert_x=b("invert_x", False),
            invert_y=b("invert_y", False),
            invert_z=b("invert_z", False),
            mirror_horizontal=b("mirror_horizontal", False),
            swap_lr=b("swap_lr", False),
            ground_contact=b("ground_contact", True),
            ankle_ref_m=f("ankle_ref_m", ANKLE_JOINT_HEIGHT_M),
            hip_height_m=f("hip_height_m", 0.95),
            nose_height_ratio=f("nose_height_ratio", NOSE_HEIGHT_RATIO),
            position_offset=_offset_tuple(data.get("position_offset")),
            neutral=dict(data.get("neutral") or {}),
            checks=dict(data.get("checks") or {}),
            notes=str(data.get("notes", "")),
        )
        return profile

    # -- derived ------------------------------------------------------------
    def to_transform_settings(self) -> TransformSettings:
        return TransformSettings(
            invert_x=bool(self.invert_x),
            invert_y=bool(self.invert_y),
            invert_z=bool(self.invert_z),
            mirror_horizontal=bool(self.mirror_horizontal),
            yaw_deg=float(self.yaw_deg),
            scale=float(self.scale),
            depth_scale=float(self.depth_scale),
            hip_height_m=float(self.hip_height_m),
            ankle_ref_m=float(self.ankle_ref_m),
            ground_contact=bool(self.ground_contact),
            position_offset=tuple(float(v) for v in self.position_offset),
        )

    def tracker_overrides(self) -> dict:
        return {"swap_lr": bool(self.swap_lr)}

    def critical_checks_passed(self) -> bool:
        # Motion checks are recorded as non-critical: they catch a mirrored
        # camera, but a user with limited mobility must still be able to finish
        # calibration.  Orientation, scale and floor are mandatory.
        required = ("orientation", "scale", "floor")
        for name in required:
            check = self.checks.get(name)
            if check is None or not check.get("passed", False):
                return False
        for check in self.checks.values():
            if check.get("critical", True) and not check.get("passed", False):
                return False
        return True

    def is_ready(self) -> bool:
        """True when the profile may be used for live OSC transmission."""
        return bool(self.completed and self.critical_checks_passed())

    def summary(self) -> dict:
        return {
            "completed": self.completed,
            "ready": self.is_ready(),
            "height_cm": self.height_cm,
            "scale": round(self.scale, 4),
            "depth_scale": round(self.depth_scale, 4),
            "yaw_deg": round(self.yaw_deg, 2),
            "hip_height_m": round(self.hip_height_m, 3),
            "ankle_ref_m": round(self.ankle_ref_m, 3),
            "invert_x": self.invert_x,
            "invert_y": self.invert_y,
            "invert_z": self.invert_z,
            "mirror_horizontal": self.mirror_horizontal,
            "swap_lr": self.swap_lr,
            "ground_contact": self.ground_contact,
            "checks": self.checks,
        }


def _offset_tuple(value) -> tuple[float, float, float]:
    try:
        arr = [float(v) for v in value]
    except (TypeError, ValueError):
        return (0.0, 0.0, 0.0)
    if len(arr) != 3 or not all(math.isfinite(v) for v in arr):
        return (0.0, 0.0, 0.0)
    return (arr[0], arr[1], arr[2])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def camera_checks(
    frame: T.PoseFrame | None,
    validation: T.ValidationResult | None,
    min_visibility: float = 0.5,
) -> list[CheckResult]:
    """Stage 1 checks: person present, full body, lighting, landmark quality."""
    checks: list[CheckResult] = []
    checks.append(
        CheckResult(
            "person_detected",
            bool(validation and validation.detected),
            "Person detected" if validation and validation.detected else "No person detected",
        )
    )
    full = bool(validation and validation.full_body_visible)
    checks.append(
        CheckResult(
            "full_body_visible",
            full,
            "Full body inside the frame"
            if full
            else (validation.partial_reason if validation else "No pose data"),
        )
    )
    confidence = float(validation.confidence) if validation else 0.0
    checks.append(
        CheckResult(
            "landmark_confidence",
            confidence >= min_visibility,
            f"Core landmark confidence {confidence:.2f} (min {min_visibility:.2f})",
            value=confidence,
        )
    )
    luma = float(frame.luma) if frame else 0.0
    lighting_ok = 45.0 <= luma <= 225.0
    checks.append(
        CheckResult(
            "lighting",
            lighting_ok,
            f"Scene brightness {luma:.0f}/255" + ("" if lighting_ok else " (adjust lighting)"),
            value=luma,
        )
    )
    separation = 0.0
    if frame is not None and frame.detected:
        separation = distance(frame.world_landmarks[T.LEFT_ANKLE], frame.world_landmarks[T.RIGHT_ANKLE])
    checks.append(
        CheckResult(
            "feet_separated",
            separation >= 0.08,
            f"Ankle separation {separation * 100:.0f} cm",
            value=separation,
        )
    )
    return checks


def _median_pose_frame(frames: list[T.PoseFrame]) -> T.PoseFrame:
    world = np.stack([np.asarray(f.world_landmarks, dtype=float) for f in frames], axis=0)
    image = np.stack([np.asarray(f.image_landmarks, dtype=float) for f in frames], axis=0)
    wvis = np.stack([np.asarray(f.world_visibility, dtype=float) for f in frames], axis=0)
    wpres = np.stack([np.asarray(f.world_presence, dtype=float) for f in frames], axis=0)
    ivis = np.stack([np.asarray(f.image_visibility, dtype=float) for f in frames], axis=0)
    ipres = np.stack([np.asarray(f.image_presence, dtype=float) for f in frames], axis=0)
    last = frames[-1]
    return T.PoseFrame(
        seq=last.seq,
        timestamp=last.timestamp,
        image_landmarks=np.median(image, axis=0),
        world_landmarks=np.median(world, axis=0),
        image_visibility=np.median(ivis, axis=0),
        image_presence=np.median(ipres, axis=0),
        world_visibility=np.median(wvis, axis=0),
        world_presence=np.median(wpres, axis=0),
        image_width=last.image_width,
        image_height=last.image_height,
        inference_ms=float(np.mean([f.inference_ms for f in frames])),
        luma=float(np.mean([f.luma for f in frames])),
        detected=True,
    )


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
class CalibrationSession:
    def __init__(
        self,
        processor: LandmarkProcessor | None = None,
        profile_path: str | Path | None = None,
    ) -> None:
        self.processor = processor or LandmarkProcessor()
        self.profile_path = Path(profile_path) if profile_path else None
        self.neutral: NeutralCapture | None = None
        self.profile = CalibrationProfile()
        self.motion_checks: dict[str, MotionCheck] = {}
        self.orientation: OrientationAnalysis | None = None
        self.scale_analysis: ScaleAnalysis | None = None
        self.floor_analysis: FloorAnalysis | None = None

    # -- stage 2 ------------------------------------------------------------
    def capture_neutral(self, frames: list[T.PoseFrame], duration_s: float = 3.0) -> NeutralCapture:
        good = [
            f
            for f in frames
            if f.detected
            and np.all(np.isfinite(f.world_landmarks))
            and min(float(f.world_visibility[i]) for i in CORE_LANDMARKS) >= 0.5
        ]
        if len(good) < 5:
            raise ValueError(
                f"not enough valid neutral-pose frames ({len(good)} of {len(frames)}); "
                "stand fully visible and try again"
            )

        median_frame = _median_pose_frame(good)
        body = self.processor.build_body(median_frame)
        if body is None:
            raise ValueError("could not build body geometry from the neutral pose")

        world = np.stack([np.asarray(f.world_landmarks, dtype=float)[list(CORE_LANDMARKS)] for f in good], axis=0)
        per_landmark_std = np.std(world, axis=0)
        stability_mm = float(np.mean(np.linalg.norm(per_landmark_std, axis=1)) * 1000.0)

        warnings: list[str] = []
        if stability_mm > 25.0:
            warnings.append(
                f"neutral pose was not very stable ({stability_mm:.0f} mm); hold stiller or reduce smoothing"
            )
        if stability_mm > 60.0:
            warnings.append("neutral pose stability is poor; the scale estimate may be unreliable")

        capture = NeutralCapture(
            body=body,
            frame=median_frame,
            frames_used=len(good),
            frames_seen=len(frames),
            stability_mm=stability_mm,
            duration_s=float(duration_s),
            timestamp=float(median_frame.timestamp),
            warnings=warnings,
        )
        self.neutral = capture
        self.profile.neutral = {
            "frames_used": capture.frames_used,
            "stability_mm": round(stability_mm, 2),
            "hip_width_m": round(body.hip_width, 4),
            "shoulder_width_m": round(body.shoulder_width, 4),
            "torso_len_m": round(body.torso_len, 4),
            "leg_len_m": round(body.leg_len, 4),
            "nose_to_ankle_m": round(body.nose_to_ankle, 4),
            "ankle_y_mp": round(float(body.joints["ankle_mid"][1]), 4),
            "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        return capture

    # -- stage 3 ------------------------------------------------------------
    def analyze_orientation(self, body: T.BodyPose | None = None) -> OrientationAnalysis:
        body = body or (self.neutral.body if self.neutral else None)
        if body is None:
            raise ValueError("capture a neutral pose before analysing orientation")

        # Analyse in the base axis frame: no yaw, no scale, no translation.
        probe = CoordinateTransformer(
            TransformSettings(yaw_deg=0.0, scale=1.0, depth_scale=1.0, ground_contact=False, hip_height_m=0.0)
        )
        joints = {name: probe.to_axis_frame(vec) for name, vec in body.joints.items()}

        up = joints["shoulder_mid"] - joints["hip_mid"]
        left = joints["hip_left"] - joints["hip_right"]
        nose_rel = joints["nose"] - joints["shoulder_mid"]

        up_norm = norm(up)
        up_unit = up / up_norm if up_norm > 1e-6 else np.zeros(3)
        up_y = float(up_unit[1])
        up_tilt = float(math.degrees(math.acos(clamp(up_y, -1.0, 1.0))))
        up_ok = up_y > 0.75 and up_tilt < 40.0

        left_x = float(left[0])
        left_right_ok = left_x < 0.0

        facing_camera = float(nose_rel[2]) >= 0.0
        recommended_yaw = 0.0 if facing_camera else 180.0

        # Informational: rotation that would make the neutral stance face +Z.
        stance_yaw = wrap_deg_180(math.degrees(math.atan2(float(left[2]), float(left[0]))) + 180.0)

        notes: list[str] = []
        if not up_ok:
            notes.append(
                "the torso is not aligned with +Y; check that the camera is upright and the user is standing"
            )
        if not left_right_ok:
            notes.append(
                "the left hip is on the +X side; the image is mirrored or the left/right mapping is wrong"
            )
        if not facing_camera:
            notes.append("the nose points away from the camera; the user is facing away (yaw 180 recommended)")

        return OrientationAnalysis(
            up_ok=up_ok,
            up_y=up_y,
            up_tilt_deg=up_tilt,
            facing_camera=facing_camera,
            left_right_ok=left_right_ok,
            left_x=left_x,
            recommended_yaw_deg=recommended_yaw,
            recommended_invert_x=not left_right_ok,
            stance_yaw_deg=stance_yaw,
            confidence=float(body.visibility["hip"]),
            notes=notes,
        )

    # -- stage 4 ------------------------------------------------------------
    def compute_scale(
        self,
        height_cm: float | None = None,
        hip_height_cm: float | None = None,
        ankle_ref_m: float = ANKLE_JOINT_HEIGHT_M,
        nose_height_ratio: float = NOSE_HEIGHT_RATIO,
        body: T.BodyPose | None = None,
    ) -> ScaleAnalysis:
        body = body or (self.neutral.body if self.neutral else None)
        if body is None:
            raise ValueError("capture a neutral pose before computing scale")

        probe = CoordinateTransformer(
            TransformSettings(yaw_deg=0.0, scale=1.0, depth_scale=1.0, ground_contact=False, hip_height_m=0.0)
        )
        hip = probe.to_axis_frame(body.joints["hip_mid"])
        ankle = probe.to_axis_frame(body.joints["ankle_mid"])
        nose = probe.to_axis_frame(body.joints["nose"])

        hip_above_ankle = float(hip[1] - ankle[1])
        nose_to_ankle = float(nose[1] - ankle[1])
        if hip_above_ankle < 0.2 or nose_to_ankle < 0.4:
            raise ValueError("neutral pose geometry is not upright enough to compute scale")

        warnings: list[str] = []
        if hip_height_cm:
            method = "hip_height"
            input_height_m = float(hip_height_cm) / 100.0
            denominator = max(1e-6, hip_above_ankle)
            scale = (input_height_m - ankle_ref_m) / denominator
            stature = nose_to_ankle / max(0.5, nose_height_ratio)
        elif height_cm:
            method = "body_height"
            input_height_m = float(height_cm) / 100.0
            stature = nose_to_ankle / max(0.5, nose_height_ratio)
            scale = input_height_m / max(1e-6, stature)
        else:
            raise ValueError("provide either a body height or a hip height")

        if not math.isfinite(scale) or scale <= 0.0:
            raise ValueError("computed scale is invalid; check the neutral pose")
        if scale < 0.85 or scale > 1.25:
            warnings.append(
                f"scale {scale:.3f} is outside the usual range 0.85-1.25; "
                "verify your height and that the whole body is visible"
            )
        if scale < 0.6 or scale > 1.8:
            warnings.append(f"scale {scale:.3f} is out of the accepted range 0.6-1.8")
            scale = clamp(scale, 0.6, 1.8)

        resulting_hip_height = hip_above_ankle * scale + ankle_ref_m
        if not (0.55 <= resulting_hip_height <= 1.30):
            warnings.append(
                f"resulting hip height {resulting_hip_height:.2f} m is implausible for an adult"
            )

        analysis = ScaleAnalysis(
            method=method,
            input_height_m=input_height_m,
            measured_stature_m=float(stature),
            hip_above_ankle_m=hip_above_ankle,
            scale=float(scale),
            resulting_hip_height_m=float(resulting_hip_height),
            resulting_leg_length_m=float(body.leg_len * scale),
            warnings=warnings,
        )
        self.scale_analysis = analysis
        return analysis

    # -- stage 5 ------------------------------------------------------------
    def compute_floor(
        self,
        scale: float | None = None,
        ankle_ref_m: float = ANKLE_JOINT_HEIGHT_M,
        body: T.BodyPose | None = None,
    ) -> FloorAnalysis:
        body = body or (self.neutral.body if self.neutral else None)
        if body is None:
            raise ValueError("capture a neutral pose before computing floor alignment")
        scale = float(scale if scale is not None else (self.scale_analysis.scale if self.scale_analysis else 1.0))

        probe = CoordinateTransformer(
            TransformSettings(yaw_deg=0.0, scale=scale, depth_scale=1.0, ground_contact=False, hip_height_m=0.0)
        )
        ankle = probe.to_axis_frame(body.joints["ankle_mid"]) * scale
        hip_height = float(-ankle[1] + ankle_ref_m)
        sole_y = float(ankle_ref_m - ANKLE_JOINT_HEIGHT_M)

        warnings: list[str] = []
        if abs(sole_y) > 0.02:
            warnings.append(
                f"ankle reference {ankle_ref_m:.3f} m puts the sole at {sole_y:+.3f} m; "
                "adjust it so the sole sits at 0 m"
            )
        if not (0.55 <= hip_height <= 1.30):
            warnings.append(f"hip height {hip_height:.2f} m is implausible")

        analysis = FloorAnalysis(
            ankle_y_m=float(ankle[1]),
            ankle_ref_m=float(ankle_ref_m),
            hip_height_m=hip_height,
            sole_y_m=sole_y,
            warnings=warnings,
        )
        self.floor_analysis = analysis
        return analysis

    # -- stage 3b: movement based left/right validation --------------------
    def finish_motion_check(
        self,
        frames: list[T.PoseFrame],
        expected_side: str,
        neutral: T.BodyPose | None = None,
    ) -> MotionCheck:
        neutral = neutral or (self.neutral.body if self.neutral else None)
        if neutral is None:
            raise ValueError("capture a neutral pose before the movement check")
        if expected_side not in ("left", "right"):
            raise ValueError("expected_side must be 'left' or 'right'")

        good = [
            f
            for f in frames
            if f.detected and np.all(np.isfinite(f.world_landmarks))
        ]
        if len(good) < 3:
            raise ValueError("not enough frames for the movement check")

        probe = CoordinateTransformer(
            TransformSettings(yaw_deg=0.0, scale=1.0, depth_scale=1.0, ground_contact=False, hip_height_m=0.0)
        )
        base_l = probe.to_axis_frame(neutral.joints["ankle_left"])
        base_r = probe.to_axis_frame(neutral.joints["ankle_right"])

        left_disp = 0.0
        right_disp = 0.0
        for frame in good:
            # MediaPipe world landmarks are already hip-centred; only the axis
            # conversion is needed here.
            ankle_l = probe.to_axis_frame(np.asarray(frame.world_landmarks[T.LEFT_ANKLE]))
            ankle_r = probe.to_axis_frame(np.asarray(frame.world_landmarks[T.RIGHT_ANKLE]))
            left_disp = max(left_disp, float(np.linalg.norm(ankle_l - base_l)))
            right_disp = max(right_disp, float(np.linalg.norm(ankle_r - base_r)))

        moved = "left" if left_disp > right_disp else "right"
        dominant = max(left_disp, right_disp)
        other = min(left_disp, right_disp)
        passed = moved == expected_side and dominant >= 0.05 and dominant > other * 1.5
        recommend_swap = moved != expected_side and dominant >= 0.05 and dominant > other * 1.5

        if passed:
            message = f"{expected_side} foot moved {dominant * 100:.0f} cm; mapping correct"
        elif recommend_swap:
            message = (
                f"you moved the {expected_side} foot but the {moved} ankle moved most "
                f"({dominant * 100:.0f} cm vs {other * 100:.0f} cm); swap left/right"
            )
        else:
            message = (
                f"movement was ambiguous ({expected_side} {dominant * 100:.0f} cm, "
                f"other {other * 100:.0f} cm); repeat with a larger step"
            )

        check = MotionCheck(
            expected_side=expected_side,
            moved_side=moved,
            left_displacement_m=left_disp,
            right_displacement_m=right_disp,
            passed=passed,
            message=message,
            recommend_swap=recommend_swap,
        )
        self.motion_checks[expected_side] = check
        return check

    # -- profile ------------------------------------------------------------
    def build_profile(
        self,
        orientation: OrientationAnalysis | None = None,
        scale_analysis: ScaleAnalysis | None = None,
        floor_analysis: FloorAnalysis | None = None,
        height_cm: float = 0.0,
        hip_height_cm: float = 0.0,
        yaw_deg: float | None = None,
        invert_x: bool | None = None,
        invert_y: bool = False,
        invert_z: bool = False,
        mirror_horizontal: bool = False,
        swap_lr: bool | None = None,
        ground_contact: bool = True,
        ankle_ref_m: float = ANKLE_JOINT_HEIGHT_M,
        depth_scale: float = 1.0,
        notes: str = "",
    ) -> CalibrationProfile:
        orientation = orientation or self.orientation
        scale_analysis = scale_analysis or self.scale_analysis
        floor_analysis = floor_analysis or self.floor_analysis
        if scale_analysis is None or floor_analysis is None:
            raise ValueError("scale and floor analysis are required before building a profile")

        if yaw_deg is None:
            yaw_deg = orientation.recommended_yaw_deg if orientation else 0.0
        if invert_x is None:
            invert_x = orientation.recommended_invert_x if orientation else False
        if swap_lr is None:
            swap_lr = any(c.recommend_swap for c in self.motion_checks.values())

        profile = CalibrationProfile(
            completed=True,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            height_cm=float(height_cm),
            hip_height_cm=float(hip_height_cm),
            scale=float(scale_analysis.scale),
            depth_scale=float(depth_scale),
            yaw_deg=float(wrap_deg_180(yaw_deg)),
            invert_x=bool(invert_x),
            invert_y=bool(invert_y),
            invert_z=bool(invert_z),
            mirror_horizontal=bool(mirror_horizontal),
            swap_lr=bool(swap_lr),
            ground_contact=bool(ground_contact),
            ankle_ref_m=float(ankle_ref_m),
            hip_height_m=float(floor_analysis.hip_height_m),
            nose_height_ratio=float(NOSE_HEIGHT_RATIO),
            neutral=self.profile.neutral,
            notes=notes,
        )

        # Persist the checks that cannot be recomputed from a single frame.
        if orientation is not None:
            profile.checks["orientation"] = CheckResult(
                "orientation",
                orientation.up_ok and orientation.left_right_ok,
                f"up={orientation.up_y:+.2f}, left_x={orientation.left_x:+.2f}, "
                f"yaw={profile.yaw_deg:+.0f} deg",
                value=orientation.confidence,
            ).to_dict()
        for side, check in self.motion_checks.items():
            profile.checks[f"motion_{side}"] = CheckResult(
                f"motion_{side}", check.passed, check.message, critical=False
            ).to_dict()
        profile.checks["scale"] = CheckResult(
            "scale",
            0.6 <= profile.scale <= 1.8,
            f"scale {profile.scale:.3f} from {scale_analysis.method}",
            value=profile.scale,
        ).to_dict()
        profile.checks["floor"] = CheckResult(
            "floor",
            abs(floor_analysis.sole_y_m) <= 0.02,
            f"hip {profile.hip_height_m:.2f} m, sole {floor_analysis.sole_y_m:+.3f} m",
            value=profile.hip_height_m,
        ).to_dict()

        self.profile = profile
        return profile

    def validate_profile(
        self,
        profile: CalibrationProfile | None = None,
        body: T.BodyPose | None = None,
    ) -> list[CheckResult]:
        """Mathematically validate the relationships the spec requires.

        This is run before OSC transmission is allowed and can be re-run live
        from the diagnostics panel.
        """
        profile = profile or self.profile
        body = body or (self.neutral.body if self.neutral else None)
        checks: list[CheckResult] = []
        if body is None:
            return [
                CheckResult(
                    "neutral_pose",
                    False,
                    "No neutral pose captured or available; run calibration",
                )
            ]

        transformer = CoordinateTransformer(profile.to_transform_settings())
        transformed = transformer.transform_body(body)
        joints = transformed.joints

        up = joints["shoulder_mid"] - joints["hip_mid"]
        checks.append(
            CheckResult(
                "shoulders_above_hips",
                float(up[1]) > 0.15,
                f"shoulder mid is {up[1]:+.2f} m above the hip mid",
                value=float(up[1]),
            )
        )

        ankles = [joints["ankle_left"], joints["ankle_right"]]
        lowest = min(float(a[1]) for a in ankles)
        checks.append(
            CheckResult(
                "ankles_below_hips",
                lowest < float(joints["hip_mid"][1]) - 0.20,
                f"lowest ankle is {joints['hip_mid'][1] - lowest:.2f} m below the hip",
                value=float(joints["hip_mid"][1] - lowest),
            )
        )

        left = joints["ankle_left"]
        right = joints["ankle_right"]
        checks.append(
            CheckResult(
                "left_foot_on_left",
                float(left[0]) < float(right[0]) - 0.02,
                f"left ankle X={left[0]:+.3f}, right ankle X={right[0]:+.3f} "
                "(left must be at -X)",
                value=float(right[0] - left[0]),
            )
        )
        checks.append(
            CheckResult(
                "feet_separated",
                distance(left, right) >= 0.05,
                f"ankle separation {distance(left, right) * 100:.0f} cm",
                value=distance(left, right),
            )
        )

        hip_height = float(joints["hip_mid"][1])
        checks.append(
            CheckResult(
                "hip_height_plausible",
                0.45 <= hip_height <= 1.35,
                f"hip height {hip_height:.2f} m above the floor",
                value=hip_height,
            )
        )

        floor_error = max(abs(float(a[1]) - profile.ankle_ref_m) for a in ankles)
        checks.append(
            CheckResult(
                "feet_at_floor",
                floor_error <= 0.08,
                f"worst ankle floor error {floor_error * 100:.1f} cm "
                f"(reference {profile.ankle_ref_m:.3f} m)",
                value=floor_error,
            )
        )

        finite = all(np.all(np.isfinite(v)) for v in joints.values())
        checks.append(CheckResult("finite_values", finite, "All tracker coordinates are finite"))

        checks.append(
            CheckResult(
                "scale_plausible",
                0.6 <= profile.scale <= 1.8,
                f"body scale {profile.scale:.3f}",
                value=profile.scale,
            )
        )

        # Stored wizard checks (orientation + movement) are part of the gate.
        for name in ("orientation", "motion_left", "motion_right"):
            stored = profile.checks.get(name)
            critical = name == "orientation"
            if stored is None:
                checks.append(
                    CheckResult(
                        name,
                        False,
                        f"{name} check has not been performed",
                        critical=critical,
                    )
                )
            else:
                result = CheckResult.from_dict(stored)
                result.critical = bool(stored.get("critical", critical))
                checks.append(result)

        return checks

    # -- persistence --------------------------------------------------------
    def save(self, path: str | Path | None = None) -> Path:
        target = Path(path) if path else self.profile_path
        if target is None:
            raise ValueError("no calibration profile path configured")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.profile.to_dict()
        fd, tmp_name = tempfile.mkstemp(prefix=".calibration-", suffix=".json", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
            os.replace(tmp_name, target)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        self.profile_path = target
        return target

    def load(self, path: str | Path | None = None) -> CalibrationProfile | None:
        target = Path(path) if path else self.profile_path
        if target is None or not target.exists():
            return None
        try:
            with open(target, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return None
        self.profile = CalibrationProfile.from_dict(data)
        self.profile_path = target
        return self.profile

    def reset(self) -> None:
        self.neutral = None
        self.orientation = None
        self.scale_analysis = None
        self.floor_analysis = None
        self.motion_checks.clear()
        self.profile = CalibrationProfile()
