import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from camtrackvr.core.camera import (
    CameraBusyError,
    CameraCapture,
    CameraConfig,
    CameraRegistry,
    CameraState,
)


ROOT = Path(__file__).resolve().parent.parent


class FakeCap:
    def __init__(self, opened=True, block_after=0):
        self.opened = opened
        self.block_after = block_after
        self.read_calls = 0
        self.release_count = 0
        self.block_started = threading.Event()
        self.unblock = threading.Event()

    def isOpened(self):
        return self.opened

    def set(self, *_args):
        return True

    def get(self, prop):
        if prop == 3:
            return 640
        if prop == 4:
            return 360
        if prop == 5:
            return 30
        return 0

    def read(self):
        self.read_calls += 1
        if self.block_after and self.read_calls == self.block_after:
            self.block_started.set()
            self.unblock.wait(2)
        return True, np.zeros((360, 640, 3), dtype=np.uint8)

    def release(self):
        self.release_count += 1


class FakeCV2:
    CAP_DSHOW = 1
    CAP_MSMF = 2
    CAP_V4L2 = 3
    CAP_ANY = 4
    CAP_PROP_FOURCC = 6
    CAP_PROP_FRAME_WIDTH = 3
    CAP_PROP_FRAME_HEIGHT = 4
    CAP_PROP_FPS = 5
    CAP_PROP_BUFFERSIZE = 38

    def __init__(self, opened=True, block_after=0):
        self.opened = opened
        self.block_after = block_after
        self.caps = []

    def VideoCapture(self, *_args):
        cap = FakeCap(opened=self.opened, block_after=self.block_after)
        self.caps.append(cap)
        return cap

    def VideoWriter_fourcc(self, *chars):
        return sum(ord(char) << (8 * i) for i, char in enumerate(chars))


def wait_state(capture, expected, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if capture.state == expected:
            return
        time.sleep(0.01)
    raise AssertionError(f"state {capture.state} != {expected}")


def test_concurrent_start_is_idempotent_and_restartable():
    fake = FakeCV2()
    capture = CameraCapture(
        CameraConfig(index=30, auto_reconnect=False, warmup_frames=1),
        cv2_module=fake,
    )
    errors = []

    def start():
        try:
            capture.start()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    wait_state(capture, CameraState.RUNNING)
    capture.stop()
    assert capture.state == CameraState.CLOSED
    capture.stop()

    capture.start()
    wait_state(capture, CameraState.RUNNING)
    capture.stop()
    assert capture.state == CameraState.CLOSED


def test_multiple_consumers_cannot_own_the_same_camera():
    fake = FakeCV2()
    first = CameraCapture(CameraConfig(index=31, auto_reconnect=False), cv2_module=fake)
    second = CameraCapture(CameraConfig(index=31, auto_reconnect=False), cv2_module=fake)

    first.start()
    wait_state(first, CameraState.RUNNING)
    try:
        second.start()
        raise AssertionError("second consumer acquired the same camera")
    except CameraBusyError:
        pass
    finally:
        first.stop()


def test_open_failure_is_recoverable():
    fake = FakeCV2(opened=False)
    capture = CameraCapture(
        CameraConfig(index=32, auto_reconnect=False, warmup_frames=1),
        cv2_module=fake,
    )
    capture.start()
    wait_state(capture, CameraState.ERROR)
    capture.stop()

    fake.opened = True
    capture.start()
    wait_state(capture, CameraState.RUNNING)
    capture.stop()


def test_stop_during_read_waits_for_read_to_finish():
    fake = FakeCV2(block_after=2)
    capture = CameraCapture(
        CameraConfig(index=33, auto_reconnect=False, warmup_frames=1),
        cv2_module=fake,
    )
    capture.start()
    cap = fake.caps[0]
    assert cap.block_started.wait(2)

    capture.stop(timeout=0.05)
    assert capture.state == CameraState.STOPPING
    assert cap.release_count == 0

    cap.unblock.set()
    deadline = time.monotonic() + 2
    while capture.state != CameraState.CLOSED and time.monotonic() < deadline:
        time.sleep(0.01)
    assert capture.state == CameraState.CLOSED
    assert cap.release_count == 1


def test_cross_process_registry_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMTRACKVR_CAMERA_LOCK_DIR", str(tmp_path))
    owner = CameraRegistry.acquire(34)
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    code = (
        "from camtrackvr.core.camera import CameraRegistry, CameraBusyError\n"
        "try:\n"
        "    CameraRegistry.acquire(34)\n"
        "except CameraBusyError:\n"
        "    print('busy')\n"
        "else:\n"
        "    raise SystemExit('unexpected acquire')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "busy"

    CameraRegistry.release(34, owner)
    code = (
        "from camtrackvr.core.camera import CameraRegistry\n"
        "CameraRegistry.acquire(34)\n"
        "print('acquired')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "acquired"
