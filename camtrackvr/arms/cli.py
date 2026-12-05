"""Webcam arm positions for Monado (future.md, phase 2b.C).

Runs MediaPipe Pose on the webcam and sends the wrists/elbows, relative to the head, to
``monado-service`` (UDP 5507, ``arms=true`` in the driver config). The driver uses them
for a controller only while the phone camera does not see that hand; the phone stays the
main source. Independent from the hands service: either can run without the other.

    python main.py --pose-arms --camera 0 --width 640 --height 480 --rotate 270
"""

from __future__ import annotations

import argparse
import logging
import socket
import time

import numpy as np

from ..hands.smoothing import HandSmoother
from .convert import BodyScale, arm_packet_from_pose

log = logging.getLogger("camtrackvr.arms")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="main.py --pose-arms", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    p.add_argument("--video", help="read frames from a video file (test)")
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--camera-fps", type=float, default=30.0)
    p.add_argument("--rotate", type=int, default=0, choices=(0, 90, 180, 270),
                   help="rotate frames clockwise (webcam mounted on its side: 90 or 270)")
    p.add_argument("--fps", type=float, default=20.0, help="max inference rate (default 20)")
    p.add_argument("--model", default="lite", help="pose model: lite (default), full, heavy")
    p.add_argument("--host", default="127.0.0.1", help="monado-service host")
    p.add_argument("--port", type=int, default=5507, help="arm_port of the driver (default 5507)")
    p.add_argument("--height-cm", type=float, default=170.0,
                   help="your height; scales the pose to your real arm length (default 170)")
    p.add_argument("--arm-length", type=float, default=None,
                   help="measured shoulder-to-wrist length in metres (overrides --height-cm)")
    p.add_argument("--no-smoothing", action="store_true", help="send raw landmarks")
    p.add_argument("--smooth-min-cutoff", type=float, default=1.0)
    p.add_argument("--smooth-beta", type=float, default=4.0)
    p.add_argument("--report-interval", type=float, default=5.0)
    p.add_argument("--verbose", action="store_true")
    return p


def _frames(args):
    import cv2

    rotate = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(args.rotate)
    if args.video:
        cap = cv2.VideoCapture(args.video)
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    return
                yield frame if rotate is None else cv2.rotate(frame, rotate)
        finally:
            cap.release()
        return

    from ..core.camera import CameraCapture, CameraConfig

    capture = CameraCapture(CameraConfig(index=args.camera, width=args.width, height=args.height,
                                         fps=args.camera_fps))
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
            yield packet.frame if rotate is None else cv2.rotate(packet.frame, rotate)
    finally:
        capture.stop()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from ..core.pose_estimator import MediaPipePoseEstimator, PoseEstimatorConfig

    estimator = MediaPipePoseEstimator(PoseEstimatorConfig(model=args.model))
    smoother = None if args.no_smoothing else HandSmoother(
        min_cutoff_hz=args.smooth_min_cutoff, beta=args.smooth_beta, depth_scale=0.6, reset_jump_m=0.3)
    if not 120.0 <= args.height_cm <= 220.0:
        raise SystemExit("--height-cm must be between 120 and 220")
    body = BodyScale(height_m=args.height_cm / 100.0, arm_length_m=args.arm_length)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    target = (args.host, args.port)
    log.info("event=arms_start camera=%s size=%dx%d rotate=%d fps=%.0f target=%s:%d arm_target=%.2fm",
             args.video or args.camera, args.width, args.height, args.rotate, args.fps, *target, body.target_m)

    interval = 1.0 / args.fps if args.fps > 0 else 0.0
    tolerance = 0.5 / max(args.camera_fps, 1.0)
    next_due = 0.0
    seq = sent = detected = 0
    valid = [0, 0]
    infer_ms = 0.0
    window_start = time.monotonic()
    try:
        for frame in _frames(args):
            now = time.monotonic()
            if interval and not args.video:
                if now < next_due - tolerance:
                    continue
                next_due = max(next_due + interval, now - tolerance)
            seq += 1
            pose = estimator.estimate(frame, now, seq)
            infer_ms += pose.inference_ms
            packet = arm_packet_from_pose(pose, time.time_ns(), body.update(pose))
            if smoother is not None:
                for name, side in (("left", packet.left), ("right", packet.right)):
                    if side.valid:
                        pts = smoother.smooth(name, np.vstack([side.wrist, side.elbow]), now)
                        side.wrist, side.elbow = np.asarray(pts[0], float), np.asarray(pts[1], float)
                    else:
                        smoother.drop(name)
            sock.sendto(packet.encode(), target)
            sent += 1
            detected += int(pose.detected)
            valid[0] += int(packet.left.valid)
            valid[1] += int(packet.right.valid)

            elapsed = now - window_start
            if elapsed >= args.report_interval:
                n = max(sent, 1)
                log.info("arms fps=%.1f inference=%.1fms person=%.0f%% left=%.0f%% right=%.0f%% scale=%.2f",
                         sent / elapsed, infer_ms / n, 100.0 * detected / n, 100.0 * valid[0] / n,
                         100.0 * valid[1] / n, body.scale)
                sent = detected = 0
                valid = [0, 0]
                infer_ms = 0.0
                window_start = now
    except KeyboardInterrupt:
        pass
    finally:
        estimator.close()
        sock.close()
    return 0
