"""Gestor de Packs Curados (.zip con pack.json: estilos, poses, outfits, prompts de video) (T30-06)."""

from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

from app.engine import EngineError

PACKS_DIRNAME = "packs"
PACK_MANIFEST = "pack.json"
MAX_PACK_BYTES = 32 * 1024 * 1024
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
VALID_PACK_TYPES = ("styles", "poses", "outfits", "video_prompts", "mixed")


def packs_root(data_dir: str | Path) -> Path:
    return Path(data_dir) / PACKS_DIRNAME


def _validate_manifest(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise EngineError("pack.json debe ser un objeto JSON")
    pack_id = str(data.get("id") or "").strip()
    if not PACK_ID_RE.fullmatch(pack_id):
        raise EngineError("id de pack invalido")
    name = str(data.get("name") or "").strip()
    version = str(data.get("version") or "").strip()
    if not name or not version:
        raise EngineError("pack.json requiere name y version")
    pack_type = str(data.get("type") or "mixed").strip().lower()
    if pack_type not in VALID_PACK_TYPES:
        raise EngineError(f"tipo de pack invalido; usar: {', '.join(VALID_PACK_TYPES)}")
    items = data.get("items") or []
    if not isinstance(items, list):
        raise EngineError("items en pack.json debe ser una lista")
    return {
        "id": pack_id,
        "name": name,
        "version": version,
        "type": pack_type,
        "author": str(data.get("author") or "").strip(),
        "description": str(data.get("description") or "").strip(),
        "items": items,
    }


def import_pack_zip(data_dir: str | Path, raw: bytes) -> dict[str, Any]:
    if not raw or len(raw) > MAX_PACK_BYTES:
        raise EngineError("archivo ZIP de pack vacio o excede 32 MB")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise EngineError("archivo ZIP invalido") from exc

    with zf:
        names = zf.namelist()
        manifest_entry = next((n for n in names if n == PACK_MANIFEST or n.endswith("/" + PACK_MANIFEST)), None)
        if not manifest_entry:
            raise EngineError("el ZIP no contiene pack.json")
        prefix = manifest_entry[:-len(PACK_MANIFEST)]
        try:
            manifest_raw = json.loads(zf.read(manifest_entry).decode("utf-8"))
        except Exception as exc:
            raise EngineError(f"pack.json ilegible: {exc}") from exc
        meta = _validate_manifest(manifest_raw)

        dest = (packs_root(data_dir) / meta["id"]).resolve()
        root = packs_root(data_dir).resolve()
        if not dest.is_relative_to(root):
            raise EngineError("ruta de pack fuera de data/packs")
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)

        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(prefix):] if prefix and info.filename.startswith(prefix) else info.filename
            if not rel or rel.startswith("/") or ".." in Path(rel).parts:
                raise EngineError(f"entrada insegura en ZIP: {info.filename!r}")
            target = (dest / rel).resolve()
            if not target.is_relative_to(dest):
                raise EngineError(f"escape de ruta en ZIP: {info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))

    return {**meta, "item_count": len(meta["items"])}


def list_packs(data_dir: str | Path) -> list[dict[str, Any]]:
    root = packs_root(data_dir)
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for sub in sorted(root.iterdir()):
        mf = sub / PACK_MANIFEST
        if not mf.is_file():
            continue
        try:
            meta = _validate_manifest(json.loads(mf.read_text(encoding="utf-8")))
            out.append({**meta, "item_count": len(meta["items"])})
        except Exception:
            continue
    return out


def delete_pack(data_dir: str | Path, pack_id: str) -> bool:
    if not PACK_ID_RE.fullmatch(pack_id or ""):
        raise EngineError("id de pack invalido")
    root = packs_root(data_dir).resolve()
    target = (root / pack_id).resolve()
    if not target.is_relative_to(root):
        raise EngineError("ruta de pack invalida")
    if not target.exists():
        return False
    shutil.rmtree(target)
    return True
