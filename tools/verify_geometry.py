"""End-to-end geometric verification without a camera or VRChat.

Feeds real photographs (or a synthetic pose) through the exact production chain:

    MediaPipe -> LandmarkProcessor -> CoordinateTransformer -> TrackerGenerator

and prints the resulting VRChat-space tracker data plus a list of hard geometric
assertions.  Useful for verifying an install and for debugging "my avatar is
upside down" reports.

Usage:
    python tools/verify_geometry.py
    python tools/verify_geometry.py --image tests/fixtures/pose.jpg
    python tools/verify_geometry.py --synthetic
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from camtrackvr.core import types as T  # noqa: E402
from camtrackvr.core.coordinate_transform import CoordinateTransformer, TransformSettings  # noqa: E402
from camtrackvr.core.landmark_processor import LandmarkProcessor  # noqa: E402
from camtrackvr.core.synthetic import SyntheticPoseSource  # noqa: E402
from camtrackvr.core.tracker_generator import TrackerConfig, TrackerGenerator  # noqa: E402


def _fmt(vec) -> str:
    return f"[{vec[0]:+.3f}, {vec[1]:+.3f}, {vec[2]:+.3f}]"


def check(name: str, ok: bool, detail: str) -> bool:
    print(f"  {'PASS' if ok else 'FAIL'}  {name:<32} {detail}")
    return ok


def run(frame: T.PoseFrame, label: str, height_m: float = 1.75) -> bool:
    processor = LandmarkProcessor()
    validation = processor.validate(frame)
    body = processor.build_body(frame)
    print(f"\n=== {label} ===")
    print(
        f"validation: detected={validation.detected} ok={validation.ok} "
        f"full_body={validation.full_body_visible} confidence={validation.confidence:.2f}"
    )
    for issue in validation.issues:
        print(f"  issue: {issue}")
    if body is None:
        print("FAILED: no body geometry")
        return False

    # Estimate scale the way the calibration wizard does.
    stature = processor.estimate_stature(body)
    scale = height_m / stature if stature > 0.1 else 1.0
    settings = TransformSettings(
        scale=scale,
        hip_height_m=0.95,
        ankle_ref_m=0.07,
        ground_contact=True,
    )
    transformer = CoordinateTransformer(settings)
    transformed = transformer.transform_body(body)
    trackers = TrackerGenerator(
        TrackerConfig(enable_experimental=True)
    ).generate(transformed, body, frame.timestamp, frame.seq)

    joints = transformed.joints
    print(f"scale: {scale:.4f} (stature estimate {stature:.3f} m for {height_m:.2f} m)")
    print(f"hip midpoint      : {_fmt(joints['hip_mid'])}")
    print(f"shoulder midpoint : {_fmt(joints['shoulder_mid'])}")
    print(f"left ankle        : {_fmt(joints['ankle_left'])}")
    print(f"right ankle       : {_fmt(joints['ankle_right'])}")
    print(f"left toe          : {_fmt(joints['toe_left'])}")
    print(f"root offset       : {_fmt(transformed.root_offset)}")
    for sample in sorted(trackers, key=lambda s: s.tracker_id):
        e = sample.euler_deg
        print(
            f"tracker {sample.tracker_id} {sample.role.value:<11} "
            f"pos={_fmt(sample.position)} euler=[{e[0]:+7.2f}, {e[1]:+7.2f}, {e[2]:+7.2f}] "
            f"conf={sample.confidence:.2f}"
        )

    up = joints["shoulder_mid"] - joints["hip_mid"]
    ankle_low = min(joints["ankle_left"][1], joints["ankle_right"][1])
    hip = joints["hip_mid"]
    axis_hip = transformer.to_axis_frame(body.joints["hip_mid"])
    results = [
        check("hip origin exactly zero", float(np.linalg.norm(axis_hip)) < 1e-9,
              f"|hip_axis|={np.linalg.norm(axis_hip):.2e}"),
        check("shoulders above hips", float(up[1]) > 0.15, f"dy={up[1]:+.3f} m"),
        check("ankles below hips", ankle_low < float(hip[1]) - 0.20,
              f"hip-ankle={float(hip[1]) - ankle_low:.3f} m"),
        check("left ankle at -X", float(joints["ankle_left"][0]) < float(joints["ankle_right"][0]),
              f"xL={joints['ankle_left'][0]:+.3f} xR={joints['ankle_right'][0]:+.3f}"),
        check("toes point +Z", float(joints["toe_left"][2]) > float(joints["heel_left"][2]),
              f"toeZ={joints['toe_left'][2]:+.3f} heelZ={joints['heel_left'][2]:+.3f}"),
        check("hip height plausible", 0.45 <= float(hip[1]) <= 1.35, f"y={hip[1]:.3f} m"),
        check("feet at floor", abs(ankle_low - 0.07) < 0.02, f"lowest ankle={ankle_low:.3f} m"),
        check("six trackers", len(trackers) == 6, f"count={len(trackers)}"),
        check("all values finite",
              all(np.all(np.isfinite(s.position)) and np.all(np.isfinite(s.euler_deg)) for s in trackers),
              "no NaN/inf"),
    ]
    return all(results)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", action="append", default=[], help="image path (repeatable)")
    parser.add_argument("--synthetic", action="store_true", help="verify the synthetic source")
    parser.add_argument("--height", type=float, default=1.75, help="assumed body height in metres")
    args = parser.parse_args()

    ok = True
    if args.synthetic or not args.image:
        source = SyntheticPoseSource()
        ok &= run(source.frame_at(0, 0.0), "synthetic pose (t=0)", args.height)
        ok &= run(source.frame_at(1, 2.0), "synthetic pose (t=2s)", args.height)

    if args.image:
        import cv2

        from camtrackvr.core.pose_estimator import MediaPipePoseEstimator

        estimator = MediaPipePoseEstimator()
        try:
            for path in args.image:
                image = cv2.imread(str(ROOT / path if not Path(path).is_absolute() else path))
                if image is None:
                    print(f"FAILED: cannot read {path}")
                    ok = False
                    continue
                frame = estimator.estimate(image, 0.0, 0)
                ok &= run(frame, Path(path).name, args.height)
        finally:
            estimator.close()

    print("\nRESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
