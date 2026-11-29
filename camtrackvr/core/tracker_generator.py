"""Tracker generation from transformed body geometry.

The generator works exclusively with *final VRChat-space* joint positions
produced by :class:`~camtrackvr.core.coordinate_transform.CoordinateTransformer`.
Rotations are therefore derived from the geometry that is actually transmitted,
which means every axis inversion, yaw and scale is automatically reflected in the
tracker orientation as well.

Default upper-body expansion: hip + left foot + right foot + chest + left/right
elbows (upper arms), matching VRChat's documented tracker slots. Knee and hand
trackers are not generated.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import types as T
from .math3d import (
    clamp,
    euler_zxy_from_matrix,
    matrix_from_euler_zxy_deg,
    matrix_from_columns,
    norm,
    rotation_from_forward_up,
    rotation_from_right_up,
    rotation_y,
    safe_normalize,
    wrap_deg_180,
)


@dataclass(frozen=True)
class TrackerConfig:
    hip_id: int = 1
    left_foot_id: int = 2
    right_foot_id: int = 3

    send_hip: bool = True
    send_left_foot: bool = True
    send_right_foot: bool = True
    send_chest: bool = True
    send_left_arm: bool = True
    send_right_arm: bool = True
    swap_lr: bool = False

    hip_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    left_foot_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    right_foot_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)

    # "level"  : yaw from the hip line, pelvis kept level (stable default)
    # "pelvis" : full hip-line + torso-axis basis (follows torso lean)
    # "identity": no rotation at all
    hip_rotation_mode: str = "level"
    # "level"      : yaw from heel->toe, foot kept level (physical tracker is
    #                flat on the foot; default)
    # "toe_forward": full heel->toe basis with the pitch clamped to +-30 deg
    # "identity"   : no rotation at all
    foot_rotation_mode: str = "level"
    hip_rotation_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    foot_rotation_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)

    min_foot_confidence: float = 0.35
    min_foot_length: float = 0.04
    max_hip_to_ankle: float = 1.60

    # Experimental expansion (never enabled by default).
    enable_experimental: bool = False
    chest_id: int = 4
    left_knee_id: int = 5
    right_knee_id: int = 6
    left_elbow_id: int = 7
    right_elbow_id: int = 8


def _identity() -> np.ndarray:
    return np.eye(3, dtype=float)


def _hip_yaw_deg(right: np.ndarray) -> float:
    """Yaw of the pelvis from its right axis, stable when the torso is upright."""
    r = np.asarray(right, dtype=float)
    if norm(r[[0, 2]]) < 1e-6:
        return 0.0
    return float(np.degrees(np.arctan2(-r[2], r[0])))


def _foot_yaw_deg(forward: np.ndarray) -> float:
    """Yaw that rotates +Z onto the horizontal forward direction.

    ``rotation_y(yaw)`` maps +Z to ``(sin yaw, 0, cos yaw)``, so the yaw is
    ``atan2(fx, fz)`` — *not* ``atan2(fz, fx)``.
    """
    f = np.asarray(forward, dtype=float)
    if norm(f[[0, 2]]) < 1e-6:
        return 0.0
    return float(np.degrees(np.arctan2(f[0], f[2])))


def _clamp_pitch(rotation: np.ndarray, limit_deg: float = 30.0) -> np.ndarray:
    """Limit the pitch component of a rotation while preserving yaw."""
    euler = euler_zxy_from_matrix(rotation)
    euler[0] = float(np.clip(euler[0], -limit_deg, limit_deg))
    euler[2] = float(np.clip(euler[2], -limit_deg, limit_deg))
    return matrix_from_euler_zxy_deg(euler)


class TrackerGenerator:
    def __init__(self, settings: TrackerConfig | None = None) -> None:
        self.settings = settings or TrackerConfig()

    # -- helpers ------------------------------------------------------------
    def _make_sample(
        self,
        tracker_id: int,
        role: T.TrackerRole,
        position: np.ndarray,
        rotation: np.ndarray,
        euler_offset: tuple[float, float, float],
        timestamp: float,
        seq: int,
        confidence: float,
        rotation_confidence: float,
        note: str = "",
        landmark_index: int = -1,
    ) -> T.TrackerSample:
        rot = np.asarray(rotation, dtype=float)
        if np.all(np.isfinite(euler_offset)) and any(abs(v) > 1e-9 for v in euler_offset):
            rot = rot @ matrix_from_euler_zxy_deg(euler_offset)
        euler = euler_zxy_from_matrix(rot)
        pos = np.asarray(position, dtype=float)
        return T.TrackerSample(
            tracker_id=int(tracker_id),
            role=role,
            position=pos,
            rotation_matrix=rot,
            euler_deg=euler,
            confidence=float(clamp(confidence, 0.0, 1.0)),
            rotation_confidence=float(clamp(rotation_confidence, 0.0, 1.0)),
            timestamp=float(timestamp),
            seq=int(seq),
            note=note,
            landmark_index=int(landmark_index),
        )

    # -- public API ---------------------------------------------------------
    def generate(
        self,
        transformed: T.TransformedBody,
        body: T.BodyPose,
        timestamp: float,
        seq: int,
    ) -> list[T.TrackerSample]:
        s = self.settings
        joints = transformed.joints
        samples: list[T.TrackerSample] = []

        # Pelvis basis, reused as a rotation fallback for the feet.
        hip_right = safe_normalize(joints["hip_right"] - joints["hip_left"], fallback=np.array([1.0, 0.0, 0.0]))
        torso_up = safe_normalize(joints["shoulder_mid"] - joints["hip_mid"], fallback=np.array([0.0, 1.0, 0.0]))
        pelvis_yaw = _hip_yaw_deg(hip_right)

        if s.send_hip:
            samples.append(
                self._hip_sample(transformed, body, hip_right, torso_up, pelvis_yaw, timestamp, seq)
            )

        left_source, right_source = self._foot_sources(s.swap_lr)
        if s.send_left_foot:
            samples.append(
                self._foot_sample(
                    left_source, s.left_foot_id, T.TrackerRole.LEFT_FOOT,
                    s.left_foot_offset, pelvis_yaw, transformed, body, timestamp, seq,
                )
            )
        if s.send_right_foot:
            samples.append(
                self._foot_sample(
                    right_source, s.right_foot_id, T.TrackerRole.RIGHT_FOOT,
                    s.right_foot_offset, pelvis_yaw, transformed, body, timestamp, seq,
                )
            )

        if s.enable_experimental:
            samples.extend(self._experimental_samples(transformed, body, timestamp, seq))

        # Final validity gate: nothing invalid or non-finite may reach OSC.
        valid: list[T.TrackerSample] = []
        for sample in samples:
            if not np.all(np.isfinite(sample.position)) or not np.all(np.isfinite(sample.euler_deg)):
                sample.valid = False
                sample.note = "non-finite tracker geometry"
                continue
            distance = float(np.linalg.norm(sample.position - joints["hip_mid"]))
            if sample.role != T.TrackerRole.HIP and distance > s.max_hip_to_ankle:
                sample.valid = False
                sample.note = f"implausible hip-to-tracker distance ({distance:.2f} m)"
                continue
            valid.append(sample)
        return valid

    # -- individual trackers -------------------------------------------------
    def _hip_sample(
        self,
        transformed: T.TransformedBody,
        body: T.BodyPose,
        hip_right: np.ndarray,
        torso_up: np.ndarray,
        pelvis_yaw: float,
        timestamp: float,
        seq: int,
    ) -> T.TrackerSample:
        s = self.settings
        mode = s.hip_rotation_mode
        if mode == "identity":
            rot = _identity()
            rot_conf = 0.5
        elif mode == "pelvis":
            rot = rotation_from_right_up(hip_right, torso_up)
            rot_conf = min(body.visibility["hip"], body.visibility["shoulder"])
        else:
            rot = rotation_y(pelvis_yaw)
            rot_conf = min(1.0, body.visibility["hip"] + 0.1)

        pos = transformed.joints["hip_mid"] + np.asarray(s.hip_offset, dtype=float)
        return self._make_sample(
            s.hip_id,
            T.TrackerRole.HIP,
            pos,
            rot,
            s.hip_rotation_offset,
            timestamp,
            seq,
            confidence=body.visibility["hip"],
            rotation_confidence=rot_conf,
        )

    def _foot_sources(self, swap: bool) -> tuple[str, str]:
        if swap:
            return "right", "left"
        return "left", "right"

    def _foot_sample(
        self,
        source: str,
        tracker_id: int,
        role: T.TrackerRole,
        offset: tuple[float, float, float],
        pelvis_yaw: float,
        transformed: T.TransformedBody,
        body: T.BodyPose,
        timestamp: float,
        seq: int,
    ) -> T.TrackerSample:
        s = self.settings
        joints = transformed.joints
        ankle = joints[f"ankle_{source}"]
        heel = joints[f"heel_{source}"]
        toe = joints[f"toe_{source}"]
        ankle_vis = body.visibility[f"ankle_{source}"]
        foot_vis = body.visibility[f"foot_{source}"]

        note = ""
        forward = np.asarray(toe, dtype=float) - np.asarray(heel, dtype=float)
        length = float(np.linalg.norm(forward))
        reliable = (
            ankle_vis >= s.min_foot_confidence
            and foot_vis >= s.min_foot_confidence
            and length >= s.min_foot_length
            and np.all(np.isfinite(forward))
        )

        if s.foot_rotation_mode == "identity":
            rot = _identity()
            rot_conf = 0.5
        elif s.foot_rotation_mode == "toe_forward":
            if reliable:
                rot = _clamp_pitch(
                    rotation_from_forward_up(forward, np.array([0.0, 1.0, 0.0]))
                )
                rot_conf = foot_vis
            else:
                rot = rotation_y(pelvis_yaw)
                rot_conf = 0.2
                note = "foot rotation fallback (toe/heel unreliable)"
        else:  # "level"
            if reliable:
                rot = rotation_y(_foot_yaw_deg(forward))
                rot_conf = foot_vis
            else:
                # Keep the foot level and pointing along the pelvis instead of
                # emitting a random orientation from unreliable toe/heel data.
                rot = rotation_y(pelvis_yaw)
                rot_conf = 0.2
                note = "foot rotation fallback (toe/heel unreliable)"

        pos = np.asarray(ankle, dtype=float) + np.asarray(offset, dtype=float)
        confidence = min(ankle_vis, max(foot_vis, 0.0) if reliable else ankle_vis)
        return self._make_sample(
            tracker_id,
            role,
            pos,
            rot,
            s.foot_rotation_offset,
            timestamp,
            seq,
            confidence=confidence,
            rotation_confidence=rot_conf,
            note=note,
            landmark_index=(
                T.LEFT_ANKLE if source == "left" else T.RIGHT_ANKLE
            ),
        )

    def _experimental_samples(
        self,
        transformed: T.TransformedBody,
        body: T.BodyPose,
        timestamp: float,
        seq: int,
    ) -> list[T.TrackerSample]:
        """Chest and elbow/upper-arm trackers for optional VRChat slots 4/7/8.

        Wrist and hand pose are not sent or inferred.
        """
        s = self.settings
        joints = transformed.joints
        out: list[T.TrackerSample] = []

        if s.send_chest:
            shoulder_right = safe_normalize(
                joints["shoulder_right"] - joints["shoulder_left"],
                fallback=np.array([1.0, 0.0, 0.0]),
            )
            torso_up = safe_normalize(
                joints["shoulder_mid"] - joints["hip_mid"],
                fallback=np.array([0.0, 1.0, 0.0]),
            )
            chest_rot = rotation_from_right_up(shoulder_right, torso_up)
            out.append(
                self._make_sample(
                    s.chest_id, T.TrackerRole.CHEST, joints["shoulder_mid"], chest_rot, (0, 0, 0),
                    timestamp, seq, body.visibility["shoulder"], body.visibility["shoulder"],
                    note="upper body",
                )
            )

        # VRChat tracker IDs 7/8 represent elbows (upper arms), so both the
        # position and orientation basis must describe the upper arm, not the
        # wrist/forearm.
        for side, tid, role in (
            ("left", s.left_elbow_id, T.TrackerRole.LEFT_ELBOW),
            ("right", s.right_elbow_id, T.TrackerRole.RIGHT_ELBOW),
        ):
            enabled = s.send_left_arm if side == "left" else s.send_right_arm
            if not enabled:
                continue
            shoulder = joints[f"shoulder_{side}"]
            elbow = joints[f"elbow_{side}"]

            upper_arm = safe_normalize(elbow - shoulder, fallback=np.array([0.0, -1.0, 0.0]))
            arm_rot = rotation_from_forward_up(upper_arm, np.array([0.0, 1.0, 0.0]))

            conf = float(min(
                body.visibility["shoulder"],
                body.visibility[f"elbow_{side}"],
            ))
            out.append(
                self._make_sample(
                    tid,
                    role,
                    elbow,
                    arm_rot,
                    (0, 0, 0),
                    timestamp,
                    seq,
                    confidence=conf,
                    rotation_confidence=conf,
                    note="elbow position; upper-arm orientation",
                )
            )
        return out

    def describe(self) -> dict[str, object]:
        s = self.settings
        return {
            "hip_id": s.hip_id,
            "left_foot_id": s.left_foot_id,
            "right_foot_id": s.right_foot_id,
            "swap_lr": s.swap_lr,
            "hip_rotation_mode": s.hip_rotation_mode,
            "foot_rotation_mode": s.foot_rotation_mode,
            "experimental": s.enable_experimental,
        }
