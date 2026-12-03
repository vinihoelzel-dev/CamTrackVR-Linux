import numpy as np
from PySide6.QtWidgets import QApplication

from camtrackvr.hands.pipeline import HandPipelineStats
from camtrackvr.ui.hands_preview import HAND_CONNECTIONS, HandsPreview


def test_hands_preview_renders_image_and_post_conversion_landmarks():
    app = QApplication.instance() or QApplication([])
    view = HandsPreview()
    view.resize(1200, 700)

    image_points = np.zeros((21, 3), dtype=np.float32)
    image_points[:, 0] = np.linspace(0.3, 0.6, 21)
    image_points[:, 1] = np.linspace(0.2, 0.8, 21)
    world_points = np.zeros((21, 3), dtype=np.float32)
    world_points[:, 0] = np.linspace(-0.08, 0.08, 21)
    world_points[:, 1] = np.linspace(0.0, 0.12, 21)
    world_points[:, 2] = -0.5

    view.set_snapshot(
        HandPipelineStats(
            source="phone",
            frames_out=1,
            fps=10.0,
            inference_ms=42.0,
            preview_bgr=np.zeros((360, 640, 3), dtype=np.uint8),
            image_landmarks={"Left": image_points},
            hand_positions={"Left": world_points},
        )
    )
    view.show()
    app.processEvents()

    rendered = view.grab().toImage()
    assert rendered.width() == 1200
    assert rendered.height() == 700
    assert len(HAND_CONNECTIONS) >= 20
    assert view._status.endswith("1 hand(s)")
    view.close()
