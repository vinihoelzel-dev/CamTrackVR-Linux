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


def test_reset_clears_history():
    tracker = HandSlotTracker()
    tracker.assign([("Left", hand(-0.2), None)], 0.0)
    tracker.reset()
    assert list(tracker.assign([("Right", hand(-0.2), None)], 0.1)) == ["Right"]


def test_unknown_labels_are_ignored_and_empty_input_is_safe():
    tracker = HandSlotTracker()
    assert tracker.assign([], 0.0) == {}
    assert tracker.assign([("Unknown", hand(0.0), None)], 0.1) == {}


def test_hand_locked_into_the_wrong_slot_is_corrected_by_persistent_labels():
    tracker = HandSlotTracker()
    # Right hand seen once labelled Left (wrong), then continuity keeps it there
    # while MediaPipe now says "Right" in every frame.
    tracker.assign([("Left", hand(0.2), None)], 0.0)
    slots = []
    for i in range(1, 40):
        result = tracker.assign([("Right", hand(0.2 + 0.001 * i), None)], i * 0.07)
        slots.append(next(iter(result)))
    assert slots[0] == "Left"
    assert slots[-1] == "Right"
    assert tracker.corrections == 1


def test_two_hands_locked_swapped_are_corrected():
    tracker = HandSlotTracker()
    tracker.assign([("Right", hand(-0.3), "l"), ("Left", hand(0.3), "r")], 0.0)
    for i in range(1, 40):
        result = tracker.assign(
            [("Left", hand(-0.3 + 0.001 * i), "l"), ("Right", hand(0.3), "r")], i * 0.07
        )
    assert result["Left"][1] == "l" and result["Right"][1] == "r"
