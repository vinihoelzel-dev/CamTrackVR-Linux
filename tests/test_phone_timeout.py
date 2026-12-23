import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PHONE_TIMEOUT = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_timeout.c"
PHONE_TIMEOUT_H = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_timeout.h"


def compile_timeout_harness(tmp_path):
    harness = tmp_path / "timeout_harness.c"
    harness.write_text(
        """
#include "phone_timeout.h"
#include <stdio.h>
#include <stdlib>

int main(int argc, char **argv) {
    if (argc == 5 && strcmp(argv[1], "fresh") == 0) {
        printf("%d", phone_timeout_is_fresh_at(
            (int64_t)strtoll(argv[2], NULL, 10),
            (int64_t)strtoll(argv[3], NULL, 10),
            (int64_t)strtoll(argv[4], NULL, 10)) ? 1 : 0);
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "state") == 0) {
        struct phone_timeout_state state = {0};
        printf("%d|", phone_timeout_is_fresh(&state, 100, 100) ? 1 : 0);
        phone_timeout_mark(&state, 100);
        printf("%d|", phone_timeout_is_fresh(&state, 200, 100) ? 1 : 0);
        printf("%d|", phone_timeout_is_fresh(&state, 201, 100) ? 1 : 0);
        phone_timeout_mark(&state, 300);
        printf("%d", phone_timeout_is_fresh(&state, 400, 100) ? 1 : 0);
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "constants") == 0) {
        printf("%lld|%lld|%lld",
               (long long)PHONE_POSE_TIMEOUT_NS,
               (long long)PHONE_HAND_TIMEOUT_NS,
               (long long)PHONE_ARMS_DEFAULT_TIMEOUT_NS);
        return 0;
    }
    return 2;
}
""",
        encoding="utf-8",
    )
    harness.write_text(
        harness.read_text(encoding="utf-8").replace("#include <stdlib>", "#include <stdlib.h>\n#include <string.h>"),
        encoding="utf-8",
    )
    binary = tmp_path / "timeout_harness"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(PHONE_TIMEOUT_H.parent),
            str(PHONE_TIMEOUT),
            str(harness),
            "-o",
            str(binary),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return binary


def run_harness(binary, *args):
    return subprocess.run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_exact_boundary_and_monotonic_clock(tmp_path):
    binary = compile_timeout_harness(tmp_path)
    assert run_harness(binary, "fresh", "100", "199", "100").stdout == "1"
    assert run_harness(binary, "fresh", "100", "200", "100").stdout == "1"
    assert run_harness(binary, "fresh", "100", "201", "100").stdout == "0"
    assert run_harness(binary, "fresh", "200", "100", "100").stdout == "0"


def test_state_absence_timeout_and_recovery(tmp_path):
    binary = compile_timeout_harness(tmp_path)
    assert run_harness(binary, "state").stdout == "0|1|0|1"


def test_source_timeout_budgets_are_distinct_and_tolerant(tmp_path):
    binary = compile_timeout_harness(tmp_path)
    assert run_harness(binary, "constants").stdout == "500000000|750000000|750000000"
    assert run_harness(binary, "fresh", "100", "600", "500").stdout == "1"
    assert run_harness(binary, "fresh", "100", "601", "500").stdout == "0"
    assert run_harness(binary, "fresh", "100", "850", "750").stdout == "1"
    assert run_harness(binary, "fresh", "100", "851", "750").stdout == "0"
