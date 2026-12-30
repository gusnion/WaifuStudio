#!/usr/bin/env bash
# WaifuStudio v3.0 — Instalador unificado para Linux y macOS (equivalente a install.bat en Windows).
# Instala uv + entorno Python (.venv-linux o .venv-macos), comprueba ffmpeg y configura
# acceso/servicio en Linux, sin tocar la instalacion de Windows.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS="$(uname -s)"
SKIP_DESKTOP=0
SKIP_SERVICE=0
NO_OPEN=0
WITH_ENGINE=0

if [ "$OS" = "Darwin" ]; then
  SKIP_SERVICE=1
  VENV_DIR="$ROOT/.venv-macos"
  VENV_NAME=".venv-macos"
else
  VENV_DIR="$ROOT/.venv-linux"
  VENV_NAME=".venv-linux"
fi

for arg in "$@"; do
  case "$arg" in
    --skip-desktop) SKIP_DESKTOP=1 ;;
    --skip-service) SKIP_SERVICE=1 ;;
    --no-open) NO_OPEN=1 ;;
    --with-engine) WITH_ENGINE=1 ;;
    -h|--help)
      cat <<'EOF'
Uso: ./install.sh [--with-engine] [--skip-desktop] [--skip-service] [--no-open]
  --with-engine   (Linux) Clona ComfyUI v0.42.5 e instala PyTorch CUDA + requisitos
  --skip-desktop  No crear icono ni acceso directo (.desktop en Linux / .app en macOS)
  --skip-service  No registrar servicio systemd --user (Linux)
  --no-open       No abrir el navegador al finalizar
EOF
      exit 0
      ;;
    *) echo "Opcion desconocida: $arg" >&2; exit 1 ;;
  esac
done

echo "==> WaifuStudio — Instalacion ($OS) en $ROOT"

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

# 2. Crear entorno virtual hermetico (.venv-linux o .venv-macos)
PY_SYS="$(command -v python3 || true)"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "==> Creando entorno virtual $VENV_NAME..."
  if [ -n "$PY_SYS" ]; then
    uv venv "$VENV_DIR" --python "$PY_SYS"
  else
    uv venv "$VENV_DIR" --python 3.12
  fi
fi

echo "==> Instalando dependencias de WaifuStudio..."
uv pip install --python "$VENV_DIR/bin/python" -r "$ROOT/requirements.txt"

# 3. Comprobar ffmpeg (opcional para Timeline/Video)
if command -v ffmpeg >/dev/null 2>&1; then
  echo "==> ffmpeg detectado: $(command -v ffmpeg)"
else
  if [ "$OS" = "Darwin" ]; then
    echo "AVISO: ffmpeg no esta en PATH (Timeline/export MP4 lo requieren). Instala con: brew install ffmpeg"
  else
    echo "AVISO: ffmpeg no esta en PATH (Timeline/export MP4 lo requieren). Instala con: sudo apt install ffmpeg"
  fi
fi

# 3b. Engine local ComfyUI opcional (--with-engine, solo Linux)
if [ "$OS" != "Darwin" ] && [ "$WITH_ENGINE" -eq 1 ]; then
  if [ ! -d "$ROOT/ComfyUI/.git" ]; then
    echo "==> Clonando ComfyUI v0.42.5..."
    git clone --depth 1 --branch v0.42.5 https://github.com/comfyanonymous/ComfyUI.git "$ROOT/ComfyUI"
  fi
  TORCH_INDEX="https://download.pytorch.org/whl/cu128"
  if command -v nvidia-smi >/dev/null 2>&1; then
    DRV_VER="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n1 | tr -d ' ')"
    DRV_MAJOR="${DRV_VER%%.*}"
    if [ -n "$DRV_MAJOR" ] && [ "$DRV_MAJOR" -lt 570 ] 2>/dev/null; then
      TORCH_INDEX="https://download.pytorch.org/whl/cu124"
    fi
  fi
  echo "==> Instalando PyTorch CUDA ($TORCH_INDEX) y dependencias de ComfyUI..."
  uv pip install --python "$VENV_DIR/bin/python" --index-url "$TORCH_INDEX" torch torchvision torchaudio
  if [ -f "$ROOT/ComfyUI/requirements.txt" ]; then
    uv pip install --python "$VENV_DIR/bin/python" -r "$ROOT/ComfyUI/requirements.txt"
  fi
  for local_node in waifu_anima_patch waifu_video_control; do
    if [ -d "$ROOT/tools/custom_nodes/$local_node" ]; then
      mkdir -p "$ROOT/ComfyUI/custom_nodes"
      ln -sfn "$ROOT/tools/custom_nodes/$local_node" "$ROOT/ComfyUI/custom_nodes/$local_node"
    fi
  done
