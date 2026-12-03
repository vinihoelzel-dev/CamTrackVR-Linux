"""Stable Left/Right slot assignment for detected hands.

MediaPipe labels each frame independently, and with a single hand in view (or a
wide-angle, low-resolution image) the label flips between ``Left`` and ``Right``
from one frame to the next. Fed straight to the game, one real hand then drives
both virtual hands alternately and they end up on top of each other.

``HandSlotTracker`` decides which slot a detection belongs to from where each
slot's hand was last seen (temporal continuity of the wrist) and only falls back
to MediaPipe's label when there is no usable history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

LEFT = "Left"
RIGHT = "Right"
SLOTS = (LEFT, RIGHT)


@dataclass
class HandSlotTracker:
    """Assigns detections to the ``Left``/``Right`` slots.

    ``max_jump_m``: largest wrist displacement between two detections that is
    still considered the same hand.
    ``max_age_s``: how long a slot's last position stays usable as history.
    """

    max_jump_m: float = 0.15
    max_age_s: float = 0.8
    _last: dict[str, tuple[np.ndarray, float]] = field(default_factory=dict, init=False, repr=False)

    def reset(self) -> None:
        self._last.clear()

    # ------------------------------------------------------------------ helpers

    def _history(self, slot: str, now_s: float) -> np.ndarray | None:
        entry = self._last.get(slot)
        if entry is None:
            return None
        position, seen_s = entry
        age = now_s - seen_s
        if age < 0.0 or age > self.max_age_s:
            return None
        return position

    def _distance(self, slot: str, position: np.ndarray, now_s: float) -> float | None:
        previous = self._history(slot, now_s)
        if previous is None:
            return None
        return float(np.linalg.norm(previous - position))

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
                distance = self._distance(slot, wrist, now_s)
                if distance is not None and distance <= self.max_jump_m:
                    candidates.append((distance, slot))
            slot = min(candidates)[1] if candidates else label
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
            both_known = all(self._history(slot, now_s) is not None for slot in SLOTS)

            if both_known:
                order = (LEFT, RIGHT) if costs[0] <= costs[1] else (RIGHT, LEFT)
            elif first[0] != second[0]:
                order = (first[0], second[0])
            else:
                # Same label twice: the hand with the smaller x (camera frame,
                # x grows to the right) is the left one.
                order = (LEFT, RIGHT) if wrists[0][0] <= wrists[1][0] else (RIGHT, LEFT)
            for slot, detection in zip(order, (first, second)):
                assigned[slot] = (detection[1], detection[2])

        for slot, (points, _extra) in assigned.items():
            self._last[slot] = (self._wrist(points).copy(), now_s)
        return assigned
