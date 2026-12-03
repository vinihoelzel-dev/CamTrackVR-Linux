"""Live preview of MediaPipe hands and converted Monado-space landmarks."""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..hands.pipeline import HandPipelineStats
from ..hands.protocol import HAND_LANDMARKS
from .preview import to_qimage
from .theme import ACCENT, BORDER, PANEL, TEXT, TEXT_DIM, mono_font

# MediaPipe Hands landmark connections (21 landmarks, wrist-rooted).
HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)
HAND_COLORS = {"Left": QColor("#4cc2ff"), "Right": QColor("#c792ea")}


class HandsPreview(QWidget):
    """Aspect-fit camera preview with 2D and converted 3D hand overlays."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._image_landmarks: dict[str, np.ndarray] = {}
        self._hand_positions: dict[str, np.ndarray] = {}
        self._status = "Waiting for hand frames..."
        self._fps = 0.0
        self._inference_ms = 0.0
        self._error = ""

    def set_snapshot(self, snapshot: HandPipelineStats) -> None:
        if snapshot.preview_bgr is not None and snapshot.preview_bgr.size:
            self._image = to_qimage(snapshot.preview_bgr)
        self._image_landmarks = {
            label: points for label, points in snapshot.image_landmarks.items()
        }
        self._hand_positions = {
            label: points for label, points in snapshot.hand_positions.items()
        }
        self._fps = snapshot.fps
        self._inference_ms = snapshot.inference_ms
        self._error = snapshot.last_error
        age = time.monotonic() - snapshot.last_frame_monotonic if snapshot.last_frame_monotonic else None
        if age is not None and age > 0.75:
            self._image_landmarks = {}
            self._hand_positions = {}
            self._status = f"{snapshot.source}  signal stale ({age:.1f}s)"
        else:
            self._status = (
                f"{snapshot.source}  {snapshot.frames_out} frames  "
                f"{len(self._hand_positions)} hand(s)"
            )
        self.update()

    def clear(self) -> None:
        self._image = None
        self._image_landmarks.clear()
        self._hand_positions.clear()
        self._status = "stopped"
        self._fps = 0.0
        self._inference_ms = 0.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(PANEL))
        self._draw_inset(painter)
        self._draw_3d_panel(painter)
        self._draw_hud(painter)
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)

    def _draw_inset(self, painter: QPainter) -> None:
        panel = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        panel.setWidth(panel.width() * 0.46)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#080b10"))
        painter.drawRoundedRect(panel, 5, 5)
        if self._image is not None and not self._image.isNull():
            size = self._image.size()
            scale = min(panel.width() / size.width(), panel.height() / size.height())
            width, height = size.width() * scale, size.height() * scale
            target = QRectF(
                panel.left() + (panel.width() - width) * 0.5,
                panel.top() + (panel.height() - height) * 0.5,
                width,
                height,
            )
            painter.drawImage(target, self._image)
            self._draw_2d_hands(painter, target)
        else:
            painter.setPen(QColor(TEXT_DIM))
            painter.drawText(panel, Qt.AlignmentFlag.AlignCenter, "Waiting for camera frame")

    def _draw_2d_hands(self, painter: QPainter, rect: QRectF) -> None:
        for label, points in self._image_landmarks.items():
            if points.ndim != 2 or points.shape[0] < HAND_LANDMARKS:
                continue
            projected = [
                QPointF(rect.left() + float(p[0]) * rect.width(),
                        rect.top() + float(p[1]) * rect.height())
                for p in points[:HAND_LANDMARKS]
            ]
            color = HAND_COLORS.get(label, QColor(ACCENT))
            painter.setPen(QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for a, b in HAND_CONNECTIONS:
                painter.drawLine(projected[a], projected[b])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            for point in projected:
                painter.drawEllipse(point, 2.7, 2.7)
            painter.setPen(QColor(TEXT))
            painter.setFont(mono_font(8, bold=True))
            wrist = projected[0]
            painter.drawText(wrist + QPointF(6, -5), label.upper())

    def _draw_3d_panel(self, painter: QPainter) -> None:
        area = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        panel = QRectF(
            area.left() + area.width() * 0.49,
            area.top(),
            area.width() * 0.51,
            area.height(),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#10151c"))
        painter.drawRoundedRect(panel, 5, 5)
        painter.setPen(QColor(TEXT_DIM))
        painter.setFont(mono_font(8))
        painter.drawText(panel.adjusted(10, 8, -8, -8), Qt.AlignmentFlag.AlignTop,
                         "POST-CONVERSION · MONADO SPACE (metres)")

        center_x = panel.center().x()
        center_y = panel.center().y() + 5
        pixels_per_m = max(30.0, min(panel.width(), panel.height()) * 0.42)
        origin = QPointF(center_x, center_y)
        # Camera/runtime axes: X right, Y up, Z forward (away from the user).
        axis_points = {
            "X": QPointF(center_x + pixels_per_m * 0.42, center_y),
            "Y": QPointF(center_x, center_y - pixels_per_m * 0.42),
            "Z": QPointF(center_x - pixels_per_m * 0.25, center_y + pixels_per_m * 0.25),
        }
        for label, endpoint in axis_points.items():
            color = {"X": QColor("#ff6b6b"), "Y": QColor("#3ecf8e"), "Z": QColor("#4cc2ff")}[label]
            painter.setPen(QPen(color, 1.2))
            painter.drawLine(origin, endpoint)
            painter.drawText(endpoint + QPointF(3, -3), label)

        if not self._hand_positions:
            painter.setPen(QColor(TEXT_DIM))
            painter.drawText(panel.adjusted(8, 30, -8, -8), Qt.AlignmentFlag.AlignCenter,
                             "No detected hands")
            return

        painter.save()
        painter.setClipRect(panel.adjusted(4, 24, -4, -48))
        for label, points in self._hand_positions.items():
            if points.ndim != 2 or points.shape[0] < HAND_LANDMARKS:
                continue
            color = HAND_COLORS.get(label, QColor(ACCENT))
            projected = [
                QPointF(
                    center_x + (float(point[0]) - float(point[2]) * 0.5) * pixels_per_m,
                    center_y - (float(point[1]) + float(point[2]) * 0.35) * pixels_per_m,
                )
                for point in points[:HAND_LANDMARKS]
            ]
            painter.setPen(QPen(color, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for a, b in HAND_CONNECTIONS:
                painter.drawLine(projected[a], projected[b])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            for point in projected:
                painter.drawEllipse(point, 2.5, 2.5)
            wrist = points[0]
            painter.setPen(color)
            painter.setFont(mono_font(8, bold=True))
            painter.drawText(
                QRectF(panel.left() + 10, panel.bottom() - 38 + (0 if label == "Left" else 16),
                       panel.width() - 20, 16),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{label.upper()}  X {wrist[0]:+.2f}  Y {wrist[1]:+.2f}  Z {wrist[2]:+.2f} m",
            )
        painter.restore()

    def _draw_hud(self, painter: QPainter) -> None:
        text = self._status
        if self._fps > 0:
            text += f"  |  {self._fps:.1f} fps  |  {self._inference_ms:.1f} ms"
        painter.setFont(mono_font(8))
        metrics = painter.fontMetrics()
        width = min(self.width() - 24, metrics.horizontalAdvance(text) + 18)
        height = metrics.height() + 8
        box = QRectF(18, 18, max(20, width), height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(5, 8, 12, 205))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QColor("#ff8f8f" if self._error else TEXT))
        painter.drawText(box.adjusted(8, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, text)
        if self._error:
            painter.setPen(QColor("#ff8f8f"))
            painter.drawText(QRectF(18, 18 + height + 4, self.width() - 36, 36),
                             Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                             self._error[:140])
