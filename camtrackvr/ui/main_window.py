"""Main application window."""

from __future__ import annotations

import logging
import time
from dataclasses import replace

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import AppConfig, save_config
from ..core import types as T
from ..core.calibration import CalibrationSession
from ..core.camera import enumerate_cameras
from ..core.tracking_pipeline import PipelineSettings, TrackingPipeline
from ..paths import logs_dir
from .calibration_panel import CalibrationPanel
from .diagnostics_panel import DiagnosticsPanel
from .preview import CameraPreview
from .settings_panel import SettingsPanel
from .theme import ACCENT, BORDER, ERROR, OK, PANEL, TEXT, TEXT_DIM, WARN
from .view3d import Tracker3DView
from .widgets import MetricStrip, StatusPill, TrackerTable

log = logging.getLogger(__name__)

HELP_HTML = """
<h2>CamTrackVR quick start</h2>
<ol>
  <li>Mount the camera at about waist height, 2-3 m away, pointing straight at you.</li>
  <li>Open <b>Calibration</b> optionally to tune orientation, scale and floor
      geometry. Calibration does not gate OSC transmission.</li>
  <li>In VRChat, open the Action Menu and enable <b>OSC &gt; Enabled</b>.</li>
  <li>VRChat listens on UDP port 9000 by default. Use <b>Test OSC</b> to send
      fixed position/rotation messages and confirm the local UDP listener.</li>
  <li>Start tracking. Use the <b>Trackers</b> tab to see the exact outgoing coordinates
      and the <b>Diagnostics</b> tab to see every intermediate value.</li>
</ol>

<h3>Coordinate conventions</h3>
<p>MediaPipe world landmarks use the hip midpoint as the origin, +X towards the image
right (your anatomical left when facing the camera), +Y down and +Z away from the camera.
VRChat uses +X right, +Y up, +Z forward, metres, and Euler rotations in degrees applied
Z then X then Y. CamTrackVR converts with <code>(-x, -y, -z)</code> by default; every
stage is visible in Diagnostics.</p>

<h3>OSC addresses</h3>
<pre>/tracking/trackers/1/position   (hip)
/tracking/trackers/2/position   (left foot)
/tracking/trackers/3/position   (right foot)
/tracking/trackers/4/position   (chest; optional)
/tracking/trackers/7/position   (left elbow/upper arm; optional)
/tracking/trackers/8/position   (right elbow/upper arm; optional)
/tracking/trackers/N/rotation   (same IDs)</pre>
<p>Each message contains exactly three floats. Positions are metres; rotations are
degrees. No head or hand data is ever sent.</p>

<h3>Known limitations</h3>
<ul>
  <li>A single webcam cannot measure walking translation. The hip stays above the
      calibrated origin horizontally; crouching, sitting and stepping in place work.</li>
  <li>Depth is estimated, not measured. The depth scale control is a manual correction.</li>
  <li>Foot rotation is yaw-only by default because heel/toe landmarks include the
      vertical drop to the floor; the toe-forward mode adds a clamped pitch.</li>
  <li>Tracking degrades when a foot leaves the frame or the body is occluded. Trackers
      hold briefly, then stop being sent.</li>
</ul>
<p>See <code>README.md</code> and <code>TECHNICAL_REPORT.md</code> in the application
folder for the full documentation and the test report.</p>
"""


class _EnumThread(QThread):
    done = Signal(list)

    def __init__(self, backend: str, parent=None) -> None:
        super().__init__(parent)
        self.backend = backend

    def run(self) -> None:
        try:
            cameras = enumerate_cameras(self.backend)
        except Exception as exc:  # pragma: no cover - driver specific
            log.warning("event=camera_enumeration_failed error=%s", exc)
            cameras = []
        self.done.emit(cameras)


