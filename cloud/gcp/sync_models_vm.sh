#!/usr/bin/env bash
# Descarga Minimax H3 (Comfy-Org/MiniMax-H3 + lightx2v/Minimax-h3-Turbo) dentro de la VM GCP.
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [ -z "$PROJECT_ID" ] || [ "$PROJECT_ID" = "(unset)" ]; then
  echo "ERROR: Define GCP_PROJECT_ID o ejecuta 'gcloud config set project TU_PROYECTO'." >&2
  exit 1
fi
ZONE="${GCP_ZONE:-us-east4-c}"
INSTANCE_NAME="${GCP_INSTANCE_NAME:-waifu-gpu-l4}"
PROFILE="${1:-minimax-h3}"

echo "==> Sincronizando perfil '$PROFILE' en VM $INSTANCE_NAME ($ZONE)..."

gcloud compute ssh "$INSTANCE_NAME" --zone="$ZONE" --project="$PROJECT_ID" -- bash -s "$PROFILE" <<'REMOTE_EOF'
set -euo pipefail
PROFILE="${1:-minimax-h3}"
PY="/opt/waifu-cloud/.venv/bin/python"
MODELS="/opt/waifu-cloud/ComfyUI/models"

sudo systemctl stop waifu-idle-shutdown.timer 2>/dev/null || true
trap 'sudo date +%s | sudo tee /var/run/waifu-last-active >/dev/null 2>&1 || true; sudo systemctl start waifu-idle-shutdown.timer 2>/dev/null || true' EXIT

sudo HF_HUB_DISABLE_XET=1 "$PY" - "$PROFILE" "$MODELS" <<'PYEOF'
import sys
from pathlib import Path
from huggingface_hub import hf_hub_download

profile = sys.argv[1]
models = Path(sys.argv[2])

bundles = {
    "minimax-h3": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "diffusion_models"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "text_encoders"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors", "vae"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors", "vae"),
        ("lightx2v/Minimax-h3-Turbo", "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors", "loras"),
    ],
    "minimax-h3-lite": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors", "diffusion_models"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "text_encoders"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_int8_convrot.safetensors", "vae"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors", "vae"),
        ("lightx2v/Minimax-h3-Turbo", "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors", "loras"),
    ],
}

items = bundles.get(profile)
if not items:
    raise SystemExit(f"Perfil desconocido: {profile} (usar: {', '.join(bundles)})")

for repo, filename, target_sub in items:
    dest_dir = models / target_sub
    dest_dir.mkdir(parents=True, exist_ok=True)
    print(f"Descargando {repo}/{filename} -> {dest_dir}")
    hf_hub_download(repo_id=repo, filename=filename, local_dir=str(models if "/" in filename else dest_dir))
print("Sync completado.")
PYEOF
REMOTE_EOF
