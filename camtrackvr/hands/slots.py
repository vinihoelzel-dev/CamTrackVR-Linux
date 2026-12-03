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

from collections import deque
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
    ``vote_window`` / ``vote_max_agree``: continuity alone can lock a hand into
    the wrong slot (e.g. after one hand left the view and came back mislabeled)
    and keep it there until both hands disappear. MediaPipe's label flickers, but
    when it says "the other hand" in almost every one of the last ``vote_window``
    detections of a slot (at most ``vote_max_agree`` agreeing), the assignment is
    corrected. A flickering label agrees ~50% of the time and never triggers this.
    """

    max_jump_m: float = 0.15
    max_age_s: float = 0.8
    vote_window: int = 15
    vote_max_agree: int = 2
    _last: dict[str, tuple[np.ndarray, float]] = field(default_factory=dict, init=False, repr=False)
    _votes: dict[str, deque] = field(default_factory=dict, init=False, repr=False)
    corrections: int = field(default=0, init=False)

    def reset(self) -> None:
        self._last.clear()
        self._votes.clear()

    def _record_vote(self, slot: str, label: str) -> None:
        votes = self._votes.setdefault(slot, deque(maxlen=self.vote_window))
        votes.append(label == slot)

    def _mislabeled(self, slot: str) -> bool:
        votes = self._votes.get(slot)
        return (
            votes is not None
            and len(votes) >= self.vote_window
            and sum(votes) <= self.vote_max_agree
        )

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
        labels: dict[str, str] = {}
        for slot in SLOTS:
            if self._history(slot, now_s) is None:
                self._votes.pop(slot, None)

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
            labels[slot] = label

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
                labels[slot] = detection[0]

        for slot, label in labels.items():
            self._record_vote(slot, label)

        # Persistent disagreement with the label: undo a wrong lock-in.
        if len(assigned) == 1:
            slot = next(iter(assigned))
            if self._mislabeled(slot):
                other = RIGHT if slot == LEFT else LEFT
                assigned = {other: assigned[slot]}
                self._last.pop(slot, None)
                self._votes.clear()
                self.corrections += 1
        elif len(assigned) == 2 and all(self._mislabeled(slot) for slot in SLOTS):
            assigned = {LEFT: assigned[RIGHT], RIGHT: assigned[LEFT]}
            self._votes.clear()
            self.corrections += 1

        for slot, (points, _extra) in assigned.items():
            self._last[slot] = (self._wrist(points).copy(), now_s)
        return assigned
