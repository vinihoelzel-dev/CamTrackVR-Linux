"""Logging configuration: rotating file log plus optional console output."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(
    level: str = "INFO",
    log_dir: str | Path | None = None,
    console: bool = True,
    max_bytes: int = 2_000_000,
    backups: int = 3,
) -> Path | None:
    """Configure the root logger and return the log file path (if any)."""
    # MediaPipe/LiteRT write to stderr through absl; keep it quiet unless the
    # user asked for debug logging.
    if str(level).upper() not in ("DEBUG",):
        os.environ.setdefault("GLOG_minloglevel", "2")
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)

    if console:
        stream = logging.StreamHandler(stream=sys.stderr)
        stream.setLevel(getattr(logging, str(level).upper(), logging.INFO))
        stream.setFormatter(formatter)
        root.addHandler(stream)

    log_path: Path | None = None
    if log_dir is not None:
        directory = Path(log_dir)
        try:
            directory.mkdir(parents=True, exist_ok=True)
            log_path = directory / "camtrackvr.log"
            file_handler = logging.handlers.RotatingFileHandler(
                log_path,
                maxBytes=max(100_000, int(max_bytes)),
                backupCount=max(1, int(backups)),
                encoding="utf-8",
            )
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)
        except OSError:
            log_path = None

    logging.getLogger("mediapipe").setLevel(logging.WARNING)
    logging.getLogger("absl").setLevel(logging.WARNING)
    logging.getLogger("PIL").setLevel(logging.WARNING)
    return log_path


def shutdown_logging() -> None:
    logging.shutdown()
