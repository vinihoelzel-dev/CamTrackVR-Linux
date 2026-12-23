import os
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PHONE_CONFIG = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_config.c"
PHONE_CONFIG_H = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_config.h"


def compile_config_harness(tmp_path):
    harness = tmp_path / "config_harness.c"
    harness.write_text(
        """
#include "phone_config.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

static void *set_thread(void *ptr) {
    char key[32];
    snprintf(key, sizeof(key), "thread_%ld", (long)ptr);
    return config_set(key, "value") == 0 ? NULL : (void *)1;
}

static void *init_thread(void *ptr) {
    (void)ptr;
    config_init();
    char *value = config_get("stream_w");
    bool ok = value && strcmp(value, "1600") == 0;
    free(value);
    return ok ? NULL : (void *)1;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "get_no_init") == 0) {
        enum config_value_status status;
        char *value = config_get_status(argv[2], &status);
        printf("%d|%s", status, value ? value : "");
        free(value);
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "set_threads") == 0) {
        pthread_t threads[16];
        for (long i = 0; i < 16; ++i) {
            pthread_create(&threads[i], NULL, set_thread, (void *)i);
        }
        int ok = 0;
        for (int i = 0; i < 16; ++i) {
            void *result;
            pthread_join(threads[i], &result);
            ok |= result != NULL;
        }
        return ok;
    }
    if (argc == 2 && strcmp(argv[1], "init_threads") == 0) {
        pthread_t threads[16];
        for (long i = 0; i < 16; ++i) {
            pthread_create(&threads[i], NULL, init_thread, (void *)i);
        }
        int ok = 0;
        for (int i = 0; i < 16; ++i) {
            void *result;
            pthread_join(threads[i], &result);
            ok |= result != NULL;
        }
        return ok;
    }
    config_init();
    if (argc == 3 && strcmp(argv[1], "get") == 0) {
        enum config_value_status status;
        char *value = config_get_status(argv[2], &status);
        printf("%d|%s", status, value ? value : "");
        free(value);
        return 0;
    }
    if (argc == 4 && strcmp(argv[1], "set") == 0) {
        return config_set(argv[2], argv[3]) == 0 ? 0 : 1;
    }
    if (argc == 4 && strcmp(argv[1], "bool") == 0) {
        bool fallback = strcmp(argv[3], "true") == 0;
        printf("%d", config_get_bool(argv[2], fallback) ? 1 : 0);
        return 0;
    }
    return 2;
}
""",
        encoding="utf-8",
    )
    binary = tmp_path / "config_harness"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pthread",
            "-I",
            str(PHONE_CONFIG_H.parent),
            str(PHONE_CONFIG),
            str(harness),
            "-o",
            str(binary),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return binary


