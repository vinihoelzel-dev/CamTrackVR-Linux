import pytest

from camtrackvr.core.synthetic import SyntheticPoseSource
from camtrackvr.core.engine import TrackingEngine
from camtrackvr.osc.osc_client import OscSettings, OscTransmitter, RecordingTransport


def test_osc_addresses_and_three_floats():
    transport = RecordingTransport()
    tx = OscTransmitter(OscSettings(rate_hz=100.0, test_mode=True), transport=transport)
    tx.start()
    tx.pump(now=0.0)
    tx.stop()
    assert len(transport.messages) >= 12
    for address, values in transport.messages:
        assert address.startswith("/tracking/trackers/")
        assert len(values) == 3
        assert all(isinstance(v, float) for v in values)


def test_synthetic_pipeline_defaults_to_core_vrchat_trackers():
    source = SyntheticPoseSource()
    frame = source.next_frame(1, 0.0)
    result = TrackingEngine().process(frame, now=0.0)
    assert result.trackers is not None
    assert set(result.trackers.samples) == {1, 2, 3}


def test_upper_body_tracker_slots_are_opt_in():
    from camtrackvr.core.engine import EngineSettings
    from camtrackvr.core.tracker_generator import TrackerConfig

    source = SyntheticPoseSource()
    frame = source.next_frame(1, 0.0)
    result = TrackingEngine(
        EngineSettings(trackers=TrackerConfig(enable_experimental=True))
    ).process(frame, now=0.0)
    assert result.trackers is not None
    assert set(result.trackers.samples) == {1, 2, 3, 4, 7, 8}


def test_vrchat_elbow_slots_use_elbow_landmarks_not_wrists():
    from camtrackvr.core.engine import EngineSettings
    from camtrackvr.core.tracker_generator import TrackerConfig

    source = SyntheticPoseSource()
    frame = source.next_frame(1, 0.0)
    result = TrackingEngine(
        EngineSettings(trackers=TrackerConfig(enable_experimental=True))
    ).process(frame, now=0.0)

    assert result.transformed is not None
    assert result.trackers is not None
    assert result.trackers.samples[7].role.value == "left_elbow"
    assert result.trackers.samples[8].role.value == "right_elbow"
    assert result.trackers.samples[7].position == pytest.approx(
        result.transformed.joints["elbow_left"]
    )
    assert result.trackers.samples[8].position == pytest.approx(
        result.transformed.joints["elbow_right"]
    )


def test_osc_only_validates_the_enabled_message_component():
    import numpy as np
    from camtrackvr.osc.vrchat_protocol import VRChatTrackerProtocol, synthetic_test_samples

    sample = synthetic_test_samples()[0]
    sample.euler_deg = np.array([np.nan, 0.0, 0.0])
    position_only = VRChatTrackerProtocol(send_positions=True, send_rotations=False)
    messages = position_only.messages_for([sample])
    assert [message.kind for message in messages] == ["position"]

    sample.position = np.array([np.nan, 0.0, 0.0])
    sample.euler_deg = np.zeros(3)
    rotation_only = VRChatTrackerProtocol(send_positions=False, send_rotations=True)
    messages = rotation_only.messages_for([sample])
    assert [message.kind for message in messages] == ["rotation"]


def test_osc_rejects_tracker_ids_that_do_not_match_vrchat_roles():
    from camtrackvr.osc.vrchat_protocol import VRChatTrackerProtocol, synthetic_test_samples

    sample = synthetic_test_samples()[0]
    sample.tracker_id = 2  # VRChat ID 2 is the left foot, not the hip.
    assert VRChatTrackerProtocol().messages_for([sample]) == []


def test_udp_loopback_transport_receives_osc_packets():
    import socket
    import threading
    from camtrackvr.osc.osc_client import UdpOscTransport

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.settimeout(1.0)

    received = []

    def receive():
        try:
            received.append(sock.recv(4096))
        except socket.timeout:
            pass

    thread = threading.Thread(target=receive, daemon=True)
    thread.start()

    transport = UdpOscTransport("127.0.0.1", port)
    try:
        transport.send("/tracking/trackers/1/position", [0.0, 0.95, 0.0])
    finally:
        transport.close()
    thread.join(timeout=1.5)
    sock.close()

    assert len(received) == 1
    assert received[0].startswith(b"/tracking/trackers/1/position")


def test_live_synthetic_positions_change_over_time():
    import numpy as np
    from camtrackvr.core.synthetic import SyntheticPoseSource
    from camtrackvr.core.engine import TrackingEngine
    from camtrackvr.core import types as T

    source = SyntheticPoseSource()
    from camtrackvr.core.engine import EngineSettings
    from camtrackvr.core.tracker_generator import TrackerConfig

    engine = TrackingEngine(EngineSettings(trackers=TrackerConfig(enable_experimental=True)))
    a = engine.process(source.frame_at(1, 0.0), now=0.0)
    b = engine.process(source.frame_at(2, 1.0), now=1.0)

    assert a.trackers is not None and b.trackers is not None
    for role in (
        T.TrackerRole.HIP,
        T.TrackerRole.LEFT_FOOT,
        T.TrackerRole.RIGHT_FOOT,
        T.TrackerRole.CHEST,
        T.TrackerRole.LEFT_ELBOW,
        T.TrackerRole.RIGHT_ELBOW,
    ):
        sample_a = a.trackers.by_role(role)
        sample_b = b.trackers.by_role(role)
        assert sample_a is not None and sample_b is not None
        assert np.any(np.abs(sample_a.position - sample_b.position) > 1e-6)


def test_pipeline_sends_without_calibration_profile():
    from camtrackvr.core.tracking_pipeline import PipelineSettings, TrackingPipeline
    from camtrackvr.osc.osc_client import RecordingTransport

    transport = RecordingTransport()
    settings = PipelineSettings(synthetic=True, require_calibration=False)
    pipeline = TrackingPipeline(settings=settings, osc_transport=transport)
    pipeline.start()
    import time
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        time.sleep(0.02)
    pipeline.stop()

    assert transport.messages


def test_unready_calibration_profile_does_not_change_live_transform():
    from camtrackvr.core.calibration import CalibrationProfile
    from camtrackvr.core.coordinate_transform import TransformSettings
    from camtrackvr.core.tracking_pipeline import PipelineSettings, TrackingPipeline

    settings = PipelineSettings(transform=TransformSettings(scale=1.0), synthetic=True)
    pipeline = TrackingPipeline(settings=settings, osc_transport=RecordingTransport())
    unready = CalibrationProfile(scale=1.7, yaw_deg=90.0, completed=False)

    pipeline.set_calibration(unready, ready=False)

    assert pipeline.settings.transform.scale == 1.0
    assert pipeline.engine.transformer.settings.scale == 1.0
    assert pipeline.settings.transform.yaw_deg == 0.0
