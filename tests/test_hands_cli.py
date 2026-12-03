from camtrackvr.hands.cli import build_parser
from camtrackvr.hands.estimator import CAMERA_20_FOCAL_SCALE, ULTRAWIDE_21_FOCAL_SCALE, HAND_CAMERA_FOCAL_SCALES


def test_camera_presets_match_the_measured_optics():
    # focal length / sensor width: 1.94/2.8 (camera 20) and 1.66/3.656 (camera 21)
    assert abs(CAMERA_20_FOCAL_SCALE - 1.94 / 2.8) < 1e-3
    assert abs(ULTRAWIDE_21_FOCAL_SCALE - 1.66 / 3.656) < 1e-3
    assert set(HAND_CAMERA_FOCAL_SCALES) == {"20", "21"}


def test_cli_defaults_to_camera_20_and_allows_overrides():
    args = build_parser().parse_args([])
    assert args.hand_camera == "20"
    assert args.focal_scale is None
    assert build_parser().parse_args(["--hand-camera", "21"]).hand_camera == "21"
    assert build_parser().parse_args(["--focal-scale", "0.5"]).focal_scale == 0.5
