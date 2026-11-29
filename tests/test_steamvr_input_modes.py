import json

import pytest

from camtrackvr.steamvr.input_modes import (
    ControlMode,
    InputFrame,
    InputModeRouter,
)


def test_starts_in_interaction_mode_and_routes_only_interaction_axes():
    router = InputModeRouter()
    mapped = router.update(InputFrame(timestamp=1.0, left_x=0.8, right_y=-0.7))

    assert mapped.mode == ControlMode.INTERACTION
    assert mapped.interaction_left[0] > 0.7
    assert mapped.interaction_right[1] < -0.6
    assert mapped.hud_left == (0.0, 0.0)
    assert mapped.hud_right == (0.0, 0.0)
    assert mapped.pointer_yaw_delta == 0.0


def test_triangle_plus_up_cycles_once_per_chord_press_and_consumes_chord():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})

    first = router.update(InputFrame(timestamp=1.0, buttons=chord))
    held = router.update(InputFrame(timestamp=1.1, buttons=chord))
    released = router.update(InputFrame(timestamp=1.2))
    second = router.update(InputFrame(timestamp=1.3, buttons=chord))

    assert first.mode == ControlMode.HUD_GUI
    assert first.mode_changed is True
    assert first.buttons == frozenset()
    assert held.mode == ControlMode.HUD_GUI
    assert held.mode_changed is False
    assert released.mode == ControlMode.HUD_GUI
    assert second.mode == ControlMode.COMBINED
    assert second.mode_changed is True


def test_debounce_suppresses_rapid_retrigger_after_release():
    router = InputModeRouter(debounce_s=0.35)
    chord = frozenset({"triangle", "dpad_up"})

    router.update(InputFrame(timestamp=1.0, buttons=chord))
    router.update(InputFrame(timestamp=1.1))
    rapid = router.update(InputFrame(timestamp=1.2, buttons=chord))
    assert rapid.mode == ControlMode.HUD_GUI
    assert rapid.mode_changed is False

    router.update(InputFrame(timestamp=1.5))
    later = router.update(InputFrame(timestamp=1.6, buttons=chord))
    assert later.mode == ControlMode.COMBINED
    assert later.mode_changed is True


def test_hud_mode_routes_sticks_to_hud_axes_only():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})
    router.update(InputFrame(timestamp=1.0, buttons=chord))

    mapped = router.update(InputFrame(timestamp=1.1, left_x=0.7, right_y=0.8))
    assert mapped.mode == ControlMode.HUD_GUI
    assert mapped.interaction_left == (0.0, 0.0)
    assert mapped.interaction_right == (0.0, 0.0)
    assert mapped.hud_left[0] > 0.6
    assert mapped.hud_right[1] > 0.7


def test_combined_mode_keeps_ds4_axes_and_adds_mouse_pointer():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})
    router.update(InputFrame(timestamp=1.0, buttons=chord))
    router.update(InputFrame(timestamp=1.1))
    router.update(InputFrame(timestamp=1.2, buttons=chord))

    mapped = router.update(
        InputFrame(
            timestamp=1.3,
            left_x=0.6,
            right_y=-0.6,
            buttons=frozenset({"cross", "triangle"}),
            mouse_dx=12,
            mouse_dy=-8,
            mouse_left=True,
            mouse_right=True,
        )
    )
    assert mapped.mode == ControlMode.COMBINED
    assert mapped.interaction_left == mapped.hud_left
    assert mapped.interaction_right == mapped.hud_right
    assert "cross" in mapped.buttons
    assert "triangle" in mapped.buttons
    assert mapped.pointer_yaw_delta == pytest.approx(-0.03)
    assert mapped.pointer_pitch_delta == pytest.approx(0.02)
    assert mapped.pointer_trigger is True
    assert mapped.pointer_grip is True


def test_mouse_is_ignored_outside_combined_mode():
    router = InputModeRouter()
    mapped = router.update(
        InputFrame(timestamp=1.0, mouse_dx=50, mouse_dy=20, mouse_left=True)
    )
    assert mapped.pointer_yaw_delta == 0.0
    assert mapped.pointer_pitch_delta == 0.0
    assert mapped.pointer_trigger is False


