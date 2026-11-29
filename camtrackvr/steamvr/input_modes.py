"""Deterministic DS4/mouse routing for the two virtual SteamVR controllers.

This module deliberately contains no device I/O. Hardware adapters normalize
their events into :class:`InputFrame`; the native OpenVR driver consumes the
resulting versioned payload. Keeping the router pure makes mode switching and
dead-zone behavior testable without a DS4 or a running SteamVR session.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Iterable

_WIRE_PACKET = struct.Struct("<4sIBB8f2f2fI")
_BUTTON_BITS = {
    "cross": 0,
    "circle": 1,
    "square": 2,
    "triangle": 3,
    "share": 4,
    "options": 5,
    "l3": 6,
    "r3": 7,
    "l1": 8,
    "r1": 9,
    "dpad_up": 10,
    "dpad_down": 11,
    "dpad_left": 12,
    "dpad_right": 13,
    "guide": 14,
}


class ControlMode(IntEnum):
    INTERACTION = 0
    HUD_GUI = 1
    COMBINED = 2


@dataclass(frozen=True)
class InputFrame:
    """One normalized hardware snapshot.

    Stick axes use [-1, 1], with positive X right and positive Y up. Button
    names are SDL-style lower-case names (``triangle``, ``dpad_up``, etc.).
    Mouse deltas are relative counts since the previous snapshot. Pointer deltas
    emitted downstream are radians, not metres.
    """

    timestamp: float
    left_x: float = 0.0
    left_y: float = 0.0
    right_x: float = 0.0
    right_y: float = 0.0
    buttons: frozenset[str] = frozenset()
    left_trigger: float = 0.0
    right_trigger: float = 0.0
    mouse_dx: float = 0.0
    mouse_dy: float = 0.0
    mouse_left: bool = False
    mouse_right: bool = False
    ds4_connected: bool = True


@dataclass(frozen=True)
class MappedInput:
    """Driver-facing logical state for one polling frame."""

    mode: ControlMode
    interaction_left: tuple[float, float]
    interaction_right: tuple[float, float]
    hud_left: tuple[float, float]
    hud_right: tuple[float, float]
    buttons: frozenset[str]
    left_trigger: float
    right_trigger: float
    pointer_yaw_delta: float
    pointer_pitch_delta: float
    pointer_trigger: bool
    pointer_grip: bool
    ds4_connected: bool
    mode_changed: bool = False

    def to_payload(self, sequence: int) -> dict:
        """Return the stable JSON schema expected by the native driver."""
        return {
            "version": 1,
            "sequence": int(sequence),
            "mode": int(self.mode),
            "connected": bool(self.ds4_connected),
            "interaction": {
                "left": list(self.interaction_left),
                "right": list(self.interaction_right),
            },
            "hud": {
                "left": list(self.hud_left),
                "right": list(self.hud_right),
            },
            "buttons": sorted(self.buttons),
            "triggers": {
                "left": float(self.left_trigger),
                "right": float(self.right_trigger),
            },
            "pointer": {
                "yaw_delta": float(self.pointer_yaw_delta),
                "pitch_delta": float(self.pointer_pitch_delta),
                "trigger": bool(self.pointer_trigger),
                "grip": bool(self.pointer_grip),
            },
        }

    def to_json(self, sequence: int) -> bytes:
        return json.dumps(
            self.to_payload(sequence), separators=(",", ":"), allow_nan=False
        ).encode("utf-8")

    def to_packet(self, sequence: int) -> bytes:
        """Pack a bounded, versioned binary UDP frame for the native driver."""
        flags = int(self.ds4_connected)
        flags |= int(self.pointer_trigger) << 1
        flags |= int(self.pointer_grip) << 2
        button_mask = 0
        for button in self.buttons:
            bit = _BUTTON_BITS.get(button)
            if bit is not None:
                button_mask |= 1 << bit
        values = (
            *self.interaction_left,
            *self.interaction_right,
            *self.hud_left,
            *self.hud_right,
            self.left_trigger,
            self.right_trigger,
            self.pointer_yaw_delta,
            self.pointer_pitch_delta,
        )
        return _WIRE_PACKET.pack(
            b"CTV1",
            int(sequence) & 0xFFFFFFFF,
            int(self.mode),
            flags,
            *(float(value) for value in values),
            button_mask,
        )


def _finite_axis(value: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(-1.0, min(1.0, result)) if math.isfinite(result) else 0.0


def _radial_deadzone(x: float, y: float, deadzone: float) -> tuple[float, float]:
    """Apply a rescaled radial dead zone and clamp diagonal magnitude."""
    x, y = _finite_axis(x), _finite_axis(y)
    magnitude = math.hypot(x, y)
    dz = max(0.0, min(0.95, float(deadzone)))
    if magnitude <= dz:
        return 0.0, 0.0
    scaled = min(1.0, (magnitude - dz) / (1.0 - dz))
    factor = scaled / magnitude
    return x * factor, y * factor


def _finite_trigger(value: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, result)) if math.isfinite(result) else 0.0


def _finite_mouse_delta(value: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(-500.0, min(500.0, result)) if math.isfinite(result) else 0.0


class InputModeRouter:
    """Cycle modes with Triangle+D-pad-Up and map DS4 plus mouse inputs.

    Mode 0 publishes the DS4 sticks as interaction axes. Mode 1 publishes them
    as HUD/GUI axes. Mode 2 publishes both and adds mouse deltas as relative
    pointer aim for the right virtual controller. The chord is consumed while
    held and only one transition is generated until both buttons are released.
    """

    def __init__(
        self,
        *,
        initial_mode: ControlMode = ControlMode.INTERACTION,
        deadzone: float = 0.18,
        debounce_s: float = 0.35,
        mouse_sensitivity: float = 0.0025,
    ) -> None:
        self.mode = ControlMode(initial_mode)
        self.deadzone = max(0.0, min(0.95, float(deadzone)))
        self.debounce_s = max(0.0, float(debounce_s))
        try:
            sensitivity = float(mouse_sensitivity)
        except (TypeError, ValueError):
            sensitivity = 0.0025
        if not math.isfinite(sensitivity):
            sensitivity = 0.0025
        self.mouse_sensitivity = max(0.0, min(0.0025, sensitivity))
        self._chord_latched = False
        self._last_toggle = -math.inf
        self._block_mouse_left_until_release = False
        self._block_mouse_right_until_release = False

    def reset(self) -> None:
        """Return to Interaction mode and clear chord/debounce state."""
        self.mode = ControlMode.INTERACTION
        self._chord_latched = False
        self._last_toggle = -math.inf
        self._block_mouse_left_until_release = False
        self._block_mouse_right_until_release = False

    def update(self, frame: InputFrame) -> MappedInput:
        now = float(frame.timestamp)
        buttons = set(frame.buttons) if frame.ds4_connected else set()
        previous_mode = self.mode
        chord_down = frame.ds4_connected and {"triangle", "dpad_up"}.issubset(buttons)
        changed = False

        if chord_down and not self._chord_latched:
            self._chord_latched = True
            if now - self._last_toggle >= self.debounce_s:
                self.mode = ControlMode((int(self.mode) + 1) % 3)
                self._last_toggle = now
                changed = True
        elif not chord_down:
            self._chord_latched = False

        # Consume both chord buttons whenever the complete chord is held.
        if chord_down:
            buttons.difference_update(("triangle", "dpad_up"))

        if changed and self.mode == ControlMode.COMBINED:
            self._block_mouse_left_until_release = bool(frame.mouse_left)
            self._block_mouse_right_until_release = bool(frame.mouse_right)
        elif previous_mode != self.mode and self.mode != ControlMode.COMBINED:
            self._block_mouse_left_until_release = False
            self._block_mouse_right_until_release = False

        if not frame.mouse_left:
            self._block_mouse_left_until_release = False
        if not frame.mouse_right:
            self._block_mouse_right_until_release = False

        if not frame.ds4_connected:
            buttons.clear()

        left = _radial_deadzone(frame.left_x, frame.left_y, self.deadzone)
        right = _radial_deadzone(frame.right_x, frame.right_y, self.deadzone)
        left_trigger = _finite_trigger(frame.left_trigger) if frame.ds4_connected else 0.0
        right_trigger = _finite_trigger(frame.right_trigger) if frame.ds4_connected else 0.0

        interaction_enabled = self.mode in (ControlMode.INTERACTION, ControlMode.COMBINED)
        hud_enabled = self.mode in (ControlMode.HUD_GUI, ControlMode.COMBINED)
        pointer_enabled = self.mode == ControlMode.COMBINED

        return MappedInput(
            mode=self.mode,
            interaction_left=left if interaction_enabled and frame.ds4_connected else (0.0, 0.0),
            interaction_right=right if interaction_enabled and frame.ds4_connected else (0.0, 0.0),
            hud_left=left if hud_enabled and frame.ds4_connected else (0.0, 0.0),
            hud_right=right if hud_enabled and frame.ds4_connected else (0.0, 0.0),
            buttons=frozenset(buttons),
            left_trigger=left_trigger,
            right_trigger=right_trigger,
            pointer_yaw_delta=(
                -_finite_mouse_delta(frame.mouse_dx) * self.mouse_sensitivity
                if pointer_enabled and not changed
                else 0.0
            ),
            pointer_pitch_delta=(
                -_finite_mouse_delta(frame.mouse_dy) * self.mouse_sensitivity
                if pointer_enabled and not changed
                else 0.0
            ),
            pointer_trigger=bool(
                pointer_enabled and frame.mouse_left and not self._block_mouse_left_until_release
            ),
            pointer_grip=bool(
                pointer_enabled and frame.mouse_right and not self._block_mouse_right_until_release
            ),
            ds4_connected=bool(frame.ds4_connected),
            mode_changed=changed,
        )


def normalize_button_names(names: Iterable[str]) -> frozenset[str]:
    """Canonicalize backend button names for stable adapters and tests."""
    return frozenset(str(name).strip().lower().replace(" ", "_") for name in names if name)
