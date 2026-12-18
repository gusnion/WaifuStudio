#!/usr/bin/env bash
# Arranca ComfyUI local en Linux/macOS (puerto 8288) con --lowvram automatico en GPUs <= 8 GB VRAM.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=""
for cand in "$ROOT/.venv-linux/bin/python" "$ROOT/.venv-macos/bin/python" "$ROOT/.venv/bin/python"; do
  if [ -x "$cand" ]; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "ERROR: No se encontro entorno Python (.venv-linux/.venv-macos/.venv)." >&2
  exit 1
fi

PORT="${WAIFU_COMFY_PORT:-8288}"
mkdir -p "$ROOT/data/run" "$ROOT/data/logs"
PID_FILE="$ROOT/data/run/engine.pid"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "ComfyUI local ya esta corriendo (PID $(cat "$PID_FILE")) en http://127.0.0.1:$PORT"
  exit 0
fi

EXTRA_FLAGS=()
if command -v nvidia-smi >/dev/null 2>&1; then
  VRAM_MB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -n 1 | tr -d ' ' || echo 0)"
  if [ "${VRAM_MB:-0}" -gt 0 ] && [ "${VRAM_MB:-0}" -le 8500 ]; then
    EXTRA_FLAGS+=(--lowvram)
  fi
fi

cd "$ROOT/ComfyUI"
nohup "$PY" main.py --listen 127.0.0.1 --port "$PORT" "${EXTRA_FLAGS[@]}" > "$ROOT/data/logs/engine.log" 2>&1 &
echo $! > "$PID_FILE"
echo "ComfyUI local iniciado (PID $(cat "$PID_FILE")) en http://127.0.0.1:$PORT ${EXTRA_FLAGS[*]:-}"
