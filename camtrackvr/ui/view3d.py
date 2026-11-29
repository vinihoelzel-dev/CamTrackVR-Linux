"""Independent 3D view of the *final outgoing* tracker coordinates.

This widget deliberately reads only ``snapshot.transformed`` and
``snapshot.trackers`` — i.e. the exact numbers handed to the OSC layer.  It is
therefore an honest picture of what VRChat receives, not a re-projection of the
camera image.

No OpenGL dependency: a small painter's-algorithm renderer with an orbit camera
keeps the app portable and testable on a headless machine.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..core import types as T
from ..core.landmark_processor import POSE_CONNECTIONS
from .theme import ACCENT, BORDER, PANEL, TEXT, TEXT_DIM, mono_font, tracker_color

FACE_HIDDEN = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 17, 18, 19, 20, 21, 22}


class Tracker3DView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(False)
        self._yaw = -34.0
        self._pitch = 15.0
        self._distance = 3.6
        self._target = np.array([0.0, 0.90, 0.0])
        self._defaults = (self._yaw, self._pitch, self._distance, self._target.copy())

        self._landmarks: np.ndarray | None = None
        self._trackers: list[T.TrackerSample] = []
        self._show_skeleton = True
        self._show_floor = True
        self._show_labels = True
        self._last_drag: QPointF | None = None

    # ------------------------------------------------------------------
    def set_snapshot(self, snapshot: T.PipelineSnapshot, show_skeleton: bool = True,
                     show_floor: bool = True, show_labels: bool = True) -> None:
        transformed = snapshot.transformed
        self._landmarks = None if transformed is None else np.asarray(transformed.landmarks, dtype=float)
        self._trackers = (
            sorted(snapshot.trackers.samples.values(), key=lambda s: s.tracker_id)
            if snapshot.trackers is not None
            else []
        )
        self._show_skeleton = show_skeleton
        self._show_floor = show_floor
        self._show_labels = show_labels
        if transformed is not None:
            # Keep the body in frame as the hip moves up and down.
            self._target[1] = max(0.75, min(1.35, float(transformed.joints["hip_mid"][1])))
        self.update()

    def reset_view(self) -> None:
        self._yaw, self._pitch, self._distance, target = self._defaults
        self._target = target.copy()
        self.update()

    def clear(self) -> None:
        self._landmarks = None
        self._trackers = []
        self.update()

    # ------------------------------------------------------------------
    # camera
    # ------------------------------------------------------------------
    def _camera(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        offset = np.array(
            [math.cos(pitch) * math.sin(yaw), math.sin(pitch), math.cos(pitch) * math.cos(yaw)]
        ) * self._distance
        eye = self._target + offset
        forward = self._target - eye
        n = float(np.linalg.norm(forward))
        forward = forward / n if n > 1e-6 else np.array([0.0, 0.0, -1.0])
        right = np.cross(forward, np.array([0.0, 1.0, 0.0]))
        n = float(np.linalg.norm(right))
        right = right / n if n > 1e-6 else np.array([1.0, 0.0, 0.0])
        up = np.cross(right, forward)
        return eye, right, up, forward

    def _project(self, point: np.ndarray, eye, right, up, forward) -> tuple[QPointF, float] | None:
        rel = np.asarray(point, dtype=float) - eye
        x = float(np.dot(rel, right))
        y = float(np.dot(rel, up))
        z = float(np.dot(rel, forward))
        if z <= 0.08 or not math.isfinite(z):
            return None
        fov = math.radians(46.0)
        focal = 0.5 * self.height() / math.tan(fov * 0.5)
        sx = self.width() * 0.5 + focal * x / z
        sy = self.height() * 0.5 - focal * y / z
        return QPointF(sx, sy), z

    # ------------------------------------------------------------------
    # painting
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, QColor("#0a0e13"))
        gradient.setColorAt(1.0, QColor("#141c25"))
        painter.fillRect(self.rect(), gradient)

        eye, right, up, forward = self._camera()

        if self._show_floor:
            self._draw_floor(painter, eye, right, up, forward)
        self._draw_axes(painter, eye, right, up, forward)
        self._draw_origin(painter, eye, right, up, forward)
        if self._show_skeleton and self._landmarks is not None:
            self._draw_skeleton(painter, eye, right, up, forward)
        self._draw_trackers(painter, eye, right, up, forward)
        self._draw_hud(painter)

        if self._landmarks is None and not self._trackers:
            painter.setPen(QPen(QColor(TEXT_DIM)))
            painter.setFont(mono_font(10))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for tracker data")
        painter.end()

    # ------------------------------------------------------------------
    def _line(self, painter: QPainter, a, b, color: QColor, width: float = 1.0,
              eye=None, right=None, up=None, forward=None) -> None:
        pa = self._project(a, eye, right, up, forward)
        pb = self._project(b, eye, right, up, forward)
        if pa is None or pb is None:
            return
        painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(pa[0], pb[0])

    def _draw_floor(self, painter: QPainter, eye, right, up, forward) -> None:
        extent = 2.0
        corners = [
            np.array([-extent, 0.0, -extent]),
            np.array([extent, 0.0, -extent]),
            np.array([extent, 0.0, extent]),
            np.array([-extent, 0.0, extent]),
        ]
        projected = [self._project(c, eye, right, up, forward) for c in corners]
        if all(p is not None for p in projected):
            polygon = QPolygonF([p[0] for p in projected if p is not None])
            painter.setPen(QPen(QColor("#243140"), 1.0))
            painter.setBrush(QColor(18, 26, 34, 170))
            painter.drawPolygon(polygon)

        step = 0.5
        count = int(extent / step)
        for i in range(-count, count + 1):
            v = i * step
            major = i == 0
            color = QColor("#2e4356") if major else QColor("#1d2833")
            width = 1.4 if major else 1.0
            self._line(painter, np.array([v, 0.0, -extent]), np.array([v, 0.0, extent]),
                       color, width, eye, right, up, forward)
            self._line(painter, np.array([-extent, 0.0, v]), np.array([extent, 0.0, v]),
                       color, width, eye, right, up, forward)

        # 1 m ruler marks
        painter.setFont(mono_font(7))
        painter.setPen(QPen(QColor("#4a6074")))
        for i in (-2, -1, 1, 2):
            p = self._project(np.array([float(i), 0.0, extent]), eye, right, up, forward)
            if p is not None:
                painter.drawText(p[0] + QPointF(3, 10), f"{i:+d} m")

    def _draw_axes(self, painter: QPainter, eye, right, up, forward) -> None:
        origin = np.zeros(3)
        length = 0.45
        axes = (
            (np.array([length, 0, 0]), QColor("#ff6b6b"), "X"),
            (np.array([0, length, 0]), QColor("#3ecf8e"), "Y"),
            (np.array([0, 0, length]), QColor("#4cc2ff"), "Z"),
        )
        painter.setFont(mono_font(8, bold=True))
        for vector, color, label in axes:
            self._line(painter, origin, vector, color, 2.0, eye, right, up, forward)
            tip = self._project(vector * 1.12, eye, right, up, forward)
            if tip is not None:
                painter.setPen(QPen(color))
                painter.drawText(tip[0], label)

    def _draw_origin(self, painter: QPainter, eye, right, up, forward) -> None:
        p = self._project(np.zeros(3), eye, right, up, forward)
        if p is None:
            return
        painter.setPen(QPen(QColor("#ffffff"), 1.2))
        painter.setBrush(QBrush(QColor("#0a0e13")))
        painter.drawEllipse(p[0], 3.5, 3.5)
        painter.setFont(mono_font(7))
        painter.setPen(QPen(QColor("#8b98a9")))
        painter.drawText(p[0] + QPointF(6, 13), "floor origin")

    def _draw_skeleton(self, painter: QPainter, eye, right, up, forward) -> None:
        landmarks = self._landmarks
        if landmarks is None or landmarks.shape[0] < T.NUM_LANDMARKS:
            return
        for a, b in POSE_CONNECTIONS:
            if a in FACE_HIDDEN or b in FACE_HIDDEN:
                continue
            self._line(painter, landmarks[a], landmarks[b], QColor(120, 190, 240, 210), 1.8,
                       eye, right, up, forward)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(200, 225, 255, 180))
        for i in range(T.NUM_LANDMARKS):
            if i in FACE_HIDDEN:
                continue
            p = self._project(landmarks[i], eye, right, up, forward)
            if p is not None:
                painter.drawEllipse(p[0], 1.8, 1.8)

    def _draw_trackers(self, painter: QPainter, eye, right, up, forward) -> None:
        painter.setFont(mono_font(8, bold=True))
        metrics = painter.fontMetrics()
        half = 0.032
        for sample in self._trackers:
            color = tracker_color(sample.role.value)
            if not sample.valid:
                color = QColor("#ff6b6b")
            elif sample.stale:
                color = QColor("#f5b544")

            pos = np.asarray(sample.position, dtype=float)
            rotation = np.asarray(sample.rotation_matrix, dtype=float).reshape(3, 3)
            corners = []
            for sx in (-1, 1):
                for sy in (-1, 1):
                    for sz in (-1, 1):
                        corners.append(pos + rotation @ (np.array([sx, sy, sz], dtype=float) * half))
            projected = [self._project(c, eye, right, up, forward) for c in corners]
            edges = (
                (0, 1), (0, 2), (1, 3), (2, 3),
                (4, 5), (4, 6), (5, 7), (6, 7),
                (0, 4), (1, 5), (2, 6), (3, 7),
            )
            painter.setPen(QPen(color, 1.6))
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 60))
            for a, b in edges:
                if projected[a] is not None and projected[b] is not None:
                    painter.drawLine(projected[a][0], projected[b][0])

            center = self._project(pos, eye, right, up, forward)
            if center is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                painter.drawEllipse(center[0], 3.0, 3.0)
                # +Z direction of the tracker (its forward axis).
                tip = self._project(pos + rotation @ np.array([0.0, 0.0, 0.11]),
                                    eye, right, up, forward)
                if tip is not None:
                    painter.setPen(QPen(color, 2.0))
                    painter.drawLine(center[0], tip[0])

                if self._show_labels:
                    label = f"{sample.tracker_id} {sample.role.label.upper()}"
                    value = f"({pos[0]:+.2f}, {pos[1]:+.2f}, {pos[2]:+.2f})"
                    w = max(metrics.horizontalAdvance(label), metrics.horizontalAdvance(value)) + 14
                    h = metrics.height() * 2 + 8
                    x = min(max(6.0, center[0].x() + 10), self.width() - w - 6)
                    y = min(max(6.0, center[0].y() - h - 6), self.height() - h - 6)
                    box = QRectF(x, y, w, h)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(5, 8, 12, 210))
                    painter.drawRoundedRect(box, 4, 4)
                    painter.setPen(QPen(color))
                    painter.drawText(box.adjusted(7, 3, -4, -2), Qt.AlignmentFlag.AlignLeft,
                                     label)
                    painter.setPen(QPen(QColor(TEXT_DIM)))
                    painter.drawText(box.adjusted(7, 3 + metrics.height(), -4, -2),
                                     Qt.AlignmentFlag.AlignLeft, value)

    def _draw_hud(self, painter: QPainter) -> None:
        painter.setFont(mono_font(8))
        painter.setPen(QPen(QColor(TEXT_DIM)))
        painter.drawText(
            QRectF(10, 8, self.width() - 20, 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "Outgoing VRChat coordinates  -  drag to orbit, wheel to zoom, double-click to reset",
        )
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)

    # ------------------------------------------------------------------
    # interaction
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._last_drag is None:
            return
        delta = event.position() - self._last_drag
        self._last_drag = event.position()
        self._yaw = (self._yaw - delta.x() * 0.45) % 360.0
        self._pitch = max(-5.0, min(85.0, self._pitch + delta.y() * 0.35))
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._last_drag = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.reset_view()

    def wheelEvent(self, event) -> None:  # noqa: N802
        steps = event.angleDelta().y() / 120.0
        self._distance = max(1.2, min(8.0, self._distance * math.exp(-steps * 0.12)))
        self.update()
