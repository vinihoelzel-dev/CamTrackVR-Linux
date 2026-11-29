"""Empirically probe MediaPipe Pose Landmarker axis conventions.

Run:  python tools/probe_conventions.py

This tool exists so that the coordinate conversion in the application is based on
measured behaviour of the installed MediaPipe build, not on folklore. It prints the
raw world landmarks (metres, hip-origin) for a full-body test photo together with
the direction of well-known anatomical vectors.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "models" / "pose_landmarker_lite.task"

NAMES = {
    0: "nose",
    7: "left_ear",
    8: "right_ear",
    11: "left_shoulder",
    12: "right_shoulder",
    23: "left_hip",
    24: "right_hip",
    25: "left_knee",
    26: "right_knee",
    27: "left_ankle",
    28: "right_ankle",
    29: "left_heel",
    30: "right_heel",
    31: "left_toe",
    32: "right_toe",
}


def main() -> int:
    import mediapipe as mp
    from mediapipe.tasks.python import vision

    if not MODEL.exists():
        print(f"model not found: {MODEL}", file=sys.stderr)
        return 2

    images = [Path(a) for a in sys.argv[1:]]
    if not images:
        images = sorted((ROOT / "tests" / "fixtures").glob("*.jpg"))

    options = vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL)),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=1,
        min_pose_detection_confidence=0.3,
        min_pose_presence_confidence=0.3,
    )

    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for path in images:
            print("=" * 78)
            print(path.name)
            image = mp.Image.create_from_file(str(path))
            result = landmarker.detect(image)
            if not result.pose_world_landmarks:
                print("  NO POSE DETECTED")
                continue
            world = np.array([[p.x, p.y, p.z] for p in result.pose_world_landmarks[0]])
            norm = np.array([[p.x, p.y, p.z] for p in result.pose_landmarks[0]])
            vis = np.array([p.visibility for p in result.pose_world_landmarks[0]])

            print(f"  image {image.width}x{image.height}")
            print(f"  {'landmark':16s} {'world x':>9s} {'y':>9s} {'z':>9s} {'vis':>6s} | {'img x':>6s} {'img y':>6s}")
            for idx, name in NAMES.items():
                w, n = world[idx], norm[idx]
                print(
                    f"  {name:16s} {w[0]:9.4f} {w[1]:9.4f} {w[2]:9.4f} {vis[idx]:6.3f}"
                    f" | {n[0]:6.3f} {n[1]:6.3f}"
                )

            hip_mid = (world[23] + world[24]) / 2
            sh_mid = (world[11] + world[12]) / 2
            ankle_mid = (world[27] + world[28]) / 2
            nose = world[0]

            up = sh_mid - hip_mid
            left = world[23] - world[24]  # anatomical left minus right
            front = nose - sh_mid
            print("\n  derived vectors (world, metres):")
            print(f"    up    (shoulder_mid - hip_mid) = {np.round(up, 4)}")
            print(f"    left  (left_hip - right_hip)   = {np.round(left, 4)}")
            print(f"    nose  (nose - shoulder_mid)    = {np.round(front, 4)}")
            print(f"    down  (ankle_mid - hip_mid)    = {np.round(ankle_mid - hip_mid, 4)}")
            for side, heel, toe in ((("L"), 29, 31), ("R", 30, 32)):
                print(f"    toe{side}  (toe - heel)              = {np.round(world[toe] - world[heel], 4)}")
            print("\n  interpretation:")
            print(f"    up.y  = {up[1]:+.3f}  -> world Y points {'DOWN' if up[1] < 0 else 'UP'}")
            print(f"    left.x= {left[0]:+.3f}  -> anatomical LEFT is at world X {'+' if left[0] > 0 else '-'}")
            print(
                "    nose depth relative to shoulders: "
                f"{front[2]:+.3f} -> nose is {'CLOSER to' if front[2] < 0 else 'FARTHER from'} the camera "
                "(if the subject faces the camera)"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
