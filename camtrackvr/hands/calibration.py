"""Per-user palm length calibration.

The hand depth is ``focal * palm_length / apparent_palm_size``, so every metre of
depth scales linearly with the assumed palm length. Holding an open palm facing
the camera at a known distance gives the real value (and absorbs part of the
focal length uncertainty at that distance).
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from ..paths import user_data_dir

MIN_PALM_LENGTH_M = 0.05
MAX_PALM_LENGTH_M = 0.14
MIN_SAMPLES = 15


def hand_calibration_path() -> Path:
    return user_data_dir() / "hand_calibration.json"


def load_palm_length(path: Path | None = None) -> float | None:
    """Saved palm length in metres, or ``None`` when missing or invalid."""

    target = path or hand_calibration_path()
    try:
        value = float(json.loads(target.read_text(encoding="utf-8"))["palm_length_m"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (MIN_PALM_LENGTH_M <= value <= MAX_PALM_LENGTH_M):
        return None
    return value


def save_palm_length(value: float, distance_m: float, path: Path | None = None) -> Path:
    target = path or hand_calibration_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"palm_length_m": round(float(value), 4), "distance_m": float(distance_m)}, indent=2),
        encoding="utf-8",
    )
    return target


def palm_length_from_samples(palm_px: list[float], distance_m: float, focal_px: float) -> float:
    """Palm length (m) from apparent palm sizes (px) seen at ``distance_m``.

    Raises ``ValueError`` when there are too few samples, they are too noisy, or
    the result is not a plausible human palm.
    """

    samples = [float(v) for v in palm_px if v > 0.0]
    if len(samples) < MIN_SAMPLES:
        raise ValueError(
            f"only {len(samples)} usable samples, need {MIN_SAMPLES}: "
            "is the phone app sending frames, and is exactly ONE hand visible?"
        )
    if distance_m <= 0.0 or focal_px <= 0.0:
        raise ValueError("distance and focal length must be positive")
    median = statistics.median(samples)
    spread = statistics.median(abs(v - median) for v in samples)
    if spread > 0.08 * median:
        raise ValueError("palm size varied too much: keep the hand still and flat")
    length = median * float(distance_m) / float(focal_px)
    if not (MIN_PALM_LENGTH_M <= length <= MAX_PALM_LENGTH_M):
        raise ValueError(
            f"implausible palm length {length:.3f} m: check the distance and the --hand-camera preset"
        )
    return length
