"""MediaPipe Pose landmarks -> head-relative arm positions for ``phone_arms.c``.

MediaPipe's world landmarks are metric, centred between the hips, with the image axes:
+X to the image right, +Y down, +Z away from the camera. For a user facing a
non-mirrored webcam the image right is the user's left, so the frame of the arm
packets (+X user's right, +Y up, +Z away from the webcam) is ``diag(-1, -1, 1)`` of it,
a proper rotation (no mirroring).
"""

from __future__ import annotations

from collections import deque

import numpy as np

from ..core import types as T
from .protocol import ArmPacket, ArmSide

MP_TO_ARM = np.array([-1.0, -1.0, 1.0])
RIGHT_EAR = T.LEFT_EAR + 1
MIN_VISIBILITY = 0.5
# Landmarks outside the image (plus this margin) are the model's guess: not sent.
FRAME_MARGIN = 0.05


def _in_frame(image_xy: np.ndarray) -> bool:
    x, y = float(image_xy[0]), float(image_xy[1])
    return -FRAME_MARGIN <= x <= 1.0 + FRAME_MARGIN and -FRAME_MARGIN <= y <= 1.0 + FRAME_MARGIN


# Shoulder-to-wrist length (upper arm + forearm) as a fraction of body height
# (anthropometric averages: upper arm ~0.186 H, forearm ~0.146 H).
ARM_TO_HEIGHT = 0.332
# MediaPipe's world landmarks come out smaller than the real body: measured 24 + 20 cm
# for upper arm + forearm and 31 cm between the shoulders (real adult ~57 and ~39 cm).
# Uncorrected, a straight arm (T-pose) ends ~13 cm short and the avatar bends its elbow.
MP_TYPICAL_ARM_M = 0.44


class BodyScale:
    """Scale that brings MediaPipe's world landmarks to the user's real size.

    The MediaPipe arm length (upper arm + forearm, independent of how bent the arm is) is
    tracked with a running median over well-seen frames; the scale maps it to the arm
    length expected for the user's height (or an explicitly measured arm length).
    """

    def __init__(self, height_m: float = 1.70, arm_length_m: float | None = None, window: int = 300) -> None:
        self.target_m = float(arm_length_m) if arm_length_m else ARM_TO_HEIGHT * float(height_m)
        self._lengths: deque[float] = deque(maxlen=window)
        self.scale = self.target_m / MP_TYPICAL_ARM_M

    def update(self, pose: T.PoseFrame) -> float:
        if pose.detected:
            world = np.asarray(pose.world_landmarks, dtype=float)
            vis = np.asarray(pose.image_visibility, dtype=float)
            for sh, el, wr in ((T.LEFT_SHOULDER, T.LEFT_ELBOW, T.LEFT_WRIST),
                               (T.RIGHT_SHOULDER, T.RIGHT_ELBOW, T.RIGHT_WRIST)):
                if min(vis[sh], vis[el], vis[wr]) >= 0.8:
                    length = float(np.linalg.norm(world[el] - world[sh]) + np.linalg.norm(world[wr] - world[el]))
                    if 0.2 <= length <= 0.9:
                        self._lengths.append(length)
            if len(self._lengths) >= 30:
                self.scale = float(np.clip(self.target_m / float(np.median(self._lengths)), 0.8, 1.8))
        return self.scale


def head_point(world: np.ndarray, visibility: np.ndarray) -> np.ndarray | None:
    """Head reference: midpoint of the ears, or the nose when an ear is hidden."""
    if visibility[T.LEFT_EAR] >= MIN_VISIBILITY and visibility[RIGHT_EAR] >= MIN_VISIBILITY:
        return (world[T.LEFT_EAR] + world[RIGHT_EAR]) / 2.0
    if visibility[T.NOSE] >= MIN_VISIBILITY:
        return world[T.NOSE].copy()
    return None


def arm_packet_from_pose(pose: T.PoseFrame, timestamp_ns: int, scale: float = 1.0) -> ArmPacket:
    """Build the packet for one pose frame; sides that are not reliable are marked invalid.

    ``scale`` multiplies the head-relative vectors (see :class:`BodyScale`)."""
    packet = ArmPacket(timestamp_ns=timestamp_ns)
    if not pose.detected:
        return packet
    world = np.asarray(pose.world_landmarks, dtype=float)
    image = np.asarray(pose.image_landmarks, dtype=float)
    vis = np.asarray(pose.image_visibility, dtype=float)
    head = head_point(world, vis)
    if head is None:
        return packet
    for side, wrist_i, elbow_i in (("left", T.LEFT_WRIST, T.LEFT_ELBOW), ("right", T.RIGHT_WRIST, T.RIGHT_ELBOW)):
        confidence = float(min(vis[wrist_i], vis[elbow_i]))
        valid = confidence >= MIN_VISIBILITY and _in_frame(image[wrist_i]) and _in_frame(image[elbow_i])
        setattr(packet, side, ArmSide(
            wrist=(world[wrist_i] - head) * MP_TO_ARM * scale,
            elbow=(world[elbow_i] - head) * MP_TO_ARM * scale,
            confidence=confidence,
            valid=bool(valid),
        ))
    return packet
