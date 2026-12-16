#!/usr/bin/env bash
# WaifuStudio v3.0 — Instalador unificado para Linux (equivalente a install.bat en Windows).
# Instala uv + entorno Python (.venv-linux), comprueba ffmpeg, configura servicio systemd --user
# y acceso directo de escritorio (.desktop), sin tocar la instalacion de Windows.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKIP_DESKTOP=0
SKIP_SERVICE=0
NO_OPEN=0

for arg in "$@"; do
  case "$arg" in
    --skip-desktop) SKIP_DESKTOP=1 ;;
    --skip-service) SKIP_SERVICE=1 ;;
    --no-open) NO_OPEN=1 ;;
    -h|--help)
      cat <<'EOF'
Uso: ./install.sh [--skip-desktop] [--skip-service] [--no-open]
  --skip-desktop  No crear icono ni acceso directo .desktop
  --skip-service  No registrar servicio systemd --user (waifustudio.service)
  --no-open       No abrir el navegador al finalizar
EOF
      exit 0
      ;;
    *) echo "Opcion desconocida: $arg" >&2; exit 1 ;;
  esac
done

echo "==> WaifuStudio — Instalacion Linux en $ROOT"

# 1. Asegurar uv
if ! command -v uv >/dev/null 2>&1; then
  if [ -x "$HOME/.local/bin/uv" ]; then
    export PATH="$HOME/.local/bin:$PATH"
  else
    echo "==> Instalando uv en ~/.local/bin..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi

# 2. Crear entorno virtual Linux hermético (.venv-linux)
PY_SYS="$(command -v python3 || true)"
if [ ! -x "$ROOT/.venv-linux/bin/python" ]; then
  echo "==> Creando entorno virtual .venv-linux..."
  if [ -n "$PY_SYS" ]; then
    uv venv "$ROOT/.venv-linux" --python "$PY_SYS"
  else
    uv venv "$ROOT/.venv-linux" --python 3.12
  fi
fi

echo "==> Instalando dependencias de WaifuStudio..."
uv pip install --python "$ROOT/.venv-linux/bin/python" -r "$ROOT/requirements.txt"

# 3. Comprobar ffmpeg (opcional para Timeline/Video)
if command -v ffmpeg >/dev/null 2>&1; then
  echo "==> ffmpeg detectado: $(command -v ffmpeg)"
else
  echo "AVISO: ffmpeg no esta en PATH (Timeline/export MP4 lo requieren). Instala con: sudo apt install ffmpeg"
fi

# 4. Permisos ejecutables en lanzadores
chmod +x "$ROOT/start.sh" "$ROOT/stop.sh" "$ROOT/healthcheck.sh" "$ROOT/open_webapp.sh" "$ROOT/update.sh" 2>/dev/null || true

# 5. Servicio systemd --user (opcional)
if [ "$SKIP_SERVICE" -eq 0 ] && command -v systemctl >/dev/null 2>&1 && systemctl --user status >/dev/null 2>&1; then
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat <<EOF > "$UNIT_DIR/waifustudio.service"
[Unit]
Description=WaifuStudio Webapp (FastAPI local + Cloud GPU)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$ROOT
Environment=WAIFU_APP_HOST=127.0.0.1
Environment=WAIFU_APP_PORT=8765
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$ROOT/.venv-linux/bin/python -m app.server
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
  systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY 2>/dev/null || true
  systemctl --user daemon-reload
  systemctl --user enable --now waifustudio.service
  echo "==> Servicio systemd --user waifustudio.service activo."
fi

# 6. Acceso directo de escritorio (.desktop + icono PNG)
if [ "$SKIP_DESKTOP" -eq 0 ]; then
  ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
  APP_DIR="$HOME/.local/share/applications"
  mkdir -p "$ICON_DIR" "$APP_DIR"
  if [ -f "$ROOT/waifystudioicon.ico" ]; then
    "$ROOT/.venv-linux/bin/python" - "$ROOT/waifystudioicon.ico" "$ICON_DIR/waifustudio.png" <<'PYEOF'
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGBA").resize((256, 256), Image.LANCZOS)
im.save(sys.argv[2], format="PNG")
PYEOF
  fi
  cat <<EOF > "$APP_DIR/waifustudio.desktop"
[Desktop Entry]
Version=1.0
Type=Application
Name=WaifuStudio
GenericName=AI Image & Video Studio
Comment=WaifuStudio Webapp (Local & Private Cloud GPU)
Exec=$ROOT/open_webapp.sh
Icon=waifustudio
Terminal=false
Categories=Graphics;AudioVideo;Development;
StartupNotify=true
EOF
  update-desktop-database "$APP_DIR" 2>/dev/null || true
  echo "==> Acceso directo instalado en $APP_DIR/waifustudio.desktop"
fi

echo "==> Instalacion completada. Abre http://127.0.0.1:8765"
if [ "$NO_OPEN" -eq 0 ]; then
  "$ROOT/open_webapp.sh" &
fi
