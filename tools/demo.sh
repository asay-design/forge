#!/bin/sh
# Build the demo project (fake Claude CLI, no tokens) and open its board.
#   tools/demo.sh [port]
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${1:-7777}"
PY="$HERE/.venv/bin/python"; [ -x "$PY" ] || PY=python3
DIR="$("$PY" "$HERE/tools/demo.py" "$HERE/.demo/project")"
. "$HERE/.demo/home/env.sh"
cd "$DIR"
exec "$PY" "$HERE/skills/forge/scripts/forge.py" board --port "$PORT" --demo
