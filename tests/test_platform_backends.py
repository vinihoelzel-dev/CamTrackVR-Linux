"""Platform-specific camera backend defaults and normalization."""

import sys

from camtrackvr.config import AppConfig
from camtrackvr.core import camera
from camtrackvr.platform_support import (
    available_backends,
    default_backend,
    normalize_backend,
)


class _FakeCV2:
    CAP_DSHOW = 700
    CAP_MSMF = 1400
    CAP_V4L2 = 200
    CAP_ANY = 0


def test_default_backend_matches_platform():
    assert default_backend() == ("dshow" if sys.platform == "win32" else "v4l2")


def test_available_backends_include_native_backend_first():
    backends = available_backends()
    assert backends[0] == default_backend()
    assert "any" in backends
    if sys.platform == "win32":
        assert "v4l2" not in backends
    else:
        assert "v4l2" in backends
        assert "dshow" not in backends


def test_normalize_backend_clamps_cross_platform_values():
    if sys.platform == "win32":
        assert normalize_backend("v4l2") == "dshow"
        assert normalize_backend("dshow") == "dshow"
    else:
        assert normalize_backend("dshow") == "v4l2"
        assert normalize_backend("msmf") == "v4l2"
        assert normalize_backend("v4l2") == "v4l2"
    assert normalize_backend("any") == "any"
    assert normalize_backend("bogus") == default_backend()


def test_backend_flag_uses_native_opencv_constant():
    if sys.platform == "win32":
        assert camera.backend_flag("dshow", _FakeCV2) == _FakeCV2.CAP_DSHOW
    else:
        assert camera.backend_flag("v4l2", _FakeCV2) == _FakeCV2.CAP_V4L2
        # A Windows-only value falls back to the native backend, not a bogus flag.
        assert camera.backend_flag("dshow", _FakeCV2) == _FakeCV2.CAP_V4L2
    assert camera.backend_flag("any", _FakeCV2) == _FakeCV2.CAP_ANY


def test_camera_scan_reports_missing_opencv(monkeypatch):
    monkeypatch.setattr(camera, "_cv2", None)

    result = camera.enumerate_cameras()

    assert len(result) == 1
    assert "OpenCV (cv2) is unavailable" in result[0].error


def test_config_normalizes_a_cross_platform_backend():
    if sys.platform == "win32":
        config = AppConfig.from_dict({"camera": {"backend": "v4l2"}})
        assert config.camera.backend == "dshow"
    else:
        config = AppConfig.from_dict({"camera": {"backend": "dshow"}})
        assert config.camera.backend == "v4l2"
