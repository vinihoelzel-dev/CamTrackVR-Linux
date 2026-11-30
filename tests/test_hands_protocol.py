import numpy as np

from camtrackvr.hands.protocol import (
    FLAG_LEFT,
    FLAG_RIGHT,
    FRAME_HEADER_SIZE,
    HAND_HEADER_SIZE,
    HAND_LANDMARKS,
    HandPacket,
    encode_frame,
    parse_frame,
)


def test_frame_roundtrip():
    payload = encode_frame(7, 123456789, 640, 360, b"\xff\xd8fake-jpeg\xff\xd9")
    frame = parse_frame(payload, ("192.168.18.140", 42000))

    assert frame is not None
    assert frame.seq == 7
    assert frame.timestamp_ns == 123456789
    assert (frame.width, frame.height) == (640, 360)
    assert frame.jpeg.endswith(b"\xff\xd9")
    assert frame.address == ("192.168.18.140", 42000)


def test_frame_rejects_malformed_packets():
    assert parse_frame(b"") is None
    assert parse_frame(b"PHF1" + b"\x00" * (FRAME_HEADER_SIZE - 4)) is None
    bad_magic = bytearray(encode_frame(1, 1, 640, 360, b"jpeg"))
    bad_magic[0] = ord("X")
    assert parse_frame(bytes(bad_magic)) is None


def test_hand_packet_roundtrip_both_hands():
    left = np.arange(HAND_LANDMARKS * 3, dtype=np.float32).reshape(HAND_LANDMARKS, 3)
    right = -left.copy()
    packet = HandPacket(timestamp_ns=99, left=left, right=right)

    data = packet.encode()
    assert len(data) == HAND_HEADER_SIZE + 252 * 2
    decoded = HandPacket.decode(data)

    assert decoded is not None
    assert decoded.timestamp_ns == 99
    assert decoded.flags == FLAG_LEFT | FLAG_RIGHT
    assert np.allclose(decoded.left, left)
    assert np.allclose(decoded.right, right)


def test_hand_packet_single_hand_and_bad_lengths():
    hand = np.zeros((HAND_LANDMARKS, 3), dtype=np.float32)
    data = HandPacket(timestamp_ns=5, right=hand).encode()

    decoded = HandPacket.decode(data)
    assert decoded is not None
    assert decoded.flags == FLAG_RIGHT
    assert decoded.left is None
    assert HandPacket.decode(data + b"\x00") is None
    assert HandPacket.decode(data[:-1]) is None
