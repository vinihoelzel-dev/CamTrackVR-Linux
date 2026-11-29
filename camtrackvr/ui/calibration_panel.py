"""Six-stage calibration wizard.

The wizard is intentionally explicit: every stage shows the measurement it made
and the value it is about to apply.  It never silently changes the coordinate
system; the user can always see (and override) yaw, scale and floor values.

Stages: camera -> neutral pose -> orientation -> body scale -> floor -> finish.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import types as T
from ..core.calibration import (
    ANKLE_JOINT_HEIGHT_M,
    CalibrationProfile,
    CalibrationSession,
    FloorAnalysis,
    MotionCheck,
    OrientationAnalysis,
    ScaleAnalysis,
    camera_checks,
)
from ..core.coordinate_transform import TransformSettings
from ..core.tracking_pipeline import TrackingPipeline
from .theme import ACCENT, ERROR, OK, TEXT, TEXT_DIM, WARN
from .widgets import CheckTable, KeyValueGrid

STAGES = (
    "1. Camera setup",
    "2. Neutral pose",
    "3. Orientation",
    "4. Body scale",
    "5. Floor and feet",
    "6. Finish",
)


def _label(text: str = "", color: str = TEXT_DIM, size: int = 11, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    label.setStyleSheet(f"color: {color}; font-size: {size}px;")
    return label


class CalibrationPanel(QWidget):
    profile_applied = Signal(object, bool)  # CalibrationProfile, ready
    message = Signal(str)

    def __init__(
        self,
        session: CalibrationSession,
        pipeline: TrackingPipeline,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.pipeline = pipeline
        self._snapshot: T.PipelineSnapshot | None = None
        self._profile: CalibrationProfile | None = session.profile if session.profile.completed else None
        self._motion_side: str | None = None
        self._motion_count = 0
        self._camera_check_rows: list = []
        self._camera_ok = False
        self._swap = bool(session.profile.swap_lr) if session.profile else False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.stage_list = QListWidget()
        self.stage_list.addItems(STAGES)
        self.stage_list.setFixedWidth(210)
        self.stage_list.currentRowChanged.connect(self._stage_changed)
        left.addWidget(self.stage_list)
        self.live_status = _label("Waiting for the tracking pipeline...", TEXT_DIM, 10)
        left.addWidget(self.live_status)
        left.addStretch(1)
        outer.addLayout(left)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_camera_page())
        self.stack.addWidget(self._build_neutral_page())
        self.stack.addWidget(self._build_orientation_page())
        self.stack.addWidget(self._build_scale_page())
        self.stack.addWidget(self._build_floor_page())
        self.stack.addWidget(self._build_finish_page())
        right.addWidget(self.stack, 1)

        nav = QHBoxLayout()
        self.back_button = QPushButton("Back")
        self.back_button.clicked.connect(lambda: self._go(-1))
        self.next_button = QPushButton("Next")
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(lambda: self._go(1))
        nav.addWidget(self.back_button)
        nav.addStretch(1)
        nav.addWidget(self.next_button)
        right.addLayout(nav)
        outer.addLayout(right, 1)

        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(1000)
        self._motion_timer.timeout.connect(self._motion_tick)

        self.stage_list.setCurrentRow(0)
        self._update_stage_list()
        self._update_nav()

    # ==================================================================
    # pages
    # ==================================================================
    def _build_camera_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Position the camera and your body")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "Place the camera at roughly waist height, 2-3 m away, pointing straight at you "
                "(not tilted). Stand with your whole body - head to feet - inside the frame, "
                "with a little margin. Face the camera for the first calibration.",
                TEXT_DIM,
                12,
            )
        )

        box = QGroupBox("Live checks")
        box_layout = QVBoxLayout(box)
        self.camera_checks = CheckTable()
        self.camera_checks.setMinimumHeight(190)
        box_layout.addWidget(self.camera_checks)
        layout.addWidget(box)

        self.camera_detail = _label("", TEXT_DIM, 10)
        layout.addWidget(self.camera_detail)
        layout.addStretch(1)
        return page

    def _build_neutral_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Capture a neutral pose")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "Stand relaxed, feet about shoulder width apart, arms slightly away from your "
                "body, looking straight ahead. Press capture and hold still for 3 seconds. "
                "This pose is used for scale, floor height and the left/right check.",
                TEXT_DIM,
                12,
            )
        )

        self.neutral_button = QPushButton("Capture 3 s neutral pose")
        self.neutral_button.setObjectName("primary")
        self.neutral_button.clicked.connect(self._capture_neutral)
        layout.addWidget(self.neutral_button)

        box = QGroupBox("Measurement")
        form = QFormLayout(box)
        self.neutral_grid = KeyValueGrid()
        for key, label in (
            ("frames", "Frames used"),
            ("stability", "Stability"),
            ("hip_width", "Hip width"),
            ("leg", "Leg length"),
            ("stature", "Estimated stature"),
        ):
            self.neutral_grid.add(key, label)
        form.addRow(self.neutral_grid)
        layout.addWidget(box)
        self.neutral_note = _label("", TEXT_DIM, 10)
        layout.addWidget(self.neutral_note)
        layout.addStretch(1)
        return page

    def _build_orientation_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Confirm orientation and left/right")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "First analyse the neutral pose. Then perform two short movement checks: "
                "lift your left foot, then your right foot. This catches a mirrored camera, "
                "which is the most common reason an avatar's legs move backwards.",
                TEXT_DIM,
                12,
            )
        )

        analyse = QPushButton("Analyse orientation")
        analyse.clicked.connect(self._analyse_orientation)
        layout.addWidget(analyse)

        box = QGroupBox("Orientation")
        form = QFormLayout(box)
        self.orientation_grid = KeyValueGrid()
        for key, label in (
            ("up", "Torso upright"),
            ("facing", "Facing"),
            ("leftright", "Left hip on -X"),
            ("stance", "Stance yaw"),
            ("recommended", "Recommended yaw"),
        ):
            self.orientation_grid.add(key, label)
        form.addRow(self.orientation_grid)
        layout.addWidget(box)

        controls = QGroupBox("Applied orientation")
        controls_layout = QFormLayout(controls)
        self.yaw_spin = QDoubleSpinBox()
        self.yaw_spin.setRange(-180.0, 180.0)
        self.yaw_spin.setDecimals(1)
        self.yaw_spin.setSuffix(" deg")
        self.yaw_spin.valueChanged.connect(self._yaw_changed)
        controls_layout.addRow("Global yaw", self.yaw_spin)
        self.invert_x_check = QCheckBox("Invert X (mirrored camera)")
        self.invert_x_check.toggled.connect(self._preview_transform)
        controls_layout.addRow("", self.invert_x_check)
        layout.addWidget(controls)

        motion = QGroupBox("Left/right movement checks")
        motion_layout = QVBoxLayout(motion)
        self.motion_label = _label(
            "Stand still with both feet on the floor, then run each check.", TEXT_DIM, 11
        )
        motion_layout.addWidget(self.motion_label)
        buttons = QHBoxLayout()
        self.left_motion_button = QPushButton("Check LEFT foot")
        self.left_motion_button.clicked.connect(lambda: self._start_motion("left"))
        self.right_motion_button = QPushButton("Check RIGHT foot")
        self.right_motion_button.clicked.connect(lambda: self._start_motion("right"))
        buttons.addWidget(self.left_motion_button)
        buttons.addWidget(self.right_motion_button)
        motion_layout.addLayout(buttons)
        self.swap_button = QPushButton("Apply left/right swap")
        self.swap_button.setEnabled(False)
        self.swap_button.clicked.connect(self._apply_swap)
        motion_layout.addWidget(self.swap_button)
        layout.addWidget(motion)
        layout.addStretch(1)
        return page

    def _build_scale_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Body scale from your real height")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "MediaPipe's metric scale is a model estimate and is usually 10-20% short. "
                "Enter your standing height without shoes. The scale is applied to every "
                "coordinate, so it affects both the avatar's size and the tracker spacing.",
                TEXT_DIM,
                12,
            )
        )

        box = QGroupBox("Scale")
        form = QFormLayout(box)
        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(100.0, 230.0)
        self.height_spin.setDecimals(1)
        self.height_spin.setValue(175.0)
        self.height_spin.setSuffix(" cm")
        form.addRow("Your height", self.height_spin)
        self.hip_height_spin = QDoubleSpinBox()
        self.hip_height_spin.setRange(0.0, 160.0)
        self.hip_height_spin.setDecimals(1)
        self.hip_height_spin.setValue(0.0)
        self.hip_height_spin.setSuffix(" cm")
        self.hip_height_spin.setSpecialValueText("not used")
        form.addRow("Hip height (optional)", self.hip_height_spin)
        self.scale_button = QPushButton("Compute scale")
        self.scale_button.setObjectName("primary")
        self.scale_button.clicked.connect(self._compute_scale)
        form.addRow(self.scale_button)
        self.scale_grid = KeyValueGrid()
        for key, label in (
            ("method", "Method"),
            ("measured", "Measured stature"),
            ("scale", "Scale"),
            ("hip", "Resulting hip height"),
            ("leg", "Resulting leg length"),
        ):
            self.scale_grid.add(key, label)
        form.addRow(self.scale_grid)
        layout.addWidget(box)
        self.scale_note = _label("", TEXT_DIM, 10)
        layout.addWidget(self.scale_note)
        layout.addStretch(1)
        return page

    def _build_floor_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Floor and foot alignment")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "The ankle joint sits about 7 cm above the floor. With ground-contact mode the "
                "hip height is derived from the lowest ankle on every frame, so squats and "
                "sitting keep your feet on the floor. This is a single-camera estimate: it "
                "cannot detect walking translation.",
                TEXT_DIM,
                12,
            )
        )

        box = QGroupBox("Floor")
        form = QFormLayout(box)
        self.ankle_spin = QDoubleSpinBox()
        self.ankle_spin.setRange(0.0, 0.25)
        self.ankle_spin.setDecimals(3)
        self.ankle_spin.setSingleStep(0.005)
        self.ankle_spin.setValue(ANKLE_JOINT_HEIGHT_M)
        self.ankle_spin.setSuffix(" m")
        form.addRow("Ankle joint above floor", self.ankle_spin)
        self.ground_check = QCheckBox("Derive hip height from the support foot (recommended)")
        self.ground_check.setChecked(True)
        form.addRow("", self.ground_check)
        self.floor_button = QPushButton("Compute floor alignment")
        self.floor_button.setObjectName("primary")
        self.floor_button.clicked.connect(self._compute_floor)
        form.addRow(self.floor_button)
        self.floor_grid = KeyValueGrid()
        for key, label in (
            ("ankle", "Ankle height in pose"),
            ("hip", "Hip height above floor"),
            ("sole", "Sole offset"),
            ("mode", "Mode"),
        ):
            self.floor_grid.add(key, label)
        form.addRow(self.floor_grid)
        layout.addWidget(box)
        self.floor_note = _label("", TEXT_DIM, 10)
        layout.addWidget(self.floor_note)
        layout.addStretch(1)
        return page

    def _build_finish_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(10)

        title = QLabel("Validate and enable OSC")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "Calibration is optional and provides mathematical geometry checks: the hip is "
                "the exact origin, shoulders are above the hips, ankles are below the hips and "
                "on the floor, the left foot is on the left and every value is finite. "
                "Calibration checks remain optional and do not gate OSC transmission.",
                TEXT_DIM,
                12,
            )
        )

        summary = QGroupBox("Profile")
        summary_layout = QFormLayout(summary)
        self.finish_grid = KeyValueGrid()
        for key, label in (
            ("height", "Body height"),
            ("scale", "Body scale"),
            ("yaw", "Global yaw"),
            ("hip", "Hip height"),
            ("ankle", "Ankle reference"),
            ("swap", "Left/right swapped"),
            ("path", "Profile file"),
        ):
            self.finish_grid.add(key, label)
        summary_layout.addRow(self.finish_grid)
        layout.addWidget(summary)

        buttons = QHBoxLayout()
        validate = QPushButton("Validate relationships")
        validate.clicked.connect(self._validate)
        save = QPushButton("Save and enable OSC")
        save.setObjectName("primary")
        save.clicked.connect(self._save_and_enable)
        load = QPushButton("Load saved profile")
        load.clicked.connect(self._load_saved)
        reset = QPushButton("Reset calibration")
        reset.setObjectName("danger")
        reset.clicked.connect(self._reset)
        buttons.addWidget(validate)
        buttons.addWidget(save)
        buttons.addWidget(load)
        buttons.addStretch(1)
        buttons.addWidget(reset)
        layout.addLayout(buttons)

        self.validation_table = CheckTable()
        self.validation_table.setMinimumHeight(240)
        layout.addWidget(self.validation_table, 1)

        self.finish_note = _label("", TEXT_DIM, 10)
        layout.addWidget(self.finish_note)
        return page

    # ==================================================================
    # navigation
    # ==================================================================
    def _stage_changed(self, row: int) -> None:
        if 0 <= row < self.stack.count():
            self.stack.setCurrentIndex(row)
        self._update_nav()
        if row == 5:
            self._refresh_finish()

    def _go(self, delta: int) -> None:
        row = self.stage_list.currentRow() + delta
        row = max(0, min(self.stack.count() - 1, row))
        self.stage_list.setCurrentRow(row)

    def _update_nav(self) -> None:
        row = self.stage_list.currentRow()
        self.back_button.setEnabled(row > 0)
        self.next_button.setEnabled(row < self.stack.count() - 1)
        self.next_button.setText("Next" if row < self.stack.count() - 2 else "Review and finish")

    def _update_stage_list(self) -> None:
        done = [
            bool(self._camera_check_rows) and all(c.passed for c in self._camera_check_rows),
            self.session.neutral is not None,
            self.session.orientation is not None,
            self.session.scale_analysis is not None,
            self.session.floor_analysis is not None,
            bool(self._profile and self._profile.is_ready()),
        ]
        for row, text in enumerate(STAGES):
            mark = "  ✓" if done[row] else ""
            item = self.stage_list.item(row)
            item.setText(text + mark)
            item.setForeground(QBrush(QColor(OK if done[row] else TEXT_DIM)))

    # ==================================================================
    # live refresh (called by the main window)
    # ==================================================================
    def refresh(self, snapshot: T.PipelineSnapshot) -> None:
        self._snapshot = snapshot
        self._camera_check_rows = camera_checks(snapshot.pose_frame, snapshot.validation)
        camera_ok = bool(self._camera_check_rows) and all(c.passed for c in self._camera_check_rows)
        if camera_ok != self._camera_ok:
            self._camera_ok = camera_ok
            self._update_stage_list()
        if self.stack.currentIndex() == 0:
            self.camera_checks.set_checks(self._camera_check_rows)
            cam = snapshot.camera
            frames = len(self.pipeline.recent_pose_frames(1.0))
            self.camera_detail.setText(
                f"Camera: {cam.width}x{cam.height} @ {cam.fps:.1f} fps ({cam.backend}) | "
                f"pose frames in the last second: {frames} | "
                f"inference {snapshot.metrics.get('inference_ms', 0.0):.1f} ms"
            )
        self.live_status.setText(
            f"Live: {snapshot.statuses.primary.label}"
            + (f" | {snapshot.error[:60]}" if snapshot.error else "")
        )
        self.live_status.setStyleSheet(
            f"color: {OK if snapshot.statuses.primary.severity == 'ok' else WARN}; font-size: 10px;"
        )

    # ==================================================================
    # stage 1
    # ==================================================================
    # (checks are computed in refresh)

    # ==================================================================
    # stage 2
    # ==================================================================
    def _capture_neutral(self) -> None:
        frames = self.pipeline.recent_pose_frames(3.6)
        if len(frames) < 10:
            self._warn(
                "Not enough live frames. Start tracking, stand fully in view and try again "
                f"(got {len(frames)} frames in 3.6 s)."
            )
            return
        try:
            capture = self.session.capture_neutral(frames, duration_s=3.0)
        except ValueError as exc:
            self._warn(str(exc))
            return
        self.neutral_grid.set("frames", f"{capture.frames_used} / {capture.frames_seen}")
        color = OK if capture.stability_mm <= 25 else WARN if capture.stability_mm <= 60 else ERROR
        self.neutral_grid.set("stability", f"{capture.stability_mm:.1f} mm", color)
        self.neutral_grid.set("hip_width", f"{capture.body.hip_width * 100:.1f} cm")
        self.neutral_grid.set("leg", f"{capture.body.leg_len * 100:.1f} cm")
        self.neutral_grid.set("stature", f"{capture.body.nose_to_ankle * 100:.1f} cm (nose-ankle)")
        self.neutral_note.setText(
            " ".join(capture.warnings) if capture.warnings else
            "Neutral pose captured. Continue to orientation."
        )
        self.neutral_note.setStyleSheet(
            f"color: {WARN if capture.warnings else OK}; font-size: 10px;"
        )
        self._update_stage_list()

    # ==================================================================
    # stage 3
    # ==================================================================
    def _analyse_orientation(self) -> None:
        if self.session.neutral is None:
            self._warn("Capture the neutral pose first (stage 2).")
            return
        try:
            analysis: OrientationAnalysis = self.session.analyze_orientation()
        except ValueError as exc:
            self._warn(str(exc))
            return
        self.orientation_grid.set("up", f"{'yes' if analysis.up_ok else 'no'} "
                                        f"({analysis.up_y:+.2f}, {analysis.up_tilt_deg:.0f} deg tilt)",
                                   OK if analysis.up_ok else ERROR)
        self.orientation_grid.set("facing", "towards the camera" if analysis.facing_camera
                                  else "away from the camera")
        self.orientation_grid.set("leftright", f"{'ok' if analysis.left_right_ok else 'MIRRORED'} "
                                             f"(left x={analysis.left_x:+.3f})",
                                  OK if analysis.left_right_ok else ERROR)
        self.orientation_grid.set("stance", f"{analysis.stance_yaw_deg:+.1f} deg")
        self.orientation_grid.set("recommended", f"{analysis.recommended_yaw_deg:+.0f} deg")
        self.yaw_spin.blockSignals(True)
        self.yaw_spin.setValue(analysis.recommended_yaw_deg)
        self.yaw_spin.blockSignals(False)
        self.invert_x_check.blockSignals(True)
        self.invert_x_check.setChecked(analysis.recommended_invert_x)
        self.invert_x_check.blockSignals(False)
        self._preview_transform()
        if analysis.notes:
            self.motion_label.setText(" ".join(analysis.notes))
            self.motion_label.setStyleSheet(f"color: {WARN}; font-size: 11px;")
        self._update_stage_list()

    def _yaw_changed(self) -> None:
        self._preview_transform()

    def _start_motion(self, side: str) -> None:
        if self.session.neutral is None:
            self._warn("Capture the neutral pose first (stage 2).")
            return
        if self._motion_timer.isActive():
            return
        self._motion_side = side
        self._motion_count = 3
        self.motion_label.setText(f"Get ready: lift your {side.upper()} foot in 3 ...")
        self.motion_label.setStyleSheet(f"color: {ACCENT}; font-size: 11px;")
        self.left_motion_button.setEnabled(False)
        self.right_motion_button.setEnabled(False)
        self._motion_timer.start()

    def _motion_tick(self) -> None:
        self._motion_count -= 1
        side = (self._motion_side or "").upper()
        if self._motion_count > 0:
            self.motion_label.setText(f"Lift your {side} foot in {self._motion_count} ...")
            return
        self._motion_timer.stop()
        self.motion_label.setText(
            f"Recording - lift your {side} foot now and hold for 2 seconds ..."
        )
        QTimer.singleShot(2000, self._finish_motion)

    def _finish_motion(self) -> None:
        side = self._motion_side
        self.left_motion_button.setEnabled(True)
        self.right_motion_button.setEnabled(True)
        if side is None:
            return
        frames = self.pipeline.recent_pose_frames(2.2)
        try:
            check: MotionCheck = self.session.finish_motion_check(frames, side)
        except ValueError as exc:
            self._warn(str(exc))
            return
        color = OK if check.passed else WARN if check.recommend_swap else TEXT_DIM
        self.motion_label.setText(check.message)
        self.motion_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.swap_button.setEnabled(any(c.recommend_swap for c in self.session.motion_checks.values()))
        self._update_stage_list()

    def _apply_swap(self) -> None:
        self._swap = not self._swap
        self.swap_button.setEnabled(False)
        self.motion_label.setText(
            "Left/right swap applied to the pending profile. Re-run both checks to confirm."
        )
        self.session.motion_checks.clear()
        self._preview_transform()

    # ==================================================================
    # stage 4
    # ==================================================================
    def _compute_scale(self) -> None:
        if self.session.neutral is None:
            self._warn("Capture the neutral pose first (stage 2).")
            return
        hip_cm = self.hip_height_spin.value()
        try:
            analysis: ScaleAnalysis = self.session.compute_scale(
                height_cm=self.height_spin.value() if hip_cm <= 0 else None,
                hip_height_cm=hip_cm if hip_cm > 0 else None,
                ankle_ref_m=self.ankle_spin.value(),
            )
        except ValueError as exc:
            self._warn(str(exc))
            return
        self.scale_grid.set("method", analysis.method)
        self.scale_grid.set("measured", f"{analysis.measured_stature_m:.3f} m")
        self.scale_grid.set("scale", f"{analysis.scale:.4f}",
                            OK if analysis.plausible else WARN)
        self.scale_grid.set("hip", f"{analysis.resulting_hip_height_m:.3f} m")
        self.scale_grid.set("leg", f"{analysis.resulting_leg_length_m:.3f} m")
        self.scale_note.setText(
            " ".join(analysis.warnings) if analysis.warnings
            else "Scale is within the plausible range. Check the live 3D view: your avatar should "
                 "now match your real height."
        )
        self.scale_note.setStyleSheet(
            f"color: {WARN if analysis.warnings else OK}; font-size: 10px;"
        )
        self._preview_transform()
        self._update_stage_list()

    # ==================================================================
    # stage 5
    # ==================================================================
    def _compute_floor(self) -> None:
        if self.session.neutral is None:
            self._warn("Capture the neutral pose first (stage 2).")
            return
        try:
            analysis: FloorAnalysis = self.session.compute_floor(
                ankle_ref_m=self.ankle_spin.value()
            )
        except ValueError as exc:
            self._warn(str(exc))
            return
        self.floor_grid.set("ankle", f"{analysis.ankle_y_m:+.3f} m")
        self.floor_grid.set("hip", f"{analysis.hip_height_m:.3f} m",
                            OK if 0.55 <= analysis.hip_height_m <= 1.30 else WARN)
        self.floor_grid.set("sole", f"{analysis.sole_y_m * 100:+.1f} cm",
                            OK if abs(analysis.sole_y_m) <= 0.02 else WARN)
        self.floor_grid.set("mode", "ground contact" if self.ground_check.isChecked() else "fixed")
        self.floor_note.setText(
            " ".join(analysis.warnings) if analysis.warnings
            else "Feet are aligned to the floor. Continue to the final validation."
        )
        self.floor_note.setStyleSheet(
            f"color: {WARN if analysis.warnings else OK}; font-size: 10px;"
        )
        self._preview_transform()
        self._update_stage_list()

    # ==================================================================
    # preview / profile
    # ==================================================================
    def _preview_transform(self) -> None:
        """Apply the current calibration values to the live pipeline."""
        current = self.pipeline.settings.transform
        scale = (self.session.scale_analysis.scale if self.session.scale_analysis
                 else current.scale)
        hip_height = (self.session.floor_analysis.hip_height_m if self.session.floor_analysis
                      else current.hip_height_m)
        transform = replace(
            current,
            scale=float(scale),
            yaw_deg=float(self.yaw_spin.value()),
            invert_x=bool(self.invert_x_check.isChecked()),
            hip_height_m=float(hip_height),
            ankle_ref_m=float(self.ankle_spin.value()),
            ground_contact=bool(self.ground_check.isChecked()),
        )
        trackers = replace(self.pipeline.settings.trackers, swap_lr=self._swap_pending())
        try:
            self.pipeline.update_settings(transform=transform, trackers=trackers)
        except ValueError as exc:
            self._warn(f"Invalid calibration values: {exc}")

    def _swap_pending(self) -> bool:
        return bool(self._swap)

    def _ensure_profile(self) -> CalibrationProfile | None:
        if self.session.neutral is None:
            self._warn("Capture the neutral pose first (stage 2).")
            return None
        if self.session.scale_analysis is None:
            self._warn("Compute the body scale first (stage 4).")
            return None
        if self.session.floor_analysis is None:
            self._warn("Compute the floor alignment first (stage 5).")
            return None
        try:
            profile = self.session.build_profile(
                height_cm=self.height_spin.value(),
                hip_height_cm=self.hip_height_spin.value(),
                yaw_deg=self.yaw_spin.value(),
                invert_x=self.invert_x_check.isChecked(),
                swap_lr=self._swap_pending(),
                ground_contact=self.ground_check.isChecked(),
                ankle_ref_m=self.ankle_spin.value(),
            )
        except ValueError as exc:
            self._warn(str(exc))
            return None
        self._profile = profile
        return profile

    def _validate(self) -> bool:
        profile = self._ensure_profile()
        if profile is None:
            return False
        checks = self.session.validate_profile(profile, body=self.session.neutral.body)
        self.validation_table.set_checks(checks)
        failed = [c for c in checks if c.critical and not c.passed]
        if failed:
            self.finish_note.setText(
                f"{len(failed)} critical check(s) failed: "
                + ", ".join(c.name for c in failed)
                + ". Fix these before enabling OSC."
            )
            self.finish_note.setStyleSheet(f"color: {ERROR}; font-size: 10px;")
            return False
        self.finish_note.setText("All critical relationships passed. You can enable OSC.")
        self.finish_note.setStyleSheet(f"color: {OK}; font-size: 10px;")
        self._refresh_finish()
        return True

    def _save_and_enable(self) -> None:
        if not self._validate():
            return
        profile = self._profile
        if profile is None:
            return
        checks = self.session.validate_profile(profile, body=self.session.neutral.body)
        for check in checks:
            profile.checks[check.name] = check.to_dict()
        profile.completed = True
        ready = profile.is_ready()
        try:
            path = self.session.save()
        except (OSError, ValueError) as exc:
            self._warn(f"Could not save the calibration profile: {exc}")
            return
        self.finish_grid.set("path", str(path))
        self._profile = profile
        self.profile_applied.emit(profile, ready)
        self._update_stage_list()
        self._refresh_finish()
        if ready:
            self.finish_note.setText(
                "Calibration saved. OSC transmission is enabled for this profile."
            )
            self.finish_note.setStyleSheet(f"color: {OK}; font-size: 10px;")
        else:
            self.finish_note.setText(
            "Profile saved with optional checks incomplete; OSC continues independently."
            )
            self.finish_note.setStyleSheet(f"color: {WARN}; font-size: 10px;")

    def _refresh_finish(self) -> None:
        profile = self._profile or self.session.profile
        if profile is None or not profile.completed:
            self.finish_grid.set("height", f"{self.height_spin.value():.1f} cm")
            self.finish_grid.set("scale", "not built yet")
            self.finish_grid.set("yaw", f"{self.yaw_spin.value():+.1f} deg")
            self.finish_grid.set("hip", "--")
            self.finish_grid.set("ankle", f"{self.ankle_spin.value():.3f} m")
            self.finish_grid.set("swap", "yes" if self._swap_pending() else "no")
            self.finish_grid.set("path", str(self.session.profile_path or "not saved"))
            return
        self.finish_grid.set("height", f"{profile.height_cm:.1f} cm" if profile.height_cm else "--")
        self.finish_grid.set("scale", f"{profile.scale:.4f}")
        self.finish_grid.set("yaw", f"{profile.yaw_deg:+.1f} deg")
        self.finish_grid.set("hip", f"{profile.hip_height_m:.3f} m")
        self.finish_grid.set("ankle", f"{profile.ankle_ref_m:.3f} m")
        self.finish_grid.set("swap", "yes" if profile.swap_lr else "no")
        self.finish_grid.set("path", str(self.session.profile_path or "not saved"))

    def _load_saved(self) -> None:
        profile = self.session.load()
        if profile is None:
            self._warn("No saved calibration profile was found.")
            return
        self._profile = profile
        self.height_spin.setValue(profile.height_cm if profile.height_cm else 175.0)
        self.yaw_spin.blockSignals(True)
        self.yaw_spin.setValue(profile.yaw_deg)
        self.yaw_spin.blockSignals(False)
        self.invert_x_check.blockSignals(True)
        self.invert_x_check.setChecked(profile.invert_x)
        self.invert_x_check.blockSignals(False)
        self.ankle_spin.setValue(profile.ankle_ref_m)
        self.ground_check.setChecked(profile.ground_contact)
        self._swap = bool(profile.swap_lr)
        self.pipeline.update_settings(
            transform=profile.to_transform_settings(),
            trackers=replace(self.pipeline.settings.trackers, swap_lr=profile.swap_lr),
        )
        self.profile_applied.emit(profile, profile.is_ready())
        self._refresh_finish()
        self._update_stage_list()
        self.finish_note.setText(
            f"Loaded profile from {self.session.profile_path}. "
            + ("Calibration complete." if profile.is_ready() else "Optional profile incomplete; OSC is still independent.")
        )
        self.finish_note.setStyleSheet(
            f"color: {OK if profile.is_ready() else WARN}; font-size: 10px;"
        )

    def _reset(self) -> None:
        answer = QMessageBox.question(
            self,
            "Reset calibration",
            "Discard the neutral pose and all computed values? The saved profile on disk is kept.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.session.reset()
        self._profile = None
        self._swap = False
        self.neutral_grid.set("frames", "--")
        self.neutral_grid.set("stability", "--")
        self.orientation_grid.set("up", "--")
        self.orientation_grid.set("facing", "--")
        self.orientation_grid.set("leftright", "--")
        self.scale_grid.set("scale", "--")
        self.floor_grid.set("hip", "--")
        self.validation_table.setRowCount(0)
        self.swap_button.setEnabled(False)
        self._update_stage_list()
        self._refresh_finish()
        self.finish_note.setText("Calibration reset. Start again from stage 2.")
        self.finish_note.setStyleSheet(f"color: {TEXT_DIM}; font-size: 10px;")

    # ==================================================================
    def _warn(self, text: str) -> None:
        self.finish_note.setText(text)
        self.finish_note.setStyleSheet(f"color: {WARN}; font-size: 10px;")
        self.message.emit(text)
