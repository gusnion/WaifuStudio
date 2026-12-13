#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$ROOT/data/run/app.pid"
if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    echo "WaifuStudio detenido (PID $PID)"
  fi
  rm -f "$PID_FILE"
else
  echo "WaifuStudio no estaba corriendo (sin $PID_FILE)"
fi
