"""Send a synthetic side-by-side H.264/RTP stream to the Android stereo viewer."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys


DEFAULT_PORT = 9006
EYE_WIDTH = 960
HEIGHT = 900
FPS = 20


def build_pipeline(host: str, port: int, bitrate_kbps: int, fps: int) -> list[str]:
    width = EYE_WIDTH * 2
    caps = f"video/x-raw,width={width},height={HEIGHT},framerate={fps}/1"
    encoder_caps = f"video/x-raw,format=I420,width={width},height={HEIGHT},framerate={fps}/1"
    eye_caps = f"video/x-raw,width={EYE_WIDTH},height={HEIGHT},framerate={fps}/1"
    return [
        "gst-launch-1.0", "-v",
        "compositor", "name=mix", "background=black",
        "sink_0::xpos=0", f"sink_1::xpos={EYE_WIDTH}", "!",
        caps, "!", "videoconvert", "!", encoder_caps, "!",
        "x264enc", "tune=zerolatency", "speed-preset=ultrafast",
        f"bitrate={bitrate_kbps}", f"key-int-max={fps}", "!",
        "h264parse", "config-interval=-1", "!",
        "video/x-h264,stream-format=byte-stream,alignment=au", "!",
        "rtph264pay", "pt=96", "config-interval=1", "aggregate-mode=none", "!",
        "udpsink", f"host={host}", f"port={port}", "sync=false", "async=false",
        "videotestsrc", "is-live=true", "pattern=smpte", "!", eye_caps, "!",
        "queue", "!", "mix.sink_0",
        "videotestsrc", "is-live=true", "pattern=ball", "!", eye_caps, "!",
        "queue", "!", "mix.sink_1",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="phone IP on the local Wi-Fi")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--bitrate-kbps", type=int, default=1500)
    parser.add_argument("--fps", type=int, default=FPS)
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not 250 <= args.bitrate_kbps <= 12000:
        parser.error("--bitrate-kbps must be between 250 and 12000")
    if not 1 <= args.fps <= 60:
        parser.error("--fps must be between 1 and 60")
    if shutil.which("gst-launch-1.0") is None:
        print("GStreamer is required (install gst-plugins-good, gst-plugins-base and gst-plugins-ugly).", file=sys.stderr)
        return 2
    print(
        f"Sending test stereo H.264/RTP to {args.host}:{args.port} "
        f"({EYE_WIDTH}x{HEIGHT} per eye, {args.fps} FPS); Ctrl+C stops",
        flush=True,
    )
    try:
        return subprocess.call(build_pipeline(args.host, args.port, args.bitrate_kbps, args.fps))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
