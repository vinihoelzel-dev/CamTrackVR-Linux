"""Configuration schema, defaults, validation and persistence.

The bundled ``config/default.json`` is the human readable reference; the user's
settings live in ``%LOCALAPPDATA%/CamTrackVR/settings.json``.  Loading deep-merges
the user file over the bundled defaults, so partial files are safe.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

from .core.camera import CameraConfig
from .core.coordinate_transform import TransformSettings
from .core.filtering import FilterParams, FilterSettings
from .core.pose_estimator import PoseEstimatorConfig
from .core.tracker_generator import TrackerConfig
from .osc.osc_client import OscSettings
from .paths import bundled_config_path, calibration_path, settings_path
from .platform_support import default_backend, normalize_backend

log = logging.getLogger(__name__)

CAMERA_BACKENDS = ("dshow", "msmf", "v4l2", "any")
POSE_MODELS = ("lite", "full", "heavy")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def _num(data: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(data.get(key, default))
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return _clamp(value, lo, hi)


def _int(data: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(data.get(key, default))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


def _bool(data: dict, key: str, default: bool) -> bool:
    value = data.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _choice(data: dict, key: str, default: str, allowed: tuple[str, ...]) -> str:
    value = str(data.get(key, default)).strip().lower()
    return value if value in allowed else default


def _offset(data: dict, key: str, default: tuple[float, float, float]) -> tuple[float, float, float]:
    raw = data.get(key, list(default))
    try:
        values = [float(v) for v in raw]
    except (TypeError, ValueError):
        return default
    if len(values) != 3 or not all(math.isfinite(v) for v in values):
        return default
    return (values[0], values[1], values[2])


@dataclass
class UiConfig:
    preview_max_fps: float = 30.0
    show_skeleton: bool = True
    show_landmark_labels: bool = False
    show_floor: bool = True
    show_skeleton_3d: bool = True
    window_width: int = 1520
    window_height: int = 950
    theme: str = "dark"
    last_tab: int = 0

    @classmethod
    def from_dict(cls, data: dict) -> "UiConfig":
        return cls(
            preview_max_fps=_num(data, "preview_max_fps", 30.0, 1.0, 60.0),
            show_skeleton=_bool(data, "show_skeleton", True),
            show_landmark_labels=_bool(data, "show_landmark_labels", False),
            show_floor=_bool(data, "show_floor", True),
            show_skeleton_3d=_bool(data, "show_skeleton_3d", True),
            window_width=_int(data, "window_width", 1520, 900, 3840),
            window_height=_int(data, "window_height", 950, 600, 2160),
            theme=_choice(data, "theme", "dark", ("dark", "light")),
            last_tab=_int(data, "last_tab", 0, 0, 5),
        )


@dataclass
class LoggingConfig:
    level: str = "INFO"
    max_bytes: int = 2_000_000
    backups: int = 3
    console: bool = True

    @classmethod
    def from_dict(cls, data: dict) -> "LoggingConfig":
        return cls(
            level=_choice(data, "level", "INFO", LOG_LEVELS),
            max_bytes=_int(data, "max_bytes", 2_000_000, 100_000, 50_000_000),
            backups=_int(data, "backups", 3, 1, 10),
            console=_bool(data, "console", True),
        )


@dataclass
class AppConfig:
    camera: CameraConfig = field(default_factory=CameraConfig)
    pose: PoseEstimatorConfig = field(default_factory=PoseEstimatorConfig)
    transform: TransformSettings = field(default_factory=TransformSettings)
    trackers: TrackerConfig = field(default_factory=TrackerConfig)
    filters: FilterSettings = field(default_factory=FilterSettings)
    osc: OscSettings = field(default_factory=OscSettings)
    ui: UiConfig = field(default_factory=UiConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    calibration_path: str = ""

    # -- serialisation ------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "camera": asdict(self.camera),
            "pose": asdict(self.pose),
            "transform": asdict(self.transform),
            "trackers": asdict(self.trackers),
            "filters": asdict(self.filters),
            "osc": asdict(self.osc),
            "ui": asdict(self.ui),
            "logging": asdict(self.logging),
            "calibration_path": self.calibration_path,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "AppConfig":
        data = data or {}
        config = cls()
        config.camera = _camera_from_dict(data.get("camera") or {})
        config.pose = _pose_from_dict(data.get("pose") or {})
        config.transform = _transform_from_dict(data.get("transform") or {})
        config.trackers = _trackers_from_dict(data.get("trackers") or {})
        config.filters = _filters_from_dict(data.get("filters") or {})
        config.osc = _osc_from_dict(data.get("osc") or {})
        config.ui = UiConfig.from_dict(data.get("ui") or {})
        config.logging = LoggingConfig.from_dict(data.get("logging") or {})
        config.calibration_path = str(data.get("calibration_path") or "")
        config.validate()
        return config

    def validate(self) -> None:
        self.camera.index = max(0, int(self.camera.index))
        self.camera.width = max(160, min(3840, int(self.camera.width)))
        self.camera.height = max(120, min(2160, int(self.camera.height)))
        self.camera.fps = _clamp(float(self.camera.fps), 1.0, 120.0)
        self.camera.backend = normalize_backend(
            _choice({"v": self.camera.backend}, "v", default_backend(), CAMERA_BACKENDS)
        )
        self.camera.reconnect_interval_s = _clamp(float(self.camera.reconnect_interval_s), 0.25, 30.0)
        self.camera.max_read_failures = max(3, int(self.camera.max_read_failures))
        self.camera.fourcc = str(self.camera.fourcc or "")[:4]

        self.pose.model = _choice({"v": self.pose.model}, "v", "lite", POSE_MODELS)
        self.pose.delegate = _choice({"v": self.pose.delegate}, "v", "cpu", ("cpu", "gpu"))
        self.pose.num_poses = max(1, int(self.pose.num_poses))
        for name in (
            "min_detection_confidence",
            "min_presence_confidence",
            "min_tracking_confidence",
        ):
            setattr(self.pose, name, _clamp(float(getattr(self.pose, name)), 0.0, 1.0))

        from dataclasses import replace

        self.transform = replace(
            self.transform,
            scale=_clamp(float(self.transform.scale), 0.6, 1.8),
            depth_scale=_clamp(float(self.transform.depth_scale), 0.4, 2.5),
            yaw_deg=float(self.transform.yaw_deg % 360.0),
            hip_height_m=_clamp(float(self.transform.hip_height_m), 0.3, 1.6),
            ankle_ref_m=_clamp(float(self.transform.ankle_ref_m), 0.0, 0.30),
            position_offset=tuple(
                _clamp(float(v), -5.0, 5.0) for v in self.transform.position_offset
            ),
            hip_height_min=_clamp(float(self.transform.hip_height_min), 0.05, 1.0),
            hip_height_max=_clamp(float(self.transform.hip_height_max), 1.0, 2.5),
        )

        tracker_values = {
            role: max(1, min(8, int(getattr(self.trackers, role))))
            for role in (
                "hip_id", "left_foot_id", "right_foot_id", "chest_id",
                "left_knee_id", "right_knee_id", "left_elbow_id", "right_elbow_id",
            )
        }
        vrchat_tracker_ids = {
            "hip_id": 1,
            "left_foot_id": 2,
            "right_foot_id": 3,
            "chest_id": 4,
            "left_knee_id": 5,
            "right_knee_id": 6,
            "left_elbow_id": 7,
            "right_elbow_id": 8,
        }
        if any(tracker_values[key] != value for key, value in vrchat_tracker_ids.items()):
            log.warning("event=config_vrchat_tracker_ids_reset mapping=1..8")
        tracker_values.update(vrchat_tracker_ids)
        tracker_values.update({
            key: tuple(_clamp(float(v), -2.0, 2.0) for v in getattr(self.trackers, key))
            for key in ("hip_offset", "left_foot_offset", "right_foot_offset")
        })
        tracker_values.update({
            "hip_rotation_mode": _choice(
                {"v": self.trackers.hip_rotation_mode}, "v", "level", ("level", "pelvis", "identity")
            ),
            "foot_rotation_mode": _choice(
                {"v": self.trackers.foot_rotation_mode}, "v", "level",
                ("level", "toe_forward", "identity"),
            ),
        })
        tracker_values.update({
            key: tuple(_clamp(float(v), -180.0, 180.0) for v in getattr(self.trackers, key))
            for key in ("hip_rotation_offset", "foot_rotation_offset")
        })
        self.trackers = replace(
            self.trackers,
            **tracker_values,
            min_foot_confidence=_clamp(float(self.trackers.min_foot_confidence), 0.0, 1.0),
            min_foot_length=_clamp(float(self.trackers.min_foot_length), 0.005, 0.3),
            max_hip_to_ankle=_clamp(float(self.trackers.max_hip_to_ankle), 0.5, 3.0),
        )

        f = self.filters
        from dataclasses import replace
        hold_s = _clamp(float(f.hold_s), 0.0, 2.0)

        def params(name: str) -> FilterParams:
            value = getattr(f, name)
            return FilterParams(
                min_cutoff=_clamp(float(value.min_cutoff), 0.05, 30.0),
                beta=_clamp(float(value.beta), 0.0, 5.0),
                d_cutoff=_clamp(float(value.d_cutoff), 0.05, 30.0),
            )

        self.filters = replace(
            f,
            hip_position=params("hip_position"),
            foot_position=params("foot_position"),
            hip_rotation=params("hip_rotation"),
            foot_rotation=params("foot_rotation"),
            hold_s=hold_s,
            stale_s=_clamp(float(f.stale_s), 0.0, hold_s),
            stop_send_s=_clamp(float(f.stop_send_s), hold_s, 5.0),
            max_speed_mps=_clamp(float(f.max_speed_mps), 0.5, 30.0),
            max_hip_speed_mps=_clamp(float(f.max_hip_speed_mps), 0.2, 10.0),
            min_confidence=_clamp(float(f.min_confidence), 0.0, 1.0),
        )

        self.osc.validate()
        if self.osc.rate_hz > 90:
            log.warning("event=config_high_osc_rate rate=%.1f", self.osc.rate_hz)


# ---------------------------------------------------------------------------
# Section parsers
# ---------------------------------------------------------------------------
def _camera_from_dict(data: dict) -> CameraConfig:
    return CameraConfig(
        index=_int(data, "index", 0, 0, 32),
        backend=normalize_backend(_choice(data, "backend", default_backend(), CAMERA_BACKENDS)),
        width=_int(data, "width", 640, 160, 3840),
        height=_int(data, "height", 360, 120, 2160),
        fps=_num(data, "fps", 30.0, 1.0, 120.0),
        fourcc=str(data.get("fourcc", "MJPG"))[:4],
        buffer_size=_int(data, "buffer_size", 1, 1, 8),
        auto_reconnect=_bool(data, "auto_reconnect", True),
        reconnect_interval_s=_num(data, "reconnect_interval_s", 2.0, 0.25, 30.0),
        max_read_failures=_int(data, "max_read_failures", 15, 3, 100),
        warmup_frames=_int(data, "warmup_frames", 4, 1, 30),
    )


def _pose_from_dict(data: dict) -> PoseEstimatorConfig:
    return PoseEstimatorConfig(
        model=_choice(data, "model", "lite", POSE_MODELS),
        model_path=str(data.get("model_path", "") or ""),
        delegate=_choice(data, "delegate", "cpu", ("cpu", "gpu")),
        min_detection_confidence=_num(data, "min_detection_confidence", 0.5, 0.0, 1.0),
        min_presence_confidence=_num(data, "min_presence_confidence", 0.5, 0.0, 1.0),
        min_tracking_confidence=_num(data, "min_tracking_confidence", 0.5, 0.0, 1.0),
        num_poses=_int(data, "num_poses", 1, 1, 1),
    )


def _transform_from_dict(data: dict) -> TransformSettings:
    return TransformSettings(
        invert_x=_bool(data, "invert_x", False),
        invert_y=_bool(data, "invert_y", False),
        invert_z=_bool(data, "invert_z", False),
        mirror_horizontal=_bool(data, "mirror_horizontal", False),
        yaw_deg=_num(data, "yaw_deg", 0.0, -360.0, 360.0),
        scale=_num(data, "scale", 1.0, 0.6, 1.8),
        depth_scale=_num(data, "depth_scale", 1.0, 0.4, 2.5),
        hip_height_m=_num(data, "hip_height_m", 0.95, 0.3, 1.6),
        ankle_ref_m=_num(data, "ankle_ref_m", 0.07, 0.0, 0.30),
        position_offset=_offset(data, "position_offset", (0.0, 0.0, 0.0)),
        ground_contact=_bool(data, "ground_contact", True),
        hip_height_min=_num(data, "hip_height_min", 0.05, 0.05, 1.0),
        hip_height_max=_num(data, "hip_height_max", 2.10, 1.0, 2.5),
    )


def _trackers_from_dict(data: dict) -> TrackerConfig:
    return TrackerConfig(
        hip_id=_int(data, "hip_id", 1, 1, 8),
        left_foot_id=_int(data, "left_foot_id", 2, 1, 8),
        right_foot_id=_int(data, "right_foot_id", 3, 1, 8),
        send_hip=_bool(data, "send_hip", True),
        send_left_foot=_bool(data, "send_left_foot", True),
        send_right_foot=_bool(data, "send_right_foot", True),
        send_chest=_bool(data, "send_chest", True),
        send_left_arm=_bool(data, "send_left_arm", True),
        send_right_arm=_bool(data, "send_right_arm", True),
        swap_lr=_bool(data, "swap_lr", False),
        hip_offset=_offset(data, "hip_offset", (0.0, 0.0, 0.0)),
        left_foot_offset=_offset(data, "left_foot_offset", (0.0, 0.0, 0.0)),
        right_foot_offset=_offset(data, "right_foot_offset", (0.0, 0.0, 0.0)),
        hip_rotation_mode=_choice(
            data, "hip_rotation_mode", "level", ("level", "pelvis", "identity")
        ),
        foot_rotation_mode=_choice(
            data, "foot_rotation_mode", "level", ("level", "toe_forward", "identity")
        ),
        hip_rotation_offset=_offset(data, "hip_rotation_offset", (0.0, 0.0, 0.0)),
        foot_rotation_offset=_offset(data, "foot_rotation_offset", (0.0, 0.0, 0.0)),
        min_foot_confidence=_num(data, "min_foot_confidence", 0.35, 0.0, 1.0),
        min_foot_length=_num(data, "min_foot_length", 0.04, 0.005, 0.3),
        max_hip_to_ankle=_num(data, "max_hip_to_ankle", 1.6, 0.5, 3.0),
        enable_experimental=_bool(data, "enable_experimental", False),
        chest_id=_int(data, "chest_id", 4, 1, 8),
        left_knee_id=_int(data, "left_knee_id", 5, 1, 8),
        right_knee_id=_int(data, "right_knee_id", 6, 1, 8),
        left_elbow_id=_int(data, "left_elbow_id", 7, 1, 8),
        right_elbow_id=_int(data, "right_elbow_id", 8, 1, 8),
    )


def _filter_params(data: dict, defaults: FilterParams) -> FilterParams:
    return FilterParams(
        min_cutoff=_num(data, "min_cutoff", defaults.min_cutoff, 0.05, 30.0),
        beta=_num(data, "beta", defaults.beta, 0.0, 5.0),
        d_cutoff=_num(data, "d_cutoff", defaults.d_cutoff, 0.05, 30.0),
    )


def _filters_from_dict(data: dict) -> FilterSettings:
    defaults = FilterSettings()
    return FilterSettings(
        hip_position=_filter_params(data.get("hip_position") or {}, defaults.hip_position),
        foot_position=_filter_params(data.get("foot_position") or {}, defaults.foot_position),
        hip_rotation=_filter_params(data.get("hip_rotation") or {}, defaults.hip_rotation),
        foot_rotation=_filter_params(data.get("foot_rotation") or {}, defaults.foot_rotation),
        hold_s=_num(data, "hold_s", 0.25, 0.0, 2.0),
        stale_s=_num(data, "stale_s", 0.12, 0.0, 2.0),
        stop_send_s=_num(data, "stop_send_s", 0.50, 0.0, 5.0),
        max_speed_mps=_num(data, "max_speed_mps", 6.0, 0.5, 30.0),
        max_hip_speed_mps=_num(data, "max_hip_speed_mps", 2.0, 0.2, 10.0),
        min_confidence=_num(data, "min_confidence", 0.4, 0.0, 1.0),
        freq=_num(data, "freq", 30.0, 1.0, 120.0),
    )


def _osc_from_dict(data: dict) -> OscSettings:
    settings = OscSettings(
        enabled=_bool(data, "enabled", True),
        host=str(data.get("host", "127.0.0.1") or "127.0.0.1"),
        port=_int(data, "port", 9000, 1, 65535),
        rate_hz=_num(data, "rate_hz", 30.0, 1.0, 120.0),
        send_positions=_bool(data, "send_positions", True),
        send_rotations=_bool(data, "send_rotations", True),
        stale_timeout_s=_num(data, "stale_timeout_s", 0.5, 0.05, 5.0),
        test_mode=_bool(data, "test_mode", False),
        wrap_euler_360=_bool(data, "wrap_euler_360", False),
    )
    settings.validate()
    return settings


# ---------------------------------------------------------------------------
# File IO
# ---------------------------------------------------------------------------
def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _read_json(path: Path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("event=config_read_failed path=%s error=%s", path, exc)
        return {}


def load_config(
    settings_file: str | Path | None = None,
    defaults_file: str | Path | None = None,
) -> AppConfig:
    base = _read_json(Path(defaults_file) if defaults_file else bundled_config_path())
    user_path = Path(settings_file) if settings_file else settings_path()
    if user_path.exists():
        base = deep_merge(base, _read_json(user_path))
    config = AppConfig.from_dict(base)
    if not config.calibration_path:
        config.calibration_path = str(calibration_path())
    return config


def save_config(config: AppConfig, path: str | Path | None = None) -> Path:
    target = Path(path) if path else settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = config.to_dict()
    fd, tmp_name = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return target


def default_config_dict() -> dict:
    return AppConfig().to_dict()
