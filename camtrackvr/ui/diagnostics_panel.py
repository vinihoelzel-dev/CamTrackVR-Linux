"""Diagnostics tab: every intermediate value of the tracking chain."""

from __future__ import annotations

import json
import time

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..core import types as T
from .theme import ERROR, OK, TEXT, TEXT_DIM, WARN, mono_font
from .widgets import KeyValueGrid, OscLogTable


def _vec(value, digits: int = 3) -> str:
    try:
        arr = np.asarray(value, dtype=float).reshape(3)
    except (TypeError, ValueError):
        return "--"
    if not np.all(np.isfinite(arr)):
        return "non-finite"
    return f"({arr[0]:+.{digits}f}, {arr[1]:+.{digits}f}, {arr[2]:+.{digits}f})"


def _num(value, digits: int = 1, suffix: str = "") -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "--"
    if not np.isfinite(v):
        return "non-finite"
    return f"{v:.{digits}f}{suffix}"


def _yes(value: bool) -> str:
    return "yes" if value else "no"


class DiagnosticsPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._snapshot: T.PipelineSnapshot | None = None
        self._clock_start = time.monotonic()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(2, 2, 2, 0)
        self._headline = QLabel("No data yet")
        self._headline.setStyleSheet(f"color: {TEXT_DIM};")
        toolbar.addWidget(self._headline, 1)
        copy_button = QPushButton("Copy diagnostics")
        copy_button.clicked.connect(self._copy_report)
        toolbar.addWidget(copy_button)
        outer.addLayout(toolbar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(2, 2, 2, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # -- pipeline -------------------------------------------------------
        pipeline_box = QGroupBox("Pipeline")
        self.pipeline = KeyValueGrid()
        for key, label in (
            ("primary", "Primary status"),
            ("flags", "All flags"),
            ("loop_fps", "Inference loop"),
            ("capture_fps", "Camera fps"),
            ("inference_ms", "Inference time"),
            ("pose_model", "Pose model"),
            ("pose_delegate", "Pose delegate"),
            ("engine_ms", "Engine time"),
            ("transform_ms", "Transform time"),
            ("filter_ms", "Filter time"),
            ("latency_ms", "Frame latency"),
            ("confidence", "Pose confidence"),
            ("dropped", "Dropped frames"),
            ("errors", "Inference errors"),
            ("uptime", "Uptime"),
            ("error", "Last error"),
        ):
            self.pipeline.add(key, label)
        box_layout = QVBoxLayout(pipeline_box)
        box_layout.addWidget(self.pipeline)
        grid.addWidget(pipeline_box, 0, 0)

        # -- validation -----------------------------------------------------
        validation_box = QGroupBox("Validation")
        self.validation = KeyValueGrid()
        for key, label in (
            ("detected", "Person detected"),
            ("ok", "Geometry valid"),
            ("full", "Full body visible"),
            ("confidence", "Core confidence"),
            ("issues", "Issues"),
        ):
            self.validation.add(key, label)
        v_layout = QVBoxLayout(validation_box)
        v_layout.addWidget(self.validation)
        grid.addWidget(validation_box, 0, 1)

        # -- coordinate chain ----------------------------------------------
        coord_box = QGroupBox("Coordinate chain (MediaPipe -> VRChat)")
        self.coord = KeyValueGrid()
        for key, label in (
            ("mp_hip", "1. MediaPipe hip"),
            ("axis_hip", "2. Axis frame hip"),
            ("axis_ankles", "2. Axis frame ankles"),
            ("scaled_hip", "3. Scaled hip"),
            ("root", "4. Root translation"),
            ("final_hip", "5. Final hip"),
            ("final_ankles", "5. Final ankles"),
            ("scale", "Body scale"),
            ("depth", "Depth scale"),
            ("yaw", "Global yaw"),
            ("ground", "Ground contact"),
            ("hip_mode", "Hip height mode"),
            ("ankle_ref", "Ankle reference"),
            ("floor_error", "Foot floor error"),
            ("warnings", "Transform warnings"),
        ):
            self.coord.add(key, label)
        c_layout = QVBoxLayout(coord_box)
        c_layout.addWidget(self.coord)
        grid.addWidget(coord_box, 1, 0)

        # -- OSC ------------------------------------------------------------
        osc_box = QGroupBox("OSC transmission")
        self.osc = KeyValueGrid()
        for key, label in (
            ("enabled", "Enabled"),
            ("destination", "Destination"),
            ("rate", "Configured rate"),
            ("effective", "Effective rate"),
            ("test", "Test mode"),
            ("emergency", "Emergency stop"),
            ("sent", "Messages sent"),
            ("frames", "Frames sent"),
            ("errors", "Send errors"),
            ("skipped", "Skipped (no data)"),
            ("dropped", "Dropped updates"),
            ("last_send", "Last send"),
            ("last_error", "Last error"),
            ("calibration", "Calibration gate"),
        ):
            self.osc.add(key, label)
        o_layout = QVBoxLayout(osc_box)
        o_layout.addWidget(self.osc)
        grid.addWidget(osc_box, 1, 1)

        # -- OSC log --------------------------------------------------------
        log_box = QGroupBox("Last OSC messages")
        log_layout = QVBoxLayout(log_box)
        self.osc_log = OscLogTable()
        self.osc_log.setMinimumHeight(210)
        log_layout.addWidget(self.osc_log)
        grid.addWidget(log_box, 2, 0, 1, 2)

        grid.setRowStretch(2, 1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    # ------------------------------------------------------------------
    def update_from(self, snapshot: T.PipelineSnapshot) -> None:
        self._snapshot = snapshot
        primary = snapshot.statuses.primary
        self._headline.setText(
            f"seq {snapshot.seq}  |  {primary.label}  |  {snapshot.timestamp - self._clock_start:.1f}s since start"
        )
        self._headline.setStyleSheet(f"color: {TEXT_DIM};")

        metrics = snapshot.metrics
        self.pipeline.set("primary", primary.label)
        flags = sorted(f.code for f in snapshot.statuses.flags)
        self.pipeline.set("flags", ", ".join(flags) if flags else "--")
        self.pipeline.set("loop_fps", _num(metrics.get("loop_fps"), 1, " Hz"))
        self.pipeline.set("capture_fps", _num(metrics.get("capture_fps"), 1, " fps"))
        self.pipeline.set("inference_ms", _num(metrics.get("inference_ms"), 1, " ms"))
        self.pipeline.set("pose_model", snapshot.pose_model)
        self.pipeline.set("pose_delegate", snapshot.pose_delegate)
        self.pipeline.set("engine_ms", _num(metrics.get("engine_ms"), 2, " ms"))
        self.pipeline.set("transform_ms", _num(metrics.get("transform_ms"), 3, " ms"))
        self.pipeline.set("filter_ms", _num(metrics.get("filter_ms"), 3, " ms"))
        self.pipeline.set("latency_ms", _num(metrics.get("latency_ms"), 1, " ms"))
        self.pipeline.set("confidence", _num(metrics.get("confidence"), 2))
        self.pipeline.set("dropped", _num(metrics.get("dropped_frames"), 0))
        self.pipeline.set("errors", _num(metrics.get("inference_errors"), 0))
        self.pipeline.set("uptime", _num(metrics.get("uptime_s"), 0, " s"))
        self.pipeline.set("error", snapshot.error or "none",
                          ERROR if snapshot.error else TEXT)

        validation = snapshot.validation
        if validation is None:
            for key in ("detected", "ok", "full", "confidence", "issues"):
                self.validation.set(key, "--")
        else:
            self.validation.set("detected", _yes(validation.detected),
                                OK if validation.detected else WARN)
            self.validation.set("ok", _yes(validation.ok), OK if validation.ok else ERROR)
            self.validation.set("full", _yes(validation.full_body_visible),
                                OK if validation.full_body_visible else WARN)
            self.validation.set("confidence", _num(validation.confidence, 3))
            details = list(validation.issues)
            if validation.missing:
                names = ", ".join(
                    T.LANDMARK_NAMES.get(i, str(i)) for i in validation.missing
                )
                details.append(f"missing landmarks: {names}")
            if validation.low_confidence:
                names = ", ".join(
                    T.LANDMARK_NAMES.get(i, str(i)) for i in validation.low_confidence
                )
                details.append(f"low confidence: {names}")
            issues = "; ".join(details) if details else "none"
            self.validation.set("issues", issues, WARN if validation.issues else TEXT)

        self._update_coordinates(snapshot)
        self._update_osc(snapshot)

    # ------------------------------------------------------------------
    def _update_coordinates(self, snapshot: T.PipelineSnapshot) -> None:
        body = snapshot.body
        transformed = snapshot.transformed
        trace = transformed.trace if transformed is not None else None
        if body is None or trace is None:
            for key in (
                "mp_hip", "axis_hip", "axis_ankles", "scaled_hip", "root", "final_hip",
                "final_ankles", "scale", "depth", "yaw", "ground", "hip_mode",
                "ankle_ref", "floor_error", "warnings",
            ):
                self.coord.set(key, "--")
            return

        self.coord.set("mp_hip", _vec(body.joints["hip_mid"], 4))
        self.coord.set("axis_hip", _vec(trace.axis_hip, 4))
        self.coord.set(
            "axis_ankles",
            f"L{_vec(trace.axis_ankle_left, 2)} R{_vec(trace.axis_ankle_right, 2)}",
        )
        self.coord.set("scaled_hip", _vec(trace.scaled_hip, 4))
        self.coord.set("root", _vec(trace.root_offset, 4))
        self.coord.set("final_hip", _vec(trace.final_hip, 3))
        self.coord.set(
            "final_ankles",
            f"L{_vec(trace.final_ankle_left, 3)} R{_vec(trace.final_ankle_right, 3)}",
        )
        self.coord.set("scale", f"{trace.scale:.4f}")
        self.coord.set("depth", f"{trace.depth_scale:.3f}")
        self.coord.set("yaw", f"{trace.yaw_deg:+.1f} deg")
        self.coord.set("ground", _yes(trace.ground_contact))
        self.coord.set(
            "hip_mode",
            "ground contact (derived)" if trace.ground_contact else "fixed calibrated",
        )
        self.coord.set("ankle_ref", f"{trace.ankle_ref_m:.3f} m")

        ankles = [
            float(trace.final_ankle_left[1]),
            float(trace.final_ankle_right[1]),
        ]
        lowest = min(ankles)
        error = abs(lowest - float(trace.ankle_ref_m))
        self.coord.set(
            "floor_error",
            f"{error * 1000:.0f} mm",
            OK if error <= 0.02 else WARN,
        )
        warnings = transformed.warnings
        self.coord.set("warnings", "; ".join(warnings) if warnings else "none",
                       WARN if warnings else TEXT)

    def _update_osc(self, snapshot: T.PipelineSnapshot) -> None:
        osc = snapshot.osc
        now = time.monotonic()
        self.osc.set("enabled", _yes(osc.get("enabled", False)),
                     OK if osc.get("enabled") else TEXT_DIM)
        self.osc.set("destination", f"{osc.get('host', '?')}:{osc.get('port', '?')}")
        self.osc.set("rate", _num(osc.get("rate_hz"), 1, " Hz"))
        self.osc.set("effective", _num(osc.get("effective_rate"), 1, " Hz"))
        self.osc.set("test", _yes(osc.get("test_mode", False)),
                     WARN if osc.get("test_mode") else TEXT)
        self.osc.set("emergency", _yes(osc.get("emergency", False)),
                     ERROR if osc.get("emergency") else TEXT)
        self.osc.set("sent", _num(osc.get("sent_messages"), 0))
        self.osc.set("frames", _num(osc.get("sent_frames"), 0))
        self.osc.set("errors", _num(osc.get("errors"), 0),
                     ERROR if osc.get("errors") else TEXT)
        self.osc.set("skipped", _num(osc.get("skipped_no_data"), 0))
        self.osc.set("dropped", _num(osc.get("dropped_updates"), 0))
        last = float(osc.get("last_send_time", 0.0) or 0.0)
        if last > 0:
            self.osc.set("last_send", f"{max(0.0, now - last) * 1000:.0f} ms ago")
        else:
            self.osc.set("last_send", "never")
        self.osc.set("last_error", str(osc.get("last_error") or "none"),
                     ERROR if osc.get("last_error") else TEXT)
        calib = snapshot.calibration or {}
        if not calib.get("required", True):
            text, color = "not required", TEXT_DIM
        elif calib.get("ready"):
            text, color = "ready", OK
        else:
            text, color = "optional, not yet calibrated", WARN
        self.osc.set("calibration", text, color)

        self.osc_log.update_from(osc.get("recent", []), self._clock_start)

    # ------------------------------------------------------------------
    def _copy_report(self) -> None:
        if self._snapshot is None:
            return
        snapshot = self._snapshot
        lines = [
            "CamTrackVR diagnostics",
            f"seq={snapshot.seq} time={snapshot.timestamp:.3f}",
            f"statuses={sorted(f.code for f in snapshot.statuses.flags)}",
            f"metrics={json.dumps({k: round(float(v), 3) for k, v in snapshot.metrics.items()}, indent=2)}",
            f"pose_model={snapshot.pose_model}",
            f"pose_delegate={snapshot.pose_delegate}",
            f"osc={json.dumps({k: v for k, v in snapshot.osc.items() if k != 'recent'}, indent=2, default=str)}",
            f"calibration={json.dumps(snapshot.calibration, indent=2, default=str)}",
            f"error={snapshot.error}",
        ]
        if snapshot.transformed is not None:
            trace = snapshot.transformed.trace
            lines.append(
                "trace="
                + json.dumps(
                    {
                        "root_offset": [round(float(v), 4) for v in trace.root_offset],
                        "scale": trace.scale,
                        "depth_scale": trace.depth_scale,
                        "yaw_deg": trace.yaw_deg,
                        "hip_height_m": trace.hip_height_m,
                        "ankle_ref_m": trace.ankle_ref_m,
                        "ground_contact": trace.ground_contact,
                    },
                    indent=2,
                )
            )
        if snapshot.trackers is not None:
            for sample in sorted(snapshot.trackers.samples.values(), key=lambda s: s.tracker_id):
                lines.append(
                    f"tracker {sample.tracker_id} {sample.role.value} "
                    f"pos={np.round(sample.position, 4).tolist()} "
                    f"euler={np.round(sample.euler_deg, 2).tolist()} "
                    f"conf={sample.confidence:.2f} valid={sample.valid} stale={sample.stale}"
                )
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText("\n".join(lines))
        self._headline.setText("Diagnostics copied to the clipboard")
