#!/usr/bin/env bash
# Start the Forge board on a fresh copy of the weather-app example.
# Usage: tools/demo.sh [port]     (default 7777)
# The copy lives in .demo/ (git-ignored), so nothing you do there touches the example.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${1:-7777}"
DEMO="$ROOT/.demo"
rm -rf "$DEMO"
mkdir -p "$DEMO/home"
cp -r "$ROOT/examples/weather-app" "$DEMO/weather-app"
cp "$ROOT/examples/weather-app/.forge/profile.yaml" "$DEMO/home/profile.yaml"
cd "$DEMO/weather-app"
export FORGE_HOME="$DEMO/home"
exec python3 "$ROOT/skills/forge/scripts/forge.py" board --port "$PORT" --demo
