"""Router HTTP del actualizador seguro de WaifuStudio."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import APP_ROOT
from app.updater import MAX_ZIP_BYTES, apply_local_zip, apply_update, check_for_update

router = APIRouter()


def _app_root(request: Request):
    cfg = getattr(request.app.state, "config", None)
    return getattr(cfg, "app_root", None) or APP_ROOT


@router.get("/api/update/check")
async def api_update_check(request: Request):
    try:
        return await asyncio.to_thread(check_for_update, app_root=_app_root(request))
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})


@router.post("/api/update/apply")
async def api_update_apply(request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Se esperaba objeto JSON"})
    zipball_url = str(payload.get("zipball_url") or "").strip()

    app_root = _app_root(request)
    if not zipball_url and not (app_root / ".git").exists():
        try:
            info = await asyncio.to_thread(check_for_update, app_root=app_root)
            zipball_url = str(info.get("zipball_url") or "")
        except RuntimeError as exc:
            return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})

    data_dir = request.app.state.config.data_dir
    try:
        return await asyncio.to_thread(apply_update, app_root, data_dir, zipball_url=zipball_url)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})


@router.post("/api/update/apply_zip")
async def api_update_apply_zip(request: Request):
    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) > MAX_ZIP_BYTES:
            return JSONResponse(
                status_code=413,
                content={"ok": False, "error": "Archivo ZIP excede el limite maximo de 64 MB"},
            )
    raw = bytes(buf)
    data_dir = request.app.state.config.data_dir
    app_root = _app_root(request)
    try:
        return await asyncio.to_thread(apply_local_zip, app_root, data_dir, raw)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})
