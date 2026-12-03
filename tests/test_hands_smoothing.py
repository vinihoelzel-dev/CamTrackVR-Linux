import numpy as np

from camtrackvr.hands.smoothing import HandSmoother


def hand(x=0.0, y=0.0, z=-0.45):
    points = np.zeros((21, 3), dtype=np.float32)
    points[:] = (x, y, z)
    return points


def test_first_sample_passes_through():
    smoother = HandSmoother()
    first = hand(0.1, -0.05, -0.4)
    np.testing.assert_allclose(smoother.smooth("Left", first, 0.0), first)


def test_still_hand_noise_is_strongly_reduced():
    rng = np.random.default_rng(0)
    smoother = HandSmoother()
    raw, smooth = [], []
    for i in range(120):
        # MediaPipe noise is independent per landmark.
        noisy = (hand() + rng.normal(0, 0.01, (21, 3))).astype(np.float32)
        raw.append(noisy[0].copy())
        smooth.append(smoother.smooth("Left", noisy, i * 0.1)[0].copy())
    raw, smooth = np.array(raw[20:]), np.array(smooth[20:])
    assert smooth.std(axis=0).mean() < 0.5 * raw.std(axis=0).mean()


def test_fast_motion_is_followed_with_small_lag():
    smoother = HandSmoother()
    errors = []
    for i in range(30):
        target = hand(x=0.8 * i * 0.1)  # 0.8 m/s sweep
        out = smoother.smooth("Left", target, i * 0.1)
        errors.append(abs(out[0, 0] - target[0, 0]))
    assert max(errors[5:]) < 0.06  # under 6 cm behind a 0.8 m/s hand


def test_jump_or_gap_resets_instead_of_smearing():
    smoother = HandSmoother()
    for i in range(10):
        smoother.smooth("Left", hand(0.0), i * 0.1)
    far = hand(0.6)  # 60 cm away in one step: a different hand
    np.testing.assert_allclose(smoother.smooth("Left", far, 1.0), far)
    smoother.smooth("Left", hand(0.0), 1.1)
    later = hand(0.05)
    np.testing.assert_allclose(smoother.smooth("Left", later, 3.0), later)  # long gap


def test_slots_are_independent():
    smoother = HandSmoother()
    for i in range(10):
        smoother.smooth("Left", hand(-0.3), i * 0.1)
    right = hand(0.3)
    np.testing.assert_allclose(smoother.smooth("Right", right, 1.0), right)


def test_duplicate_timestamp_keeps_previous_output_and_reset_clears():
    smoother = HandSmoother()
    smoother.smooth("Left", hand(0.0), 0.0)
    a = smoother.smooth("Left", hand(0.01), 0.1)
    b = smoother.smooth("Left", hand(0.05), 0.1)
    np.testing.assert_allclose(a, b)
    smoother.reset()
    fresh = hand(0.2)
    np.testing.assert_allclose(smoother.smooth("Left", fresh, 0.2), fresh)
    assert smoother.smooth("Left", hand(0.0), 0.3).dtype == np.float32
