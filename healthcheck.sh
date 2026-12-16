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
cd "$ROOT"
exec "$PY" -m app.health "$@"
