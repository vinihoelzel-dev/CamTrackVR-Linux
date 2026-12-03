"""Minimal phone-camera viewer.

The Android HMD app sends one JPEG per UDP datagram (``PHF1`` on port 5505)
when PC-side hand tracking is enabled.  This window only shows the decoded
image: no skeleton, labels, badges or telemetry on top of the video.
"""

from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QMainWindow, QSizePolicy, QWidget

from ..hands.receiver import PhoneFrameReceiver
from .preview import to_qimage

log = logging.getLogger(__name__)


class PhoneImageView(QWidget):
    """Aspect-fit JPEG view with a plain black background."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._message = "Waiting for phone camera frames..."
        self._error = False

    def set_frame(self, image: QImage) -> None:
        self._image = image
        self._message = ""
        self._error = False
        self.update()

    def set_message(self, message: str, error: bool = False) -> None:
        self._image = None
        self._message = message
        self._error = bool(error)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))

        image = self._image
        if image is None or image.isNull():
            painter.setPen(QColor("#ff8f8f" if self._error else "#8a8f98"))
            painter.drawText(
                self.rect().adjusted(24, 24, -24, -24),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._message,
            )
            return

        size = image.size()
        available_w = max(1, self.width())
        available_h = max(1, self.height())
        scale = min(available_w / max(1, size.width()), available_h / max(1, size.height()))
        width = size.width() * scale
        height = size.height() * scale
        target = QRectF(
            (self.width() - width) * 0.5,
            (self.height() - height) * 0.5,
            width,
            height,
        )
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(target, image)


class PhoneCameraWindow(QMainWindow):
    """Receives ``PHF1`` JPEG datagrams and displays the image only."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 5505,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.port = int(port)
        self.setWindowTitle(f"CamTrackVR - Phone camera (UDP {self.port})")
        self.resize(960, 540)

        self.view = PhoneImageView()
        self.setCentralWidget(self.view)

        self._receiver = PhoneFrameReceiver(host=host, port=self.port)
        self._last_seq = -1
        self._decode_errors = 0
        self._reported_size: tuple[int, int] | None = None
        try:
            self._receiver.start()
        except OSError as exc:
            log.error("event=phone_camera_bind_failed port=%d error=%s", self.port, exc)
            self.view.set_message(
                f"Could not listen on UDP {self.port}: {exc}\n\n"
                "Close the other receiver (for example --phone-hands) and try again.",
                error=True,
            )

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self) -> None:
        frame = self._receiver.wait_for_new(self._last_seq, timeout=0.0)
        if frame is None:
            return
        self._last_seq = frame.seq

        image = _decode_jpeg(frame.jpeg)
        if image is None:
            self._decode_errors += 1
            log.warning(
                "event=phone_camera_decode_failed seq=%d bytes=%d errors=%d",
                frame.seq,
                len(frame.jpeg),
                self._decode_errors,
            )
            return

        self.view.set_frame(image)
        size = (frame.width, frame.height)
        if size != self._reported_size:
            self._reported_size = size
            self.setWindowTitle(f"CamTrackVR - Phone camera {size[0]}x{size[1]} (UDP {self.port})")

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self._timer.stop()
        self._receiver.stop()
        super().closeEvent(event)


def _decode_jpeg(jpeg: bytes) -> QImage | None:
    if not jpeg:
        return None
    try:
        import cv2
    except Exception:  # pragma: no cover - OpenCV is a hard dependency of the app
        return None
    buffer = np.frombuffer(jpeg, dtype=np.uint8)
    bgr = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    if bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    return to_qimage(bgr)
