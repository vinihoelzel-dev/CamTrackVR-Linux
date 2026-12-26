"""Application entry point: configuration, logging and the Qt main window."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from . import __version__
from .config import AppConfig, load_config, save_config
from .core.calibration import CalibrationSession
from .core.tracking_pipeline import PipelineSettings, TrackingPipeline
from .position.head_position import HeadPositionSettings
from .logging_setup import setup_logging, shutdown_logging
from .paths import ensure_user_dirs, logs_dir
from .platform_support import normalize_backend
from .ui.theme import apply_theme

log = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="CamTrackVR",
        description=(
            "Webcam full-body tracking for VRChat over OSC. "
            "Positions and rotations are derived from MediaPipe world landmarks."
        ),
    )
    parser.add_argument("--synthetic", action="store_true",
                        help="run the built-in animated skeleton instead of a camera "
                             "(also bypasses the calibration gate so the OSC path can be verified)")
    parser.add_argument("--no-osc", action="store_true", help="do not send any OSC messages")
    parser.add_argument("--test-mode", action="store_true",
                        help="send fixed hip, feet, chest and elbow values instead of live data")
    parser.add_argument("--config", type=Path, default=None,
                        help="settings JSON file to load instead of the user profile")
    parser.add_argument("--calibration", type=Path, default=None,
                        help="calibration profile JSON to load")
    parser.add_argument("--camera", type=int, default=None, help="camera index (default 0)")
    parser.add_argument("--backend", choices=("dshow", "msmf", "v4l2", "any"), default=None,
                        help="OpenCV capture backend (default: V4L2 on Linux, DirectShow on Windows)")
    parser.add_argument("--width", type=int, default=None, help="requested capture width")
    parser.add_argument("--height", type=int, default=None, help="requested capture height")
    parser.add_argument("--fps", type=float, default=None, help="requested capture frame rate")
    parser.add_argument("--model", choices=("lite", "full", "heavy"), default=None,
                        help="MediaPipe pose model")
    parser.add_argument("--host", default=None, help="OSC destination host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="OSC destination port (default 9000)")
    parser.add_argument(
        "--phone-camera",
        action="store_true",
        help="show only the JPEG camera feed sent by the phone (PHF1 on UDP 5505); "
             "no pose tracking or overlays",
    )
    parser.add_argument("--phone-host", default="0.0.0.0",
                        help="bind address for phone camera frames (default 0.0.0.0)")
    parser.add_argument("--phone-port", type=int, default=5505,
                        help="phone camera UDP port (default 5505)")
    parser.add_argument(
        "--hmd-position",
        action="store_true",
        help="send the HMD position estimated from the webcam to the Monado driver "
             "(CTVX on UDP 5506); requires position_source=webcam in the driver config",
    )
    parser.add_argument("--position-host", default=None,
                        help="CTVX destination host (default 127.0.0.1)")
    parser.add_argument("--position-port", type=int, default=None,
                        help="CTVX destination port (default 5506)")
    parser.add_argument("--position-focal-scale", type=float, default=None,
                        help="webcam focal length as a fraction of the image width (default 1.0)")
    parser.add_argument("--debug", action="store_true", help="enable debug logging")
    parser.add_argument("--version", action="version", version=f"CamTrackVR {__version__}")
    return parser


def _apply_overrides(config: AppConfig, args: argparse.Namespace) -> None:
    if args.camera is not None:
        config.camera.index = int(args.camera)
    if args.backend is not None:
        config.camera.backend = normalize_backend(args.backend)
    if args.width is not None:
        config.camera.width = int(args.width)
    if args.height is not None:
        config.camera.height = int(args.height)
    if args.fps is not None:
        config.camera.fps = float(args.fps)
    if args.model is not None:
        config.pose.model = args.model
    if args.host is not None:
        config.osc.host = str(args.host)
    if args.port is not None:
        config.osc.port = int(args.port)
    if args.no_osc:
        config.osc.enabled = False
    if args.test_mode:
        config.osc.test_mode = True
    if args.calibration is not None:
        config.calibration_path = str(args.calibration)
    config.validate()


def _truthy_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "on", "yes")


def _position_settings(args: argparse.Namespace) -> HeadPositionSettings | None:
    """CTVX sender settings: CLI flag or CAMTRACKVR_HMD_POSITION=1."""
    if not (args.hmd_position or _truthy_env("CAMTRACKVR_HMD_POSITION")):
        return None
    return HeadPositionSettings(
        host=args.position_host or os.environ.get("CAMTRACKVR_POSITION_HOST", "127.0.0.1"),
        port=args.position_port
        or int(os.environ.get("CAMTRACKVR_POSITION_PORT", "5506")),
        focal_scale=args.position_focal_scale
        if args.position_focal_scale is not None
        else float(os.environ.get("CAMTRACKVR_POSITION_FOCAL_SCALE", "1.0")),
    )


def create_pipeline(
    config: AppConfig,
    synthetic: bool = False,
    position: HeadPositionSettings | None = None,
) -> TrackingPipeline:
    settings = PipelineSettings(
        camera=config.camera,
        pose=config.pose,
        transform=config.transform,
        trackers=config.trackers,
        filters=config.filters,
        osc=config.osc,
        position=position,
        synthetic=bool(synthetic),
        # Synthetic mode is a deliberate test source: there is no real body to
        # calibrate, so the gate would only prevent verifying the OSC path.
        require_calibration=False,
    )
    return TrackingPipeline(settings)


def _run_phone_camera(args: argparse.Namespace) -> int:
    """Open the image-only viewer for the phone's UDP JPEG stream."""
    from PySide6.QtWidgets import QApplication

    from .ui.phone_preview import PhoneCameraWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("CamTrackVR Phone Camera")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("CamTrackVR")
    apply_theme(app)

    window = PhoneCameraWindow(host=args.phone_host, port=args.phone_port)
    window.show()
    return int(app.exec())


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    ensure_user_dirs()
    config = load_config(settings_file=args.config)
    _apply_overrides(config, args)

    level = "DEBUG" if args.debug else config.logging.level
    log_path = setup_logging(
        level=level,
        log_dir=logs_dir(),
        console=True,
        max_bytes=config.logging.max_bytes,
        backups=config.logging.backups,
    )
    log.info(
        "event=app_start version=%s synthetic=%s osc=%s:%d enabled=%s config=%s",
        __version__, args.synthetic, config.osc.host, config.osc.port,
        config.osc.enabled, args.config or "user profile",
    )

    if args.phone_camera:
        try:
            return _run_phone_camera(args)
        finally:
            log.info("event=phone_camera_exit")
            shutdown_logging()

    # Import Qt lazily so --version and import errors stay cheap.
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("CamTrackVR")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("CamTrackVR")
    apply_theme(app)

    session = CalibrationSession(profile_path=config.calibration_path)
    pipeline = create_pipeline(config, synthetic=args.synthetic, position=_position_settings(args))
    window = MainWindow(
        config=config,
        pipeline=pipeline,
        session=session,
        log_path=str(log_path) if log_path else None,
    )
    window.show()

    try:
        return int(app.exec())
    finally:
        try:
            pipeline.stop()
        except Exception:  # pragma: no cover - shutdown must never raise
            log.exception("event=pipeline_shutdown_failed")
        if not args.config:
            try:
                save_config(config)
            except OSError:
                log.warning("event=settings_save_failed")
        log.info("event=app_exit")
        shutdown_logging()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
