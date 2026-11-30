"""Command line entry point for PC-side hand tracking."""

from __future__ import annotations

import argparse
import logging
import sys

from .estimator import HandEstimatorConfig
from .pipeline import HandPipelineConfig, PhoneHandsPipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="camtrackvr-hands",
        description=(
            "Track hands on the PC from phone JPEG frames and publish them to "
            "monado-service on UDP 5504."
        ),
    )
    parser.add_argument(
        "--source",
        choices=("phone", "local"),
        default="phone",
        help="phone: UDP JPEG from the app; local: webcam for testing (default: phone)",
    )
    parser.add_argument("--host", default="0.0.0.0", help="bind address for phone frames")
    parser.add_argument("--frame-port", type=int, default=5505, help="phone JPEG UDP port")
    parser.add_argument("--hands-host", default="127.0.0.1", help="monado-service address")
    parser.add_argument("--hands-port", type=int, default=5504, help="hand packet UDP port")
    parser.add_argument("--camera-index", type=int, default=0, help="local test camera index")
    parser.add_argument("--camera-width", type=int, default=640)
    parser.add_argument("--camera-height", type=int, default=360)
    parser.add_argument("--camera-fps", type=float, default=30.0)
    parser.add_argument(
        "--model",
        default="hand_landmarker.task",
        help="model name in models/ or an absolute path",
    )
    parser.add_argument("--delegate", choices=("cpu", "gpu"), default="cpu")
    parser.add_argument("--num-hands", type=int, default=2)
    parser.add_argument("--min-detection-confidence", type=float, default=0.5)
    parser.add_argument("--min-tracking-confidence", type=float, default=0.3)
    parser.add_argument("--palm-length", type=float, default=0.09, help="assumed wrist-to-MCP in metres")
    parser.add_argument("--focal-scale", type=float, default=1.0, help="focal length as fraction of image width")
    parser.add_argument("--report-interval", type=float, default=2.0)
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    estimator = HandEstimatorConfig(
        model_path=args.model,
        delegate=args.delegate,
        num_hands=args.num_hands,
        min_detection_confidence=args.min_detection_confidence,
        min_tracking_confidence=args.min_tracking_confidence,
        palm_length_m=args.palm_length,
        focal_scale=args.focal_scale,
    )
    config = HandPipelineConfig(
        source=args.source,
        host=args.host,
        frame_port=args.frame_port,
        hands_host=args.hands_host,
        hands_port=args.hands_port,
        camera_index=args.camera_index,
        camera_width=args.camera_width,
        camera_height=args.camera_height,
        camera_fps=args.camera_fps,
        estimator=estimator,
    )
    pipeline = PhoneHandsPipeline(config)
    try:
        pipeline.run(args.report_interval)
    except (FileNotFoundError, OSError, ValueError) as exc:
        logging.error("event=hand_pipeline_failed error=%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
