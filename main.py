"""CamTrackVR launcher.

Usage:
    python main.py                 # normal webcam tracking
    python main.py --synthetic     # animated test skeleton, no camera
    python main.py --no-osc        # preview only
"""

from __future__ import annotations

import sys

from camtrackvr.app import main

if __name__ == "__main__":
    sys.exit(main())
