"""Headless UI smoke test: starts MainWindow in synthetic mode and renders every tab."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from camtrackvr.config import AppConfig
from camtrackvr.core.calibration import CalibrationSession
from camtrackvr.core.tracking_pipeline import PipelineSettings, TrackingPipeline
from camtrackvr.ui.main_window import MainWindow
from camtrackvr.ui.theme import apply_theme


def main() -> int:
    out_dir = Path(os.environ.get("CAMTRACKVR_SMOKE_DIR") or tempfile.gettempdir()) / "camtrackvr_ui_smoke"
    out_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication(sys.argv[:1])
    apply_theme(app)

    config = AppConfig()
    config.osc.enabled = True
    config.osc.host = "127.0.0.1"
    config.osc.port = 9000  # VRChat OSC receiver default
    config.calibration_path = str(out_dir / "calibration.json")

    pipeline = TrackingPipeline(
        PipelineSettings(
            camera=config.camera,
            pose=config.pose,
            transform=config.transform,
            trackers=config.trackers,
            filters=config.filters,
            osc=config.osc,
            synthetic=True,
            require_calibration=False,
        )
    )
    session = CalibrationSession(profile_path=config.calibration_path)
    window = MainWindow(config=config, pipeline=pipeline, session=session)
    window.resize(1440, 900)
    window.show()

    # Let the synthetic pipeline produce several frames and OSC ticks.
    deadline = time.monotonic() + 0.8
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)

    names = ["trackers", "diagnostics", "calibration", "settings", "help"]
    saved = []
    for idx, name in enumerate(names):
        window.tabs.setCurrentIndex(idx)
        for _ in range(5):
            app.processEvents()
            time.sleep(0.02)
        window._refresh_now()
        app.processEvents()
        path = out_dir / f"{idx}_{name}.png"
        window.grab().save(str(path))
        saved.append(str(path))
        print(f"saved {path}")

    snap = pipeline.snapshot()
    print(f"seq={snap.seq} primary={snap.statuses.primary.code} osc_sent={snap.osc.get('sent_messages')}")

    window.close()
    app.processEvents()
    pipeline.stop()
    return 0 if snap.seq > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
