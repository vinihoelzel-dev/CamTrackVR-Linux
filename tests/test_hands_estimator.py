import numpy as np

from camtrackvr.hands.estimator import HandEstimatorConfig, convert_landmarks
from camtrackvr.hands.protocol import HAND_LANDMARKS


def _synthetic_hand(width: int = 640, height: int = 360) -> tuple[np.ndarray, np.ndarray]:
    image = np.zeros((HAND_LANDMARKS, 3), dtype=float)
    world = np.zeros((HAND_LANDMARKS, 3), dtype=float)
    image[:, 0] = 0.5
    image[:, 1] = 0.5
    # Wrist to the four MCPs: 100 px at 640x360.
    for index in (5, 9, 13, 17):
        image[index, 0] += 100.0 / width
    world[:, 2] = 0.01
    return image, world


def test_convert_landmarks_uses_image_palm_size_for_depth():
    image, world = _synthetic_hand()
    result = convert_landmarks(image, world, "Right", 640, 360)

    assert result is not None
    assert result.shape == (HAND_LANDMARKS, 3)
    # focal (640) * 0.09 m / 100 px = 0.576 m, plus 0.01 m world Z offset.
    assert np.isclose(result[0, 2], -0.586)
    # Image Y grows downwards; Monado Y grows upwards.
    assert np.isclose(result[0, 1], 0.0)
    assert np.all(np.isfinite(result))


def test_convert_landmarks_maps_handedness_and_rejects_short_input():
    image, world = _synthetic_hand()
    left = convert_landmarks(image, world, "Left", 640, 360)
    assert left is not None

    assert convert_landmarks(image, world, "Unknown", 640, 360) is None
    assert convert_landmarks(image[:5], world[:5], "Left", 640, 360) is None


def test_focal_scale_changes_estimated_depth():
    image, world = _synthetic_hand()
    config = HandEstimatorConfig(focal_scale=0.5)
    result = convert_landmarks(image, world, "Left", 640, 360, config)

    assert result is not None
    assert np.isclose(result[0, 2], -0.298)


def test_convert_landmarks_accepts_mediapipe_containers():
    class Point:
        def __init__(self, x, y, z):
            self.x, self.y, self.z = x, y, z

    image, world = _synthetic_hand()
    mp_image = [Point(x, y, z) for x, y, z in image]
    mp_world = [Point(x, y, z) for x, y, z in world]

    result = convert_landmarks(mp_image, mp_world, "Right", 640, 360)

    assert result is not None
    assert np.allclose(result, convert_landmarks(image, world, "Right", 640, 360))
