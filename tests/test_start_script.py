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
        "cmd_hands_delegate",
        "hands-delegate",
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
    home = tmp_path / "home"
    openvr_dir = home / ".local/share/camtrackvr/compat/xrizer/openvr_config/openvr"
    openvr_dir.mkdir(parents=True)
    (openvr_dir / "openvrpaths.vrpath").write_text("{}", encoding="utf-8")
    env = dict(
        os.environ,
        HOME=str(home),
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
    assert f'XDG_CONFIG_HOME="{home}/.local/share/camtrackvr/compat/xrizer/openvr_config"' in line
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


def test_config_diagnostic_is_read_only_and_reports_missing_invalid_and_unknown(tmp_path):
    import os
    import subprocess

    config = tmp_path / "config.cfg"
    config.write_text(
        "screen_scale=0.75\n"
        "stream_w=bad\n"
        "unknown_keep=preserve\n",
        encoding="utf-8",
    )
    before = config.read_bytes()
    env = dict(os.environ, CAMTRACKVR_MONADO_CONFIG=str(config))

    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "config"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert "screen_scale" in out and "[carregado; config.cfg]" in out
    assert "stream_w" in out and "[inválido;" in out and "1600" in out
    assert "hand_emulation" in out and "[ausente; default]" in out
    assert "unknown_keep" in out and "[desconhecido; carregado do config.cfg]" in out
    assert config.read_bytes() == before


def test_config_diagnostic_does_not_create_a_missing_file(tmp_path):
    import os
    import subprocess

    config = tmp_path / "missing" / "config.cfg"
    env = dict(os.environ, CAMTRACKVR_MONADO_CONFIG=str(config))
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "config"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert "[ausente; default]" in out
    assert not config.exists()


def test_config_diagnostic_handles_crlf_comments_empty_duplicate_and_bool(tmp_path):
    import os
    import subprocess

    config = tmp_path / "config.cfg"
    config.write_bytes(
        b"# comment\r\n"
        b"\r\n"
        b"hand_emulation=0\r\n"
        b"hand_emulation=1\r\n"
        b"controller_emulation=invalid\r\n"
        b"stream_w=bad\r\n"
    )
    env = dict(os.environ, CAMTRACKVR_MONADO_CONFIG=str(config))
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "config"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert "hand_emulation" in out and "1" in out and "[carregado; config.cfg]" in out
    assert "controller_emulation" in out and "[inválido;" in out and "true" in out
    assert "stream_w" in out and "[inválido;" in out and "1600" in out
    assert "# comment" not in out


def test_start_script_writers_are_process_safe(tmp_path):
    import os
    import subprocess

    perf_file = tmp_path / "perf"
    env = dict(os.environ, CAMTRACKVR_PERF_FILE=str(perf_file))
    commands = [
        ["bash", str(ROOT / "start.sh"), "perf", "comp", "90"],
        ["bash", str(ROOT / "start.sh"), "perf", "scale", "0.90"],
        ["bash", str(ROOT / "start.sh"), "perf", "hz", "60"],
        ["bash", str(ROOT / "start.sh"), "perf", "bitrate", "18000"],
        ["bash", str(ROOT / "start.sh"), "perf", "deblock", "0,0"],
    ]
    processes = [subprocess.Popen(command, env=env) for command in commands]
    assert all(process.wait() == 0 for process in processes)

    content = perf_file.read_text(encoding="utf-8")
    assert "comp=90\n" in content
    assert "scale=0.90\n" in content
    assert "hz=60\n" in content
    assert "bitrate=18000\n" in content
    assert "deblock=0,0\n" in content


def _start_env(tmp_path, **extra):
    import os

    env = dict(
        os.environ,
        CAMTRACKVR_LOG_DIR=str(tmp_path / "logs"),
        CAMTRACKVR_RUN_DIR=str(tmp_path / "run"),
        CAMTRACKVR_EURO_FILE=str(tmp_path / "euro"),
        CAMTRACKVR_HAND_CAMERA_FILE=str(tmp_path / "hand_camera"),
        CAMTRACKVR_HANDS_DELEGATE_FILE=str(tmp_path / "hands_delegate"),
        CAMTRACKVR_MONADO_CONFIG=str(tmp_path / "config.cfg"),
    )
    for key in (
        "CAMTRACKVR_EURO",
        "CAMTRACKVR_HAND_CAMERA",
        "CAMTRACKVR_HANDS_DELEGATE",
        "CAMTRACKVR_HANDS_ARGS",
    ):
        env.pop(key, None)
    env.update(extra)
    return env


def test_hand_camera_preset_is_saved_and_overridable(tmp_path):
    import subprocess

    env = _start_env(tmp_path)
    script = str(ROOT / "start.sh")

    out = subprocess.run(
        ["bash", script, "hand-camera"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: 20" in out

    bad = subprocess.run(["bash", script, "hand-camera", "99"], env=env, capture_output=True, text=True)
    assert bad.returncode != 0
    assert not (tmp_path / "hand_camera").exists()

    saved = subprocess.run(
        ["bash", script, "hand-camera", "21"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "câmera de mãos salva: 21" in saved
    assert (tmp_path / "hand_camera").read_text(encoding="utf-8") == "21\n"

    out = subprocess.run(
        ["bash", script, "hand-camera"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: 21" in out

    overridden = _start_env(tmp_path, CAMTRACKVR_HAND_CAMERA="20")
    out = subprocess.run(
        ["bash", script, "hand-camera"], env=overridden, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: 20" in out


def test_hands_command_passes_saved_hand_camera_before_user_args(tmp_path):
    import subprocess

    (tmp_path / "hand_camera").write_text("21\n", encoding="utf-8")
    fake_python = tmp_path / "fake-python"
    fake_python.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ]; then exit 0; fi\n'
        'printf "%s\\n" "$@"\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)

    env = _start_env(
        tmp_path,
        PYTHON=str(fake_python),
        CAMTRACKVR_HANDS_ARGS="--no-smoothing --hand-camera 20",
    )
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "hands"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    assert out[0] == "main.py"
    assert "--phone-hands" in out
    preset = out.index("--hand-camera")
    assert out[preset + 1] == "21"
    # User arguments come last and can still override the saved preset.
    assert out[-2:] == ["--hand-camera", "20"]
    assert "--smooth-min-cutoff" in out
    assert "--no-smoothing" in out


def test_hands_delegate_is_saved_and_overridable(tmp_path):
    import subprocess

    env = _start_env(tmp_path)
    script = str(ROOT / "start.sh")

    out = subprocess.run(
        ["bash", script, "hands-delegate"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: cpu" in out

    bad = subprocess.run(
        ["bash", script, "hands-delegate", "tpu"], env=env, capture_output=True, text=True
    )
    assert bad.returncode != 0
    assert not (tmp_path / "hands_delegate").exists()

    saved = subprocess.run(
        ["bash", script, "hands-delegate", "gpu"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "delegate de mãos salvo: gpu" in saved
    assert (tmp_path / "hands_delegate").read_text(encoding="utf-8") == "gpu\n"

    out = subprocess.run(
        ["bash", script, "hands-delegate"], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: gpu" in out

    overridden = _start_env(tmp_path, CAMTRACKVR_HANDS_DELEGATE="cpu")
    out = subprocess.run(
        ["bash", script, "hands-delegate"], env=overridden, capture_output=True, text=True, check=True
    ).stdout
    assert "atual: cpu" in out


def test_hands_delegate_gpu_uses_nvidia_prime_environment(tmp_path):
    import subprocess

    (tmp_path / "hands_delegate").write_text("gpu\n", encoding="utf-8")
    fake_python = tmp_path / "fake-python"
    fake_python.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ]; then exit 0; fi\n'
        'printf "PRIME=%s\\n" "${__NV_PRIME_RENDER_OFFLOAD:-}"\n'
        'printf "GLX=%s\\n" "${__GLX_VENDOR_LIBRARY_NAME:-}"\n'
        'printf "%s\\n" "$@"\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)

    env = _start_env(tmp_path, PYTHON=str(fake_python))
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "hands"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    assert out[0] == "PRIME=1"
    assert out[1] == "GLX=nvidia"
    args = out[2:]
    delegate = args.index("--delegate")
    assert args[delegate + 1] == "gpu"


def test_hands_delegate_cpu_does_not_force_nvidia_environment(tmp_path):
    import subprocess

    fake_python = tmp_path / "fake-python"
    fake_python.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-c" ]; then exit 0; fi\n'
        'printf "PRIME=%s\\n" "${__NV_PRIME_RENDER_OFFLOAD:-}"\n'
        'printf "GLX=%s\\n" "${__GLX_VENDOR_LIBRARY_NAME:-}"\n'
        'printf "%s\\n" "$@"\n',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)

    env = _start_env(tmp_path, PYTHON=str(fake_python))
    env.pop("__NV_PRIME_RENDER_OFFLOAD", None)
    env.pop("__GLX_VENDOR_LIBRARY_NAME", None)
    out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "hands"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()

    assert out[0] == "PRIME="
    assert out[1] == "GLX="
    args = out[2:]
    delegate = args.index("--delegate")
    assert args[delegate + 1] == "cpu"
