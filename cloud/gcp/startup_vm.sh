#!/usr/bin/env bash
# Script de inicializacion idempotente dentro de la VM GCP (ComfyUI v0.42.5 + auto-apagado).
set -euo pipefail

WAIFU_DIR="/opt/waifu-cloud"
COMFY_DIR="$WAIFU_DIR/ComfyUI"
VENV_DIR="$WAIFU_DIR/.venv"
IDLE_MIN="$(curl -sf -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/attributes/waifu-idle-min || echo 20)"

mkdir -p "$WAIFU_DIR"
cd "$WAIFU_DIR"

if [ ! -d "$COMFY_DIR/.git" ]; then
  apt-get update -y
  apt-get install -y git ffmpeg curl python3-venv
  git clone --depth 1 --branch v0.42.5 https://github.com/comfyanonymous/ComfyUI.git "$COMFY_DIR"
fi

if [ ! -x "$VENV_DIR/bin/python" ]; then
  python3 -m venv "$VENV_DIR"
  "$VENV_DIR/bin/pip" install --upgrade pip
  "$VENV_DIR/bin/pip" install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
  "$VENV_DIR/bin/pip" install -r "$COMFY_DIR/requirements.txt" huggingface_hub hf_transfer
fi

# Custom nodes requeridos por WaifuStudio (GGUF, KJNodes, VHS, MMAudio, Frame-Interpolation, ClipProj, VDN-H3)
NODES_DIR="$COMFY_DIR/custom_nodes"
mkdir -p "$NODES_DIR"
for repo in \
  "https://github.com/city96/ComfyUI-GGUF" \
  "https://github.com/kijai/ComfyUI-KJNodes" \
  "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite" \
  "https://github.com/kijai/ComfyUI-MMAudio" \
  "https://github.com/Fannovel16/ComfyUI-Frame-Interpolation"
do
  name="$(basename "$repo")"
  if [ ! -d "$NODES_DIR/$name" ]; then
    git clone --depth 1 "$repo" "$NODES_DIR/$name" || true
    if [ -f "$NODES_DIR/$name/requirements.txt" ]; then
      "$VENV_DIR/bin/pip" install -r "$NODES_DIR/$name/requirements.txt" || true
    fi
  fi
done

# Servicio systemd para ComfyUI solo en loopback (acceso exclusivo por tunel SSH)
cat <<EOF > /etc/systemd/system/waifu-comfyui.service
[Unit]
Description=WaifuStudio Cloud ComfyUI Engine
After=network.target

[Service]
Type=simple
WorkingDirectory=$COMFY_DIR
ExecStart=$VENV_DIR/bin/python main.py --listen 127.0.0.1 --port 8188
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# Auto-apagado por inactividad (revisa /queue de ComfyUI cada 5 min)
cat <<'EOF' > /usr/local/bin/waifu-idle-check.sh
#!/usr/bin/env bash
set -euo pipefail
STAMP="/var/run/waifu-last-active"
IDLE_LIMIT_MIN="${1:-20}"
NOW="$(date +%s)"
[ -f "$STAMP" ] || echo "$NOW" > "$STAMP"
BUSY="$(curl -sf http://127.0.0.1:8188/queue | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    print(1 if (d.get("queue_running") or d.get("queue_pending")) else 0)
except Exception:
    print(0)
' || echo 0)"
if [ "$BUSY" -eq 1 ]; then
  echo "$NOW" > "$STAMP"
  exit 0
fi
LAST="$(cat "$STAMP" 2>/dev/null || echo "$NOW")"
ELAPSED_MIN=$(( (NOW - LAST) / 60 ))
if [ "$ELAPSED_MIN" -ge "$IDLE_LIMIT_MIN" ]; then
  logger "waifu-idle-check: ${ELAPSED_MIN}m sin jobs (limite ${IDLE_LIMIT_MIN}m), apagando VM."
  /sbin/shutdown -h now
fi
EOF
chmod +x /usr/local/bin/waifu-idle-check.sh

cat <<EOF > /etc/systemd/system/waifu-idle-shutdown.service
[Unit]
Description=WaifuStudio Idle Shutdown Check
[Service]
Type=oneshot
ExecStart=/usr/local/bin/waifu-idle-check.sh $IDLE_MIN
EOF

cat <<EOF > /etc/systemd/system/waifu-idle-shutdown.timer
[Unit]
Description=Run WaifuStudio Idle Shutdown Check every 5 min
[Timer]
OnBootSec=10min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now waifu-comfyui.service
systemctl enable --now waifu-idle-shutdown.timer
