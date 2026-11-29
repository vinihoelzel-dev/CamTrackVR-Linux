from camtrackvr.config import AppConfig, deep_merge


def test_default_config_is_valid():
    config = AppConfig()
    config.validate()
    assert config.camera.width == 640
    assert config.trackers.hip_id == 1


def test_partial_config_uses_conservative_tracker_defaults():
    config = AppConfig.from_dict({})
    assert config.trackers.enable_experimental is False


def test_tracker_ids_are_normalized_to_vrchat_role_slots():
    config = AppConfig.from_dict({
        "trackers": {"hip_id": 4, "left_foot_id": 1, "right_foot_id": 7}
    })
    assert (
        config.trackers.hip_id,
        config.trackers.left_foot_id,
        config.trackers.right_foot_id,
        config.trackers.chest_id,
        config.trackers.left_elbow_id,
        config.trackers.right_elbow_id,
    ) == (1, 2, 3, 4, 7, 8)


def test_deep_merge():
    merged = deep_merge({"camera": {"width": 640, "height": 360}}, {"camera": {"width": 1280}})
    assert merged["camera"] == {"width": 1280, "height": 360}
