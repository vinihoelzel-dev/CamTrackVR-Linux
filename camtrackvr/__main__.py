"""Allow ``python -m camtrackvr``."""

from .app import main

if __name__ == "__main__":
    raise SystemExit(main())
