"""Receive phone HMD pose packets on the LAN and forward them to the local driver."""

from __future__ import annotations

import argparse
import socket
import time

from .head_pose_protocol import DEFAULT_PORT, PACKET, decode_pose

DEFAULT_LAN_PORT = 9004


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind-host", default="0.0.0.0", help="interface for phone packets")
    parser.add_argument("--input-port", type=int, default=DEFAULT_LAN_PORT)
    parser.add_argument("--driver-host", default="127.0.0.1")
    parser.add_argument("--driver-port", type=int, default=DEFAULT_PORT)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (1 <= args.input_port <= 65535 and 1 <= args.driver_port <= 65535):
        raise SystemExit("UDP ports must be between 1 and 65535")
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((args.bind_host, args.input_port))
    destination = (args.driver_host, args.driver_port)
    print(f"Phone pose relay: {args.bind_host}:{args.input_port} -> {destination[0]}:{destination[1]}")
    last_sequence: int | None = None
    forwarded = 0
    window_start = time.monotonic()
    try:
        while True:
            packet, source = receiver.recvfrom(PACKET.size + 1)
            try:
                pose = decode_pose(packet)
            except ValueError as exc:
                print(f"Rejected datagram from {source[0]}: {exc}")
                continue
            if last_sequence is not None:
                delta = (pose.sequence - last_sequence) & 0xFFFFFFFF
                if delta == 0 or delta >= 0x80000000:
                    continue
            last_sequence = pose.sequence
            sender.sendto(packet, destination)
            forwarded += 1
            now = time.monotonic()
            if now - window_start >= 1.0:
                print(f"forwarded={forwarded} Hz, last_seq={pose.sequence}, phone={source[0]}")
                forwarded = 0
                window_start = now
    except KeyboardInterrupt:
        return 0
    finally:
        receiver.close()
        sender.close()


if __name__ == "__main__":  # pragma: no cover - network service entry point
    raise SystemExit(main())
