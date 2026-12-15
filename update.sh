#!/usr/bin/env bash
# Sincroniza dependencias/cambios y reinicia el servicio de usuario waifustudio.service.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ "${1:-}" = "--pull" ]; then
  git pull --ff-only
fi

if [ -x "$ROOT/.venv-linux/bin/python" ] && command -v uv >/dev/null 2>&1; then
  uv pip install --python "$ROOT/.venv-linux/bin/python" -r requirements.txt >/dev/null
fi

if command -v systemctl >/dev/null 2>&1 && systemctl --user list-unit-files waifustudio.service >/dev/null 2>&1; then
  systemctl --user restart waifustudio.service
  systemctl --user is-active waifustudio.service
else
  "$ROOT/stop.sh" || true
  "$ROOT/start.sh"
fi
