"""Shared value types used across CamTrackVR modules.

Coordinate conventions
----------------------
MediaPipe world landmarks (empirically verified with the installed MediaPipe
build, see ``tools/probe_conventions.py``):

* origin  : midpoint between the hips
* +X      : image right (the subject's anatomical LEFT, when they face the camera)
* +Y      : down
* +Z      : away from the camera (larger z == farther away)
* units   : metres (approximate model estimate, not a measurement)

VRChat / Unity tracking space:

* +X      : right
* +Y      : up
* +Z      : forward (the direction the user faces)
* units   : metres
* Euler   : degrees, applied Z then X then Y (``R = Ry * Rx * Rz``)

The canonical CamTrackVR "body frame" is identical to VRChat space except that
the hips are still at the origin and no global translation has been applied yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np

from ..platform_support import default_backend

NUM_LANDMARKS = 33

# ---------------------------------------------------------------------------
# MediaPipe Pose Landmarker landmark indices
# ---------------------------------------------------------------------------
NOSE = 0
LEFT_EYE_INNER = 1
LEFT_EYE = 2
LEFT_EYE_OUTER = 3
RIGHT_EYE_INNER = 4
RIGHT_EYE = 5
RIGHT_EYE_OUTER = 6
LEFT_EAR = 7
RIGHT_EAR = 8
MOUTH_LEFT = 9
MOUTH_RIGHT = 10
LEFT_SHOULDER = 11
RIGHT_SHOULDER = 12
LEFT_ELBOW = 13
RIGHT_ELBOW = 14
LEFT_WRIST = 15
RIGHT_WRIST = 16
LEFT_PINKY = 17
RIGHT_PINKY = 18
LEFT_INDEX = 19
RIGHT_INDEX = 20
LEFT_THUMB = 21
RIGHT_THUMB = 22
LEFT_HIP = 23
RIGHT_HIP = 24
LEFT_KNEE = 25
RIGHT_KNEE = 26
LEFT_ANKLE = 27
RIGHT_ANKLE = 28
LEFT_HEEL = 29
RIGHT_HEEL = 30
LEFT_FOOT_INDEX = 31
RIGHT_FOOT_INDEX = 32

LANDMARK_NAMES: dict[int, str] = {
    0: "nose",
    1: "left_eye_inner",
    2: "left_eye",
    3: "left_eye_outer",
    4: "right_eye_inner",
    5: "right_eye",
    6: "right_eye_outer",
    7: "left_ear",
    8: "right_ear",
    9: "mouth_left",
    10: "mouth_right",
    11: "left_shoulder",
    12: "right_shoulder",
    13: "left_elbow",
    14: "right_elbow",
    15: "left_wrist",
    16: "right_wrist",
    17: "left_pinky",
    18: "right_pinky",
    19: "left_index",
    20: "right_index",
    21: "left_thumb",
    22: "right_thumb",
    23: "left_hip",
    24: "right_hip",
    25: "left_knee",
    26: "right_knee",
    27: "left_ankle",
    28: "right_ankle",
    29: "left_heel",
    30: "right_heel",
    31: "left_foot_index",
    32: "right_foot_index",
}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------
class StatusFlag(Enum):
    """Explicit, user visible application states."""

    CAMERA_DISCONNECTED = ("camera_disconnected", "Camera disconnected", "error")
    CAMERA_CONNECTING = ("camera_connecting", "Camera connecting", "busy")
    CAMERA_CONNECTED = ("camera_connected", "Camera connected", "ok")
    CAMERA_ERROR = ("camera_error", "Camera error", "error")
    POSE_ERROR = ("pose_error", "Pose engine error", "error")
    NO_PERSON = ("no_person", "No person detected", "warn")
    PARTIAL_BODY = ("partial_body", "Body partially visible", "warn")
    BODY_DETECTED = ("body_detected", "Body detected", "ok")
    CALIBRATION_INCOMPLETE = ("calibration_incomplete", "Calibration incomplete", "warn")
    CALIBRATION_COMPLETE = ("calibration_complete", "Calibration complete", "ok")
    OSC_DISABLED = ("osc_disabled", "OSC disabled", "idle")
    OSC_TRANSMITTING = ("osc_transmitting", "OSC transmitting", "ok")
    OSC_ERROR = ("osc_error", "OSC transmission error", "error")
    TRACKER_OK = ("tracker_ok", "Tracker data fresh", "ok")
    TRACKER_STALE = ("tracker_stale", "Tracker data stale", "warn")
    OSC_TEST_MODE = ("osc_test_mode", "OSC test mode (synthetic data)", "warn")
    EMERGENCY_STOP = ("emergency_stop", "OSC emergency stop", "error")

    def __init__(self, code: str, label: str, severity: str) -> None:
        self.code = code
        self.label = label
        self.severity = severity


# Highest priority first: used to pick the single "primary" status for the UI.
_STATUS_PRIORITY: tuple[StatusFlag, ...] = (
    StatusFlag.EMERGENCY_STOP,
    StatusFlag.CAMERA_ERROR,
    StatusFlag.POSE_ERROR,
    StatusFlag.OSC_ERROR,
    StatusFlag.CAMERA_DISCONNECTED,
    StatusFlag.CAMERA_CONNECTING,
    StatusFlag.NO_PERSON,
    StatusFlag.PARTIAL_BODY,
    StatusFlag.TRACKER_STALE,
    StatusFlag.OSC_TEST_MODE,
    StatusFlag.CALIBRATION_INCOMPLETE,
    StatusFlag.BODY_DETECTED,
    StatusFlag.CALIBRATION_COMPLETE,
    StatusFlag.OSC_TRANSMITTING,
    StatusFlag.OSC_DISABLED,
    StatusFlag.TRACKER_OK,
    StatusFlag.CAMERA_CONNECTED,
)


@dataclass
class StatusReport:
    """A set of simultaneous status flags with a deterministic primary state."""

    flags: set[StatusFlag] = field(default_factory=set)

    def add(self, *flags: StatusFlag) -> "StatusReport":
        self.flags.update(flags)
        return self

    def discard(self, *flags: StatusFlag) -> "StatusReport":
        for f in flags:
            self.flags.discard(f)
        return self

    def has(self, flag: StatusFlag) -> bool:
        return flag in self.flags

    @property
    def primary(self) -> StatusFlag:
        for flag in _STATUS_PRIORITY:
            if flag in self.flags:
                return flag
        return StatusFlag.CAMERA_DISCONNECTED

    def codes(self) -> list[str]:
        return sorted(f.code for f in self.flags)

    def as_text(self) -> str:
        return " | ".join(f.label for f in sorted(self.flags, key=lambda f: f.code))

    def copy(self) -> "StatusReport":
        return StatusReport(set(self.flags))


# ---------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------
@dataclass
class CameraStatus:
    connected: bool = False
    index: int = 0
    backend: str = field(default_factory=default_backend)
    width: int = 0
    height: int = 0
    fps: float = 0.0
    requested_width: int = 0
    requested_height: int = 0
    requested_fps: float = 0.0
    frames: int = 0
    dropped: int = 0
    message: str = ""
    last_frame_time: float = 0.0


# ---------------------------------------------------------------------------
# Pose
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PoseFrame:
    """A single pose estimation result.

    ``image_landmarks`` are normalised image coordinates (x,y in [0,1], z
    relative to the hips, NOT metres).  ``world_landmarks`` are the metric
    hip-origin landmarks described in the module docstring.  Never use the
    normalised landmarks for distances.
    """

    seq: int
    timestamp: float
    image_landmarks: np.ndarray  # (33, 3) normalised
    world_landmarks: np.ndarray  # (33, 3) metres, hip origin
    image_visibility: np.ndarray  # (33,)
    image_presence: np.ndarray  # (33,)
    world_visibility: np.ndarray  # (33,)
    world_presence: np.ndarray  # (33,)
    image_width: int
    image_height: int
    inference_ms: float = 0.0
    luma: float = 0.0
    detected: bool = True

    def landmark(self, index: int) -> np.ndarray:
        return self.world_landmarks[index]


@dataclass
class ValidationResult:
    detected: bool = False
    ok: bool = False
    full_body_visible: bool = False
    confidence: float = 0.0
    missing: tuple[int, ...] = ()
    low_confidence: tuple[int, ...] = ()
    issues: tuple[str, ...] = ()

    @property
    def partial_reason(self) -> str:
        if not self.detected:
            return "no person"
        if self.ok:
            return ""
        if self.missing:
            names = ", ".join(LANDMARK_NAMES.get(i, str(i)) for i in self.missing[:4])
            return f"missing landmarks: {names}"
        if self.low_confidence:
            names = ", ".join(LANDMARK_NAMES.get(i, str(i)) for i in self.low_confidence[:4])
            return f"low confidence: {names}"
        if self.issues:
            return "; ".join(self.issues[:3])
        return "body partially visible"


@dataclass
class BodyPose:
    """Validated body geometry in the MediaPipe world frame (hip origin).

    ``joints`` contains named 3x vectors in MediaPipe metres (Y down, Z away
    from camera).  ``landmarks`` is the full (33,3) array re-centred exactly on
    the hip midpoint.  The coordinate transformer is responsible for converting
    these into VRChat space.
    """

    joints: dict[str, np.ndarray]
    landmarks: np.ndarray
    visibility: dict[str, float]
    confidence: float
    hip_width: float
    shoulder_width: float
    torso_len: float
    leg_len: float
    nose_to_ankle: float
    timestamp: float = 0.0
    seq: int = -1

    def joint(self, name: str) -> np.ndarray:
        return self.joints[name]


@dataclass
class TransformTrace:
    """Intermediate values of every coordinate pipeline stage."""

    axis_hip: np.ndarray
    axis_ankle_left: np.ndarray
    axis_ankle_right: np.ndarray
    scaled_hip: np.ndarray
    scaled_ankle_left: np.ndarray
    scaled_ankle_right: np.ndarray
    final_hip: np.ndarray
    final_ankle_left: np.ndarray
    final_ankle_right: np.ndarray
    root_offset: np.ndarray
    yaw_deg: float
    scale: float
    depth_scale: float
    ground_contact: bool
    hip_height_m: float
    ankle_ref_m: float


@dataclass
class TransformedBody:
    joints: dict[str, np.ndarray]  # final VRChat-space positions
    landmarks: np.ndarray  # (33,3) final VRChat-space positions
    root_offset: np.ndarray
    hip_height: float
    ankle_ref: float
    scale: float
    yaw_deg: float
    depth_scale: float
    ground_contact: bool
    trace: TransformTrace
    warnings: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Trackers
# ---------------------------------------------------------------------------
class TrackerRole(str, Enum):
    HIP = "hip"
    LEFT_FOOT = "left_foot"
    RIGHT_FOOT = "right_foot"
    CHEST = "chest"
    LEFT_KNEE = "left_knee"
    RIGHT_KNEE = "right_knee"
    LEFT_ELBOW = "left_elbow"
    RIGHT_ELBOW = "right_elbow"

    @property
    def label(self) -> str:
        return {
            "hip": "Hip",
            "left_foot": "Left foot",
            "right_foot": "Right foot",
            "chest": "Chest",
            "left_knee": "Left knee",
            "right_knee": "Right knee",
            "left_elbow": "Left elbow",
            "right_elbow": "Right elbow",
        }[self.value]

    @property
    def experimental(self) -> bool:
        return self not in (TrackerRole.HIP, TrackerRole.LEFT_FOOT, TrackerRole.RIGHT_FOOT)


@dataclass
class TrackerSample:
    tracker_id: int
    role: TrackerRole
    position: np.ndarray  # (3,) metres, VRChat space
    rotation_matrix: np.ndarray  # (3,3) local -> world
    euler_deg: np.ndarray  # (3,) degrees, ZXY order
    confidence: float = 1.0
    rotation_confidence: float = 1.0
    timestamp: float = 0.0
    seq: int = -1
    stale: bool = False
    age_s: float = 0.0
    valid: bool = True
    note: str = ""
    # MediaPipe landmark used for the position (-1 for the hip midpoint).  Only
    # used by the preview overlay so swapped left/right labels stay correct.
    landmark_index: int = -1

    @property
    def label(self) -> str:
        return self.role.label

    def copy(self) -> "TrackerSample":
        return TrackerSample(
            tracker_id=self.tracker_id,
            role=self.role,
            position=np.array(self.position, dtype=float, copy=True),
            rotation_matrix=np.array(self.rotation_matrix, dtype=float, copy=True),
            euler_deg=np.array(self.euler_deg, dtype=float, copy=True),
            confidence=self.confidence,
            rotation_confidence=self.rotation_confidence,
            timestamp=self.timestamp,
            seq=self.seq,
            stale=self.stale,
            age_s=self.age_s,
            valid=self.valid,
            note=self.note,
            landmark_index=self.landmark_index,
        )


@dataclass
class TrackerSet:
    samples: dict[int, TrackerSample]
    timestamp: float
    hip_height: float
    ankle_ref: float = 0.0
    ground_contact: bool = False

    def valid_samples(self) -> list[TrackerSample]:
        return [s for s in self.samples.values() if s.valid]

    def by_role(self, role: TrackerRole) -> TrackerSample | None:
        for sample in self.samples.values():
            if sample.role == role:
                return sample
        return None

    @property
    def any_stale(self) -> bool:
        return any(s.stale for s in self.samples.values())

    @property
    def all_stale(self) -> bool:
        return bool(self.samples) and all(s.stale for s in self.samples.values())


@dataclass
class EngineResult:
    pose_frame: PoseFrame
    validation: ValidationResult
    body: BodyPose | None
    transformed: TransformedBody | None
    trackers: TrackerSet | None
    statuses: StatusReport
    timings: dict[str, float] = field(default_factory=dict)
    error: str | None = None


# ---------------------------------------------------------------------------
# Pipeline snapshot (UI read model)
# ---------------------------------------------------------------------------
@dataclass
class PipelineSnapshot:
    timestamp: float = 0.0
    seq: int = -1
    statuses: StatusReport = field(default_factory=StatusReport)
    camera: CameraStatus = field(default_factory=CameraStatus)
    pose_frame: PoseFrame | None = None
    preview_bgr: np.ndarray | None = None
    validation: ValidationResult | None = None
    body: BodyPose | None = None
    transformed: TransformedBody | None = None
    trackers: TrackerSet | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    pose_model: str = "not initialized"
    pose_delegate: str = "not initialized"
    osc: dict[str, Any] = field(default_factory=dict)
    calibration: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


def as_vec3(value: Any, default: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> np.ndarray:
    """Convert a JSON-ish value to a finite float64 3-vector."""
    try:
        arr = np.asarray(value, dtype=float).reshape(3)
    except (TypeError, ValueError):
        arr = np.asarray(default, dtype=float)
    if not np.all(np.isfinite(arr)):
        arr = np.asarray(default, dtype=float)
    return arr
