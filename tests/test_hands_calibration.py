import json

import pytest

from camtrackvr.hands import calibration
from camtrackvr.hands.cli import _resolve_palm_length, build_parser
from camtrackvr.hands.estimator import PALM_LENGTH_M


def test_palm_length_from_samples_inverts_the_depth_formula():
    focal = 600.0
    distance = 0.40
    true_length = 0.085
    apparent = focal * true_length / distance  # px, from depth = f * L / px
    length = calibration.palm_length_from_samples([apparent] * 20, distance, focal)
    assert length == pytest.approx(true_length)


def test_palm_length_rejects_few_noisy_or_implausible_samples():
    with pytest.raises(ValueError, match="usable samples"):
        calibration.palm_length_from_samples([100.0] * 5, 0.4, 600.0)
    noisy = [80.0, 140.0] * 10
    with pytest.raises(ValueError, match="varied"):
        calibration.palm_length_from_samples(noisy, 0.4, 600.0)
    with pytest.raises(ValueError, match="implausible"):
        calibration.palm_length_from_samples([400.0] * 20, 0.4, 600.0)
    with pytest.raises(ValueError):
        calibration.palm_length_from_samples([100.0] * 20, 0.0, 600.0)


def test_save_and_load_round_trip_and_invalid_files(tmp_path):
    target = tmp_path / "sub" / "hand_calibration.json"
    assert calibration.load_palm_length(target) is None
    calibration.save_palm_length(0.0873, 0.4, target)
    assert calibration.load_palm_length(target) == pytest.approx(0.0873)

    target.write_text("not json", encoding="utf-8")
    assert calibration.load_palm_length(target) is None
    target.write_text(json.dumps({"palm_length_m": 5.0}), encoding="utf-8")
    assert calibration.load_palm_length(target) is None


def test_cli_palm_length_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(calibration, "hand_calibration_path", lambda: tmp_path / "hc.json")
    assert build_parser().parse_args([]).palm_length is None
    assert _resolve_palm_length(None) == PALM_LENGTH_M
    calibration.save_palm_length(0.081, 0.4)
    assert _resolve_palm_length(None) == pytest.approx(0.081)
    assert _resolve_palm_length(0.1) == 0.1
    assert build_parser().parse_args(["--calibrate-palm", "0.4"]).calibrate_palm == 0.4
