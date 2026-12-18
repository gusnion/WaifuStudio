#!/usr/bin/env bash
# Empaqueta una build Early Access (WSEA) limpia lista para subir a Patreon Tier 2.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

LABEL="${1:-$(date +%Y%m%d-%H%M)}"
mkdir -p "$ROOT/dist"
OUT="dist/WaifuStudio-WSEA-${LABEL}.zip"

git archive --format=zip --prefix=WaifuStudio/ -o "$OUT" HEAD
echo "==> Paquete WSEA generado: $ROOT/$OUT"
