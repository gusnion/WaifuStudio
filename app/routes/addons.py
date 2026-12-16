"""Rutas HTTP del gestor de addons."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.addons import (
    addons_root,
    import_addon,
    import_catalog,
    list_addons,
    list_video_engines,
    remove_addon,
    set_addon_enabled,
)
from app.engine import EngineError
from app.packs import delete_pack, import_pack_zip, list_packs

router = APIRouter()


@router.get("/api/addons")
async def api_addons(request: Request) -> dict:
    cfg = request.app.state.config
    items = list_addons(cfg.data_dir, cfg.comfy_models_dir)
    return {
        "items": items,
        "paths": {
            "models_dir": str(cfg.comfy_models_dir),
            "addons_dir": str(addons_root(cfg.data_dir)),
        },
    }


@router.post("/api/addons/import")
async def api_addon_import(request: Request) -> Any:
    raw = await request.body()
    try:
        addon = import_addon(request.app.state.config.data_dir, raw)
    except EngineError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return {"ok": True, "addon": addon}


@router.post("/api/addons/catalog")
async def api_addon_catalog(request: Request) -> Any:
    try:
        payload = await request.json()
        return import_catalog(request.app.state.config.data_dir, payload)
    except EngineError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})


@router.post("/api/addons/{addon_id}/enable")
async def api_addon_enable(request: Request, addon_id: str) -> Any:
    try:
        return set_addon_enabled(request.app.state.config.data_dir, addon_id, True)
    except EngineError as exc:
        return JSONResponse(status_code=409, content={"error": str(exc)})


@router.post("/api/addons/{addon_id}/disable")
async def api_addon_disable(request: Request, addon_id: str) -> Any:
    try:
        return set_addon_enabled(request.app.state.config.data_dir, addon_id, False)
    except EngineError as exc:
        return JSONResponse(status_code=409, content={"error": str(exc)})


@router.post("/api/addons/{addon_id}/rollback")
async def api_addon_rollback(request: Request, addon_id: str) -> Any:
    try:
        return set_addon_enabled(request.app.state.config.data_dir, addon_id, False)
    except EngineError as exc:
        return JSONResponse(status_code=409, content={"error": str(exc)})


@router.get("/api/addons/{addon_id}")
async def api_addon(request: Request, addon_id: str) -> Any:
    items = list_addons(request.app.state.config.data_dir)
    found = next((item for item in items if item.get("id") == addon_id), None)
    if found is None:
        return JSONResponse(status_code=404, content={"error": "addon no instalado"})
    return found


@router.delete("/api/addons/{addon_id}")
async def api_addon_delete(request: Request, addon_id: str) -> Any:
    try:
        return remove_addon(request.app.state.config.data_dir, addon_id)
    except EngineError as exc:
        return JSONResponse(status_code=404, content={"error": str(exc)})


@router.get("/api/video/engines")
async def api_video_engines(request: Request) -> dict:
    return {"engines": list_video_engines(request.app.state.config.data_dir)}


@router.get("/api/packs")
async def api_packs(request: Request) -> dict:
    return {"ok": True, "packs": list_packs(request.app.state.config.data_dir)}


@router.post("/api/packs/import")
async def api_packs_import(request: Request):
    raw = await request.body()
    pack = import_pack_zip(request.app.state.config.data_dir, raw)
    return {"ok": True, "pack": pack}


@router.delete("/api/packs/{pack_id}")
async def api_packs_delete(request: Request, pack_id: str):
    deleted = delete_pack(request.app.state.config.data_dir, pack_id)
    if not deleted:
        return JSONResponse(status_code=404, content={"error": "pack no encontrado"})
    return {"ok": True, "deleted": True, "id": pack_id}

