#!/bin/bash
# runs the engine with its own private Python
D="$(cd "$(dirname "$0")" && pwd)"
PY="$HOME/.vlog-shorts/venv/bin/python"
[ -x "$PY" ] || { echo "ERROR: not set up yet. Run: bash \"$D/setup.sh\""; exit 1; }
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
exec "$PY" "$D/scripts/vs.py" "$@"
