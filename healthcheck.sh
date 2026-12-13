#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$ROOT/.venv-linux/bin/python"
if [ ! -x "$PY" ]; then
  PY="$ROOT/.venv/bin/python"
fi
cd "$ROOT"
exec "$PY" -m app.health "$@"