fi

# 4. Permisos ejecutables en lanzadores
chmod +x "$ROOT/start.sh" "$ROOT/stop.sh" "$ROOT/start_engine.sh" "$ROOT/stop_engine.sh" "$ROOT/healthcheck.sh" "$ROOT/open_webapp.sh" "$ROOT/update.sh" 2>/dev/null || true

# 5. Servicio systemd --user (solo Linux, opcional)
if [ "$OS" != "Darwin" ] && [ "$SKIP_SERVICE" -eq 0 ] && command -v systemctl >/dev/null 2>&1 && systemctl --user status >/dev/null 2>&1; then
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
ExecStart=$VENV_DIR/bin/python -m app.server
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

# 6. Acceso directo de escritorio (.desktop en Linux / .app en macOS)
if [ "$OS" != "Darwin" ] && [ "$SKIP_DESKTOP" -eq 0 ]; then
  ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
  APP_DIR="$HOME/.local/share/applications"
  mkdir -p "$ICON_DIR" "$APP_DIR"
  if [ -f "$ROOT/waifystudioicon.ico" ]; then
    "$VENV_DIR/bin/python" - "$ROOT/waifystudioicon.ico" "$ICON_DIR/waifustudio.png" <<'PYEOF'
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
elif [ "$OS" = "Darwin" ] && [ "$SKIP_DESKTOP" -eq 0 ]; then
  APP_BUNDLE="$HOME/Applications/WaifuStudio.app"
  mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
  cat <<'EOF' > "$APP_BUNDLE/Contents/Info.plist"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>es</string>
  <key>CFBundleExecutable</key><string>WaifuStudio</string>
  <key>CFBundleIconFile</key><string>WaifuStudio.icns</string>
  <key>CFBundleIdentifier</key><string>io.waifustudio.app</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>WaifuStudio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>3.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
  cat <<EOF > "$APP_BUNDLE/Contents/MacOS/WaifuStudio"
#!/usr/bin/env bash
exec "$ROOT/open_webapp.sh"
EOF
  chmod +x "$APP_BUNDLE/Contents/MacOS/WaifuStudio"
  ICON_SRC=""
  if [ -f "$ROOT/static/waifustudio-icon.png" ]; then
    ICON_SRC="$ROOT/static/waifustudio-icon.png"
  elif [ -f "$ROOT/waifystudioicon.ico" ]; then
    ICON_SRC="$ROOT/waifystudioicon.ico"
  fi
  if [ -n "$ICON_SRC" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
    ICONSET_DIR="$(mktemp -d)/WaifuStudio.iconset"
    mkdir -p "$ICONSET_DIR"
    sips -s format png -z 16 16 "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16.png" >/dev/null 2>&1 || true
    sips -s format png -z 32 32 "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16@2x.png" >/dev/null 2>&1 || true
    sips -s format png -z 32 32 "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32.png" >/dev/null 2>&1 || true
    sips -s format png -z 64 64 "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32@2x.png" >/dev/null 2>&1 || true
    sips -s format png -z 128 128 "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128.png" >/dev/null 2>&1 || true
    sips -s format png -z 256 256 "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128@2x.png" >/dev/null 2>&1 || true
    sips -s format png -z 256 256 "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256.png" >/dev/null 2>&1 || true
    sips -s format png -z 512 512 "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256@2x.png" >/dev/null 2>&1 || true
    iconutil -c icns "$ICONSET_DIR" -o "$APP_BUNDLE/Contents/Resources/WaifuStudio.icns" 2>/dev/null || true
    rm -rf "$(dirname "$ICONSET_DIR")"
  fi
  echo "==> App instalada en $APP_BUNDLE"
fi

echo "==> Instalacion completada. Abre http://127.0.0.1:8765"
if [ "$NO_OPEN" -eq 0 ]; then
  "$ROOT/open_webapp.sh" &
fi
