import json
import os
import zipfile

import pytest

import camtrackvr.xrizer as xrizer


def test_isolated_install_metadata_and_library(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)

    root = xrizer.xrizer_install_dir()
    library = root / "bin/linux64/vrclient.so"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"fake-library")
    xrizer.xrizer_metadata_path().write_text(json.dumps({
        "version": "v0.6",
        "archive_sha256": xrizer.XRIZER_SHA256,
    }), encoding="utf-8")

    info = xrizer.installed_xrizer_info()

    assert info.installed is True
    assert info.version == "v0.6"
    assert info.library == str(library)


def test_missing_install_is_detected(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)

    info = xrizer.installed_xrizer_info()

    assert info.installed is False
    assert info.library is None


def test_remove_does_not_touch_global_openvrpaths(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    root = xrizer.xrizer_install_dir()
    root.mkdir(parents=True)
    (root / "bin").mkdir()
    xrizer.xrizer_metadata_path().write_text("{}", encoding="utf-8")

    global_openvrpaths = tmp_path / ".config/openvr/openvrpaths.vrpath"
    global_openvrpaths.parent.mkdir(parents=True)
    original = '{"runtime":["steamvr"]}'
    global_openvrpaths.write_text(original, encoding="utf-8")

    assert xrizer.remove_xrizer() is True
    assert global_openvrpaths.read_text(encoding="utf-8") == original


def test_build_launch_environment_is_application_scoped(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    root = xrizer.xrizer_install_dir()
    library = root / "bin/linux64/vrclient.so"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"fake-library")

    runtime = tmp_path / "monado/openxr_monado-dev.json"
    runtime.parent.mkdir(parents=True)
    runtime.write_text('{"runtime":{"name":"Monado","library_path":"./lib.so"}}', encoding="utf-8")

    old_runtime = os.environ.get("XR_RUNTIME_JSON")
    old_override = os.environ.get("VR_OVERRIDE")
    env = xrizer.build_launch_environment(runtime)

    assert env["XR_RUNTIME_JSON"] == str(runtime)
    assert env["VR_OVERRIDE"] == str(root)
    assert env["XDG_CONFIG_HOME"] == str(xrizer.xrizer_base_dir() / "openvr_config")
    assert (
        xrizer.xrizer_base_dir() / "openvr_config/openvr/openvrpaths.vrpath"
    ).is_file()
    assert "PRESSURE_VESSEL_FILESYSTEMS_RW" in env
    assert os.environ.get("XR_RUNTIME_JSON") == old_runtime
    assert os.environ.get("VR_OVERRIDE") == old_override


def test_build_launch_environment_rejects_missing_xrizer(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    runtime = tmp_path / "openxr_monado-dev.json"
    runtime.write_text("{}", encoding="utf-8")

    with pytest.raises(RuntimeError, match="xrizer"):
        xrizer.build_launch_environment(runtime)


def test_build_launch_environment_rejects_missing_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    root = xrizer.xrizer_install_dir()
    library = root / "bin/linux64/vrclient.so"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"fake-library")

    with pytest.raises(RuntimeError, match="Monado"):
        xrizer.build_launch_environment(tmp_path / "missing.json")


def test_install_rejects_hash_mismatch(monkeypatch, tmp_path):
    archive = tmp_path / "bad.zip"
    archive.write_bytes(b"bad archive")

    def bad_downloader(destination):
        destination.write_bytes(archive.read_bytes())

    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(xrizer, "is_linux_x86_64", lambda: True)

    with pytest.raises(RuntimeError, match="hash SHA-256"):
        xrizer.install_xrizer(downloader=bad_downloader)


def test_isolated_openvrpaths_does_not_modify_global(monkeypatch, tmp_path):
    monkeypatch.setattr(xrizer.Path, "home", lambda: tmp_path)
    root = xrizer.xrizer_install_dir()
    xrizer._write_isolated_openvrpaths(root)

    isolated = tmp_path / ".local/share/camtrackvr/compat/xrizer/openvr_config/openvr/openvrpaths.vrpath"
    data = json.loads(isolated.read_text(encoding="utf-8"))

    assert data["runtime"] == [str(root)]
    assert not (tmp_path / ".config/openvr/openvrpaths.vrpath").exists()
