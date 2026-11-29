"""Settings tab: every persisted option, grouped and validated."""

from __future__ import annotations

import copy
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import AppConfig
from ..core.camera import CameraInfo
from ..core.pose_estimator import MODEL_FILES, available_models, resolve_model_path
from ..platform_support import available_backends, backend_label, default_backend, normalize_backend
from .theme import ACCENT, TEXT_DIM, WARN


def _spin(value: int, lo: int, hi: int, suffix: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setRange(lo, hi)
    box.setValue(int(value))
    if suffix:
        box.setSuffix(suffix)
    return box


def _dspin(value: float, lo: float, hi: float, step: float = 0.1, decimals: int = 3,
           suffix: str = "") -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(float(value))
    if suffix:
        box.setSuffix(suffix)
    return box


def _combo(items: list[tuple[str, str]], current: str) -> QComboBox:
    box = QComboBox()
    for value, label in items:
        box.addItem(label, value)
    index = box.findData(current)
    box.setCurrentIndex(max(0, index))
    return box


def _check(text: str, checked: bool) -> QCheckBox:
    box = QCheckBox(text)
    box.setChecked(bool(checked))
    return box


class OffsetRow(QWidget):
    def __init__(self, values: tuple[float, float, float], lo: float, hi: float,
                 step: float = 0.01, decimals: int = 3, suffix: str = " m") -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.x = _dspin(values[0], lo, hi, step, decimals, suffix)
        self.y = _dspin(values[1], lo, hi, step, decimals, suffix)
        self.z = _dspin(values[2], lo, hi, step, decimals, suffix)
        for box in (self.x, self.y, self.z):
            layout.addWidget(box)

    def values(self) -> tuple[float, float, float]:
        return (self.x.value(), self.y.value(), self.z.value())


class SettingsPanel(QWidget):
    applied = Signal(object)  # AppConfig
    enumerate_requested = Signal(str)
    message = Signal(str)

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = copy.deepcopy(config)
        self._w: dict[str, object] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        bar = QHBoxLayout()
        bar.setContentsMargins(2, 2, 2, 0)
        self._hint = QLabel(
            "Changes apply immediately after pressing Apply. Calibration overrides scale, yaw and floor values."
        )
        self._hint.setStyleSheet(f"color: {TEXT_DIM};")
        self._hint.setWordWrap(True)
        bar.addWidget(self._hint, 1)
        reset = QPushButton("Reset defaults")
        reset.clicked.connect(self._reset_defaults)
        bar.addWidget(reset)
        apply_button = QPushButton("Apply settings")
        apply_button.setObjectName("primary")
        apply_button.clicked.connect(self._apply)
        bar.addWidget(apply_button)
        outer.addLayout(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(2, 2, 2, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        grid.addWidget(self._build_camera(), 0, 0)
        grid.addWidget(self._build_pose(), 0, 1)
        grid.addWidget(self._build_transform(), 1, 0)
        grid.addWidget(self._build_trackers(), 1, 1)
        grid.addWidget(self._build_filters(), 2, 0)
        grid.addWidget(self._build_osc(), 2, 1)
        grid.setRowStretch(3, 1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        self.load_config(config)

    # ------------------------------------------------------------------
    # builders
    # ------------------------------------------------------------------
    def _build_camera(self) -> QGroupBox:
        box = QGroupBox("Camera")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._w["camera.index"] = _spin(0, 0, 8)
        form.addRow("Device index", self._w["camera.index"])

        self._w["camera.backend"] = _combo(
            [
                (
                    key,
                    f"{backend_label(key)} (recommended)"
                    if key == default_backend()
                    else backend_label(key),
                )
                for key in available_backends()
            ],
            default_backend(),
        )
        form.addRow("Backend", self._w["camera.backend"])

        self._w["camera.resolution"] = _combo(
            [("640x360", "640 x 360 (recommended)"), ("1280x720", "1280 x 720"),
             ("custom", "Custom")],
            "640x360",
        )
        self._w["camera.resolution"].currentIndexChanged.connect(self._resolution_changed)
        form.addRow("Resolution", self._w["camera.resolution"])

        size = QWidget()
        size_layout = QHBoxLayout(size)
        size_layout.setContentsMargins(0, 0, 0, 0)
        self._w["camera.width"] = _spin(640, 160, 3840, " px")
        self._w["camera.height"] = _spin(360, 120, 2160, " px")
        size_layout.addWidget(self._w["camera.width"])
        size_layout.addWidget(QLabel("x"))
        size_layout.addWidget(self._w["camera.height"])
        form.addRow("Size", size)

        self._w["camera.fps"] = _dspin(30.0, 1.0, 120.0, 1.0, 1, " fps")
        form.addRow("Frame rate", self._w["camera.fps"])
        self._w["camera.fourcc"] = _combo(
            [("MJPG", "MJPG (higher fps at 720p)"), ("YUY2", "YUY2 (raw)"), ("", "Driver default")],
            "MJPG",
        )
        form.addRow("Pixel format", self._w["camera.fourcc"])
        self._w["camera.auto_reconnect"] = _check("Reconnect automatically", True)
        form.addRow("", self._w["camera.auto_reconnect"])

        detect_row = QWidget()
        detect_layout = QHBoxLayout(detect_row)
        detect_layout.setContentsMargins(0, 0, 0, 0)
        self._w["camera.detected"] = QComboBox()
        self._w["camera.detected"].addItem("Press Scan to detect cameras", None)
        self._w["camera.detected"].currentIndexChanged.connect(self._detected_selected)
        scan = QPushButton("Scan")
        scan.clicked.connect(self._scan)
        detect_layout.addWidget(self._w["camera.detected"], 1)
        detect_layout.addWidget(scan)
        form.addRow("Detected", detect_row)

        self._w["camera.note"] = QLabel("")
        self._w["camera.note"].setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        self._w["camera.note"].setWordWrap(True)
        form.addRow("", self._w["camera.note"])
        return box

    def _build_pose(self) -> QGroupBox:
        box = QGroupBox("Pose estimation (MediaPipe)")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._w["pose.model"] = _combo(
            [("lite", "Lite (fastest, recommended)"), ("full", "Full"), ("heavy", "Heavy (slow)")],
            "lite",
        )
        self._w["pose.model"].currentIndexChanged.connect(self._update_pose_model_status)
        form.addRow("Model", self._w["pose.model"])
        self._w["pose.model_status"] = QLabel("")
        self._w["pose.model_status"].setWordWrap(True)
        self._w["pose.model_status"].setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("Model file", self._w["pose.model_status"])
        self._w["pose.delegate"] = _combo(
            [("cpu", "CPU (safe, recommended)"), ("gpu", "GPU (experimental)")], "cpu"
        )
        form.addRow("Delegate", self._w["pose.delegate"])
        self._w["pose.min_detection_confidence"] = _dspin(0.5, 0.0, 1.0, 0.05, 2)
        self._w["pose.min_presence_confidence"] = _dspin(0.5, 0.0, 1.0, 0.05, 2)
        self._w["pose.min_tracking_confidence"] = _dspin(0.5, 0.0, 1.0, 0.05, 2)
        form.addRow("Detection confidence", self._w["pose.min_detection_confidence"])
        form.addRow("Presence confidence", self._w["pose.min_presence_confidence"])
        form.addRow("Tracking confidence", self._w["pose.min_tracking_confidence"])
        note = QLabel(
            "The Lite model at 640x360 is the only configuration validated on the target "
            "hardware (i5-3570 / GTX 750 Ti). GPU delegate support varies by MediaPipe build; "
            "the app falls back to CPU automatically."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("", note)
        self._update_pose_model_availability()
        return box

    def _update_pose_model_availability(self) -> None:
        availability = available_models()
        model = self._w["pose.model"].model()
        if isinstance(model, QStandardItemModel):
            for index, key in enumerate(MODEL_FILES):
                item = model.item(index)
                if item is None:
                    continue
                base_label = {
                    "lite": "Lite (fastest, recommended)",
                    "full": "Full",
                    "heavy": "Heavy (slow)",
                }[key]
                item.setText(base_label if availability[key] else f"{base_label} (not installed)")
                item.setEnabled(availability[key])
        self._update_pose_model_status()

    def _update_pose_model_status(self, *_args) -> None:
        selected = self._w["pose.model"].currentData()
        path = resolve_model_path(str(selected or "lite"))
        available = path.is_file()
        self._w["pose.model_status"].setText(
            f"Available: {path.name}" if available else f"Missing: {path.name}"
        )
        color = TEXT_DIM if available else WARN
        self._w["pose.model_status"].setStyleSheet(f"color: {color}; font-size: 11px;")

    def _build_transform(self) -> QGroupBox:
        box = QGroupBox("Coordinates and scale")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        flips = QWidget()
        flips_layout = QHBoxLayout(flips)
        flips_layout.setContentsMargins(0, 0, 0, 0)
        self._w["transform.invert_x"] = _check("Invert X", False)
        self._w["transform.invert_y"] = _check("Invert Y", False)
        self._w["transform.invert_z"] = _check("Invert Z", False)
        for widget in ("transform.invert_x", "transform.invert_y", "transform.invert_z"):
            flips_layout.addWidget(self._w[widget])
        form.addRow("Axis inversion", flips)

        self._w["transform.mirror_horizontal"] = _check("Mirror horizontally (same as invert X)", False)
        form.addRow("", self._w["transform.mirror_horizontal"])
        self._w["transform.ground_contact"] = _check(
            "Derive hip height from the support foot (recommended)", True
        )
        form.addRow("", self._w["transform.ground_contact"])

        self._w["transform.yaw_deg"] = _dspin(0.0, -180.0, 180.0, 1.0, 1, " deg")
        form.addRow("Global yaw", self._w["transform.yaw_deg"])
        self._w["transform.scale"] = _dspin(1.0, 0.6, 1.8, 0.005, 3)
        form.addRow("Body scale", self._w["transform.scale"])
        self._w["transform.depth_scale"] = _dspin(1.0, 0.4, 2.5, 0.01, 3)
        form.addRow("Depth scale", self._w["transform.depth_scale"])
        self._w["transform.hip_height_m"] = _dspin(0.95, 0.3, 1.6, 0.005, 3, " m")
        form.addRow("Fixed hip height", self._w["transform.hip_height_m"])
        self._w["transform.ankle_ref_m"] = _dspin(0.07, 0.0, 0.30, 0.005, 3, " m")
        form.addRow("Ankle above floor", self._w["transform.ankle_ref_m"])
        self._w["transform.position_offset"] = OffsetRow((0.0, 0.0, 0.0), -3.0, 3.0)
        form.addRow("Position offset", self._w["transform.position_offset"])

        note = QLabel(
            "MediaPipe: +Y down, +Z away from camera. VRChat: +Y up, +Z forward. "
            "The default conversion is (-x, -y, -z). Calibration sets scale, yaw and floor values."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("", note)
        return box

    def _build_trackers(self) -> QGroupBox:
        box = QGroupBox("Trackers")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        mapping = QLabel("Fixed VRChat slots: hip 1 · feet 2/3 · chest 4 · knees 5/6 · elbows 7/8")
        mapping.setWordWrap(True)
        mapping.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("OSC ID mapping", mapping)

        sends = QWidget()
        sends_layout = QHBoxLayout(sends)
        sends_layout.setContentsMargins(0, 0, 0, 0)
        self._w["trackers.send_hip"] = _check("Hip", True)
        self._w["trackers.send_left_foot"] = _check("Left foot", True)
        self._w["trackers.send_right_foot"] = _check("Right foot", True)
        self._w["trackers.send_chest"] = _check("Chest", True)
        self._w["trackers.send_left_arm"] = _check("Left elbow", True)
        self._w["trackers.send_right_arm"] = _check("Right elbow", True)
        for key in (
            "trackers.send_hip",
            "trackers.send_left_foot",
            "trackers.send_right_foot",
            "trackers.send_chest",
            "trackers.send_left_arm",
            "trackers.send_right_arm",
        ):
            sends_layout.addWidget(self._w[key])
        form.addRow("Send", sends)

        self._w["trackers.enable_experimental"] = _check(
            "Enable optional chest and upper-arm slots", False
        )
        self._w["trackers.enable_experimental"].stateChanged.connect(
            self._update_experimental_controls
        )
        form.addRow("Optional VRChat trackers", self._w["trackers.enable_experimental"])
        optional_note = QLabel(
            "These monocular estimates can reduce IK quality; start with hip and feet if the avatar jitters."
        )
        optional_note.setWordWrap(True)
        optional_note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("", optional_note)

        self._w["trackers.swap_lr"] = _check("Swap left/right", False)
        form.addRow("", self._w["trackers.swap_lr"])

        self._w["trackers.hip_rotation_mode"] = _combo(
            [("level", "Level (yaw only, stable)"), ("pelvis", "Pelvis (follows torso)"),
             ("identity", "Identity (no rotation)")],
            "level",
        )
        form.addRow("Hip rotation", self._w["trackers.hip_rotation_mode"])
        self._w["trackers.foot_rotation_mode"] = _combo(
            [("level", "Level (yaw only, stable)"), ("toe_forward", "Toe forward (pitch, +-30 deg)"),
             ("identity", "Identity (no rotation)")],
            "level",
        )
        form.addRow("Foot rotation", self._w["trackers.foot_rotation_mode"])

        self._w["trackers.hip_offset"] = OffsetRow((0.0, 0.0, 0.0), -1.0, 1.0)
        form.addRow("Hip offset", self._w["trackers.hip_offset"])
        self._w["trackers.left_foot_offset"] = OffsetRow((0.0, 0.0, 0.0), -1.0, 1.0)
        form.addRow("Left foot offset", self._w["trackers.left_foot_offset"])
        self._w["trackers.right_foot_offset"] = OffsetRow((0.0, 0.0, 0.0), -1.0, 1.0)
        form.addRow("Right foot offset", self._w["trackers.right_foot_offset"])

        self._w["trackers.hip_rotation_offset"] = OffsetRow((0.0, 0.0, 0.0), -180.0, 180.0,
                                                            1.0, 1, " deg")
        form.addRow("Hip rotation trim", self._w["trackers.hip_rotation_offset"])
        self._w["trackers.foot_rotation_offset"] = OffsetRow((0.0, 0.0, 0.0), -180.0, 180.0,
                                                             1.0, 1, " deg")
        form.addRow("Foot rotation trim", self._w["trackers.foot_rotation_offset"])
        return box

    def _build_filters(self) -> QGroupBox:
        box = QGroupBox("Filtering and stale handling")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        for label, prefix in (
            ("Hip position", "hip_position"),
            ("Foot position", "foot_position"),
            ("Hip rotation", "hip_rotation"),
            ("Foot rotation", "foot_rotation"),
        ):
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            self._w[f"filters.{prefix}.min_cutoff"] = _dspin(1.0, 0.05, 30.0, 0.1, 2, " Hz")
            self._w[f"filters.{prefix}.beta"] = _dspin(0.05, 0.0, 5.0, 0.01, 3)
            layout.addWidget(QLabel("cutoff"))
            layout.addWidget(self._w[f"filters.{prefix}.min_cutoff"])
            layout.addWidget(QLabel("beta"))
            layout.addWidget(self._w[f"filters.{prefix}.beta"])
            form.addRow(label, row)

        self._w["filters.hold_s"] = _dspin(0.25, 0.0, 2.0, 0.05, 2, " s")
        form.addRow("Hold last pose", self._w["filters.hold_s"])
        self._w["filters.stale_s"] = _dspin(0.12, 0.0, 2.0, 0.01, 2, " s")
        form.addRow("Mark stale after", self._w["filters.stale_s"])
        self._w["filters.stop_send_s"] = _dspin(0.5, 0.0, 5.0, 0.05, 2, " s")
        form.addRow("Stop sending after", self._w["filters.stop_send_s"])
        self._w["filters.max_speed_mps"] = _dspin(6.0, 0.5, 30.0, 0.5, 1, " m/s")
        form.addRow("Max foot speed", self._w["filters.max_speed_mps"])
        self._w["filters.max_hip_speed_mps"] = _dspin(2.0, 0.2, 10.0, 0.1, 1, " m/s")
        form.addRow("Max hip speed", self._w["filters.max_hip_speed_mps"])

        note = QLabel(
            "One Euro filtering: lower cutoff = smoother but laggier, higher beta = less lag "
            "during fast motion. Jump rejection holds the last good value instead of snapping."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("", note)
        return box

    def _build_osc(self) -> QGroupBox:
        box = QGroupBox("VRChat OSC")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._w["osc.enabled"] = _check("Send OSC to VRChat", True)
        form.addRow("", self._w["osc.enabled"])
        self._w["osc.host"] = QLineEdit("127.0.0.1")
        form.addRow("Host", self._w["osc.host"])
        self._w["osc.port"] = _spin(9000, 1, 65535)
        form.addRow("Port", self._w["osc.port"])
        self._w["osc.rate_hz"] = _dspin(30.0, 1.0, 120.0, 1.0, 1, " Hz")
        form.addRow("Send rate", self._w["osc.rate_hz"])
        self._w["osc.stale_timeout_s"] = _dspin(0.5, 0.05, 5.0, 0.05, 2, " s")
        form.addRow("Stale timeout", self._w["osc.stale_timeout_s"])

        toggles = QWidget()
        toggles_layout = QHBoxLayout(toggles)
        toggles_layout.setContentsMargins(0, 0, 0, 0)
        self._w["osc.send_positions"] = _check("Positions", True)
        self._w["osc.send_rotations"] = _check("Rotations", True)
        self._w["osc.wrap_euler_360"] = _check("Euler 0..360", False)
        for key in ("osc.send_positions", "osc.send_rotations", "osc.wrap_euler_360"):
            toggles_layout.addWidget(self._w[key])
        form.addRow("Messages", toggles)

        self._w["osc.test_mode"] = _check("Synthetic test mode (sends fixed known values)", False)
        form.addRow("", self._w["osc.test_mode"])

        note = QLabel(
            "Addresses: /tracking/trackers/{1..8}/position and /rotation, three floats each. "
            "Positions in metres, rotations in degrees applied Z, X, Y. "
            "Enable OSC in VRChat's Action Menu (Options > OSC > Enabled)."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        form.addRow("", note)
        return box

    # ------------------------------------------------------------------
    # config <-> widgets
    # ------------------------------------------------------------------
    def load_config(self, config: AppConfig) -> None:
        self._config = copy.deepcopy(config)
        cam = config.camera
        self._set("camera.index", cam.index)
        self._set_combo("camera.backend", normalize_backend(cam.backend))
        self._set("camera.width", cam.width)
        self._set("camera.height", cam.height)
        self._set("camera.fps", cam.fps)
        self._set_combo("camera.fourcc", cam.fourcc)
        self._set("camera.auto_reconnect", cam.auto_reconnect)
        resolution = f"{cam.width}x{cam.height}"
        if resolution not in ("640x360", "1280x720"):
            resolution = "custom"
        self._set_combo("camera.resolution", resolution)
        self._resolution_changed()

        pose = config.pose
        self._set_combo("pose.model", pose.model)
        self._set_combo("pose.delegate", pose.delegate)
        self._set("pose.min_detection_confidence", pose.min_detection_confidence)
        self._set("pose.min_presence_confidence", pose.min_presence_confidence)
        self._set("pose.min_tracking_confidence", pose.min_tracking_confidence)

        tr = config.transform
        self._set("transform.invert_x", tr.invert_x)
        self._set("transform.invert_y", tr.invert_y)
        self._set("transform.invert_z", tr.invert_z)
        self._set("transform.mirror_horizontal", tr.mirror_horizontal)
        self._set("transform.ground_contact", tr.ground_contact)
        self._set("transform.yaw_deg", tr.yaw_deg)
        self._set("transform.scale", tr.scale)
        self._set("transform.depth_scale", tr.depth_scale)
        self._set("transform.hip_height_m", tr.hip_height_m)
        self._set("transform.ankle_ref_m", tr.ankle_ref_m)
        self._set("transform.position_offset", tr.position_offset)

        tk = config.trackers
        self._set("trackers.send_hip", tk.send_hip)
        self._set("trackers.send_left_foot", tk.send_left_foot)
        self._set("trackers.send_right_foot", tk.send_right_foot)
        self._set("trackers.send_chest", tk.send_chest)
        self._set("trackers.send_left_arm", tk.send_left_arm)
        self._set("trackers.send_right_arm", tk.send_right_arm)
        self._set("trackers.enable_experimental", tk.enable_experimental)
        self._update_experimental_controls()
        self._set("trackers.swap_lr", tk.swap_lr)
        self._set("trackers.hip_rotation_mode", tk.hip_rotation_mode)
        self._set("trackers.foot_rotation_mode", tk.foot_rotation_mode)
        self._set("trackers.hip_offset", tk.hip_offset)
        self._set("trackers.left_foot_offset", tk.left_foot_offset)
        self._set("trackers.right_foot_offset", tk.right_foot_offset)
        self._set("trackers.hip_rotation_offset", tk.hip_rotation_offset)
        self._set("trackers.foot_rotation_offset", tk.foot_rotation_offset)

        fl = config.filters
        for prefix in ("hip_position", "foot_position", "hip_rotation", "foot_rotation"):
            params = getattr(fl, prefix)
            self._set(f"filters.{prefix}.min_cutoff", params.min_cutoff)
            self._set(f"filters.{prefix}.beta", params.beta)
        self._set("filters.hold_s", fl.hold_s)
        self._set("filters.stale_s", fl.stale_s)
        self._set("filters.stop_send_s", fl.stop_send_s)
        self._set("filters.max_speed_mps", fl.max_speed_mps)
        self._set("filters.max_hip_speed_mps", fl.max_hip_speed_mps)

        osc = config.osc
        self._set("osc.enabled", osc.enabled)
        self._w["osc.host"].setText(osc.host)
        self._set("osc.port", osc.port)
        self._set("osc.rate_hz", osc.rate_hz)
        self._set("osc.stale_timeout_s", osc.stale_timeout_s)
        self._set("osc.send_positions", osc.send_positions)
        self._set("osc.send_rotations", osc.send_rotations)
        self._set("osc.wrap_euler_360", osc.wrap_euler_360)
        self._set("osc.test_mode", osc.test_mode)

    def build_config(self) -> AppConfig:
        config = copy.deepcopy(self._config)
        cam = config.camera
        cam.index = self._get("camera.index")
        cam.backend = self._get_combo("camera.backend")
        cam.width = self._get("camera.width")
        cam.height = self._get("camera.height")
        cam.fps = self._get("camera.fps")
        cam.fourcc = self._get_combo("camera.fourcc")
        cam.auto_reconnect = self._get("camera.auto_reconnect")

        pose = config.pose
        pose.model = self._get_combo("pose.model")
        pose.delegate = self._get_combo("pose.delegate")
        pose.min_detection_confidence = self._get("pose.min_detection_confidence")
        pose.min_presence_confidence = self._get("pose.min_presence_confidence")
        pose.min_tracking_confidence = self._get("pose.min_tracking_confidence")

        config.transform = replace(
            config.transform,
            invert_x=self._get("transform.invert_x"),
            invert_y=self._get("transform.invert_y"),
            invert_z=self._get("transform.invert_z"),
            mirror_horizontal=self._get("transform.mirror_horizontal"),
            ground_contact=self._get("transform.ground_contact"),
            yaw_deg=self._get("transform.yaw_deg"),
            scale=self._get("transform.scale"),
            depth_scale=self._get("transform.depth_scale"),
            hip_height_m=self._get("transform.hip_height_m"),
            ankle_ref_m=self._get("transform.ankle_ref_m"),
            position_offset=self._get("transform.position_offset"),
        )

        config.trackers = replace(
            config.trackers,
            send_hip=self._get("trackers.send_hip"),
            send_left_foot=self._get("trackers.send_left_foot"),
            send_right_foot=self._get("trackers.send_right_foot"),
            send_chest=self._get("trackers.send_chest"),
            send_left_arm=self._get("trackers.send_left_arm"),
            send_right_arm=self._get("trackers.send_right_arm"),
            enable_experimental=self._get("trackers.enable_experimental"),
            swap_lr=self._get("trackers.swap_lr"),
            hip_rotation_mode=self._get_combo("trackers.hip_rotation_mode"),
            foot_rotation_mode=self._get_combo("trackers.foot_rotation_mode"),
            hip_offset=self._get("trackers.hip_offset"),
            left_foot_offset=self._get("trackers.left_foot_offset"),
            right_foot_offset=self._get("trackers.right_foot_offset"),
            hip_rotation_offset=self._get("trackers.hip_rotation_offset"),
            foot_rotation_offset=self._get("trackers.foot_rotation_offset"),
        )

        fl = config.filters
        config.filters = replace(
            fl,
            hip_position=replace(
                fl.hip_position,
                min_cutoff=self._get("filters.hip_position.min_cutoff"),
                beta=self._get("filters.hip_position.beta"),
            ),
            foot_position=replace(
                fl.foot_position,
                min_cutoff=self._get("filters.foot_position.min_cutoff"),
                beta=self._get("filters.foot_position.beta"),
            ),
            hip_rotation=replace(
                fl.hip_rotation,
                min_cutoff=self._get("filters.hip_rotation.min_cutoff"),
                beta=self._get("filters.hip_rotation.beta"),
            ),
            foot_rotation=replace(
                fl.foot_rotation,
                min_cutoff=self._get("filters.foot_rotation.min_cutoff"),
                beta=self._get("filters.foot_rotation.beta"),
            ),
            hold_s=self._get("filters.hold_s"),
            stale_s=self._get("filters.stale_s"),
            stop_send_s=self._get("filters.stop_send_s"),
            max_speed_mps=self._get("filters.max_speed_mps"),
            max_hip_speed_mps=self._get("filters.max_hip_speed_mps"),
        )

        osc = config.osc
        osc.enabled = self._get("osc.enabled")
        osc.host = self._w["osc.host"].text().strip() or "127.0.0.1"
        osc.port = self._get("osc.port")
        osc.rate_hz = self._get("osc.rate_hz")
        osc.stale_timeout_s = self._get("osc.stale_timeout_s")
        osc.send_positions = self._get("osc.send_positions")
        osc.send_rotations = self._get("osc.send_rotations")
        osc.wrap_euler_360 = self._get("osc.wrap_euler_360")
        osc.test_mode = self._get("osc.test_mode")

        config.validate()
        return config

    # ------------------------------------------------------------------
    def _get(self, key: str):
        widget = self._w[key]
        if isinstance(widget, OffsetRow):
            return widget.values()
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, (QSpinBox,)):
            return int(widget.value())
        if isinstance(widget, QDoubleSpinBox):
            return float(widget.value())
        if isinstance(widget, QComboBox):
            return widget.currentData()
        return widget

    def _set(self, key: str, value) -> None:
        widget = self._w[key]
        if isinstance(widget, OffsetRow):
            widget.x.setValue(float(value[0]))
            widget.y.setValue(float(value[1]))
            widget.z.setValue(float(value[2]))
        elif isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
        elif isinstance(widget, QSpinBox):
            widget.setValue(int(value))
        elif isinstance(widget, QDoubleSpinBox):
            widget.setValue(float(value))
        elif isinstance(widget, QComboBox):
            index = widget.findData(value)
            widget.setCurrentIndex(max(0, index))

    def _get_combo(self, key: str) -> str:
        return str(self._w[key].currentData())

    def _set_combo(self, key: str, value: str) -> None:
        widget = self._w[key]
        index = widget.findData(value)
        if index >= 0:
            widget.setCurrentIndex(index)

    # ------------------------------------------------------------------
    def _resolution_changed(self) -> None:
        choice = self._get_combo("camera.resolution")
        custom = choice == "custom"
        self._w["camera.width"].setEnabled(custom)
        self._w["camera.height"].setEnabled(custom)
        if not custom and "x" in choice:
            width, height = choice.split("x")
            self._w["camera.width"].setValue(int(width))
            self._w["camera.height"].setValue(int(height))

    def _update_experimental_controls(self, *_args) -> None:
        enabled = self._get("trackers.enable_experimental")
        for key in ("trackers.send_chest", "trackers.send_left_arm", "trackers.send_right_arm"):
            self._w[key].setEnabled(enabled)

    def _scan(self) -> None:
        self._w["camera.note"].setText("Scanning camera indices 0-8 ...")
        self.enumerate_requested.emit(self._get_combo("camera.backend"))

    def set_camera_list(self, cameras: list[CameraInfo]) -> None:
        combo = self._w["camera.detected"]
        combo.blockSignals(True)
        combo.clear()
        if not cameras:
            combo.addItem("No cameras found", None)
            self._w["camera.note"].setText(
                "No camera responded. Check the USB connection, close other apps using the camera, "
                "and try the other backend."
            )
        else:
            errors = [camera.error for camera in cameras if camera.error]
            for info in cameras:
                if info.available:
                    combo.addItem(info.display_name, info.index)
                elif info.busy:
                    combo.addItem(f"{info.name} (in use by this app)", None)
            if not any(camera.available for camera in cameras) and errors:
                message = "; ".join(dict.fromkeys(errors))
                combo.addItem(message, None)
                self._w["camera.note"].setText(message)
        combo.blockSignals(False)
        available = [c for c in cameras if c.available]
        if available:
            first = available[0]
            self._w["camera.note"].setText(
                f"{len(available)} camera(s) detected. Actual reported size: "
                f"{first.width}x{first.height} @ {first.fps:.0f} fps."
            )

    def _detected_selected(self, index: int) -> None:
        combo = self._w["camera.detected"]
        data = combo.itemData(index)
        if data is None:
            return
        self._w["camera.index"].setValue(int(data))

    def _apply(self) -> None:
        try:
            config = self.build_config()
        except Exception as exc:  # pragma: no cover - defensive
            self.message.emit(f"Invalid settings: {exc}")
            return
        self._config = config
        self._hint.setText("Settings applied.")
        self._hint.setStyleSheet(f"color: {ACCENT};")
        self.applied.emit(config)

    def _reset_defaults(self) -> None:
        calibration_path = self._config.calibration_path
        defaults = AppConfig()
        defaults.calibration_path = calibration_path
        self.load_config(defaults)
        self._hint.setText("Defaults loaded. Press Apply to use them.")
        self._hint.setStyleSheet(f"color: {WARN};")
