#!/usr/bin/env bash
# Abre WaifuStudio como webapp en ventana dedicada, asegurando que el backend este activo.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS="$(uname -s)"
PORT="${WAIFU_APP_PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

if ! curl -sf "${URL}/api/health" >/dev/null 2>&1; then
  if [ "$OS" != "Darwin" ] && command -v systemctl >/dev/null 2>&1 && systemctl --user list-unit-files waifustudio.service >/dev/null 2>&1; then
    systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY 2>/dev/null || true
    systemctl --user start waifustudio.service
  else
    "$ROOT/start.sh"
  fi
  for _ in $(seq 1 30); do
    if curl -sf "${URL}/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done
fi

if [ "$OS" = "Darwin" ]; then
  if [ -d "/Applications/Firefox.app" ]; then
    exec open -a Firefox "$URL"
  else
    exec open "$URL"
  fi
fi

BROWSER=""
for cand in firefox firefox-esr; do
  if command -v "$cand" >/dev/null 2>&1; then
    BROWSER="$cand"
    break
  fi
done

if [ -n "$BROWSER" ]; then
  exec "$BROWSER" --new-window "$URL"
else
  exec xdg-open "$URL"
fi
