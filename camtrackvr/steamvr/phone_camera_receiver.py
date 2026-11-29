"""Low-latency diagnostic receiver for the Android H.264/RTP POV stream."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys


DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 9005


def build_pipeline(host: str, port: int, latency_ms: int, headless: bool) -> list[str]:
    caps = (
        "application/x-rtp,media=(string)video,clock-rate=(int)90000,"
        "encoding-name=(string)H264,payload=(int)96,packetization-mode=(string)1"
    )
    sink = "fakesink" if headless else "autovideosink"
    return [
        "gst-launch-1.0",
        "-v",
        "udpsrc",
        f"address={host}",
        f"port={port}",
        "buffer-size=2097152",
        f"caps={caps}",
        "!",
        "rtpjitterbuffer",
        f"latency={latency_ms}",
        "drop-on-latency=true",
        "!",
        "rtph264depay",
        "!",
        "h264parse",
        "!",
        "avdec_h264",
        "!",
        "videoconvert",
        "!",
        "fpsdisplaysink",
        f"video-sink={sink}",
        "text-overlay=true",
        "sync=false",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST, help="local interface address (default: all interfaces)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="RTP/UDP port (default: 9005)")
    parser.add_argument("--latency-ms", type=int, default=60, help="RTP jitter buffer (default: 60 ms)")
    parser.add_argument("--headless", action="store_true", help="decode without opening a preview window")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not 0 <= args.latency_ms <= 1000:
        parser.error("--latency-ms must be between 0 and 1000")
    if shutil.which("gst-launch-1.0") is None:
        print("GStreamer is required (install gst-plugins-good and gst-libav).", file=sys.stderr)
        return 2

    command = build_pipeline(args.host, args.port, args.latency_ms, args.headless)
    print(f"Listening for Android H.264/RTP on {args.host}:{args.port}; Ctrl+C stops the receiver", flush=True)
    try:
        return subprocess.call(command)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
