import socket
import time

from camtrackvr.hands.protocol import encode_frame
from camtrackvr.hands.receiver import INTERVAL_WINDOW_NS, PhoneFrameReceiver


def _send(sock, port, seq):
    sock.sendto(encode_frame(seq, seq * 1000, 640, 360, b"\xff\xd8jpeg"), ("127.0.0.1", port))


def _wait(receiver, received, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if receiver.stats.received + receiver.stats.duplicates >= received:
            return
        time.sleep(0.01)


def test_receiver_follows_a_restarted_sender_instead_of_dropping_it():
    receiver = PhoneFrameReceiver(host="127.0.0.1", port=0)
    receiver.start()
    port = receiver._socket.getsockname()[1]
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for seq in range(1000, 1010):
            _send(sender, port, seq)
        _wait(receiver, 10)
        assert receiver.stats.last_seq == 1009

        # The phone app restarted: the counter starts again at 0.
        for seq in range(0, 5):
            _send(sender, port, seq)
        _wait(receiver, 15)
        assert receiver.stats.last_seq == 4
        assert receiver.stats.restarts == 1
        assert receiver.stats.received == 15
    finally:
        sender.close()
        receiver.stop()


def test_receiver_reports_interval_between_accepted_frames():
    receiver = PhoneFrameReceiver(host="127.0.0.1", port=0)
    receiver.start()
    port = receiver._socket.getsockname()[1]
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        _send(sender, port, 1)
        _wait(receiver, 1)
        time.sleep(0.02)
        _send(sender, port, 2)
        _wait(receiver, 2)
        stats = receiver.stats
        assert stats.received == 2
        assert stats.interval_mean_ms >= 10.0
        assert stats.interval_p95_ms >= 10.0
    finally:
        sender.close()
        receiver.stop()


def test_receiver_interval_window_ignores_old_pauses():
    receiver = PhoneFrameReceiver(host="127.0.0.1", port=0)
    # A long pause outside the rolling window must not keep inflating the mean.
    receiver._intervals_ms.append((time.time_ns() - INTERVAL_WINDOW_NS - 1_000_000_000, 60_000.0))
    receiver.start()
    port = receiver._socket.getsockname()[1]
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        _send(sender, port, 1)
        _wait(receiver, 1)
        time.sleep(0.02)
        _send(sender, port, 2)
        _wait(receiver, 2)
        stats = receiver.stats
        assert stats.received == 2
        assert 10.0 <= stats.interval_mean_ms < 5_000.0
    finally:
        sender.close()
        receiver.stop()


def test_receiver_still_drops_late_and_duplicated_datagrams():
    receiver = PhoneFrameReceiver(host="127.0.0.1", port=0)
    receiver.start()
    port = receiver._socket.getsockname()[1]
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for seq in (10, 11, 12, 11, 12, 9):
            _send(sender, port, seq)
        _wait(receiver, 6)
        assert receiver.stats.last_seq == 12
        assert receiver.stats.duplicates == 3
        assert receiver.stats.restarts == 0
    finally:
        sender.close()
        receiver.stop()
