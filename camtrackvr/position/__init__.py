"""HMD position estimated from the PC webcam.

The Monado phone driver accepts a ``CTVX`` datagram on UDP 5506 with the head
position in tracking space. The body-pose pipeline already runs MediaPipe Pose
on the webcam, so the position is derived from the same landmarks (no extra
camera and no ARCore).
"""

from .head_position import (
    HeadPositionEstimator,
    HeadPositionSettings,
    estimate_head_position,
)
from .protocol import PORT as POSITION_PORT
from .protocol import PositionPacket
from .sender import HeadPositionSender

__all__ = [
    "HeadPositionEstimator",
    "HeadPositionSender",
    "HeadPositionSettings",
    "POSITION_PORT",
    "PositionPacket",
    "estimate_head_position",
]
