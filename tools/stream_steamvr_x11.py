#!/usr/bin/env python3
"""Capture the X11 desktop and send H.264/RTP to the CamTrackVR Android viewer.

This is a desktop/window-mirror diagnostic path, not a capture of the SteamVR
compositor's private per-eye backbuffer. The captured image is scaled to the
side-by-side dimensions used by the Android receiver.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

DEFAULT_PORT = 9006
DEFAULT_CAPTURE_SIZE = "1920x1080"
OUTPUT_WIDTH = 1920
OUTPUT_HEIGHT = 900
DEFAULT_FPS = 20
DEFAULT_BITRATE_KBPS = 1500
RTP_PAYLOAD_TYPE = 96
RTP_PACKET_SIZE = 1200


def parse_size(value: str, option: str) -> tuple[int, int]:
    try:
        width_text, height_text = value.lower().split("x", 1)
        width, height = int(width_text), int(height_text)
    except (ValueError, AttributeError):
        raise argparse.ArgumentTypeError(f"{option} must be WIDTHxHEIGHT") from None
    if width < 2 or height < 2 or width % 2 or height % 2:
        raise argparse.ArgumentTypeError(f"{option} dimensions must be positive even numbers")
    return width, height


def nvenc_available(ffmpeg: str) -> bool:
    encoders = subprocess.run(
        [ffmpeg, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=False,
    )
    if encoders.returncode != 0 or "h264_nvenc" not in encoders.stdout:
        return False
    probe = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:r=1",
            "-frames:v",
            "1",
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p1",
            "-tune",
            "ull",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    return probe.returncode == 0


def build_command(
    ffmpeg: str,
    host: str,
    port: int,
    display: str,
    capture_size: tuple[int, int],
    fps: int,
    bitrate_kbps: int,
    encoder: str,
    layout: str,
) -> list[str]:
    width, height = capture_size
    eye_width = OUTPUT_WIDTH // 2
    if layout == "sbs":
        eye_filter = (
            f"[0:v]crop=iw/2:ih:0:0,scale={eye_width}:{OUTPUT_HEIGHT}:"
            "flags=fast_bilinear:force_original_aspect_ratio=decrease,"
            f"pad={eye_width}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2[left];"
            f"[0:v]crop=iw/2:ih:iw/2:0,scale={eye_width}:{OUTPUT_HEIGHT}:"
            "flags=fast_bilinear:force_original_aspect_ratio=decrease,"
            f"pad={eye_width}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2[right];"
            "[left][right]hstack=inputs=2,format=yuv420p"
        )
    else:
        eye_filter = (
            f"[0:v]scale={eye_width}:{OUTPUT_HEIGHT}:"
            "flags=fast_bilinear:force_original_aspect_ratio=decrease,"
            f"pad={eye_width}:{OUTPUT_HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
            "split=2[left][right];[left][right]hstack=inputs=2,format=yuv420p"
        )
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-f",
        "x11grab",
        "-draw_mouse",
        "0",
        "-framerate",
        str(fps),
        "-video_size",
        f"{width}x{height}",
        "-i",
        f"{display}+0,0",
        "-filter_complex",
        eye_filter,
        "-an",
        "-c:v",
        encoder,
        "-profile:v",
        "baseline",
        "-level:v",
        "4.0",
        "-b:v",
        f"{bitrate_kbps}k",
        "-maxrate:v",
        f"{bitrate_kbps}k",
        "-bufsize:v",
        f"{bitrate_kbps}k",
        "-g",
        str(fps),
        "-keyint_min",
        str(fps),
        "-bf",
        "0",
        "-bsf:v",
        "dump_extra=freq=keyframe",
        "-flush_packets",
        "1",
        "-f",
        "rtp",
        "-payload_type",
        str(RTP_PAYLOAD_TYPE),
        "-pkt_size",
        str(RTP_PACKET_SIZE),
        f"rtp://{host}:{port}",
    ]
    if encoder == "h264_nvenc":
        command[command.index("-c:v") + 2:command.index("-profile:v")] = [
            "-preset",
            "p1",
            "-tune",
            "ull",
            "-zerolatency",
            "1",
            "-forced-idr",
            "1",
        ]
    else:
        command[command.index("-c:v") + 2:command.index("-profile:v")] = [
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-x264-params",
            "repeat-headers=1:scenecut=0",
        ]
    return command


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="phone IP; use 127.0.0.1 only with a working UDP tunnel")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--display", default=os.environ.get("DISPLAY", ":0.0"))
    parser.add_argument("--capture-size", default=DEFAULT_CAPTURE_SIZE, help="X11 capture size, WIDTHxHEIGHT")
    parser.add_argument(
        "--layout",
        choices=("duplicate", "sbs"),
        default="duplicate",
        help="duplicate desktop into both eye views or split a side-by-side desktop",
    )
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS)
    parser.add_argument("--bitrate-kbps", type=int, default=DEFAULT_BITRATE_KBPS)
    parser.add_argument("--encoder", choices=("auto", "nvenc", "libx264"), default="auto")
    parser.add_argument("--dry-run", action="store_true", help="print the FFmpeg command without starting capture")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not 1 <= args.fps <= 60:
        parser.error("--fps must be between 1 and 60")
    if not 250 <= args.bitrate_kbps <= 12000:
        parser.error("--bitrate-kbps must be between 250 and 12000")
    try:
        capture_size = parse_size(args.capture_size, "--capture-size")
    except argparse.ArgumentTypeError as error:
        parser.error(str(error))

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        print("FFmpeg is required (x11grab, libx264, and optionally h264_nvenc).", file=sys.stderr)
        return 2

    if args.encoder == "nvenc":
        if not nvenc_available(ffmpeg):
            print("h264_nvenc was requested but the encoder/device probe failed.", file=sys.stderr)
            return 2
        encoder = "h264_nvenc"
    elif args.encoder == "libx264":
        encoder = "libx264"
    else:
        try:
            encoder = "h264_nvenc" if nvenc_available(ffmpeg) else "libx264"
        except subprocess.TimeoutExpired:
            encoder = "libx264"

    command = build_command(
        ffmpeg,
        args.host,
        args.port,
        args.display,
        capture_size,
        args.fps,
        args.bitrate_kbps,
        encoder,
        args.layout,
    )
    print(
        f"X11 {args.display} ({capture_size[0]}x{capture_size[1]}) -> "
        f"H.264/RTP {args.host}:{args.port}; {OUTPUT_WIDTH}x{OUTPUT_HEIGHT} "
        f"SBS, {args.fps} FPS, {args.bitrate_kbps} kbit/s, {encoder}. Ctrl+C stops.",
        flush=True,
    )
    if args.dry_run:
        print(subprocess.list2cmdline(command) if os.name == "nt" else " ".join(command))
        return 0
    try:
        return subprocess.call(command)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
