"""Configurable filtering, stale handling and plausibility checks.

Two independent concerns live here:

1. Smoothing - a One Euro filter (low latency at speed, strong smoothing at
   rest) applied separately to hip position, foot positions and rotations.
2. State handling - holding the last valid pose briefly, marking trackers stale,
   refusing implausible jumps and stopping transmission after a timeout.

The filter bank is deterministic given (samples, timestamps), which makes it
easy to unit test without threads or a camera.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import types as T
from .math3d import matrix_from_euler_zxy_deg, wrap_deg_180


# ---------------------------------------------------------------------------
# One Euro filter primitives
# ---------------------------------------------------------------------------
class LowPassFilter:
    def __init__(self) -> None:
        self._value: float | None = None

    def reset(self) -> None:
        self._value = None

    @property
    def value(self) -> float | None:
        return self._value

    def set(self, value: float) -> None:
        self._value = float(value)

    def __call__(self, value: float, alpha: float) -> float:
        alpha = max(0.0, min(1.0, float(alpha)))
        if self._value is None:
            self._value = float(value)
        else:
            self._value = alpha * float(value) + (1.0 - alpha) * self._value
        return self._value


class OneEuroFilter:
    """Standard One Euro filter for a scalar signal.

    ``min_cutoff`` (Hz) controls smoothing at rest, ``beta`` controls how much
    the cutoff opens with speed, ``d_cutoff`` smooths the derivative estimate.
    """

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.0,
        d_cutoff: float = 1.0,
        freq: float = 30.0,
    ) -> None:
        self.min_cutoff = max(1e-3, float(min_cutoff))
        self.beta = max(0.0, float(beta))
        self.d_cutoff = max(1e-3, float(d_cutoff))
        self.freq = max(1.0, float(freq))
        self._x = LowPassFilter()
        self._dx = LowPassFilter()

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(1e-6, cutoff))
        return 1.0 / (1.0 + tau / max(1e-9, dt))

    def reset(self) -> None:
        self._x.reset()
        self._dx.reset()

    def __call__(self, value: float, dt: float | None = None) -> float:
        x = float(value)
        if not math.isfinite(x):
            return self._x.value if self._x.value is not None else 0.0
        if dt is None or not math.isfinite(dt) or dt <= 0.0:
            dt = 1.0 / self.freq
        dt = min(max(dt, 1.0 / 1000.0), 0.5)

        previous = self._x.value
        if previous is None:
            self._x.set(x)
            self._dx.set(0.0)
            return x

        raw_dx = (x - previous) / dt
        edx = self._dx(raw_dx, self._alpha(self.d_cutoff, dt))
        cutoff = self.min_cutoff + self.beta * abs(edx)
        return self._x(x, self._alpha(cutoff, dt))


class VectorOneEuroFilter:
    """Three independent One Euro filters, one per axis."""

    def __init__(self, min_cutoff: float, beta: float, d_cutoff: float = 1.0, freq: float = 30.0):
        self._filters = [
            OneEuroFilter(min_cutoff, beta, d_cutoff, freq) for _ in range(3)
        ]

    def reset(self) -> None:
        for f in self._filters:
            f.reset()

    def __call__(self, value: np.ndarray, dt: float | None = None) -> np.ndarray:
        v = np.asarray(value, dtype=float).reshape(3)
        return np.array([f(float(v[i]), dt) for i, f in enumerate(self._filters)], dtype=float)


class EulerZXYFilter:
    """One Euro filter for Euler angles in degrees with wrap-around handling."""

    def __init__(self, min_cutoff: float, beta: float, d_cutoff: float = 1.0, freq: float = 30.0):
        self._filters = [
            OneEuroFilter(min_cutoff, beta, d_cutoff, freq) for _ in range(3)
        ]
        self._prev_input: np.ndarray | None = None
        self._unwrapped = np.zeros(3, dtype=float)

    def reset(self) -> None:
        for f in self._filters:
            f.reset()
        self._prev_input = None
        self._unwrapped = np.zeros(3, dtype=float)

    def __call__(self, euler_deg: np.ndarray, dt: float | None = None) -> np.ndarray:
        e = np.asarray(euler_deg, dtype=float).reshape(3)
        if self._prev_input is None:
            self._prev_input = e.copy()
            self._unwrapped = e.copy()
            for i, f in enumerate(self._filters):
                f(float(e[i]), dt)
            return np.array([wrap_deg_180(v) for v in e], dtype=float)

        delta = np.array([wrap_deg_180(e[i] - self._prev_input[i]) for i in range(3)])
        self._unwrapped = self._unwrapped + delta
        self._prev_input = e.copy()
        out = np.array(
            [wrap_deg_180(f(float(self._unwrapped[i]), dt)) for i, f in enumerate(self._filters)],
            dtype=float,
        )
        return out


# ---------------------------------------------------------------------------
# Filter configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class FilterParams:
    min_cutoff: float = 1.0
    beta: float = 0.05
    d_cutoff: float = 1.0


@dataclass(frozen=True)
class FilterSettings:
    hip_position: FilterParams = FilterParams(1.2, 0.05, 1.0)
    foot_position: FilterParams = FilterParams(2.0, 0.12, 1.0)
    hip_rotation: FilterParams = FilterParams(1.2, 0.02, 1.0)
    foot_rotation: FilterParams = FilterParams(1.5, 0.02, 1.0)
    hold_s: float = 0.25
    stale_s: float = 0.12
    stop_send_s: float = 0.50
    max_speed_mps: float = 6.0
    max_hip_speed_mps: float = 2.0
    min_confidence: float = 0.4
    freq: float = 30.0


# ---------------------------------------------------------------------------
# Tracker filter bank
# ---------------------------------------------------------------------------
@dataclass
class _TrackerState:
    position_filter: VectorOneEuroFilter
    rotation_filter: EulerZXYFilter
    last_position: np.ndarray | None = None
    last_euler: np.ndarray | None = None
    last_time: float | None = None
    last_confidence: float = 0.0
    last_seq: int = -1


class TrackerFilterBank:
    """Smooths tracker samples and applies hold/stale/plausibility rules."""

    def __init__(self, settings: FilterSettings | None = None) -> None:
        self.settings = settings or FilterSettings()
        self._states: dict[int, _TrackerState] = {}
        self._last_result: dict[int, T.TrackerSample] = {}
        self.stats = {
            "rejected_jumps": 0,
            "held": 0,
            "stale": 0,
            "invalid": 0,
        }

    def reset(self) -> None:
        self._states.clear()
        self._last_result.clear()
        for key in self.stats:
            self.stats[key] = 0

    def _state_for(self, sample: T.TrackerSample) -> _TrackerState:
        state = self._states.get(sample.tracker_id)
        if state is None:
            if sample.role == T.TrackerRole.HIP:
                pos_params = self.settings.hip_position
                rot_params = self.settings.hip_rotation
            else:
                pos_params = self.settings.foot_position
                rot_params = self.settings.foot_rotation
            state = _TrackerState(
                position_filter=VectorOneEuroFilter(
                    pos_params.min_cutoff, pos_params.beta, pos_params.d_cutoff, self.settings.freq
                ),
                rotation_filter=EulerZXYFilter(
                    rot_params.min_cutoff, rot_params.beta, rot_params.d_cutoff, self.settings.freq
                ),
            )
            self._states[sample.tracker_id] = state
        return state

    def update(self, samples: list[T.TrackerSample], now: float) -> T.TrackerSet:
        """Filter fresh samples and produce a complete tracker set.

        ``samples`` must contain only trackers produced for the current frame.
        Missing trackers are filled from state according to hold/stale rules.
        """
        s = self.settings
        result: dict[int, T.TrackerSample] = {}
        fresh_ids = {sample.tracker_id for sample in samples}

        for sample in samples:
            state = self._state_for(sample)
            position = np.asarray(sample.position, dtype=float)
            euler = np.asarray(sample.euler_deg, dtype=float)

            if not (np.all(np.isfinite(position)) and np.all(np.isfinite(euler))):
                self.stats["invalid"] += 1
                sample.valid = False
                sample.note = "non-finite tracker values"
                result[sample.tracker_id] = sample
                continue

            dt = None if state.last_time is None else now - state.last_time
            if state.last_position is not None and dt is not None and dt > 1e-4:
                speed = float(np.linalg.norm(position - state.last_position) / dt)
                limit = s.max_hip_speed_mps if sample.role == T.TrackerRole.HIP else s.max_speed_mps
                if speed > limit:
                    # Keep the last good value for this frame instead of jumping.
                    self.stats["rejected_jumps"] += 1
                    held = self._held_sample(sample, state, now, reason=f"jump rejected ({speed:.1f} m/s)")
                    result[sample.tracker_id] = held
                    continue

            filtered_pos = state.position_filter(position, dt)
            filtered_euler = state.rotation_filter(euler, dt)
            filtered_rot = matrix_from_euler_zxy_deg(filtered_euler)

            state.last_position = position.copy()
            state.last_euler = euler.copy()
            state.last_time = now
            state.last_confidence = float(sample.confidence)
            state.last_seq = sample.seq

            result[sample.tracker_id] = T.TrackerSample(
                tracker_id=sample.tracker_id,
                role=sample.role,
                position=filtered_pos,
                rotation_matrix=filtered_rot,
                euler_deg=filtered_euler,
                confidence=sample.confidence,
                timestamp=sample.timestamp,
                seq=sample.seq,
                stale=False,
                age_s=0.0,
                valid=True,
                note=sample.note,
                landmark_index=sample.landmark_index,
            )

        # Trackers that disappeared this frame.
        for tracker_id, state in self._states.items():
            if tracker_id in fresh_ids:
                continue
            previous = self._last_result.get(tracker_id)
            if previous is None:
                continue
            result[tracker_id] = self._held_sample(previous, state, now, reason="no landmark data")

        self._last_result = {k: v.copy() for k, v in result.items()}
        return T.TrackerSet(
            samples=result,
            timestamp=now,
            hip_height=0.0,
            ankle_ref=0.0,
            ground_contact=False,
        )

    def _held_sample(
        self,
        source: T.TrackerSample,
        state: _TrackerState,
        now: float,
        reason: str,
    ) -> T.TrackerSample:
        last_time = state.last_time if state.last_time is not None else now
        age = max(0.0, now - last_time)
        s = self.settings
        if age <= s.hold_s and state.last_position is not None:
            stale = age > s.stale_s
            valid = age <= s.stop_send_s
            if stale:
                self.stats["stale"] += 1
            else:
                self.stats["held"] += 1
            if not valid:
                self.stats["invalid"] += 1
            return T.TrackerSample(
                tracker_id=source.tracker_id,
                role=source.role,
                position=state.last_position.copy(),
                rotation_matrix=matrix_from_euler_zxy_deg(
                    state.last_euler if state.last_euler is not None else np.zeros(3)
                ),
                euler_deg=(
                    np.asarray(state.last_euler, dtype=float).copy()
                    if state.last_euler is not None
                    else np.zeros(3)
                ),
                confidence=state.last_confidence,
                timestamp=last_time,
                seq=state.last_seq,
                stale=stale,
                age_s=age,
                valid=valid,
                note=f"{reason}; held {age * 1000:.0f} ms",
                landmark_index=source.landmark_index,
            )
        self.stats["invalid"] += 1
        return T.TrackerSample(
            tracker_id=source.tracker_id,
            role=source.role,
            position=state.last_position.copy() if state.last_position is not None else np.zeros(3),
            rotation_matrix=matrix_from_euler_zxy_deg(
                state.last_euler if state.last_euler is not None else np.zeros(3)
            ),
            euler_deg=(
                np.asarray(state.last_euler, dtype=float).copy()
                if state.last_euler is not None
                else np.zeros(3)
            ),
            confidence=0.0,
            timestamp=last_time,
            seq=state.last_seq,
            stale=True,
            age_s=age,
            valid=False,
            note=f"{reason}; dropped after {age * 1000:.0f} ms",
            landmark_index=source.landmark_index,
        )
