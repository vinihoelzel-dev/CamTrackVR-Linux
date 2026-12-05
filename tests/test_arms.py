import numpy as np

from camtrackvr.arms.convert import arm_packet_from_pose
from camtrackvr.arms.protocol import ARM_PACKET_SIZE, ArmPacket, ArmSide
from camtrackvr.core import types as T


def _pose(world: dict[int, tuple], image: dict[int, tuple] | None = None, detected: bool = True) -> T.PoseFrame:
    w = np.zeros((T.NUM_LANDMARKS, 3))
    img = np.full((T.NUM_LANDMARKS, 3), 0.5)
    vis = np.ones(T.NUM_LANDMARKS)
    for i, p in world.items():
        w[i] = p
    for i, p in (image or {}).items():
        img[i, :2] = p
    return T.PoseFrame(
        seq=1, timestamp=0.0, image_landmarks=img, world_landmarks=w, image_visibility=vis,
        image_presence=vis, world_visibility=vis, world_presence=vis, image_width=640,
        image_height=480, inference_ms=1.0, luma=100.0, detected=detected,
    )


def test_packet_roundtrip_is_72_bytes():
    pkt = ArmPacket(123, ArmSide(np.array([0.1, -0.2, -0.3]), np.array([0.2, -0.3, 0.0]), 0.9, True), ArmSide())
    data = pkt.encode()
    assert len(data) == ARM_PACKET_SIZE == 72
    back = ArmPacket.decode(data)
    assert back is not None and back.timestamp_ns == 123
    assert back.left.valid and not back.right.valid
    np.testing.assert_allclose(back.left.wrist, [0.1, -0.2, -0.3], atol=1e-6)
    assert ArmPacket.decode(data[:-1]) is None


def test_pose_to_head_relative_upright_frame():
    # User faces the webcam: their left side is at the image right (+X in MediaPipe), the
    # wrist is below the head (+Y down) and in front of the body (closer to the camera, -Z).
    ears = {T.LEFT_EAR: (0.08, -0.6, 0.0), T.LEFT_EAR + 1: (-0.08, -0.6, 0.0)}
    world = {**ears, T.LEFT_WRIST: (0.25, -0.2, -0.3), T.LEFT_ELBOW: (0.25, -0.3, -0.1),
             T.RIGHT_WRIST: (-0.25, -0.2, -0.3), T.RIGHT_ELBOW: (-0.25, -0.3, -0.1)}
    pkt = arm_packet_from_pose(_pose(world), 1)
    assert pkt.left.valid and pkt.right.valid
    # Left hand: to the user's left (-X), 40 cm below the head (-Y), in front (-Z).
    np.testing.assert_allclose(pkt.left.wrist, [-0.25, -0.4, -0.3], atol=1e-9)
    np.testing.assert_allclose(pkt.right.wrist, [0.25, -0.4, -0.3], atol=1e-9)


def test_out_of_frame_or_no_person_is_invalid():
    ears = {T.LEFT_EAR: (0.08, -0.6, 0.0), T.LEFT_EAR + 1: (-0.08, -0.6, 0.0)}
    pkt = arm_packet_from_pose(_pose(ears, image={T.LEFT_WRIST: (0.5, 1.3)}), 1)
    assert not pkt.left.valid and pkt.right.valid
    assert not arm_packet_from_pose(_pose(ears, detected=False), 1).left.valid


def test_body_scale_brings_mediapipe_arm_to_real_length():
    from camtrackvr.arms.convert import BodyScale

    # MediaPipe-sized straight arms: 24 cm upper arm + 20 cm forearm.
    world = {T.LEFT_SHOULDER: (0.15, -0.45, 0), T.LEFT_ELBOW: (0.39, -0.45, 0), T.LEFT_WRIST: (0.59, -0.45, 0),
             T.RIGHT_SHOULDER: (-0.15, -0.45, 0), T.RIGHT_ELBOW: (-0.39, -0.45, 0), T.RIGHT_WRIST: (-0.59, -0.45, 0),
             T.LEFT_EAR: (0.08, -0.6, 0.0), T.LEFT_EAR + 1: (-0.08, -0.6, 0.0)}
    body = BodyScale(height_m=1.75)
    for _ in range(40):
        scale = body.update(_pose(world))
    assert abs(scale - 0.332 * 1.75 / 0.44) < 1e-6  # ~1.32
    pkt = arm_packet_from_pose(_pose(world), 1, scale)
    # Head (ear midpoint) to left wrist, scaled: x = -(0.59) * 1.32
    assert abs(pkt.left.wrist[0] + 0.59 * scale) < 1e-9
