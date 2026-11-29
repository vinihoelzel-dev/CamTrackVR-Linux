#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ -x .venv/bin/python ]; then
  PYTHON=.venv/bin/python
elif command -v python3.11 >/dev/null 2>&1; then
  PYTHON=python3.11
else
  PYTHON=python3
fi

if ! "$PYTHON" -m pytest --version >/dev/null 2>&1; then
  echo "error: pytest is unavailable for $PYTHON; run ./install.sh first" >&2
  exit 1
fi

exec "$PYTHON" -m pytest "$@"