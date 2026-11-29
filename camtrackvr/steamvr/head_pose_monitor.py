"""Listen to and display simulated/phone HMD pose packets."""

from __future__ import annotations

import argparse
import socket
import time

from .head_pose_protocol import DEFAULT_PORT, PACKET, decode_pose


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="local interface to bind")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (1 <= args.port <= 65535):
        raise SystemExit("--port must be between 1 and 65535")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    print(f"Listening for CTHP v1 pose packets on {args.host}:{args.port}; Ctrl+C to stop")
    last_sequence: int | None = None
    received = 0
    window = time.monotonic()
    try:
        while True:
            packet, _address = sock.recvfrom(PACKET.size + 1)
            try:
                pose = decode_pose(packet)
            except ValueError as exc:
                print(f"Rejected datagram: {exc}")
                continue
            if last_sequence is not None:
                delta = (pose.sequence - last_sequence) & 0xFFFFFFFF
                if delta == 0 or delta >= 0x80000000:
                    print(f"Ignored stale/duplicate sequence {pose.sequence}")
                    continue
            last_sequence = pose.sequence
            received += 1
            now = time.monotonic()
            if now - window >= 1.0:
                print(
                    f"seq={pose.sequence} connected={pose.connected} "
                    f"q(wxyz)={tuple(round(v, 4) for v in pose.quaternion_wxyz)} "
                    f"rate={received / (now - window):.1f} Hz"
                )
                received = 0
                window = now
    except KeyboardInterrupt:
        return 0
    finally:
        sock.close()


if __name__ == "__main__":  # pragma: no cover - diagnostic entry point
    raise SystemExit(main())
