import socket
import struct

import numpy as np
import pytest

from camtrackvr.core.types import PoseFrame
from camtrackvr.position.head_position import (
    HeadPositionEstimator,
    HeadPositionSettings,
    estimate_head_position,
)
from camtrackvr.position.protocol import (
    FLAG_VALID,
    MAGIC,
    PACKET_SIZE,
    VERSION,
    PositionPacket,
)
from camtrackvr.position.sender import HeadPositionSender


def make_frame(
    *,
    shoulder_l=(0.4, 0.5),
    shoulder_r=(0.6, 0.5),
    nose=(0.5, 0.4),
    width=640,
    height=360,
    visibility=1.0,
) -> PoseFrame:
    landmarks = np.zeros((33, 3), dtype=float)
    landmarks[0] = (nose[0], nose[1], 0.0)
    landmarks[11] = (shoulder_l[0], shoulder_l[1], 0.0)
    landmarks[12] = (shoulder_r[0], shoulder_r[1], 0.0)
    vis = np.full(33, visibility, dtype=float)
    return PoseFrame(
        seq=1,
        timestamp=1.0,
        image_landmarks=landmarks,
        world_landmarks=landmarks.copy(),
        image_visibility=vis,
        image_presence=vis.copy(),
        world_visibility=vis.copy(),
        world_presence=vis.copy(),
        image_width=width,
        image_height=height,
    )


def test_protocol_roundtrip_and_exact_layout():
    packet = PositionPacket(seq=7, timestamp_ns=123456789, x=1.5, y=-2.0, z=3.25, confidence=0.8)
    data = packet.encode()
    assert len(data) == PACKET_SIZE == 32
    assert data[:4] == MAGIC
    magic, version, flags, seq, timestamp_ns, x, y, z, confidence = struct.unpack("<4sBBHq3ff", data)
    assert (magic, version, flags, seq, timestamp_ns) == (MAGIC, VERSION, FLAG_VALID, 7, 123456789)
    assert (x, y, z, confidence) == (1.5, -2.0, 3.25, pytest.approx(0.8))
    decoded = PositionPacket.decode(data)
    assert decoded is not None
    assert (decoded.seq, decoded.timestamp_ns, decoded.valid) == (7, 123456789, True)
    assert (decoded.x, decoded.y, decoded.z) == (1.5, -2.0, 3.25)
    assert decoded.confidence == pytest.approx(0.8)


def test_protocol_rejects_malformed_packets():
    good = PositionPacket(seq=1, timestamp_ns=2, x=0.0, y=0.0, z=1.0).encode()
    assert PositionPacket.decode(good) is not None
    for size in (0, 1, 31, 33, 64):
        assert PositionPacket.decode(good[:size].ljust(size, b"x")) is None
    assert PositionPacket.decode(b"XXXX" + good[4:]) is None
    bad_version = bytearray(good)
    bad_version[4] = 9
    assert PositionPacket.decode(bytes(bad_version)) is None
    nan = struct.pack("<4sBBHq3ff", MAGIC, VERSION, FLAG_VALID, 0, 0, float("nan"), 0.0, 0.0, 1.0)
    assert PositionPacket.decode(nan) is None
    bad_conf = struct.pack("<4sBBHq3ff", MAGIC, VERSION, FLAG_VALID, 0, 0, 0.0, 0.0, 0.0, 1.5)
    assert PositionPacket.decode(bad_conf) is None


def test_estimate_head_position_pinhole_geometry_and_axes():
    frame = make_frame()
    position = estimate_head_position(frame)
    assert position is not None
    # shoulders 128 px apart, focal 640 px, 0.40 m wide -> 2.0 m deep
    assert position[2] == pytest.approx(2.0)
    # nose is above the centre: OpenXR Y is positive
    assert position[1] == pytest.approx(0.1125)
    assert position[0] == pytest.approx(0.0)

    # appearing on the right of the image is the user's left -> negative X
    right = estimate_head_position(make_frame(nose=(0.6, 0.4)))
    assert right is not None and right[0] < 0.0

    # wider apparent shoulders = closer
    closer = estimate_head_position(make_frame(shoulder_l=(0.3, 0.5), shoulder_r=(0.7, 0.5)))
    assert closer is not None and closer[2] == pytest.approx(1.0)


def test_estimate_rejects_unusable_frames():
    assert estimate_head_position(make_frame(visibility=0.1)) is None
    # too far: shoulders only 4 px apart
    assert estimate_head_position(make_frame(shoulder_l=(0.49, 0.5), shoulder_r=(0.51, 0.5))) is None
    # too close: depth below the minimum
    huge = make_frame(shoulder_l=(0.0, 0.5), shoulder_r=(1.0, 0.5))
    assert estimate_head_position(huge, min_depth_m=0.5) is None
    bad = make_frame()
    bad.image_landmarks[11][0] = float("nan")
    assert estimate_head_position(bad) is None


def test_estimator_sets_origin_and_recovers_after_gap():
    estimator = HeadPositionEstimator(HeadPositionSettings(send_hz=30.0))
    first = estimator.update(make_frame(), now=1.0)
    assert first is not None and np.allclose(first, 0.0)
    moved = estimator.update(make_frame(nose=(0.55, 0.4)), now=1.05)
    assert moved is not None and moved[0] < 0.0
    estimator.recenter()
    after = estimator.update(make_frame(nose=(0.55, 0.4)), now=1.1)
    assert after is not None and np.allclose(after, 0.0)
    # a long gap must not make the filter lag; it restarts at the new sample
    jumped = estimator.update(make_frame(nose=(0.7, 0.4)), now=2.0)
    assert jumped is not None


def test_estimator_clamps_implausible_speed():
    estimator = HeadPositionEstimator(HeadPositionSettings(max_speed_mps=1.0, send_hz=30.0))
    estimator.update(make_frame(), now=1.0)
    out = estimator.update(make_frame(nose=(1.0, 0.4)), now=1.033)
    assert out is not None
    assert float(np.linalg.norm(out)) <= 1.0 * 0.033 + 1e-6


def test_sender_rate_limit_and_wire_packet():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    receiver.settimeout(2.0)
    port = receiver.getsockname()[1]
    sender = HeadPositionSender("127.0.0.1", port, send_hz=30.0)
    try:
        assert sender.send(np.array([0.1, 0.2, 0.3]), now=1.0, confidence=2.0)
        assert not sender.send(np.array([0.4, 0.5, 0.6]), now=1.01)
        assert sender.send(np.array([0.4, 0.5, 0.6]), now=1.1, confidence=-1.0)
        first = PositionPacket.decode(receiver.recv(64))
        second = PositionPacket.decode(receiver.recv(64))
    finally:
        sender.close()
        receiver.close()
    assert first is not None and second is not None
    assert first.seq == 1 and second.seq == 2
    assert np.allclose([second.x, second.y, second.z], [0.4, 0.5, 0.6])
    assert first.confidence == 1.0 and second.confidence == 0.0
