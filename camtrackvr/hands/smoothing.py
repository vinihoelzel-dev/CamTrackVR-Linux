"""Temporal smoothing of hand landmarks (One Euro filter).

The MediaPipe landmarks jitter from frame to frame, and the metric depth derived
from the apparent palm size jitters even more. Sent as-is, the virtual hands
shake. A One Euro filter smooths strongly while a hand is still and almost not
at all while it moves fast, so the shake goes away without a noticeable lag.

The cutoff is driven by the speed of the whole hand (mean velocity of the 21
landmarks) so the independent noise of individual fingers does not open the
filter, and the depth axis can be filtered harder because it is the noisiest.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


def _alpha(cutoff_hz: float, dt: float) -> float:
    tau = 1.0 / (2.0 * math.pi * max(cutoff_hz, 1e-6))
    return 1.0 / (1.0 + tau / dt)


@dataclass
class _SlotState:
    value: np.ndarray
    raw: np.ndarray
    velocity: np.ndarray
    time_s: float


@dataclass
class HandSmoother:
    """One One Euro filter per hand slot.

    ``min_cutoff_hz``: cutoff when the hand is still (lower = smoother).
    ``beta``: how fast the cutoff opens with hand speed (higher = less lag).
    ``depth_scale``: multiplies the cutoff of the depth (z) axis.
    ``reset_gap_s`` / ``reset_jump_m``: a hand that was not seen for that long, or
    that moved farther than that in one step, is a new hand: no smoothing across.
    """

    min_cutoff_hz: float = 0.8
    beta: float = 8.0
    depth_scale: float = 0.6
    derivative_cutoff_hz: float = 1.0
    reset_gap_s: float = 0.5
    reset_jump_m: float = 0.15
    _state: dict[str, _SlotState] = field(default_factory=dict, init=False, repr=False)

    def reset(self) -> None:
        self._state.clear()

    def drop(self, slot: str) -> None:
        self._state.pop(slot, None)

    def smooth(self, slot: str, points: np.ndarray, time_s: float) -> np.ndarray:
        """Return the smoothed (21, 3) landmarks for ``slot`` at ``time_s``."""

        raw = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        state = self._state.get(slot)

        if state is not None:
            dt = time_s - state.time_s
            jumped = float(np.linalg.norm(raw[0] - state.raw[0])) > self.reset_jump_m
            if dt <= 0.0:
                # Duplicate or out-of-order timestamp: keep the previous output.
                return state.value.astype(np.float32).reshape(np.shape(points))
            if dt > self.reset_gap_s or jumped or state.raw.shape != raw.shape:
                state = None

        if state is None:
            self._state[slot] = _SlotState(raw.copy(), raw.copy(), np.zeros(3), time_s)
            return np.asarray(points, dtype=np.float32).copy()

        velocity = (raw - state.raw).mean(axis=0) / dt
        velocity = state.velocity + _alpha(self.derivative_cutoff_hz, dt) * (velocity - state.velocity)
        cutoff = self.min_cutoff_hz + self.beta * float(np.linalg.norm(velocity))
        alpha = np.array(
            [
                _alpha(cutoff, dt),
                _alpha(cutoff, dt),
                _alpha(cutoff * self.depth_scale, dt),
            ]
        )
        value = state.value + alpha * (raw - state.value)
        self._state[slot] = _SlotState(value, raw, velocity, time_s)
        return value.astype(np.float32).reshape(np.shape(points))
