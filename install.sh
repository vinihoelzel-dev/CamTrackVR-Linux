#!/usr/bin/env bash
# CamTrackVR (Linux) installer: create a local virtualenv and install deps.
set -euo pipefail

cd "$(dirname "$0")"

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
  for candidate in python3.11 python3.12 python3.13 python3.14 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  done
fi

if [ -z "$PYTHON" ]; then
  echo "error: no Python 3 interpreter found (install python3 or set PYTHON=...)" >&2
  exit 1
fi

echo "Using $("$PYTHON" --version 2>&1) at $(command -v "$PYTHON")"

if [ ! -d .venv ]; then
  "$PYTHON" -m venv .venv
fi

.venv/bin/python -m pip install --upgrade pip setuptools wheel
.venv/bin/python -m pip install -r requirements.txt
# Editable install keeps config/ and models/ next to the source tree, which is
# what camtrackvr.paths expects.
.venv/bin/python -m pip install -e .

if [ ! -f models/pose_landmarker_lite.task ]; then
  .venv/bin/python tools/download_model.py
fi
if [ ! -f models/hand_landmarker.task ]; then
  .venv/bin/python tools/download_hand_model.py
fi

echo
echo "CamTrackVR installed."
echo "  Launch: ./start.sh"
echo "  Run:  ./run.sh"
echo "  Demo: ./run.sh --synthetic"
echo "  Test: .venv/bin/python -m pytest"
echo
echo "If Qt complains about missing libraries, install the system packages listed"
echo "in README.md (libGL, libglib2.0, libxcb-cursor0, ...)."
