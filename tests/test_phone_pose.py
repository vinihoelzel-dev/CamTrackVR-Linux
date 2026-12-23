import os
import struct
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PHONE_POSE = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_pose.c"
PHONE_POSE_H = ROOT / "third_party/monado-phone/src/xrt/drivers/phone/phone_pose.h"


def compile_pose_harness(tmp_path):
    harness = tmp_path / "pose_harness.c"
    harness.write_text(
        """
#include "phone_pose.h"
#include <arpa/inet.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint8_t *read_file(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (!file) return NULL;
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    rewind(file);
    uint8_t *data = malloc(length > 0 ? (size_t)length : 1);
    if (!data) return NULL;
    *size = (size_t)length;
    if (*size > 0 && fread(data, 1, *size, file) != *size) {
        free(data);
        fclose(file);
        return NULL;
    }
    fclose(file);
    return data;
}

static void print_packet(const struct phone_pose_packet *packet) {
    printf("%lld|%d|%.9g|%.9g|%.9g|%.9g|%.9g|%.9g|%.9g",
           (long long)packet->timestamp_ns, packet->tracking_state,
           packet->qx, packet->qy, packet->qz, packet->qw,
           packet->tx, packet->ty, packet->tz);
}

int main(int argc, char **argv) {
    if (argc == 6 && strcmp(argv[1], "origin") == 0) {
        struct sockaddr_in from = {0}, authorized = {0};
        from.sin_family = authorized.sin_family = AF_INET;
        from.sin_port = htons((uint16_t)atoi(argv[4]));
        authorized.sin_port = htons((uint16_t)atoi(argv[5]));
        inet_pton(AF_INET, argv[2], &from.sin_addr);
        inet_pton(AF_INET, argv[3], &authorized.sin_addr);
        printf("%d", phone_pose_origin_valid(&from, &authorized) ? 1 : 0);
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "parse") == 0) {
        size_t size;
        uint8_t *data = read_file(argv[2], &size);
        struct phone_pose_packet packet = {0};
        enum phone_pose_parse_result result = phone_pose_parse(data, size, &packet);
        printf("%d", result);
        if (result == PHONE_POSE_PARSE_OK) {
            printf("|");
            print_packet(&packet);
        }
        free(data);
        return 0;
    }
    if (argc == 4 && strcmp(argv[1], "integrity") == 0) {
        size_t valid_size, invalid_size;
        uint8_t *valid = read_file(argv[2], &valid_size);
        uint8_t *invalid = read_file(argv[3], &invalid_size);
        struct phone_pose_packet packet = {0};
        enum phone_pose_parse_result valid_result = phone_pose_parse(valid, valid_size, &packet);
        enum phone_pose_parse_result invalid_result = phone_pose_parse(invalid, invalid_size, &packet);
        printf("%d|%d|", valid_result, invalid_result);
        print_packet(&packet);
        free(valid);
        free(invalid);
        return 0;
    }
    return 2;
}
""",
        encoding="utf-8",
    )
    binary = tmp_path / "pose_harness"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(PHONE_POSE_H.parent),
            str(PHONE_POSE),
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


def write_packet(tmp_path, name, *, timestamp=1234, tracking=0, q=(0, 0, 0, 1), pos=(1, 2, 3)):
    path = tmp_path / name
    path.write_bytes(struct.pack("<qi7f", timestamp, tracking, *q, *pos))
    return path


def test_valid_exact_40_byte_packet(tmp_path):
    binary = compile_pose_harness(tmp_path)
    packet = write_packet(tmp_path, "valid.bin")
    result = run_harness(binary, "parse", str(packet))
    assert result.returncode == 0
    assert result.stdout.startswith("0|1234|0|0|0|0|1|1|2|3")


def test_exact_size_required_for_all_malformed_sizes(tmp_path):
    binary = compile_pose_harness(tmp_path)
    for index, size in enumerate((0, 1, 20, 39, 41, 4096)):
        path = tmp_path / f"size-{index}.bin"
        path.write_bytes(b"x" * size)
        result = run_harness(binary, "parse", str(path))
        assert result.returncode == 0
        assert result.stdout == "1"


def test_numeric_validation_and_tracking_state(tmp_path):
    binary = compile_pose_harness(tmp_path)
    cases = [
        ("zero-quat", 0, (0, 0, 0, 0), (1, 2, 3), 4),
        ("bad-magnitude", 0, (0.5, 0, 0, 0), (1, 2, 3), 4),
        ("nan", 0, (float("nan"), 0, 0, 1), (1, 2, 3), 3),
        ("positive-inf", 0, (float("inf"), 0, 0, 1), (1, 2, 3), 3),
        ("negative-inf", 0, (0, float("-inf"), 0, 1), (1, 2, 3), 3),
        ("position-inf", 0, (0, 0, 0, 1), (float("inf"), 2, 3), 3),
        ("tracking", 1, (0, 0, 0, 1), (1, 2, 3), 2),
    ]
    for name, tracking, q, pos, expected in cases:
        packet = write_packet(tmp_path, name + ".bin", tracking=tracking, q=q, pos=pos)
        result = run_harness(binary, "parse", str(packet))
        assert result.returncode == 0
        assert result.stdout == str(expected)


def test_finite_position_has_no_physical_limit(tmp_path):
    binary = compile_pose_harness(tmp_path)
    packet = write_packet(tmp_path, "huge-position.bin", pos=(1e20, -1e20, 3e20))
    result = run_harness(binary, "parse", str(packet))
    assert result.returncode == 0
    assert result.stdout.startswith("0|")


def test_origin_validation_uses_ip_not_source_port(tmp_path):
    binary = compile_pose_harness(tmp_path)
    assert run_harness(binary, "origin", "10.0.0.2", "10.0.0.2", "12345", "5503").stdout == "1"
    assert run_harness(binary, "origin", "10.0.0.3", "10.0.0.2", "12345", "5503").stdout == "0"
    assert run_harness(binary, "origin", "10.0.0.2", "0.0.0.0", "12345", "5503").stdout == "0"


def test_reconnection_changes_authorized_ip(tmp_path):
    binary = compile_pose_harness(tmp_path)
    assert run_harness(binary, "origin", "10.0.0.2", "10.0.0.2", "12345", "5503").stdout == "1"
    assert run_harness(binary, "origin", "10.0.0.2", "10.0.0.9", "12345", "5503").stdout == "0"
    assert run_harness(binary, "origin", "10.0.0.9", "10.0.0.9", "12345", "5503").stdout == "1"


def test_invalid_packet_does_not_modify_last_valid_pose(tmp_path):
    binary = compile_pose_harness(tmp_path)
    valid = write_packet(tmp_path, "valid.bin", timestamp=42, q=(0, 0, 0, 1), pos=(4, 5, 6))
    invalid = write_packet(tmp_path, "invalid.bin", q=(0.5, 0, 0, 0), pos=(9, 9, 9))
    result = run_harness(binary, "integrity", str(valid), str(invalid))
    assert result.returncode == 0
    assert result.stdout.startswith("0|4|42|0|0|0|0|1|4|5|6")
