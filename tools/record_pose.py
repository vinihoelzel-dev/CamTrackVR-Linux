#!/usr/bin/env python3
"""Record MediaPipe Pose arm landmarks from the webcam to a JSONL file (read-only diagnostic).

Phase 2b.A of future.md: run this together with the hands service started with
``--trace-slots`` and compare both sources offline with ``tools/analyze_pose_hands.py``.
Nothing is sent anywhere; the hands, Monado and VRChat keep running untouched.

Each line holds the PC wall clock when the result was ready (``wall``, same clock as the
hands trace), the inference time and, for the head/arm landmarks, the metric world
position (``w``, hip-centred, metres), the normalised image position (``i``) and the
visibility (``v``). Every ~5 s a ``{"stats": ...}`` line records this process's CPU and RSS,
which is the cost the body tracking will add to the game.

    python tools/record_pose.py --camera 0 --seconds 300 --out /tmp/pose.jsonl
    python tools/record_pose.py --video clip.mp4 --out /tmp/pose.jsonl   # offline test
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from camtrackvr.core import types as T  # noqa: E402
from camtrackvr.core.pose_estimator import MediaPipePoseEstimator, PoseEstimatorConfig  # noqa: E402

LANDMARKS = {
    "nose": T.NOSE,
    "ear_l": T.LEFT_EAR,
    "ear_r": T.LEFT_EAR + 1,
    "shoulder_l": T.LEFT_SHOULDER,
    "shoulder_r": T.RIGHT_SHOULDER,
    "elbow_l": T.LEFT_ELBOW,
    "elbow_r": T.RIGHT_ELBOW,
    "wrist_l": T.LEFT_WRIST,
    "wrist_r": T.RIGHT_WRIST,
    "index_l": T.LEFT_INDEX,
    "index_r": T.RIGHT_INDEX,
    "hip_l": 23,
    "hip_r": 24,
    "knee_l": 25,
    "knee_r": 26,
    "ankle_l": 27,
    "ankle_r": 28,
    "foot_l": 31,
    "foot_r": 32,
}


def _rss_mb() -> float:
    try:
        with open("/proc/self/status", encoding="ascii") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def _cpu_s() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


def _open_source(args):
    """Yield BGR frames from the webcam (threaded capture) or a video file."""
    import cv2

    if args.video:
        cap = cv2.VideoCapture(args.video)
        if not cap.isOpened():
            raise SystemExit(f"cannot open video {args.video}")
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    return
                yield frame
        finally:
            cap.release()
        return

    from camtrackvr.core.camera import CameraCapture, CameraConfig

    capture = CameraCapture(
        CameraConfig(index=args.camera, width=args.width, height=args.height, fps=args.camera_fps)
    )
    capture.start()
    try:
        last_seq = -1
        idle_since = time.monotonic()
        while True:
            packet = capture.wait_for_new(last_seq, timeout=0.2)
            if packet is None:
                if time.monotonic() - idle_since > 10.0:
                    raise SystemExit(f"no frames from camera {args.camera} in 10 s: {capture.status.message}")
                continue
            idle_since = time.monotonic()
            last_seq = packet.seq
            yield packet.frame
    finally:
        capture.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    parser.add_argument("--video", help="read frames from a video file instead of the webcam")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--camera-fps", type=float, default=30.0)
    parser.add_argument(
        "--rotate", type=int, default=0, choices=(0, 90, 180, 270),
        help="rotate frames clockwise before inference (webcam mounted on its side: 90 or 270)",
    )
    parser.add_argument("--fps", type=float, default=20.0, help="max inference rate (default 20; 0 = every frame)")
    parser.add_argument("--model", default="lite", help="pose model: lite (default), full, heavy")
    parser.add_argument("--seconds", type=float, default=0.0, help="stop after N seconds (default: Ctrl+C)")
    parser.add_argument("--out", required=True, help="output JSONL file")
    args = parser.parse_args(argv)

    estimator = MediaPipePoseEstimator(PoseEstimatorConfig(model=args.model))
    out = open(args.out, "w", encoding="utf-8")
    out.write(json.dumps({"meta": {
        "source": args.video or f"camera:{args.camera}", "model": estimator.model_path.name,
        "size": [args.width, args.height], "rotate": args.rotate, "fps_limit": args.fps, "started": round(time.time(), 3),
        "landmarks": list(LANDMARKS),
    }}) + "\n")

    import cv2

    rotate_code = {
        90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE,
    }.get(args.rotate)
    min_interval = 1.0 / args.fps if args.fps > 0 else 0.0
    started = time.monotonic()
    next_stats = started + 5.0
    cpu0, wall0 = _cpu_s(), started
    # Rate limit on a schedule, not "time since the last inference": with a 30 fps camera
    # (33 ms) and a 50 ms limit, the latter only ever accepts every 2nd-3rd frame (~12/s).
    # Accept a frame once it is within half a camera frame of the next slot.
    next_due = 0.0
    tolerance = 0.5 / max(args.camera_fps, 1.0)
    seq = frames = detected = 0
    print(f"recording to {args.out} (Ctrl+C to stop)", file=sys.stderr)
    try:
        for frame in _open_source(args):
            now = time.monotonic()
            if args.seconds and now - started >= args.seconds:
                break
            if not args.video and min_interval:
                if now < next_due - tolerance:
                    continue
                next_due = max(next_due + min_interval, now - tolerance)
            if rotate_code is not None:
                frame = cv2.rotate(frame, rotate_code)
            seq += 1
            pose = estimator.estimate(frame, now, seq)
            frames += 1
            row = {"wall": round(time.time(), 3), "ms": round(pose.inference_ms, 1), "det": bool(pose.detected)}
            if pose.detected:
                detected += 1
                for name, idx in LANDMARKS.items():
                    row[name] = {
                        "w": [round(float(v), 4) for v in pose.world_landmarks[idx]],
                        "i": [round(float(v), 4) for v in pose.image_landmarks[idx][:2]],
                        "v": round(float(pose.image_visibility[idx]), 3),
                    }
            out.write(json.dumps(row) + "\n")
            if now >= next_stats:
                cpu1 = _cpu_s()
                stats = {
                    "cpu_cores": round((cpu1 - cpu0) / max(1e-6, now - wall0), 3),
                    "rss_mb": round(_rss_mb(), 1),
                    "frames": frames,
                    "detected": detected,
                }
                out.write(json.dumps({"stats": stats, "wall": round(time.time(), 3)}) + "\n")
                out.flush()
                print(f"  {stats}", file=sys.stderr)
                cpu0, wall0 = cpu1, now
                next_stats = now + 5.0
    except KeyboardInterrupt:
        pass
    finally:
        now = time.monotonic()
        if now - wall0 > 1.0:
            stats = {"cpu_cores": round((_cpu_s() - cpu0) / (now - wall0), 3), "rss_mb": round(_rss_mb(), 1),
                     "frames": frames, "detected": detected}
            out.write(json.dumps({"stats": stats, "wall": round(time.time(), 3)}) + "\n")
        out.close()
        estimator.close()
    print(f"done: {frames} frames, {detected} with a person, in {time.monotonic() - started:.0f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    os.environ.setdefault("GLOG_minloglevel", "2")
    raise SystemExit(main())
