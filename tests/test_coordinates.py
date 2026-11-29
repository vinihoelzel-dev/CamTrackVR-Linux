import numpy as np

from camtrackvr.core.coordinate_transform import CoordinateTransformer, TransformSettings
from camtrackvr.core.synthetic import SyntheticPoseSource
from camtrackvr.core.landmark_processor import LandmarkProcessor


def test_synthetic_world_geometry():
    source = SyntheticPoseSource()
    frame = source.next_frame(1, 0.0)
    body = LandmarkProcessor().build_body(frame)
    assert body is not None
    transformed = CoordinateTransformer(TransformSettings()).transform_body(body)
    # The MediaPipe world hip is exact origin 0.  The transform test then adds
    # the calibrated ground root, so final hip Y is not expected to be 0.
    axis_hip = CoordinateTransformer(TransformSettings()).to_axis_frame(body.joints["hip_mid"])
    assert np.linalg.norm(axis_hip - np.zeros(3)) < 1e-9
    assert transformed.joints["shoulder_mid"][1] > transformed.joints["hip_mid"][1]
    assert transformed.joints["ankle_left"][1] < transformed.joints["hip_mid"][1]
    assert transformed.joints["ankle_left"][0] < transformed.joints["ankle_right"][0]
    assert np.all(np.isfinite(transformed.landmarks))


def test_axis_inversion_and_yaw():
    mp = np.array([1.0, -2.0, 3.0])
    normal = CoordinateTransformer(TransformSettings()).to_axis_frame(mp)
    inverted = CoordinateTransformer(TransformSettings(invert_x=True)).to_axis_frame(mp)
    assert np.array_equal(normal, np.array([-1.0, 2.0, -3.0]))
    assert np.array_equal(inverted, np.array([1.0, 2.0, -3.0]))


def test_rotation_euler_is_finite():
    from camtrackvr.core.math3d import matrix_from_euler_zxy_deg, euler_zxy_from_matrix
    for e in ([0, 0, 0], [30, -45, 20], [-30, 180, 10]):
        matrix = matrix_from_euler_zxy_deg(e)
        recovered = euler_zxy_from_matrix(matrix)
        assert np.all(np.isfinite(matrix))
        assert np.all(np.isfinite(recovered))