class MainWindow(QMainWindow):
    def __init__(
        self,
        config: AppConfig,
        pipeline: TrackingPipeline | None = None,
        session: CalibrationSession | None = None,
        log_path: str | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.log_path = log_path
        self._profile = None
        self._enum_thread: _EnumThread | None = None
        self._started = False

        self.session = session or CalibrationSession(profile_path=config.calibration_path)
        self.pipeline = pipeline or TrackingPipeline(
            PipelineSettings(
                camera=config.camera,
                pose=config.pose,
                transform=config.transform,
                trackers=config.trackers,
                filters=config.filters,
                osc=config.osc,
            )
        )

        self.setWindowTitle(f"CamTrackVR {__version__} - webcam full-body tracking for VRChat")
        self.resize(config.ui.window_width, config.ui.window_height)
        self.setMinimumSize(1100, 720)

        self._build_ui()
        self._load_calibration()
        self._install_shortcuts()

        self._timer = QTimer(self)
        self._timer.setInterval(max(16, int(1000.0 / max(5.0, config.ui.preview_max_fps))))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        self._start_pipeline()

    # ==================================================================
    # UI
    # ==================================================================
    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(10, 10, 10, 6)
        outer.setSpacing(8)

        header = QFrame()
        header.setStyleSheet(
            f"QFrame {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 9px; }}"
        )
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 9, 12, 9)
        header_layout.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel("CamTrackVR")
        title.setStyleSheet("font-size: 18px; font-weight: 800; letter-spacing: 0.5px;")
        subtitle = QLabel("Webcam full-body tracking  ->  VRChat OSC")
        subtitle.setStyleSheet(f"color: {TEXT_DIM}; font-size: 10px; letter-spacing: 0.6px;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header_layout.addLayout(title_box)
        header_layout.addSpacing(10)

        self.status_pill = StatusPill()
        header_layout.addWidget(self.status_pill)

        self.status_text = QLabel("starting ...")
        self.status_text.setStyleSheet(f"color: {TEXT_DIM};")
        self.status_text.setMinimumWidth(220)
        header_layout.addWidget(self.status_text, 1)

        self.start_button = QPushButton("Start tracking")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self._toggle_pipeline)
        header_layout.addWidget(self.start_button)

        self.emergency_button = QPushButton("Emergency stop")
        self.emergency_button.setObjectName("danger")
        self.emergency_button.clicked.connect(self._toggle_emergency)
        header_layout.addWidget(self.emergency_button)

        self.test_button = QPushButton("Fixed OSC test")
        self.test_button.setCheckable(True)
        self.test_button.setChecked(bool(self.config.osc.test_mode))
        self.test_button.setToolTip(
            "Send fixed tracker positions instead of the live body-tracking output."
        )
        self.test_button.toggled.connect(self._test_mode_toggled)
        header_layout.addWidget(self.test_button)

        recalibrate = QPushButton("Calibrate")
        recalibrate.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        header_layout.addWidget(recalibrate)

        outer.addWidget(header)

        self.banner = QFrame()
        self.banner.setStyleSheet(
            f"QFrame {{ background: #3a2c12; border: 1px solid {WARN}; border-radius: 8px; }}"
        )
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(12, 6, 8, 6)
        self.banner_text = QLabel(
            "Calibration is optional. OSC transmission can run independently while calibration checks remain available."
        )
        self.banner_text.setStyleSheet(f"color: {WARN};")
        banner_layout.addWidget(self.banner_text, 1)
        banner_button = QPushButton("Open calibration")
        banner_button.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        banner_layout.addWidget(banner_button)
        outer.addWidget(self.banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(7)
        self.preview = CameraPreview()
        left_layout.addWidget(self.preview, 1)
        self.metrics = MetricStrip()
        self.metrics.add("fps", "Loop / camera")
        self.metrics.add("inference", "Inference")
        self.metrics.add("osc", "OSC rate")
        self.metrics.add("latency", "Latency")
        self.metrics.add("hip", "Hip height")
        self.metrics.add("trackers", "Trackers")
        left_layout.addWidget(self.metrics)
        splitter.addWidget(left)

        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._tab_changed)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 6)
        splitter.setSizes([720, 800])
        outer.addWidget(splitter, 1)
        self.setCentralWidget(central)

        # -- trackers tab ---------------------------------------------------
        trackers_page = QWidget()
        trackers_layout = QVBoxLayout(trackers_page)
        trackers_layout.setContentsMargins(8, 8, 8, 8)
        trackers_layout.setSpacing(6)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Final outgoing VRChat coordinates"))
        controls.addStretch(1)
        self.show_skeleton_check = QCheckBox("Skeleton")
        self.show_skeleton_check.setChecked(self.config.ui.show_skeleton_3d)
        self.show_skeleton_check.toggled.connect(self._refresh_now)
        controls.addWidget(self.show_skeleton_check)
        self.show_floor_check = QCheckBox("Floor")
        self.show_floor_check.setChecked(self.config.ui.show_floor)
        self.show_floor_check.toggled.connect(self._refresh_now)
        controls.addWidget(self.show_floor_check)
        self.show_labels_check = QCheckBox("Labels")
        self.show_labels_check.setChecked(True)
        self.show_labels_check.toggled.connect(self._refresh_now)
        controls.addWidget(self.show_labels_check)
        reset_view = QPushButton("Reset view")
        reset_view.clicked.connect(lambda: self.view3d.reset_view())
        controls.addWidget(reset_view)
        trackers_layout.addLayout(controls)

        tracker_split = QSplitter(Qt.Orientation.Vertical)
        tracker_split.setChildrenCollapsible(False)
        self.view3d = Tracker3DView()
        tracker_split.addWidget(self.view3d)
        self.tracker_table = TrackerTable()
        self.tracker_table.setMinimumHeight(150)
        tracker_split.addWidget(self.tracker_table)
        tracker_split.setStretchFactor(0, 3)
        tracker_split.setStretchFactor(1, 2)
        tracker_split.setSizes([420, 200])
        trackers_layout.addWidget(tracker_split, 1)
        self.tabs.addTab(trackers_page, "Trackers")

        # -- diagnostics ----------------------------------------------------
        self.diagnostics = DiagnosticsPanel()
        self.tabs.addTab(self.diagnostics, "Diagnostics")

        # -- calibration ----------------------------------------------------
        self.calibration = CalibrationPanel(self.session, self.pipeline)
        self.calibration.profile_applied.connect(self._on_profile_applied)
        self.calibration.message.connect(self._show_message)
        self.tabs.addTab(self.calibration, "Calibration")

        # -- settings -------------------------------------------------------
        self.settings = SettingsPanel(self.config)
        self.settings.applied.connect(self._on_settings_applied)
        self.settings.enumerate_requested.connect(self._enumerate_cameras)
        self.settings.message.connect(self._show_message)
        self.tabs.addTab(self.settings, "Settings")

        # -- help -----------------------------------------------------------
        help_page = QTextBrowser()
        help_page.setHtml(HELP_HTML)
        help_page.setOpenExternalLinks(True)
        self.tabs.addTab(help_page, "Help")
        self.tabs.setCurrentIndex(min(self.config.ui.last_tab, self.tabs.count() - 1))

        # -- status bar -----------------------------------------------------
        self.statusBar().showMessage("Ready")
        version = QLabel(f"v{__version__}")
        version.setStyleSheet(f"color: {TEXT_DIM};")
        self.statusBar().addPermanentWidget(version)
        open_logs = QPushButton("Open logs")
        open_logs.setFlat(True)
        open_logs.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir())))
        )
        self.statusBar().addPermanentWidget(open_logs)

    def _install_shortcuts(self) -> None:
        for key, slot in (
            ("F5", self._toggle_pipeline),
            ("F8", self._toggle_emergency),
            ("F9", self.test_button.toggle),
            ("F1", lambda: self.tabs.setCurrentIndex(4)),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)

    # ==================================================================
    # pipeline lifecycle
    # ==================================================================
    def _style_start_button(self) -> None:
        """Swap the primary/secondary look without recreating the widget."""
        self.start_button.setObjectName("primary" if not self._started else "")
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)

    def _start_pipeline(self) -> None:
        try:
            self.pipeline.start()
            self._started = True
            self.start_button.setText("Stop tracking")
        except Exception as exc:
            log.exception("event=pipeline_start_failed")
            self._show_message(f"Could not start tracking: {exc}")
            self._started = False
            self.start_button.setText("Start tracking")
        self._style_start_button()
        self._refresh_now()

    def _toggle_pipeline(self) -> None:
        if self._started:
            self.pipeline.stop()
            self._started = False
            self.preview.clear()
            self.view3d.clear()
            self.tracker_table.setRowCount(0)
            self.status_pill.set_status(None)
            self.status_text.setText("stopped")
            self.start_button.setText("Start tracking")
        else:
            self._start_pipeline()
        self._style_start_button()

    def _toggle_emergency(self) -> None:
        if self.pipeline.transmitter.emergency:
            self.pipeline.resume()
            self.emergency_button.setText("Emergency stop")
            self._show_message("OSC transmission resumed.")
        else:
            self.pipeline.emergency_stop()
            self.emergency_button.setText("Resume OSC")
            self._show_message("EMERGENCY STOP: no OSC messages are being sent.")

    def _test_mode_toggled(self, checked: bool) -> None:
        self.pipeline.set_test_mode(checked)
        self.settings._w["osc.test_mode"].setChecked(checked)
        if checked:
            self._show_message(
                "Test mode ON: sending fixed hip, feet, chest and elbow tracker values. "
                "No camera geometry or hand tracking is used."
            )
        else:
            self._show_message("Test mode OFF.")

    # ==================================================================
    # refresh
    # ==================================================================
    def _tick(self) -> None:
        snapshot = self.pipeline.snapshot()
        self._render(snapshot)
        if not hasattr(self, "tabs"):
            return
        current = self.tabs.currentWidget()
        if hasattr(self, "diagnostics") and current is self.diagnostics:
            self.diagnostics.update_from(snapshot)
        elif hasattr(self, "calibration") and current is self.calibration:
            self.calibration.refresh(snapshot)

    def _refresh_now(self) -> None:
        snapshot = self.pipeline.snapshot()
        self._render(snapshot)
        if not hasattr(self, "tabs"):
            return
        current = self.tabs.currentWidget()
        if hasattr(self, "diagnostics") and current is self.diagnostics:
            self.diagnostics.update_from(snapshot)
        if hasattr(self, "calibration") and current is self.calibration:
            self.calibration.refresh(snapshot)

    def _render(self, snapshot: T.PipelineSnapshot) -> None:
        self.preview.set_snapshot(
            snapshot,
            show_skeleton=self.config.ui.show_skeleton,
            show_labels=self.config.ui.show_landmark_labels,
        )
        self.view3d.set_snapshot(
            snapshot,
            show_skeleton=self.show_skeleton_check.isChecked(),
            show_floor=self.show_floor_check.isChecked(),
            show_labels=self.show_labels_check.isChecked(),
        )
        self.tracker_table.update_from(snapshot.trackers)

        primary = snapshot.statuses.primary
        self.status_pill.set_status(primary)
        detail = snapshot.error or primary.label
        if snapshot.trackers is not None:
            valid = sum(1 for s in snapshot.trackers.samples.values() if s.valid and not s.stale)
            detail += f"  |  {valid}/{len(snapshot.trackers.samples)} trackers live"
        self.status_text.setText(detail)
        self.status_text.setStyleSheet(
            f"color: {ERROR if primary.severity == 'error' else TEXT_DIM};"
        )

        metrics = snapshot.metrics
        loop = metrics.get("loop_fps", 0.0)
        cam = metrics.get("capture_fps", 0.0)
        self.metrics.set("fps", f"{loop:.0f} / {cam:.0f}")
        inference = metrics.get("inference_ms", 0.0)
        color = OK if inference and inference < 25 else WARN if inference < 40 else ERROR
        self.metrics.set("inference", f"{inference:.1f} ms" if inference else "--", color)
        osc = snapshot.osc
        rate = osc.get("effective_rate", 0.0)
        self.metrics.set(
            "osc",
            f"{rate:.0f} Hz" if rate else "idle",
            OK if rate > 1 and not osc.get("emergency") else TEXT_DIM,
        )
        latency = metrics.get("latency_ms", 0.0)
        self.metrics.set(
            "latency", f"{latency:.0f} ms", OK if latency < 100 else WARN if latency < 250 else ERROR
        )
        if snapshot.transformed is not None:
            hip = snapshot.transformed.hip_height
            self.metrics.set("hip", f"{hip:.2f} m")
        else:
            self.metrics.set("hip", "--")
        if snapshot.trackers is not None and snapshot.trackers.samples:
            total = len(snapshot.trackers.samples)
            live = sum(1 for s in snapshot.trackers.samples.values() if s.valid and not s.stale)
            self.metrics.set("trackers", f"{live}/{total}", OK if live == total else WARN)
        else:
            self.metrics.set("trackers", "0/0", TEXT_DIM)

        calibration = snapshot.calibration or {}
        # Keep the banner hidden: calibration no longer gates OSC transmission.
        self.banner.setVisible(False)

    def _tab_changed(self, index: int) -> None:
        self.config.ui.last_tab = index
        self._refresh_now()

    # ==================================================================
    # calibration / settings
    # ==================================================================
    def _load_calibration(self) -> None:
        profile = self.session.load()
        if profile is None:
            self.pipeline.set_calibration(None, False)
            self._show_message(
                "No calibration profile found. Calibration is optional; OSC is enabled independently."
            )
            return
        self._profile = profile
        ready = profile.is_ready()
        self.pipeline.set_calibration(profile, ready)
        if ready:
            self.config.transform = profile.to_transform_settings()
            self.config.trackers = replace(self.config.trackers, swap_lr=profile.swap_lr)
            self.settings.load_config(self.config)
            self._show_message(
                f"Loaded calibration from {self.session.profile_path}: scale {profile.scale:.3f}, "
                f"yaw {profile.yaw_deg:+.1f} deg."
            )
        else:
            self._show_message(
                "A saved calibration profile failed its checks and was ignored. "
                "Re-run the wizard if you want to calibrate."
            )

    def _on_profile_applied(self, profile, ready: bool) -> None:
        self._profile = profile
        self.pipeline.set_calibration(profile, ready)
        if ready:
            self.config.transform = profile.to_transform_settings()
            self.config.trackers = replace(self.config.trackers, swap_lr=profile.swap_lr)
            self.settings.load_config(self.config)
            self._show_message(
                f"Calibration applied: scale {profile.scale:.3f}, yaw {profile.yaw_deg:+.1f} deg, "
                f"hip height {profile.hip_height_m:.3f} m. OSC enabled."
            )
        else:
            self._show_message("Calibration saved but not enabled: critical checks failed.")

    def _on_settings_applied(self, config: AppConfig) -> None:
        self.config = config
        try:
            self.pipeline.update_settings(
                camera=config.camera,
                pose=config.pose,
                transform=config.transform,
                trackers=config.trackers,
                filters=config.filters,
                osc=config.osc,
            )
            self.test_button.setChecked(config.osc.test_mode)
        except Exception as exc:
            log.exception("event=settings_apply_failed")
            self._show_message(f"Could not apply settings: {exc}")
            return
        try:
            save_config(config)
        except OSError as exc:
            self._show_message(f"Settings applied but could not be saved: {exc}")
            return
        self._timer.setInterval(max(16, int(1000.0 / max(5.0, config.ui.preview_max_fps))))
        self._show_message("Settings applied and saved.")
        self._refresh_now()

    def _enumerate_cameras(self, backend: str) -> None:
        if self._enum_thread is not None and self._enum_thread.isRunning():
            return
        self._enum_thread = _EnumThread(backend, self)
        self._enum_thread.done.connect(self._cameras_found)
        self._enum_thread.start()

    def _cameras_found(self, cameras: list) -> None:
        self.settings.set_camera_list(cameras)
        self._enum_thread = None

    # ==================================================================
    def _show_message(self, text: str) -> None:
        self.statusBar().showMessage(text, 8000)
        log.info("event=ui_message text=%s", text)

    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self.config.ui.window_width = max(1100, self.width())
            self.config.ui.window_height = max(720, self.height())
            save_config(self.config)
        except OSError:
            pass
        self._timer.stop()
        self.pipeline.stop()
        super().closeEvent(event)
