#!/usr/bin/env bash
# Detiene ComfyUI local.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$ROOT/data/run/engine.pid"
if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    echo "ComfyUI local detenido (PID $PID)"
  fi
  rm -f "$PID_FILE"
else
  echo "ComfyUI local no estaba corriendo (sin $PID_FILE)"
fi
