"""Small, dependency-free platform helpers.

Keeping these in their own module lets low-level value types (for example
``core.types.CameraStatus``) use platform defaults without importing OpenCV or
creating a circular import through ``core.camera``.
"""

from __future__ import annotations

import os
import sys

BACKEND_LABELS = {
    "dshow": "DirectShow",
    "msmf": "Media Foundation",
    "v4l2": "V4L2 (Video4Linux)",
    "any": "Automatic",
}


def is_windows() -> bool:
    return sys.platform == "win32"


def default_backend() -> str:
    """Return the native capture backend for this platform."""
    return "dshow" if is_windows() else "v4l2"


def available_backends() -> tuple[str, ...]:
    """Backends that make sense on the current platform (default first)."""
    if is_windows():
        return ("dshow", "msmf", "any")
    return ("v4l2", "any")


def backend_label(name: str) -> str:
    return BACKEND_LABELS.get(str(name).strip().lower(), str(name))


def normalize_backend(name: str) -> str:
    """Clamp a persisted backend name to a value valid on this platform.

    Settings written on Windows may contain ``dshow``/``msmf`` when the profile
    is reused on Linux (and vice versa); fall back to the native default instead
    of passing an unsupported API flag to OpenCV.
    """
    key = str(name or "").strip().lower()
    if key not in BACKEND_LABELS:
        return default_backend()
    if is_windows():
        return key if key in ("dshow", "msmf", "any") else default_backend()
    return key if key in ("v4l2", "any") else default_backend()


def is_wayland_session() -> bool:
    """True when Qt is likely to run on Wayland instead of X11."""
    if is_windows():
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY")) or (
        os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"
    )
