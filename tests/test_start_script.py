from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_start_script_exists_and_is_executable():
    script = ROOT / "start.sh"

    assert script.is_file()
    assert script.stat().st_mode & 0o111


def test_start_script_has_linux_launcher_modes():
    script = (ROOT / "start.sh").read_text(encoding="utf-8")

    for mode in (
        "webcam",
        "synthetic",
        "preview",
        "hands",
        "phone-camera",
        "monado",
        "hello-xr",
        "probe",
        "test",
        "install",
        "default",
        "cmd_default",
        "start_hands_background",
        "start_monado_background",
        "ensure_xrizer",
        "xrizer-install",
        "xrizer-check",
        "xrizer-remove",
        "xrizer-launch",
        "headless",
        "nogui",
        "cmd_headless",
        "restart-monado",
        "cmd_restart_monado",
        "calibrate-palm",
        "cmd_euro",
        "restart-hands",
        "euro_flags",
        "muito-suave",
        "cmd_calibrate_palm",
        "wait_monado_phone",
        "wait_hands_ready",
        "CAMTRACKVR_HANDS_ARGS",
    ):
        assert mode in script


def test_headless_flow_does_not_start_the_qt_interface():
    script = (ROOT / "start.sh").read_text(encoding="utf-8")
    start = script.index("cmd_headless() {")
    body = script[start:script.index("\n}\n", start)]

    assert "start_stack" in body
    assert "run_ui" not in body
    assert "main.py" not in body  # main.py without arguments is the Qt interface

    default_start = script.index("cmd_default() {")
    default_body = script[default_start:script.index("\n}\n", default_start)]
    assert "start_stack" in default_body
    assert 'run_ui "$PYTHON" main.py' in default_body


def test_windows_batch_launchers_are_removed():
    assert not (ROOT / "run.bat").exists()
    assert not (ROOT / "run_ds4_bridge.bat").exists()
    assert list(ROOT.glob("*.bat")) == []
