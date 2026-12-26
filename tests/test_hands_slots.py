import numpy as np

from camtrackvr.hands.slots import HandSlotTracker


def hand(x: float, y: float = 0.0, z: float = -0.45) -> np.ndarray:
    points = np.zeros((21, 3), dtype=np.float32)
    points[:] = (x, y, z)
    return points


def test_flickering_label_of_one_hand_keeps_a_single_slot():
    tracker = HandSlotTracker()
    slots = []
    for i in range(30):
        label = "Left" if i % 2 == 0 else "Right"  # MediaPipe flips every frame
        result = tracker.assign([(label, hand(-0.20 + 0.005 * i), None)], now_s=i * 0.1)
        assert len(result) == 1
        slots.append(next(iter(result)))
    assert len(set(slots)) == 1


def test_first_detection_without_history_uses_the_label():
    tracker = HandSlotTracker()
    assert list(tracker.assign([("Right", hand(0.2), None)], 0.0)) == ["Right"]
    tracker = HandSlotTracker()
    assert list(tracker.assign([("Left", hand(-0.2), None)], 0.0)) == ["Left"]


def test_two_hands_with_the_same_label_are_split_by_x():
    tracker = HandSlotTracker()
    result = tracker.assign([("Left", hand(0.3), "a"), ("Left", hand(-0.3), "b")], 0.0)
    assert result["Left"][1] == "b"
    assert result["Right"][1] == "a"


def test_two_hands_with_distinct_labels_and_no_history_use_the_labels():
    tracker = HandSlotTracker()
    result = tracker.assign([("Left", hand(-0.3), "l"), ("Right", hand(0.3), "r")], 0.0)
    assert result["Left"][1] == "l" and result["Right"][1] == "r"


def test_swapped_labels_are_corrected_by_history():
    tracker = HandSlotTracker()
    tracker.assign([("Left", hand(-0.3), "l"), ("Right", hand(0.3), "r")], 0.0)
    # Next frame MediaPipe swaps both labels, but the hands barely moved.
    result = tracker.assign([("Right", hand(-0.29), "l2"), ("Left", hand(0.31), "r2")], 0.1)
    assert result["Left"][1] == "l2"
    assert result["Right"][1] == "r2"


def test_history_expires_and_the_label_is_used_again():
    tracker = HandSlotTracker(max_age_s=0.8)
    tracker.assign([("Left", hand(-0.2), None)], 0.0)
    result = tracker.assign([("Right", hand(-0.2), None)], 2.0)  # too old to trust
    assert list(result) == ["Right"]


def test_large_jump_is_not_treated_as_the_same_hand():
    tracker = HandSlotTracker(max_jump_m=0.15)
    tracker.assign([("Left", hand(-0.3), None)], 0.0)
    result = tracker.assign([("Right", hand(0.3), None)], 0.1)  # 60 cm away
    assert list(result) == ["Right"]


def test_fast_movement_with_label_flip_keeps_the_slot_when_dt_scales_the_limit():
    tracker = HandSlotTracker(max_jump_m=0.15, max_speed_m_s=3.0)
    tracker.assign([("Left", hand(-0.30), "first")], 0.0)
    # 25 cm in 100 ms (2.5 m/s): the old fixed 15 cm gate sent this to "Right".
    result = tracker.assign([("Right", hand(-0.05), "second")], 0.1)
    assert list(result) == ["Left"]
    assert result["Left"][1] == "second"


def test_jump_limit_grows_with_elapsed_time_but_is_capped():
    tracker = HandSlotTracker(max_jump_m=0.15, max_speed_m_s=3.0, max_prediction_s=0.2)
    tracker.assign([("Left", hand(-0.30), None)], 0.0)
    # 55 cm in 250 ms: allowance is 0.15 + 3.0 * 0.2 = 0.75 m.
    result = tracker.assign([("Right", hand(0.25), None)], 0.25)
    assert list(result) == ["Left"]


def test_two_hands_crossing_keep_their_slots_with_velocity_prediction():
    tracker = HandSlotTracker(max_jump_m=0.15, max_speed_m_s=3.0)
    tracker.assign([("Left", hand(-0.25), "left-0"), ("Right", hand(0.25), "right-0")], 0.0)
    for step, (left_x, right_x) in enumerate(
        ((-0.15, 0.15), (-0.05, 0.05), (0.05, -0.05), (0.15, -0.15)),
        start=1,
    ):
        # Keep detections ordered by physical hand; labels are irrelevant once
        # both slots have history, and may flip around the crossing.
        left_label = "Left" if step % 2 else "Right"
        right_label = "Right" if step % 2 else "Left"
        now = step * 0.05
        result = tracker.assign(
            [
                (left_label, hand(left_x), f"left-{step}"),
                (right_label, hand(right_x), f"right-{step}"),
            ],
            now,
        )
        assert list(result) == ["Left", "Right"]
        assert result["Left"][1] == f"left-{step}"
        assert result["Right"][1] == f"right-{step}"


def test_reset_clears_history():
    tracker = HandSlotTracker()
    tracker.assign([("Left", hand(-0.2), None)], 0.0)
    tracker.reset()
    assert list(tracker.assign([("Right", hand(-0.2), None)], 0.1)) == ["Right"]


def test_unknown_labels_are_ignored_and_empty_input_is_safe():
    tracker = HandSlotTracker()
    assert tracker.assign([], 0.0) == {}
    assert tracker.assign([("Unknown", hand(0.0), None)], 0.1) == {}


def test_diagnostic_counters_track_slot_losses_and_label_swaps():
    tracker = HandSlotTracker()
    tracker.assign([("Left", hand(-0.2), None)], 0.0)
    assert (tracker.losses, tracker.swaps) == (0, 0)

    # Same hand, MediaPipe flips the label: history keeps the slot.
    tracker.assign([("Right", hand(-0.2), None)], 0.1)
    assert (tracker.losses, tracker.swaps) == (0, 1)

    # A different hand far away replaces the slot: one loss, no swap.
    tracker.assign([("Right", hand(0.3), None)], 0.2)
    assert (tracker.losses, tracker.swaps) == (1, 1)

    tracker.reset()
    assert (tracker.losses, tracker.swaps) == (0, 0)

