#!/usr/bin/env bash
# Crea la VM GPU NVIDIA L4 (24 GB VRAM) en Google Cloud Compute Engine para WaifuStudio.
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [ -z "$PROJECT_ID" ] || [ "$PROJECT_ID" = "(unset)" ]; then
  echo "ERROR: Define GCP_PROJECT_ID o ejecuta 'gcloud config set project TU_PROYECTO'." >&2
  exit 1
fi
ZONE="${GCP_ZONE:-us-east4-c}"
REGION="${ZONE%-*}"
INSTANCE_NAME="${GCP_INSTANCE_NAME:-waifu-gpu-l4}"
MACHINE_TYPE="${GCP_MACHINE_TYPE:-g2-standard-12}"
PROVISIONING="${GCP_PROVISIONING:-SPOT}"
DISK_GB="${GCP_DISK_GB:-250}"
IDLE_MIN="${GCP_IDLE_SHUTDOWN_MIN:-20}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Proyecto: $PROJECT_ID | Zona: $ZONE | VM: $INSTANCE_NAME ($MACHINE_TYPE, $PROVISIONING, ${DISK_GB}GB)"

gcloud services enable compute.googleapis.com --project="$PROJECT_ID" --quiet

# Verificar cuota global GPUS_ALL_REGIONS
GLOBAL_LIMIT="$(gcloud compute project-info describe --project="$PROJECT_ID" --format=json | python3 -c '
import json, sys
d = json.load(sys.stdin)
for q in d.get("quotas", []):
    if q.get("metric") == "GPUS_ALL_REGIONS":
        print(int(float(q.get("limit", 0))))
        break
else:
    print(0)
')"

if [ "$GLOBAL_LIMIT" -lt 1 ]; then
  echo "ERROR: Tu cuota global GPUS_ALL_REGIONS en $PROJECT_ID es $GLOBAL_LIMIT." >&2
  echo "Solicita subirla a 1 aqui (tarda pocos minutos):" >&2
  echo "  https://console.cloud.google.com/iam-admin/quotas?project=$PROJECT_ID" >&2
  exit 2
fi

PROV_FLAGS=()
if [ "$PROVISIONING" = "SPOT" ]; then
  PROV_FLAGS=(--provisioning-model=SPOT --instance-termination-action=STOP)
fi

gcloud compute instances create "$INSTANCE_NAME" \
  --project="$PROJECT_ID" \
  --zone="$ZONE" \
  --machine-type="$MACHINE_TYPE" \
  --maintenance-policy=TERMINATE \
  "${PROV_FLAGS[@]}" \
  --image-family=common-cu129-ubuntu-2404-nvidia-580 \
  --image-project=deeplearning-platform-release \
  --boot-disk-size="${DISK_GB}GB" \
  --boot-disk-type=pd-balanced \
  --metadata="install-nvidia-driver=True,waifu-idle-min=${IDLE_MIN}" \
  --metadata-from-file="startup-script=${SCRIPT_DIR}/startup_vm.sh" \
  --scopes=cloud-platform

echo "==> VM creada. Espera ~3-5 min a que termine startup_vm.sh."
echo "==> Para ver progreso: gcloud compute ssh $INSTANCE_NAME --zone=$ZONE --project=$PROJECT_ID -- 'sudo journalctl -u google-startup-scripts -f'"
