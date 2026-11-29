"""Filesystem locations used by CamTrackVR.

Writable state goes to the per-user local application data directory so the app
never needs administrator rights and never writes into Program Files.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "CamTrackVR"


def app_root() -> Path:
    return Path(__file__).resolve().parent.parent


def models_dir() -> Path:
    return app_root() / "models"


def bundled_config_path() -> Path:
    return app_root() / "config" / "default.json"


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / APP_NAME
        return Path.home() / "AppData" / "Local" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / "camtrackvr"
    return Path.home() / ".local" / "share" / "camtrackvr"


def logs_dir() -> Path:
    return user_data_dir() / "logs"


def settings_path() -> Path:
    return user_data_dir() / "settings.json"


def calibration_path() -> Path:
    return user_data_dir() / "calibration.json"


def ensure_user_dirs() -> None:
    user_data_dir().mkdir(parents=True, exist_ok=True)
    logs_dir().mkdir(parents=True, exist_ok=True)