def run_harness(binary, config_home, *args):
    env = dict(os.environ, XDG_CONFIG_HOME=str(config_home))
    return subprocess.run(
        [str(binary), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def config_file(config_home):
    return config_home / "monado-phone" / "config.cfg"


def write_config(config_home, content):
    config_file(config_home).parent.mkdir(parents=True, exist_ok=True)
    config_file(config_home).write_bytes(content)


def test_config_loads_complete_values_and_preserves_unknown(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()
    config_file(config_home).parent.mkdir()
    config_file(config_home).write_text(
        "stream_w=1728\n"
        "stream_h=864\n"
        "hand_emulation=false\n"
        "screen_scale=0.75\n"
        "k1=0.1\n"
        "unknown_keep=preserve\n",
        encoding="utf-8",
    )

    assert run_harness(binary, config_home, "get", "stream_w").stdout == "0|1728"
    assert run_harness(binary, config_home, "get", "hand_emulation").stdout == "0|false"
    assert run_harness(binary, config_home, "get", "unknown_keep").stdout == "0|preserve"


def test_missing_keys_use_central_defaults(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()
    config_file(config_home).parent.mkdir()
    config_file(config_home).write_text(
        "screen_scale=0.90\nrefresh_hz=60\nbitrate_kbps=18000\ndeblock=0,0\n"
        "arms=false\nscreen_w=2340\nscreen_h=1080\n",
        encoding="utf-8",
    )

    assert run_harness(binary, config_home, "get", "stream_w").stdout == "1|1600"
    assert run_harness(binary, config_home, "get", "stream_h").stdout == "1|768"
    assert run_harness(binary, config_home, "get", "hand_emulation").stdout == "1|true"
    assert run_harness(binary, config_home, "get", "controller_emulation").stdout == "1|true"
    assert run_harness(binary, config_home, "get", "k1").stdout == "1|0"
    assert run_harness(binary, config_home, "get", "k2").stdout == "1|0"


def test_invalid_keys_fall_back_without_rewriting(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()
    config_file(config_home).parent.mkdir()
    original = (
        "stream_w=bad\nrefresh_hz=75\nscreen_scale=1.2\n"
        "deblock=9,9\nhand_emulation=maybe\nk1=nan\nunknown_keep=preserve\n"
    )
    config_file(config_home).write_text(original, encoding="utf-8")

    assert run_harness(binary, config_home, "get", "stream_w").stdout == "2|1600"
    assert run_harness(binary, config_home, "get", "refresh_hz").stdout == "2|60"
    assert run_harness(binary, config_home, "get", "screen_scale").stdout == "2|0.90"
    assert run_harness(binary, config_home, "get", "deblock").stdout == "2|0,0"
    assert run_harness(binary, config_home, "get", "hand_emulation").stdout == "2|true"
    assert run_harness(binary, config_home, "get", "k1").stdout == "2|0"
    assert config_file(config_home).read_text(encoding="utf-8") == original


def test_persistence_updates_known_values_and_preserves_unknown(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()
    config_file(config_home).parent.mkdir()
    config_file(config_home).write_text(
        "screen_w=2340\nunknown_keep=preserve\n",
        encoding="utf-8",
    )

    assert run_harness(binary, config_home, "set", "screen_w", "2300").returncode == 0
    assert run_harness(binary, config_home, "set", "unknown_keep", "changed").returncode == 0
    assert run_harness(binary, config_home, "get", "screen_w").stdout == "0|2300"
    assert run_harness(binary, config_home, "get", "unknown_keep").stdout == "0|changed"

    original = config_file(config_home).read_text(encoding="utf-8")
    assert run_harness(binary, config_home, "set", "stream_w", "bad").returncode != 0
    assert config_file(config_home).read_text(encoding="utf-8") == original


def test_boolean_normalization_and_real_consumer_keys(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    write_config(config_home, b"hand_emulation=true\ncontroller_emulation=1\narms=false\n")

    assert run_harness(binary, config_home, "bool", "hand_emulation", "false").stdout == "1"
    assert run_harness(binary, config_home, "bool", "controller_emulation", "false").stdout == "1"
    assert run_harness(binary, config_home, "bool", "arms", "true").stdout == "0"

    write_config(config_home, b"hand_emulation=false\ncontroller_emulation=0\narms=1\n")
    assert run_harness(binary, config_home, "bool", "hand_emulation", "true").stdout == "0"
    assert run_harness(binary, config_home, "bool", "controller_emulation", "true").stdout == "0"
    assert run_harness(binary, config_home, "bool", "arms", "false").stdout == "1"

    write_config(config_home, b"hand_emulation=invalid\ncontroller_emulation=invalid\narms=invalid\n")
    assert run_harness(binary, config_home, "bool", "hand_emulation", "true").stdout == "1"
    assert run_harness(binary, config_home, "bool", "controller_emulation", "true").stdout == "1"
    assert run_harness(binary, config_home, "bool", "arms", "false").stdout == "0"


def test_config_set_handles_newlines_crlf_long_lines_and_duplicates(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"

    write_config(config_home, b"a=1\nb=2")
    assert run_harness(binary, config_home, "set", "c", "3").returncode == 0
    assert config_file(config_home).read_bytes() == b"a=1\nb=2\nc=3\n"

    write_config(config_home, b"a=1\r\nb=2\r\n")
    assert run_harness(binary, config_home, "set", "b", "3").returncode == 0
    assert config_file(config_home).read_bytes() == b"a=1\r\nb=3\r\n"

    write_config(config_home, b"")
    assert run_harness(binary, config_home, "set", "c", "3").returncode == 0
    assert config_file(config_home).read_bytes() == b"c=3\n"

    write_config(config_home, b"a=1\na=2\n")
    assert run_harness(binary, config_home, "set", "a", "3").returncode == 0
    assert config_file(config_home).read_bytes() == b"a=3\na=3\n"

    long_value = b"x" * 4096
    write_config(config_home, b"long=" + long_value)
    assert run_harness(binary, config_home, "set", "c", "3").returncode == 0
    assert config_file(config_home).read_bytes() == b"long=" + long_value + b"\nc=3\n"

    write_config(config_home, b"# comment\r\n\r\nunknown=a=b=c\r\n")
    assert run_harness(binary, config_home, "set", "unknown", "x=y=z").returncode == 0
    assert config_file(config_home).read_bytes() == b"# comment\r\n\r\nunknown=x=y=z\r\n"


def test_config_set_failure_does_not_replace_the_file(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_file(config_home).parent.mkdir(parents=True)
    config_file(config_home).mkdir()

    assert run_harness(binary, config_home, "set", "stream_w", "1600").returncode != 0
    assert config_file(config_home).is_dir()


def test_concurrent_threads_and_processes_do_not_lose_keys(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    write_config(config_home, b"")

    assert run_harness(binary, config_home, "set_threads").returncode == 0
    for i in range(16):
        assert run_harness(binary, config_home, "get", f"thread_{i}").stdout == "0|value"

    processes = [
        subprocess.Popen(
            [str(binary), "set", f"process_{i}", "value"],
            env=dict(os.environ, XDG_CONFIG_HOME=str(config_home)),
        )
        for i in range(16)
    ]
    assert all(process.wait() == 0 for process in processes)
    for i in range(16):
        assert run_harness(binary, config_home, "get", f"process_{i}").stdout == "0|value"


def test_first_creation_c_stress_repeated(tmp_path):
    binary = compile_config_harness(tmp_path)
    for run in range(30):
        config_home = tmp_path / f"c-{run}"
        config_home.mkdir()
        processes = [
            subprocess.Popen(
                [str(binary), "set", f"c_{i}", "value"],
                env=dict(os.environ, XDG_CONFIG_HOME=str(config_home)),
            )
            for i in range(16)
        ]
        assert all(process.wait() == 0 for process in processes)
        assert config_file(config_home).is_file()
        for i in range(16):
            assert run_harness(binary, config_home, "get", f"c_{i}").stdout == "0|value"


def test_first_creation_c_and_bash_stress_repeated(tmp_path):
    binary = compile_config_harness(tmp_path)
    start_no_main = tmp_path / "start_no_main.sh"
    start_no_main.write_text(
        "\n".join((ROOT / "start.sh").read_text(encoding="utf-8").splitlines()[:-1]) + "\n",
        encoding="utf-8",
    )
    bash_code = (
        'source "$1"; '
        'kv_set "$MONADO_CONFIG" "$2" "$3"'
    )
    for run in range(20):
        config_home = tmp_path / f"mixed-{run}"
        config_home.mkdir()
        config = config_file(config_home)
        env = dict(os.environ, CAMTRACKVR_MONADO_CONFIG=str(config))
        processes = [
            subprocess.Popen(
                [str(binary), "set", f"c_{i}", "value"],
                env=dict(os.environ, XDG_CONFIG_HOME=str(config_home)),
            )
            for i in range(8)
        ]
        processes.extend(
            subprocess.Popen(
                ["bash", "-c", bash_code, "_", str(start_no_main), f"bash_{i}", "value"],
                env=env,
            )
            for i in range(8)
        )
        assert all(process.wait() == 0 for process in processes)
        assert config.is_file()
        for i in range(8):
            assert run_harness(binary, config_home, "get", f"c_{i}").stdout == "0|value"
            assert run_harness(binary, config_home, "get", f"bash_{i}").stdout == "0|value"


def test_read_without_initialization_does_not_create_config(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()

    result = run_harness(binary, config_home, "get_no_init", "stream_w")
    assert result.returncode == 0
    assert result.stdout == "1|1600"
    assert not config_file(config_home).exists()


def test_concurrent_initialization_uses_one_path(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()

    assert run_harness(binary, config_home, "init_threads").returncode == 0
    assert config_file(config_home).is_file()
    assert run_harness(binary, config_home, "get", "stream_w").stdout == "0|1600"


def test_config_domains_keep_the_validated_defaults_in_sync():
    c_text = PHONE_CONFIG.read_text(encoding="utf-8")
    c_defaults = dict(re.findall(r'\{"([^"]+)", "([^"]+)", CONFIG_TYPE_[A-Z]+', c_text))
    shell_text = (ROOT / "start.sh").read_text(encoding="utf-8")
    shell_defaults = dict(re.findall(r"\[([a-z0-9_]+)\]=\"([^\"]+)\"", shell_text))
    settings_text = (
        ROOT / "third_party/monado-phone/app/app/src/main/java/org/tom/monadophone/Settings.kt"
    ).read_text(encoding="utf-8")

    expected = {
        "stream_w": "1600",
        "stream_h": "768",
        "k1": "0",
        "k2": "0",
        "screen_scale": "0.90",
        "refresh_hz": "60",
        "bitrate_kbps": "18000",
        "deblock": "0,0",
        "arms": "false",
        "hand_emulation": "true",
        "controller_emulation": "true",
    }
    for key, value in expected.items():
        assert c_defaults[key] == value
        assert shell_defaults[key] == value

    assert "DEFAULT_STREAM_W = 1600" in settings_text
    assert "DEFAULT_STREAM_H = 768" in settings_text
    assert 'DEFAULT_VIDEO_CODEC = "h264"' in settings_text


def test_c_and_bash_effective_defaults_match_for_every_pc_key(tmp_path):
    binary = compile_config_harness(tmp_path)
    config_home = tmp_path / "config"
    config_home.mkdir()
    missing_config = tmp_path / "missing" / "config.cfg"
    env = dict(os.environ, CAMTRACKVR_MONADO_CONFIG=str(missing_config))
    bash_out = subprocess.run(
        ["bash", str(ROOT / "start.sh"), "config"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    shell_values = dict(
        re.findall(r"^([a-z0-9_]+)\s+=\s+([^\s]+)\s+\[ausente; default\]", bash_out, re.MULTILINE)
    )

    keys = [
        "multicast_addr", "port", "config_port", "stream_port", "pose_port", "hand_port",
        "stream_w", "stream_h", "screen_w", "screen_h", "screen_w_m", "screen_h_m",
        "k1", "k2", "inter_lens", "screen_to_lens", "tray_to_lens",
        "controller_emulation", "hand_emulation", "codec", "bitrate_kbps", "keyint",
        "screen_scale", "refresh_hz", "deblock", "arms", "arm_autocal",
        "arm_timeout_ms", "arm_port",
    ]
    for key in keys:
        c_result = run_harness(binary, config_home, "get", key)
        assert c_result.returncode == 0
        _, value = c_result.stdout.split("|", 1)
        assert shell_values[key] == value
