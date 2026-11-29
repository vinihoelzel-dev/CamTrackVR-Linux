"""Camera preview with skeleton and tracker overlays."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..core import types as T
from ..core.landmark_processor import POSE_CONNECTIONS
from .theme import ACCENT, BORDER, PANEL, TEXT, TEXT_DIM, mono_font, tracker_color

HIDDEN = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 17, 18, 19, 20, 21, 22}


class CameraPreview(QWidget):
    """Aspect-fit preview; never blocks the UI thread."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._pose: T.PoseFrame | None = None
        self._overlays: list[tuple[int, str, float, float, str]] = []
        self._show_skeleton = True
        self._show_labels = True
        self._image_rect = QRectF()
        self._status = ""
        self._fps = 0.0
        self._error = ""

    # ------------------------------------------------------------------
    def set_snapshot(self, snapshot: T.PipelineSnapshot, show_skeleton: bool = True,
                     show_labels: bool = True) -> None:
        self._show_skeleton = show_skeleton
        self._show_labels = show_labels
        self._pose = snapshot.pose_frame
        self._error = snapshot.error or ""
        self._fps = float(snapshot.metrics.get("capture_fps", 0.0))
        self._status = self._status_text(snapshot)

        frame = snapshot.preview_bgr
        if frame is not None and getattr(frame, "size", 0):
            self._image = _to_qimage(frame)
        elif snapshot.pose_frame is None:
            self._image = None

        self._overlays = _overlay_points(snapshot)
        self.update()

    @staticmethod
    def _status_text(snapshot: T.PipelineSnapshot) -> str:
        cam = snapshot.camera
        if snapshot.error:
            return snapshot.error[:90]
        if cam.connected:
            return f"{cam.width}x{cam.height}  {cam.fps:.1f} fps  {cam.backend}"
        return cam.message or "camera not connected"

    def clear(self) -> None:
        self._image = None
        self._pose = None
        self._overlays = []
        self._status = "stopped"
        self.update()

    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(PANEL))

        if self._image is None:
            self._draw_placeholder(painter)
            self._draw_border(painter)
            return

        rect = self._fit_rect(self._image.width(), self._image.height())
        self._image_rect = rect
        painter.drawImage(rect, self._image)

        if self._pose is not None and self._show_skeleton:
            self._draw_skeleton(painter, rect)
        if self._overlays and self._show_labels:
            self._draw_trackers(painter, rect)
        self._draw_badge(painter, rect)
        self._draw_border(painter)

    # ------------------------------------------------------------------
    def _fit_rect(self, width: int, height: int) -> QRectF:
        margin = 6.0
        available_w = max(1.0, self.width() - margin * 2)
        available_h = max(1.0, self.height() - margin * 2)
        scale = min(available_w / max(1, width), available_h / max(1, height))
        w = width * scale
        h = height * scale
        x = (self.width() - w) * 0.5
        y = (self.height() - h) * 0.5
        return QRectF(x, y, w, h)

    def _draw_border(self, painter: QPainter) -> None:
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = self._image_rect if self._image is not None else QRectF(self.rect()).adjusted(6, 6, -6, -6)
        painter.drawRoundedRect(rect, 6, 6)

    def _draw_placeholder(self, painter: QPainter) -> None:
        painter.setPen(QPen(QColor(TEXT_DIM)))
        font = QFont("Segoe UI", 13)
        painter.setFont(font)
        painter.drawText(
            self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            "No camera frame\n\nStart tracking to open the camera",
        )
        if self._error:
            painter.setPen(QPen(QColor("#ff6b6b")))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(
                self.rect().adjusted(20, 0, -20, -30),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                self._error[:160],
            )

    def _draw_skeleton(self, painter: QPainter, rect: QRectF) -> None:
        pose = self._pose
        if pose is None:
            return
        landmarks = pose.image_landmarks
        if landmarks.ndim != 2 or landmarks.shape[0] < T.NUM_LANDMARKS:
            return
        width = rect.width()
        height = rect.height()
        points = [
            QPointF(rect.left() + float(landmarks[i, 0]) * width,
                    rect.top() + float(landmarks[i, 1]) * height)
            for i in range(T.NUM_LANDMARKS)
        ]
        visibility = pose.image_visibility

        for a, b in POSE_CONNECTIONS:
            if a in HIDDEN or b in HIDDEN:
                continue
            conf = min(float(visibility[a]), float(visibility[b]))
            if conf < 0.35:
                continue
            if conf >= 0.75:
                color = QColor(120, 235, 170)
            elif conf >= 0.55:
                color = QColor(245, 200, 90)
            else:
                color = QColor(255, 120, 120)
            painter.setPen(QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(points[a], points[b])

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(ACCENT)))
        for i in range(T.NUM_LANDMARKS):
            if i in HIDDEN or float(visibility[i]) < 0.4:
                continue
            painter.drawEllipse(points[i], 2.2, 2.2)

    def _draw_trackers(self, painter: QPainter, rect: QRectF) -> None:
        pose = self._pose
        if pose is None:
            return
        landmarks = pose.image_landmarks
        if landmarks.ndim != 2 or landmarks.shape[0] < T.NUM_LANDMARKS:
            return
        painter.setFont(mono_font(8, bold=True))
        metrics = painter.fontMetrics()
        for tracker_id, role, u, v, state in self._overlays:
            x = rect.left() + u * rect.width()
            y = rect.top() + v * rect.height()
            color = tracker_color(role)
            painter.setPen(QPen(QColor("#05080c"), 3.0))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(x, y), 5.5, 5.5)
            painter.setPen(QPen(QColor("#05080c"), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x, y), 8.5, 8.5)

            label = f"{tracker_id} {role.replace('_', ' ').upper()}"
            text_w = metrics.horizontalAdvance(label) + 12
            text_h = metrics.height() + 4
            lx = min(max(rect.left() + 4, x + 10), rect.right() - text_w - 4)
            ly = min(max(rect.top() + 4, y - text_h - 8), rect.bottom() - text_h - 4)
            box = QRectF(lx, ly, text_w, text_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(5, 8, 12, 205))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QPen(QColor(color)))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
            if state:
                painter.setPen(QPen(QColor("#ffb3b3")))
                painter.drawText(
                    QRectF(lx, ly + text_h + 1, text_w, text_h),
                    Qt.AlignmentFlag.AlignCenter,
                    state,
                )

    def _draw_badge(self, painter: QPainter, rect: QRectF) -> None:
        text = self._status
        if self._fps > 0 and "fps" not in text:
            text = f"{text}  {self._fps:.1f} fps"
        if not text:
            return
        painter.setFont(mono_font(8))
        metrics = painter.fontMetrics()
        w = metrics.horizontalAdvance(text) + 16
        h = metrics.height() + 8
        box = QRectF(rect.left() + 8, rect.top() + 8, min(w, rect.width() - 16), h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(5, 8, 12, 190))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QPen(QColor(TEXT if not self._error else "#ff8f8f")))
        painter.drawText(box.adjusted(8, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, text)


def _to_qimage(bgr: np.ndarray) -> QImage:
    frame = np.ascontiguousarray(bgr)
    if frame.ndim == 2:
        frame = np.stack([frame] * 3, axis=2)
    rgb = np.ascontiguousarray(frame[:, :, ::-1])
    height, width = rgb.shape[:2]
    image = QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
    return image.copy()


def _overlay_points(snapshot: T.PipelineSnapshot) -> list[tuple[int, str, float, float, str]]:
    pose = snapshot.pose_frame
    trackers = snapshot.trackers
    if pose is None or trackers is None:
        return []
    landmarks = pose.image_landmarks
    if landmarks.ndim != 2 or landmarks.shape[0] < T.NUM_LANDMARKS:
        return []
    out: list[tuple[int, str, float, float, str]] = []
    for sample in sorted(trackers.samples.values(), key=lambda s: s.tracker_id):
        if sample.role == T.TrackerRole.HIP:
            u = (float(landmarks[T.LEFT_HIP, 0]) + float(landmarks[T.RIGHT_HIP, 0])) * 0.5
            v = (float(landmarks[T.LEFT_HIP, 1]) + float(landmarks[T.RIGHT_HIP, 1])) * 0.5
        elif sample.landmark_index >= 0:
            u = float(landmarks[sample.landmark_index, 0])
            v = float(landmarks[sample.landmark_index, 1])
        else:
            continue
        if not (np.isfinite(u) and np.isfinite(v)):
            continue
        state = ""
        if not sample.valid:
            state = "DROPPED"
        elif sample.stale:
            state = "STALE"
        out.append((sample.tracker_id, sample.role.value, float(u), float(v), state))
    return out
