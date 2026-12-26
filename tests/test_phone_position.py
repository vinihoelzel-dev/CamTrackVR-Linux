import subprocess
from pathlib import Path

from camtrackvr.position.protocol import PositionPacket

ROOT = Path(__file__).resolve().parent.parent
PHONE_POSITION = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_position.c"
PHONE_POSITION_H = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_position.h"
PHONE_TIMEOUT = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_timeout.c"


def compile_harness(tmp_path):
    harness = tmp_path / "position_harness.c"
    harness.write_text(
        """
#include "phone_position.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int read_file(const char *path, uint8_t *data, size_t cap, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (!file) return -1;
    *size = fread(data, 1, cap, file);
    fclose(file);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "parse") == 0) {
        uint8_t data[256];
        size_t size = 0;
        if (read_file(argv[2], data, sizeof(data), &size) != 0) return 3;
        struct phone_position_packet packet = {0};
        enum phone_position_parse_result result = phone_position_parse(data, size, &packet);
        printf("%d", result);
        if (result == PHONE_POSITION_PARSE_OK) {
            printf("|%lld|%u|%.9g|%.9g|%.9g|%.9g", (long long)packet.timestamp_ns, packet.seq,
                   packet.x, packet.y, packet.z, packet.confidence);
        }
        return 0;
    }
    if (argc == 5 && strcmp(argv[1], "fresh") == 0) {
        struct phone_position_latest latest = {0};
        latest.valid = atoi(argv[2]) != 0;
        latest.received_ns = (int64_t)strtoll(argv[3], NULL, 10);
        printf("%d", phone_position_fresh(&latest, (int64_t)strtoll(argv[4], NULL, 10), 250000000) ? 1 : 0);
        return 0;
    }
    return 2;
}
""",
        encoding="utf-8",
    )
    binary = tmp_path / "position_harness"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(PHONE_POSITION_H.parent),
            str(PHONE_POSITION),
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
    return subprocess.run([str(binary), *args], capture_output=True, text=True, check=False)


def write_packet(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_kotlin_python_and_c_layout_match(tmp_path):
    binary = compile_harness(tmp_path)
    packet = PositionPacket(seq=9, timestamp_ns=-123456789, x=0.25, y=-0.5, z=1.75, confidence=0.5)
    path = write_packet(tmp_path, "valid.bin", packet.encode())
    result = run_harness(binary, "parse", str(path))
    assert result.returncode == 0
    fields = result.stdout.split("|")
    assert fields[0] == "0"
    assert fields[1] == "-123456789"
    assert fields[2] == "9"
    assert [float(v) for v in fields[3:]] == [0.25, -0.5, 1.75, 0.5]


def test_size_magic_version_and_flags_are_rejected(tmp_path):
    binary = compile_harness(tmp_path)
    good = PositionPacket(seq=1, timestamp_ns=2, x=0.0, y=0.0, z=1.0).encode()
    for index, size in enumerate((0, 1, 31, 33, 64)):
        path = write_packet(tmp_path, f"size-{index}.bin", good[:size].ljust(size, b"x"))
        assert run_harness(binary, "parse", str(path)).stdout == "1"
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "magic.bin", b"XXXX" + good[4:]))).stdout == "2"
    bad_version = bytearray(good)
    bad_version[4] = 9
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "version.bin", bytes(bad_version)))).stdout == "3"
    no_valid_flag = bytearray(good)
    no_valid_flag[5] = 0
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "flags0.bin", bytes(no_valid_flag)))).stdout == "4"
    unknown_flag = bytearray(good)
    unknown_flag[5] = 0x80
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "flagsx.bin", bytes(unknown_flag)))).stdout == "4"


def test_nonfinite_and_bad_confidence_are_rejected(tmp_path):
    binary = compile_harness(tmp_path)
    nan = PositionPacket(seq=0, timestamp_ns=0, x=float("nan"), y=0.0, z=0.0)
    inf = PositionPacket(seq=0, timestamp_ns=0, x=0.0, y=0.0, z=float("inf"))
    low = PositionPacket(seq=0, timestamp_ns=0, x=0.0, y=0.0, z=0.0, confidence=-0.1)
    high = PositionPacket(seq=0, timestamp_ns=0, x=0.0, y=0.0, z=0.0, confidence=1.1)
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "nan.bin", nan.encode()))).stdout == "5"
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "inf.bin", inf.encode()))).stdout == "5"
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "low.bin", low.encode()))).stdout == "6"
    assert run_harness(binary, "parse", str(write_packet(tmp_path, "high.bin", high.encode()))).stdout == "6"


def test_freshness_window(tmp_path):
    binary = compile_harness(tmp_path)
    timeout = 250_000_000
    assert run_harness(binary, "fresh", "1", "100", "100").stdout == "1"
    assert run_harness(binary, "fresh", "1", "100", str(100 + timeout)).stdout == "1"
    assert run_harness(binary, "fresh", "1", "100", str(100 + timeout + 1)).stdout == "0"
    assert run_harness(binary, "fresh", "0", "100", "100").stdout == "0"
    assert run_harness(binary, "fresh", "1", "0", "100").stdout == "0"
    assert run_harness(binary, "fresh", "1", "100", "99").stdout == "0"
