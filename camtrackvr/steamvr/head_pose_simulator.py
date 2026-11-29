"""Send a changing simulated phone HMD yaw to a local UDP receiver."""

from __future__ import annotations

import argparse
import math
import socket
import time

from .head_pose_protocol import DEFAULT_PORT, HeadPoseSample, encode_pose


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="receiver IPv4/hostname")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--rate", type=float, default=100.0, help="send rate in Hz")
    parser.add_argument("--period", type=float, default=4.0, help="yaw cycle duration in seconds")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (10.0 <= args.rate <= 500.0):
        raise SystemExit("--rate must be between 10 and 500 Hz")
    if not (0.25 <= args.period <= 60.0):
        raise SystemExit("--period must be between 0.25 and 60 seconds")
    if not (1 <= args.port <= 65535):
        raise SystemExit("--port must be between 1 and 65535")

    destination = (args.host, args.port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = time.monotonic()
    sequence = 0
    deadline = start
    print(f"Sending simulated HMD yaw to {destination[0]}:{destination[1]} at {args.rate:g} Hz; Ctrl+C to stop")
    try:
        while True:
            now = time.monotonic()
            yaw = 2.0 * math.pi * (now - start) / args.period
            sample = HeadPoseSample(
                sequence=sequence,
                timestamp_ns=time.monotonic_ns(),
                quaternion_wxyz=(math.cos(yaw / 2.0), 0.0, math.sin(yaw / 2.0), 0.0),
            )
            sock.sendto(encode_pose(sample), destination)
            sequence = (sequence + 1) & 0xFFFFFFFF
            deadline += 1.0 / args.rate
            delay = deadline - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                deadline = time.monotonic()
    except KeyboardInterrupt:
        return 0
    finally:
        sock.close()


if __name__ == "__main__":  # pragma: no cover - hardware/runtime entry point
    raise SystemExit(main())
