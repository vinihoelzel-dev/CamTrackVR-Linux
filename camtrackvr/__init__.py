"""CamTrackVR - webcam full-body tracking for VRChat over OSC.

The package is deliberately split into independently testable modules:

    core/   camera capture, pose estimation, geometry, calibration, tracking
    osc/    VRChat OSC protocol, transport and diagnostics
    ui/     PySide6 user interface
"""

from .version import __version__

__all__ = ["__version__"]
