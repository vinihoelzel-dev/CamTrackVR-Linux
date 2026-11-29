#!/usr/bin/env bash
# CamTrackVR (Linux) launcher.
set -euo pipefail

cd "$(dirname "$0")"

if [ -x .venv/bin/python ]; then
  PYTHON=.venv/bin/python
elif command -v python3.11 >/dev/null 2>&1; then
  PYTHON=python3.11
else
  PYTHON=python3
fi

exec "$PYTHON" main.py "$@"
