"""Router HTTP del actualizador seguro de WaifuStudio."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import APP_ROOT
from app.updater import apply_local_zip, apply_update, check_for_update

router = APIRouter()


@router.get("/api/update/check")
async def api_update_check():
    try:
        return await asyncio.to_thread(check_for_update, app_root=APP_ROOT)
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})


@router.post("/api/update/apply")
async def api_update_apply(request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    zipball_url = str((payload or {}).get("zipball_url") or "").strip()

    if not zipball_url and not (APP_ROOT / ".git").exists():
        try:
            info = await asyncio.to_thread(check_for_update, app_root=APP_ROOT)
            zipball_url = str(info.get("zipball_url") or "")
        except RuntimeError as exc:
            return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})

    data_dir = request.app.state.config.data_dir
    try:
        return await asyncio.to_thread(apply_update, APP_ROOT, data_dir, zipball_url=zipball_url)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})


@router.post("/api/update/apply_zip")
async def api_update_apply_zip(request: Request):
    raw = await request.body()
    data_dir = request.app.state.config.data_dir
    try:
        return await asyncio.to_thread(apply_local_zip, APP_ROOT, data_dir, raw)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(exc)})
    except RuntimeError as exc:
        return JSONResponse(status_code=502, content={"ok": False, "error": str(exc)})
