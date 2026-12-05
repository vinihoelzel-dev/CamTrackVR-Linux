"""CamTrackVR launcher.

Usage:
    python main.py                       # normal webcam body tracking
    python main.py --synthetic           # animated test skeleton, no camera
    python main.py --no-osc              # preview only
    python main.py --phone-hands         # PC-side hands for Monado (5505 -> 5504)
    python main.py --phone-hands --source local   # test the hand pipeline with a webcam
    python main.py --phone-camera        # image-only view of the phone camera (UDP 5505)
    python main.py --pose-arms           # webcam arm positions for Monado (UDP 5507, driver arms=true)
"""

from __future__ import annotations

import sys

from camtrackvr.app import main

if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--phone-hands" in argv:
        argv.remove("--phone-hands")
        from camtrackvr.hands.cli import main as hands_main

        sys.exit(hands_main(argv))
    if "--pose-arms" in argv:
        argv.remove("--pose-arms")
        from camtrackvr.arms.cli import main as arms_main

        sys.exit(arms_main(argv))
    sys.exit(main())
