"""VRChat OSC tracker protocol.

Reference: https://docs.vrchat.com/docs/osc-trackers

* Addresses: ``/tracking/trackers/<1..8>/position`` and ``.../rotation``
* Every message carries exactly three floats.
* Positions are metres in Unity tracking space (+Y up, +Z forward).
* Rotations are Euler angles in DEGREES, applied Z then X then Y.
* Never send NaN/inf, never invent a head pose.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from ..core import types as T

MAX_TRACKERS = 8
POSITION_ADDRESS = "/tracking/trackers/{tracker_id}/position"
ROTATION_ADDRESS = "/tracking/trackers/{tracker_id}/rotation"
TRACKER_ROLE_IDS = {
    T.TrackerRole.HIP: 1,
    T.TrackerRole.LEFT_FOOT: 2,
    T.TrackerRole.RIGHT_FOOT: 3,
    T.TrackerRole.CHEST: 4,
    T.TrackerRole.LEFT_KNEE: 5,
    T.TrackerRole.RIGHT_KNEE: 6,
    T.TrackerRole.LEFT_ELBOW: 7,
    T.TrackerRole.RIGHT_ELBOW: 8,
}


@dataclass(frozen=True)
class OscMessage:
    address: str
    values: tuple[float, float, float]
    tracker_id: int
    kind: str  # "position" | "rotation"
    role: str

    @property
    def osc_args(self) -> list[float]:
        return [float(v) for v in self.values]

    def as_row(self) -> dict:
        return {
            "address": self.address,
            "x": round(self.values[0], 4),
            "y": round(self.values[1], 4),
            "z": round(self.values[2], 4),
            "tracker_id": self.tracker_id,
            "kind": self.kind,
            "role": self.role,
        }


def _three_finite(values: Sequence[float]) -> tuple[float, float, float] | None:
    try:
        arr = np.asarray(values, dtype=float).reshape(3)
    except (TypeError, ValueError):
        return None
    if not np.all(np.isfinite(arr)):
        return None
    return float(arr[0]), float(arr[1]), float(arr[2])


class VRChatTrackerProtocol:
    def __init__(
        self,
        send_positions: bool = True,
        send_rotations: bool = True,
        wrap_euler_360: bool = False,
    ) -> None:
        self.send_positions = bool(send_positions)
        self.send_rotations = bool(send_rotations)
        self.wrap_euler_360 = bool(wrap_euler_360)

    def validate_sample(self, sample: T.TrackerSample) -> str:
        if type(sample.tracker_id) is not int or not (1 <= sample.tracker_id <= MAX_TRACKERS):
            return f"tracker id {sample.tracker_id!r} outside 1..{MAX_TRACKERS}"
        expected_id = TRACKER_ROLE_IDS.get(sample.role)
        if expected_id is None:
            return f"unsupported tracker role {sample.role!r}"
        if sample.tracker_id != expected_id:
            return f"{sample.role.value} must use VRChat tracker id {expected_id}"
        if not sample.valid:
            return "sample marked invalid"
        if self.send_positions and _three_finite(sample.position) is None:
            return "position contains non-finite values"
        if self.send_rotations and _three_finite(sample.euler_deg) is None:
            return "rotation contains non-finite values"
        return ""

    def messages_for(self, samples: Iterable[T.TrackerSample]) -> list[OscMessage]:
        messages: list[OscMessage] = []
        for sample in sorted(samples, key=lambda s: s.tracker_id):
            if self.validate_sample(sample):
                continue
            position = _three_finite(sample.position)
            rotation = _three_finite(sample.euler_deg)
            if position is not None and self.send_positions:
                messages.append(
                    OscMessage(
                        address=POSITION_ADDRESS.format(tracker_id=sample.tracker_id),
                        values=position,
                        tracker_id=sample.tracker_id,
                        kind="position",
                        role=sample.role.value,
                    )
                )
            if rotation is not None and self.send_rotations:
                values = rotation
                if self.wrap_euler_360:
                    values = tuple(float(v % 360.0) for v in values)  # type: ignore[assignment]
                messages.append(
                    OscMessage(
                        address=ROTATION_ADDRESS.format(tracker_id=sample.tracker_id),
                        values=values,
                        tracker_id=sample.tracker_id,
                        kind="rotation",
                        role=sample.role.value,
                    )
                )
        return messages


def synthetic_test_samples(now: float = 0.0) -> list[T.TrackerSample]:
    """Known tracker positions for OSC verification.

    Hip, feet, chest and left/right elbow positions are deliberately obvious.
    This still does not create or claim finger/hand-pose tracking.
    """
    identity = np.eye(3, dtype=float)
    zero = np.zeros(3, dtype=float)
    return [
        T.TrackerSample(
            tracker_id=1,
            role=T.TrackerRole.HIP,
            position=np.array([0.0, 0.95, 0.0]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test",
        ),
        T.TrackerSample(
            tracker_id=2,
            role=T.TrackerRole.LEFT_FOOT,
            position=np.array([-0.20, 0.06, 0.02]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test",
        ),
        T.TrackerSample(
            tracker_id=3,
            role=T.TrackerRole.RIGHT_FOOT,
            position=np.array([0.20, 0.06, 0.02]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test",
        ),
        T.TrackerSample(
            tracker_id=4,
            role=T.TrackerRole.CHEST,
            position=np.array([0.0, 1.42, 0.0]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test; upper torso",
        ),
        T.TrackerSample(
            tracker_id=7,
            role=T.TrackerRole.LEFT_ELBOW,
            position=np.array([-0.32, 1.25, 0.02]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test; left elbow position",
        ),
        T.TrackerSample(
            tracker_id=8,
            role=T.TrackerRole.RIGHT_ELBOW,
            position=np.array([0.32, 1.25, 0.02]),
            rotation_matrix=identity.copy(),
            euler_deg=zero.copy(),
            confidence=1.0,
            rotation_confidence=1.0,
            timestamp=now,
            seq=-1,
            note="synthetic test; right elbow position",
        ),
    ]


def format_message(message: OscMessage) -> str:
    x, y, z = message.values
    return f"{message.address}  [{x:+.3f}, {y:+.3f}, {z:+.3f}]"


def rotation_degrees_are_finite(sample: T.TrackerSample) -> bool:
    return all(math.isfinite(float(v)) for v in np.asarray(sample.euler_deg).reshape(3))
