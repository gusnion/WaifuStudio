#!/usr/bin/env bash
# Empaqueta una release Early Access (WSEA) limpia y la sube a Google Drive vía rclone.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DRY_RUN=0
VERSION=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      cat <<'EOF'
Uso: ./scripts/release_wsea.sh <version> [--dry-run]
  Ejemplo: ./scripts/release_wsea.sh 3.2
  Variables: WSEA_GDRIVE_REMOTE (default: gdrive:WaifuStudio-WSEA)
EOF
      exit 0
      ;;
    *)
      if [ -z "$VERSION" ]; then
        VERSION="$arg"
      else
        echo "Argumento inesperado: $arg" >&2
        exit 1
      fi
      ;;
  esac
done

if [ -z "$VERSION" ]; then
  echo "ERROR: Indica la versión. Ej: ./scripts/release_wsea.sh 3.2" >&2
  exit 1
fi

WSEA_GDRIVE_REMOTE="${WSEA_GDRIVE_REMOTE:-gdrive:WaifuStudio-WSEA}"
REMOTE_NAME="${WSEA_GDRIVE_REMOTE%%:*}"
ZIP_NAME="WSEA${VERSION}.zip"
ZIP_PATH="$ROOT/dist/$ZIP_NAME"

mkdir -p "$ROOT/dist"

echo "==> [1/3] Generando paquete limpio $ZIP_NAME desde HEAD..."
git archive --format=zip --prefix="WaifuStudio/" -o "$ZIP_PATH" HEAD

ZIP_SIZE="$(du -h "$ZIP_PATH" | cut -f1)"
if command -v sha256sum >/dev/null 2>&1; then
  SHA256="$(sha256sum "$ZIP_PATH" | awk '{print $1}')"
elif command -v shasum >/dev/null 2>&1; then
  SHA256="$(shasum -a 256 "$ZIP_PATH" | awk '{print $1}')"
else
  SHA256="(no disponible)"
fi
echo "    Archivo: $ZIP_PATH ($ZIP_SIZE)"
echo "    SHA-256: $SHA256"

DRIVE_LINK="(pendiente de subida)"
if [ "$DRY_RUN" -eq 1 ]; then
  echo "==> [2/3] Dry-run: comandos rclone que se ejecutarían:"
  echo "    rclone mkdir \"$WSEA_GDRIVE_REMOTE\""
  echo "    rclone copy \"$ZIP_PATH\" \"$WSEA_GDRIVE_REMOTE\" --progress"
  echo "    rclone link \"${WSEA_GDRIVE_REMOTE}/${ZIP_NAME}\""
  DRIVE_LINK="(dry-run: no subido)"
elif command -v rclone >/dev/null 2>&1 && rclone listremotes 2>/dev/null | grep -qx "${REMOTE_NAME}:"; then
  echo "==> [2/3] Subiendo a Google Drive ($WSEA_GDRIVE_REMOTE)..."
  rclone mkdir "$WSEA_GDRIVE_REMOTE"
  rclone copy "$ZIP_PATH" "$WSEA_GDRIVE_REMOTE" --progress
  DRIVE_LINK="$(rclone link "${WSEA_GDRIVE_REMOTE}/${ZIP_NAME}" 2>/dev/null || echo '(obten el enlace manualmente en Google Drive)')"
else
  echo "AVISO: rclone o el remoto '${REMOTE_NAME}:' no están disponibles."
  echo "       El paquete se conservó en: $ZIP_PATH"
  echo "       Configura rclone con: rclone config (crea remoto '${REMOTE_NAME}') y vuelve a ejecutar."
fi

echo ""
echo "==> [3/3] Bloque listo para copiar y pegar en Patreon:"
echo "----------------------------------------------------------------"
echo "WaifuStudio Early Access (${ZIP_NAME})"
echo "Archivo: ${ZIP_NAME} (${ZIP_SIZE})"
echo "SHA-256: ${SHA256}"
echo "Descarga (Google Drive): ${DRIVE_LINK}"
echo "Cómo actualizar: abre WaifuStudio -> Menú (☰) -> Buscar actualizaciones -> arrastra ${ZIP_NAME} (respaldo automático de data/)."
echo "----------------------------------------------------------------"
