"""Read a DualShock 4 and forward mapped controls to the local OpenVR driver.

Optional runtime dependencies: ``pygame`` and ``pynput``. Run with
``py -3.11 -m camtrackvr.steamvr.bridge`` after installing the optional
``steamvr-input`` extra.
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import math
import socket
import time

from .input_modes import InputFrame, InputModeRouter, normalize_button_names

log = logging.getLogger("camtrackvr.steamvr.bridge")


class PygameDS4Source:
    """SDL GameController adapter with standardized DS4/Xbox-style names."""

    def __init__(self, device_index: int | None = None) -> None:
        try:
            import pygame
        except ImportError as exc:  # pragma: no cover - optional runtime dep
            raise RuntimeError(
                "DS4 bridge requires pygame. Install with: "
                "py -3.11 -m pip install 'camtrackvr[steamvr-input]'"
            ) from exc

        self._pygame = pygame
        pygame.init()
        try:
            from pygame._sdl2 import controller as sdl_controller
        except ImportError as exc:  # pragma: no cover - package build specific
            raise RuntimeError("Installed pygame build has no SDL2 controller API") from exc
        self._controller_api = sdl_controller
        sdl_controller.init()
        self.controller = None
        self._preferred_name = ""
        self._next_reconnect_at = 0.0
        self.device_name = ""
        count = sdl_controller.get_count()
        candidates: list[tuple[int, str]] = []
        for index in range(count):
            if not sdl_controller.is_controller(index):
                continue
            name = sdl_controller.name_forindex(index) or f"Controller {index}"
            low = name.lower()
            if any(token in low for token in ("dualshock", "wireless controller", "sony")):
                candidates.append((index, name))

        selected = device_index
        if selected is None:
            if len(candidates) == 1:
                selected = candidates[0][0]
            elif len(candidates) > 1:
                names = ", ".join(f"{i}:{name}" for i, name in candidates)
                raise RuntimeError(f"More than one Sony controller found; use --device-index ({names})")
            elif count == 1 and sdl_controller.is_controller(0):
                selected = 0
            else:
                raise RuntimeError(
                    "No DS4 was found. Connect it by USB/Bluetooth or specify --device-index."
                )

        if selected < 0 or selected >= count:
            raise RuntimeError(f"DS4 device index {selected} is unavailable (found {count})")
        if not sdl_controller.is_controller(selected):
            raise RuntimeError(
                f"SDL device index {selected} is not a mapped game controller; "
                "try DS4Windows/XInput or another --device-index."
            )
        self.controller = sdl_controller.Controller(selected)
        self.device_name = sdl_controller.name_forindex(selected) or f"Controller {selected}"
        self._preferred_name = self.device_name.casefold()
        log.info("DS4 connected index=%d name=%s", selected, self.device_name)

    def _stick_axis(self, axis: int) -> float:
        value = float(self.controller.get_axis(axis))
        if not math.isfinite(value):
            return 0.0
        return max(-1.0, min(1.0, value / 32768.0))

    def _trigger_axis(self, axis: int) -> float:
        value = float(self.controller.get_axis(axis))
        if not math.isfinite(value):
            return 0.0
        return max(0.0, min(1.0, value / 32768.0))

    def _try_reconnect(self, now: float) -> bool:
        if now < self._next_reconnect_at:
            return False
        self._next_reconnect_at = now + 1.0
        api = self._controller_api
        count = api.get_count()
        candidates: list[int] = []
        for index in range(count):
            if not api.is_controller(index):
                continue
            name = (api.name_forindex(index) or "").casefold()
            if name == self._preferred_name or self._preferred_name in name or name in self._preferred_name:
                candidates.append(index)
        if not candidates:
            return False
        try:
            selected = candidates[0]
            self.controller = api.Controller(selected)
            self.device_name = api.name_forindex(selected) or f"Controller {selected}"
            log.info("DS4 reconnected index=%d name=%s", selected, self.device_name)
            return True
        except Exception as exc:
            log.debug("DS4 reconnect attempt failed: %s", exc)
            self.controller = None
            return False

    def read(self, now: float) -> tuple[frozenset[str], float, float, float, float, float, float, bool]:
        pygame = self._pygame
        pygame.event.pump()
        controller = self.controller
        try:
            attached = bool(controller and controller.attached())
        except Exception:
            attached = False
        if not attached:
            if controller is not None:
                try:
                    controller.quit()
                except Exception:
                    pass
                self.controller = None
            self._try_reconnect(now)
            return frozenset(), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False

        try:
            api = self._pygame
            buttons: set[str] = set()
            for button, name in (
                (api.CONTROLLER_BUTTON_A, "cross"),
                (api.CONTROLLER_BUTTON_B, "circle"),
                (api.CONTROLLER_BUTTON_X, "square"),
                (api.CONTROLLER_BUTTON_Y, "triangle"),
                (api.CONTROLLER_BUTTON_BACK, "share"),
                (api.CONTROLLER_BUTTON_START, "options"),
                (api.CONTROLLER_BUTTON_LEFTSTICK, "l3"),
                (api.CONTROLLER_BUTTON_RIGHTSTICK, "r3"),
                (api.CONTROLLER_BUTTON_LEFTSHOULDER, "l1"),
                (api.CONTROLLER_BUTTON_RIGHTSHOULDER, "r1"),
                (api.CONTROLLER_BUTTON_DPAD_UP, "dpad_up"),
                (api.CONTROLLER_BUTTON_DPAD_DOWN, "dpad_down"),
                (api.CONTROLLER_BUTTON_DPAD_LEFT, "dpad_left"),
                (api.CONTROLLER_BUTTON_DPAD_RIGHT, "dpad_right"),
                (api.CONTROLLER_BUTTON_GUIDE, "guide"),
            ):
                if controller.get_button(button):
                    buttons.add(name)
            left_trigger = self._trigger_axis(api.CONTROLLER_AXIS_TRIGGERLEFT)
            right_trigger = self._trigger_axis(api.CONTROLLER_AXIS_TRIGGERRIGHT)
            return (
                normalize_button_names(buttons),
                self._stick_axis(api.CONTROLLER_AXIS_LEFTX),
                -self._stick_axis(api.CONTROLLER_AXIS_LEFTY),
                self._stick_axis(api.CONTROLLER_AXIS_RIGHTX),
                -self._stick_axis(api.CONTROLLER_AXIS_RIGHTY),
                left_trigger,
                right_trigger,
                True,
            )
        except Exception as exc:
            log.warning("DS4 read failed; releasing controls and reconnecting: %s", exc)
            try:
                controller.quit()
            except Exception:
                pass
            self.controller = None
            return frozenset(), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False

    def close(self) -> None:
        if self.controller is not None:
            try:
                self.controller.quit()
            except Exception:
                pass
        self._controller_api.quit()
        self._pygame.quit()


class PynputMouseSource:
    """Global relative mouse reader; it does not steal focus or move the cursor."""

    def __init__(self) -> None:
        try:
            from pynput import mouse
        except ImportError as exc:  # pragma: no cover - optional runtime dep
            raise RuntimeError(
                "Mouse bridge requires pynput. Install with: "
                "py -3.11 -m pip install 'camtrackvr[steamvr-input]'"
            ) from exc
        import threading

        self._lock = threading.Lock()
        self._dx = 0.0
        self._dy = 0.0
        self._left = False
        self._right = False
        self._last_pos: tuple[int, int] | None = None

        def on_move(x: int, y: int) -> None:
            with self._lock:
                if self._last_pos is not None:
                    self._dx += x - self._last_pos[0]
                    self._dy += y - self._last_pos[1]
                self._last_pos = (x, y)

        def on_click(_x: int, _y: int, button, pressed: bool) -> None:
            with self._lock:
                if button == mouse.Button.left:
                    self._left = bool(pressed)
                elif button == mouse.Button.right:
                    self._right = bool(pressed)

        self._listener = mouse.Listener(on_move=on_move, on_click=on_click)
        self._listener.start()

    def read(self) -> tuple[float, float, bool, bool]:
        with self._lock:
            dx, dy = self._dx, self._dy
            self._dx = self._dy = 0.0
            return dx, dy, self._left, self._right

    def close(self) -> None:
        self._listener.stop()


class LocalDriverTransport:
    """Loopback-only UDP transport; never binds or sends on a LAN interface."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9002) -> None:
        address = ipaddress.ip_address(host)
        if address.version != 4 or not address.is_loopback:
            raise ValueError("SteamVR bridge transport requires IPv4 loopback (127.0.0.1)")
        if not (1 <= int(port) <= 65535):
            raise ValueError("UDP port must be in 1..65535")
        if int(port) == 9000:
            raise ValueError("UDP 9000 is reserved for VRChat OSC; the SteamVR bridge uses 9002")
        self.destination = (str(address), int(port))
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, packet: bytes) -> None:
        if len(packet) > 512:
            raise ValueError("SteamVR input packet exceeds the 512-byte safety limit")
        self._socket.sendto(packet, self.destination)

    def close(self) -> None:
        self._socket.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Forward DS4 and mouse input to the local SteamVR driver")
    parser.add_argument("--device-index", type=int, default=None, help="SDL joystick index for the DS4")
    parser.add_argument("--rate", type=float, default=120.0, help="poll/send rate in Hz")
    parser.add_argument("--deadzone", type=float, default=0.18)
    parser.add_argument("--mouse-sensitivity", type=float, default=0.0025, help="radians per mouse pixel")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not (10.0 <= args.rate <= 500.0):
        raise SystemExit("--rate must be between 10 and 500 Hz")

    source = PygameDS4Source(device_index=args.device_index)
    mouse = PynputMouseSource()
    transport = LocalDriverTransport()
    router = InputModeRouter(deadzone=args.deadzone, mouse_sensitivity=args.mouse_sensitivity)
    period = 1.0 / args.rate
    sequence = 0
    log.info("Bridge active; initial mode=0 (Interaction), destination=%s:%d",
             *transport.destination)
    try:
        while True:
            started = time.monotonic()
            values = source.read(started)
            buttons, left_x, left_y, right_x, right_y, lt, rt, connected = values
            dx, dy, mouse_left, mouse_right = mouse.read()
            mapped = router.update(
                InputFrame(
                    timestamp=started,
                    left_x=left_x,
                    left_y=left_y,
                    right_x=right_x,
                    right_y=right_y,
                    buttons=buttons,
                    left_trigger=lt,
                    right_trigger=rt,
                    mouse_dx=dx,
                    mouse_dy=dy,
                    mouse_left=mouse_left,
                    mouse_right=mouse_right,
                    ds4_connected=connected,
                )
            )
            if mapped.mode_changed:
                log.info("mode=%d", int(mapped.mode))
            transport.send(mapped.to_packet(sequence))
            sequence = (sequence + 1) & 0xFFFFFFFF
            delay = period - (time.monotonic() - started)
            if delay > 0:
                time.sleep(delay)
    except KeyboardInterrupt:
        log.info("Bridge stopping")
    finally:
        transport.close()
        mouse.close()
        source.close()
    return 0


if __name__ == "__main__":  # pragma: no cover - hardware entry point
    raise SystemExit(main())
