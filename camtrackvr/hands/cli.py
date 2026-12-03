"""Command line entry point for PC-side hand tracking."""

from __future__ import annotations

import argparse
import logging
import sys
import time

from . import calibration
from .estimator import HAND_CAMERA_FOCAL_SCALES, PALM_LENGTH_M, HandEstimatorConfig, palm_size_px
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
    parser.add_argument(
        "--palm-length",
        type=float,
        default=None,
        help=(
            "wrist-to-MCP palm length in metres; default: the value saved by --calibrate-palm, "
            f"else {PALM_LENGTH_M}"
        ),
    )
    parser.add_argument(
        "--calibrate-palm",
        type=float,
        default=None,
        metavar="DISTANCE_M",
        help=(
            "measure your palm length: hold ONE open hand flat, palm facing the camera, "
            "at DISTANCE_M metres (camera to palm, e.g. 0.40) for ~8 s; the result is saved"
        ),
    )
    parser.add_argument(
        "--hand-camera",
        choices=sorted(HAND_CAMERA_FOCAL_SCALES),
        default="20",
        help="phone camera ID used for the hands; selects the focal length preset (default 20, ~71.6 deg HFOV)",
    )
    parser.add_argument(
        "--focal-scale",
        type=float,
        default=None,
        help="focal length as fraction of image width; overrides the --hand-camera preset",
    )
    parser.add_argument(
        "--swap-handedness",
        action="store_true",
        help="invert MediaPipe Left/Right (only if the hands come out swapped)",
    )
    parser.add_argument(
        "--no-stabilize-hands",
        action="store_true",
        help="use MediaPipe's per-frame Left/Right label as-is (it flips for the same hand)",
    )
    parser.add_argument(
        "--no-tilt-compensation",
        action="store_true",
        help="do not correct the hand distance for palm foreshortening when the hand tilts",
    )
    parser.add_argument(
        "--trace-slots",
        metavar="FILE",
        default=None,
        help="diagnostic: append one JSON line per frame (labels, scores, wrists, assigned slots)",
    )
    parser.add_argument("--no-smoothing", action="store_true", help="send the raw landmarks (hands shake)")
    parser.add_argument(
        "--smooth-min-cutoff",
        type=float,
        default=0.8,
        help="One Euro cutoff in Hz when the hand is still (lower = smoother, default 0.8)",
    )
    parser.add_argument(
        "--smooth-beta",
        type=float,
        default=8.0,
        help="how fast smoothing relaxes with hand speed (higher = less lag, default 8)",
    )
    parser.add_argument(
        "--smooth-depth-scale",
        type=float,
        default=0.6,
        help="cutoff multiplier for the noisier depth axis (default 0.6)",
    )
    parser.add_argument(
        "--phone-image-rotation",
        type=int,
        choices=(0, 90, 180, 270),
        default=180,
        help="rotate phone frames before inference; 180 for reverse landscape "
        "(cameras on the right, the app default), 0 for the old landscape",
    )
    parser.add_argument("--report-interval", type=float, default=2.0)
    parser.add_argument(
        "--preview",
        action="store_true",
        help="open a live camera, detected-landmark and post-conversion hand preview",
    )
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
        palm_length_m=_resolve_palm_length(args.palm_length),
        focal_scale=(
            args.focal_scale if args.focal_scale is not None else HAND_CAMERA_FOCAL_SCALES[args.hand_camera]
        ),
        swap_handedness=args.swap_handedness,
        stabilize_handedness=not args.no_stabilize_hands,
        trace_path=args.trace_slots,
        tilt_compensation=not args.no_tilt_compensation,
        smoothing_enabled=not args.no_smoothing,
        smooth_min_cutoff_hz=args.smooth_min_cutoff,
        smooth_beta=args.smooth_beta,
        smooth_depth_scale=args.smooth_depth_scale,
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
        phone_image_rotation=args.phone_image_rotation,
        estimator=estimator,
    )
    pipeline = PhoneHandsPipeline(config)
    if args.calibrate_palm is not None:
        return _run_palm_calibration(pipeline, args.calibrate_palm)
    if args.preview:
        return _run_preview(pipeline, args.report_interval)
    try:
        pipeline.run(args.report_interval)
    except (FileNotFoundError, OSError, ValueError) as exc:
        logging.error("event=hand_pipeline_failed error=%s", exc)
        return 1
    return 0


def _resolve_palm_length(explicit: float | None) -> float:
    if explicit is not None:
        return explicit
    saved = calibration.load_palm_length()
    if saved is not None:
        logging.info("event=palm_length_loaded value_m=%.4f", saved)
        return saved
    return PALM_LENGTH_M


def _run_palm_calibration(pipeline: PhoneHandsPipeline, distance_m: float, seconds: float = 8.0) -> int:
    """Collect the apparent palm size of a single hand and store the real length."""

    cfg = pipeline.config.estimator
    # Calibrate against the nominal length so the stored value does not depend on a
    # previously saved one; only the focal length and the distance matter.
    try:
        pipeline.start()
    except (FileNotFoundError, OSError, ValueError) as exc:
        logging.error("event=hand_pipeline_failed error=%s", exc)
        return 1
    print(
        f"Segure UMA mão aberta, espalmada para a câmera, a {distance_m:.2f} m (câmera até a palma), "
        f"parada por {seconds:.0f} s. Medindo...",
        flush=True,
    )
    samples: list[float] = []
    last_stamp = 0.0
    focal_px = 0.0
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            time.sleep(0.05)
            stats = pipeline.snapshot()
            if stats.last_frame_monotonic == last_stamp or stats.preview_bgr is None:
                continue
            last_stamp = stats.last_frame_monotonic
            if len(stats.image_landmarks) != 1:
                continue
            height, width = stats.preview_bgr.shape[:2]
            focal_px = width * float(cfg.focal_scale)
            (points,) = stats.image_landmarks.values()
            samples.append(palm_size_px(points, width, height))
    finally:
        pipeline.stop()
    try:
        length = calibration.palm_length_from_samples(samples, distance_m, focal_px)
    except ValueError as exc:
        print(f"Calibração falhou: {exc}", flush=True)
        return 1
    path = calibration.save_palm_length(length, distance_m)
    print(f"Palma = {length * 100:.1f} cm ({len(samples)} amostras). Salvo em {path}", flush=True)
    print("Reinicie o serviço de mãos para usar o novo valor.", flush=True)
    return 0


def _run_preview(pipeline: PhoneHandsPipeline, report_interval: float) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow

    from .. import __version__
    from ..ui.hands_preview import HandsPreview
    from ..ui.theme import apply_theme

    app = QApplication(sys.argv[:1])
    app.setApplicationName("CamTrackVR Hands Preview")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("CamTrackVR")
    apply_theme(app)

    window = QMainWindow()
    window.setWindowTitle("CamTrackVR - Hand tracking (post-conversion)")
    window.resize(1200, 700)
    preview = HandsPreview()
    window.setCentralWidget(preview)

    try:
        pipeline.start()
    except (FileNotFoundError, OSError, ValueError) as exc:
        logging.error("event=hand_pipeline_failed error=%s", exc)
        return 1

    timer = QTimer(window)
    timer.setInterval(33)
    timer.timeout.connect(lambda: preview.set_snapshot(pipeline.snapshot()))
    timer.start()
    window.show()
    try:
        return int(app.exec())
    finally:
        timer.stop()
        pipeline.stop()


if __name__ == "__main__":
    sys.exit(main())
