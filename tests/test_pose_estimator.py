from camtrackvr.core import pose_estimator


def test_available_models_reports_installed_task_files(tmp_path, monkeypatch):
    (tmp_path / "pose_landmarker_lite.task").touch()
    monkeypatch.setattr(pose_estimator, "models_dir", lambda: tmp_path)

    assert pose_estimator.available_models() == {
        "lite": True,
        "full": False,
        "heavy": False,
    }