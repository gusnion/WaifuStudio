#!/usr/bin/env bash
# Sincroniza dependencias/cambios con backup previo y reinicia el servicio de WaifuStudio.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS="$(uname -s)"
cd "$ROOT"

PY=""
for cand in "$ROOT/.venv-linux/bin/python" "$ROOT/.venv-macos/bin/python" "$ROOT/.venv/bin/python"; do
  if [ -x "$cand" ]; then
    PY="$cand"
    break
  fi
done

if [ "${1:-}" = "--zip" ]; then
  if [ -z "${2:-}" ] || [ ! -f "${2:-}" ]; then
    echo "ERROR: Indica la ruta a un archivo .zip valido: ./update.sh --zip <ruta.zip>" >&2
    exit 1
  fi
  if [ -z "$PY" ]; then
    echo "ERROR: No se encontro entorno Python (.venv-linux/.venv-macos/.venv)." >&2
    exit 1
  fi
  "$PY" -m app.updater --zip "$2"
elif [ "${1:-}" = "--pull" ]; then
  if [ -d "$ROOT/.git" ]; then
    BACKUP_DIR="$ROOT/data/backups/pre-update-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$BACKUP_DIR"
    for f in waifu.db cloud_config.json hub_config.json preprompts.json; do
      if [ -f "$ROOT/data/$f" ]; then
        cp -p "$ROOT/data/$f" "$BACKUP_DIR/$f"
      fi
    done
    echo "==> Backup creado en $BACKUP_DIR"
    git pull --ff-only
  else
    if [ -z "$PY" ]; then
      echo "ERROR: No se encontro entorno Python para actualizar instalacion ZIP." >&2
      exit 1
    fi
    "$PY" -m app.updater --apply
  fi
fi

if [ -n "$PY" ] && command -v uv >/dev/null 2>&1; then
  uv pip install --python "$PY" -r requirements.txt >/dev/null
fi

if [ "$OS" != "Darwin" ] && command -v systemctl >/dev/null 2>&1 && systemctl --user list-unit-files waifustudio.service >/dev/null 2>&1; then
  systemctl --user restart waifustudio.service
  systemctl --user is-active waifustudio.service
else
  "$ROOT/stop.sh" || true
  "$ROOT/start.sh"
fi
