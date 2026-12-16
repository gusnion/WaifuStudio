#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=""
for cand in "$ROOT/.venv-linux/bin/python" "$ROOT/.venv-macos/bin/python" "$ROOT/.venv/bin/python"; do
  if [ -x "$cand" ]; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "ERROR: No se encontro entorno Python (.venv-linux, .venv-macos o .venv)." >&2
  exit 1
fi
PORT="${WAIFU_APP_PORT:-8765}"
HOST="${WAIFU_APP_HOST:-127.0.0.1}"
mkdir -p "$ROOT/data/run" "$ROOT/data/logs"
PID_FILE="$ROOT/data/run/app.pid"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "WaifuStudio ya esta corriendo (PID $(cat "$PID_FILE")) en http://$HOST:$PORT"
  exit 0
fi
cd "$ROOT"
WAIFU_APP_HOST="$HOST" WAIFU_APP_PORT="$PORT" nohup "$PY" -m app.server > "$ROOT/data/logs/app.log" 2>&1 &
echo $! > "$PID_FILE"
echo "WaifuStudio iniciado (PID $(cat "$PID_FILE")) -> http://$HOST:$PORT"
