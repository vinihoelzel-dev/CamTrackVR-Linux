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
        "cmd_launch_options",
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


def test_launch_options_prints_a_stable_steam_line(tmp_path):
    import os
    import subprocess

    bin_dir = tmp_path / "pasta com espaço" / "bin"
    bin_dir.mkdir(parents=True)
    service = bin_dir / "monado-service"
    service.write_text("#!/bin/sh\n")
    service.chmod(0o755)
    (bin_dir / "libopenxr_monado.so").write_text("")
    link = tmp_path / "monado-bin"
    env = dict(
        os.environ,
        CAMTRACKVR_BIN_DIR=str(bin_dir),
        CAMTRACKVR_LINK=str(link),
        CAMTRACKVR_LOG_DIR=str(tmp_path / "logs"),
        CAMTRACKVR_RUN_DIR=str(tmp_path / "run"),
    )
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "launch-options", "--no-nvidia"],
        env=env, capture_output=True, text=True, check=True,
    ).stdout

    assert link.is_symlink() and link.resolve() == bin_dir.resolve()
    line = out.strip().splitlines()[-1]
    assert f'XR_RUNTIME_JSON="{link}/openxr_monado-dev.json"' in line
    assert line.endswith("%command%")
    assert "__NV_PRIME_RENDER_OFFLOAD" not in line
    manifest = (bin_dir / "openxr_monado-dev.json").read_text()
    assert str(bin_dir.resolve()) in manifest


def test_running_service_without_pid_file_is_rediscovered(tmp_path):
    import os
    import shutil
    import subprocess

    fake = tmp_path / "monado-service"
    shutil.copy(shutil.which("sleep"), fake)  # argv[0] igual ao caminho do "serviço"
    (tmp_path / "rt.json").write_text("{}")
    proc = subprocess.Popen([str(fake), "30"])
    try:
        env = dict(
            os.environ,
            MONADO_SERVICE=str(fake),
            MONADO_RUNTIME=str(tmp_path / "rt.json"),
            CAMTRACKVR_BIN_DIR=str(tmp_path / "nobin"),
            CAMTRACKVR_LOG_DIR=str(tmp_path / "logs"),
            CAMTRACKVR_RUN_DIR=str(tmp_path / "run"),
        )
        out = subprocess.run(
            ["bash", str(ROOT / "start.sh"), "status"], env=env, capture_output=True, text=True
        ).stdout
        assert f"monado: rodando (pid {proc.pid})" in out
        assert (tmp_path / "run" / "monado.pid").read_text().strip() == str(proc.pid)
    finally:
        proc.kill()
        proc.wait()
