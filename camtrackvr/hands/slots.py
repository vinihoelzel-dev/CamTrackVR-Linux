"""Stable Left/Right slot assignment for detected hands.

MediaPipe labels each frame independently, and with a single hand in view (or a
wide-angle, low-resolution image) the label flips between ``Left`` and ``Right``
from one frame to the next. Fed straight to the game, one real hand then drives
both virtual hands alternately and they end up on top of each other.

``HandSlotTracker`` decides which slot a detection belongs to from where each
slot's hand was last seen and where it was moving (temporal continuity of the
wrist) and only falls back to MediaPipe's label when there is no usable history.
The jump allowance grows with the time elapsed between detections, so slow
frames do not look like a hand swap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

LEFT = "Left"
RIGHT = "Right"
SLOTS = (LEFT, RIGHT)


@dataclass
class _Track:
    position: np.ndarray
    time_s: float
    velocity: np.ndarray


@dataclass
class HandSlotTracker:
    """Assigns detections to the ``Left``/``Right`` slots.

    ``max_jump_m``: base wrist displacement allowed between two detections.
    ``max_age_s``: how long a slot's last position stays usable as history.
    ``max_speed_m_s``: extra jump allowance per second elapsed, so a 15 cm
    limit at 18 fps becomes larger when frames arrive farther apart.
    ``max_prediction_s``: cap for velocity extrapolation and for the elapsed
    time used by the jump allowance; after a long gap the old slot should not
    attract a different hand.
    ``velocity_smoothing_s``: time constant of the wrist velocity estimate.
    """

    max_jump_m: float = 0.15
    max_age_s: float = 0.8
    max_speed_m_s: float = 3.0
    max_prediction_s: float = 0.2
    velocity_smoothing_s: float = 0.06
    _last: dict[str, _Track] = field(default_factory=dict, init=False, repr=False)
    _active_slots: set[str] = field(default_factory=set, init=False, repr=False)
    # Diagnostic counters only; they never influence assignment.
    losses: int = field(default=0, init=False)
    swaps: int = field(default=0, init=False)

    def reset(self) -> None:
        self._last.clear()
        self._active_slots.clear()
        self.losses = 0
        self.swaps = 0

    # ------------------------------------------------------------------ helpers

    def _track(self, slot: str, now_s: float) -> tuple[_Track, float] | None:
        entry = self._last.get(slot)
        if entry is None:
            return None
        dt = now_s - entry.time_s
        if dt < 0.0 or dt > self.max_age_s:
            return None
        return entry, dt

    def _allowed_jump(self, dt: float) -> float:
        return self.max_jump_m + self.max_speed_m_s * min(dt, self.max_prediction_s)

    def _predicted(self, slot: str, now_s: float) -> np.ndarray | None:
        entry = self._track(slot, now_s)
        if entry is None:
            return None
        track, dt = entry
        prediction_dt = min(dt, self.max_prediction_s)
        return track.position + track.velocity * prediction_dt

    def _distance(self, slot: str, position: np.ndarray, now_s: float) -> float | None:
        predicted = self._predicted(slot, now_s)
        if predicted is None:
            return None
        return float(np.linalg.norm(predicted - position))

    def _record(self, slot: str, position: np.ndarray, now_s: float) -> None:
        previous = self._track(slot, now_s)
        velocity = np.zeros(3, dtype=float)
        if previous is not None:
            track, dt = previous
            if dt > 1e-6:
                predicted = track.position + track.velocity * min(dt, self.max_prediction_s)
                if float(np.linalg.norm(predicted - position)) <= self._allowed_jump(dt):
                    raw_velocity = (position - track.position) / dt
                    if self.velocity_smoothing_s > 0.0:
                        alpha = 1.0 - math.exp(-dt / float(self.velocity_smoothing_s))
                    else:
                        alpha = 1.0
                    velocity = track.velocity + alpha * (raw_velocity - track.velocity)
            else:
                velocity = track.velocity.copy()
        self._last[slot] = _Track(position.copy(), now_s, velocity)

    @staticmethod
    def _wrist(points: np.ndarray) -> np.ndarray:
        return np.asarray(points, dtype=float).reshape(-1, 3)[0]

    # --------------------------------------------------------------------- API

    def assign(
        self,
        detections: Sequence[tuple[str, np.ndarray, Any]],
        now_s: float,
    ) -> dict[str, tuple[np.ndarray, Any]]:
        """Map detections to slots.

        ``detections`` are ``(mediapipe_label, points, extra)`` tuples where
        ``points`` is the (21, 3) landmark array whose first row is the wrist and
        ``extra`` is any payload to carry through (e.g. the image landmarks).
        Returns ``{slot: (points, extra)}`` with at most one entry per slot.
        """

        detections = [d for d in detections if d[0] in SLOTS][:2]
        assigned: dict[str, tuple[np.ndarray, Any]] = {}

        if len(detections) == 1:
            label, points, extra = detections[0]
            wrist = self._wrist(points)
            candidates = []
            for slot in SLOTS:
                entry = self._track(slot, now_s)
                if entry is None:
                    continue
                _track, dt = entry
                predicted = _track.position + _track.velocity * min(dt, self.max_prediction_s)
                distance = float(np.linalg.norm(predicted - wrist))
                if distance <= self._allowed_jump(dt):
                    candidates.append((distance, slot))
            slot = min(candidates)[1] if candidates else label
            if slot != label:
                self.swaps += 1
            assigned[slot] = (points, extra)

        elif len(detections) == 2:
            first, second = detections
            wrists = (self._wrist(first[1]), self._wrist(second[1]))
            # Option A: first -> Left, second -> Right. Option B: swapped.
            costs = []
            for order in ((LEFT, RIGHT), (RIGHT, LEFT)):
                total = 0.0
                for slot, wrist in zip(order, wrists):
                    distance = self._distance(slot, wrist, now_s)
                    if distance is not None:
                        total += distance
                costs.append(total)
            both_known = all(self._track(slot, now_s) is not None for slot in SLOTS)

            if both_known:
                order = (LEFT, RIGHT) if costs[0] <= costs[1] else (RIGHT, LEFT)
            elif first[0] != second[0]:
                order = (first[0], second[0])
            else:
                # Same label twice: the hand with the smaller x (camera frame,
                # x grows to the right) is the left one.
                order = (LEFT, RIGHT) if wrists[0][0] <= wrists[1][0] else (RIGHT, LEFT)
            for slot, detection in zip(order, (first, second)):
                if detection[0] != slot:
                    self.swaps += 1
                assigned[slot] = (detection[1], detection[2])

        assigned_slots = set(assigned)
        self.losses += len(self._active_slots - assigned_slots)
        self._active_slots = assigned_slots
        for slot, (points, _extra) in assigned.items():
            self._record(slot, self._wrist(points), now_s)
        return assigned