def test_switching_into_combined_mode_does_not_inherit_held_mouse_buttons():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})
    router.update(InputFrame(timestamp=1.0, buttons=chord))
    router.update(InputFrame(timestamp=1.1))
    mapped = router.update(
        InputFrame(
            timestamp=1.2,
            buttons=chord,
            mouse_dx=50,
            mouse_left=True,
            mouse_right=True,
        )
    )
    assert mapped.mode == ControlMode.COMBINED
    assert mapped.pointer_yaw_delta == 0.0
    assert mapped.pointer_pitch_delta == 0.0
    assert mapped.pointer_trigger is False
    assert mapped.pointer_grip is False

    router.update(InputFrame(timestamp=1.3, mouse_left=False, mouse_right=False))
    pressed_after_release = router.update(
        InputFrame(timestamp=1.4, mouse_left=True, mouse_right=True)
    )
    assert pressed_after_release.pointer_trigger is True
    assert pressed_after_release.pointer_grip is True


def test_disconnect_releases_inputs_without_changing_selected_mode():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})
    router.update(InputFrame(timestamp=1.0, buttons=chord))
    router.update(InputFrame(timestamp=1.1))
    router.update(InputFrame(timestamp=1.2, buttons=chord))

    mapped = router.update(
        InputFrame(
            timestamp=1.3,
            left_x=1.0,
            right_y=1.0,
            buttons=frozenset({"cross", "l1"}),
            left_trigger=1.0,
            right_trigger=1.0,
            mouse_dx=10,
            mouse_left=True,
            ds4_connected=False,
        )
    )
    assert mapped.mode == ControlMode.COMBINED
    assert mapped.ds4_connected is False
    assert mapped.buttons == frozenset()
    assert mapped.interaction_left == (0.0, 0.0)
    assert mapped.hud_right == (0.0, 0.0)
    assert mapped.left_trigger == 0.0
    assert mapped.right_trigger == 0.0
    assert mapped.pointer_yaw_delta != 0.0
    assert mapped.pointer_trigger is True


def test_payload_is_versioned_json_and_contains_both_sources():
    router = InputModeRouter(debounce_s=0.0)
    chord = frozenset({"triangle", "dpad_up"})
    router.update(InputFrame(timestamp=1.0, buttons=chord))
    router.update(InputFrame(timestamp=1.1))
    mapped = router.update(
        InputFrame(timestamp=1.2, mouse_dx=1, mouse_left=True, left_x=0.5)
    )

    payload = json.loads(mapped.to_json(sequence=9))
    assert payload["version"] == 1
    assert payload["sequence"] == 9
    assert payload["mode"] == 1
    assert payload["hud"]["left"][0] > 0
    assert payload["pointer"]["trigger"] is False


def test_native_driver_packet_has_fixed_header_and_button_mask():
    router = InputModeRouter()
    mapped = router.update(
        InputFrame(
            timestamp=1.0,
            buttons=frozenset({"cross", "l1"}),
            left_x=0.5,
        )
    )
    packet = mapped.to_packet(sequence=42)
    assert len(packet) == 62
    assert packet[:4] == b"CTV1"
    assert int.from_bytes(packet[4:8], "little") == 42

    guide = router.update(
        InputFrame(timestamp=1.1, buttons=frozenset({"guide"}))
    ).to_packet(sequence=43)
    assert int.from_bytes(guide[58:62], "little") == (1 << 14)


def test_local_driver_transport_sends_only_to_loopback():
    import socket
    from camtrackvr.steamvr.bridge import LocalDriverTransport

    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(1.0)
    transport = LocalDriverTransport(port=receiver.getsockname()[1])
    try:
        transport.send(b"CTV1test")
        packet, _source = receiver.recvfrom(64)
        assert packet == b"CTV1test"
    finally:
        transport.close()
        receiver.close()


def test_local_driver_transport_rejects_non_loopback_hosts():
    from camtrackvr.steamvr.bridge import LocalDriverTransport

    with pytest.raises(ValueError, match="loopback"):
        LocalDriverTransport(host="192.0.2.1", port=9002)


def test_local_driver_transport_protects_vrchat_osc_port():
    from camtrackvr.steamvr.bridge import LocalDriverTransport

    with pytest.raises(ValueError, match="reserved for VRChat OSC"):
        LocalDriverTransport(port=9000)


@pytest.mark.parametrize(
    "x,y,expected",
    [
        (0.05, 0.05, (0.0, 0.0)),
        (1.0, 1.0, (2**-0.5, 2**-0.5)),
    ],
)
def test_radial_deadzone_and_diagonal_clamp(x, y, expected):
    router = InputModeRouter(deadzone=0.18)
    mapped = router.update(InputFrame(timestamp=1.0, left_x=x, left_y=y))
    assert mapped.interaction_left == pytest.approx(expected)
