"""Router HTTP para control de GPU Local / Google Cloud / Remoto Generico (T-04)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.cloud_gcp import CloudManager, extract_gpu_summary
from app.config import DEFAULT_COMFY_URL
from app.engine import ComfyEngine

router = APIRouter()


def _manager(request: Request) -> CloudManager:
    mgr = getattr(request.app.state, "cloud_manager", None)
    if mgr is None:
        cfg = request.app.state.config
        mgr = CloudManager(cfg.data_dir)
        request.app.state.cloud_manager = mgr
    return mgr


@router.get("/api/cloud/status")
async def api_cloud_status(request: Request, check_vm: bool = False) -> dict:
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    gpu_info = await asyncio.to_thread(extract_gpu_summary, eng)
    if check_vm:
        vm_info, gcp_account = await asyncio.gather(
            asyncio.to_thread(mgr.vm_status),
            asyncio.to_thread(mgr.active_account),
        )
    else:
        vm_info = {"vm_state": "UNKNOWN", "gcloud_installed": bool(mgr.gcloud_path())}
        gcp_account = ""
    return {
        "ok": True,
        "config": mgr.config.to_public_dict(),
        "is_remote": bool(getattr(eng, "is_remote", False)),
        "active_url": str(getattr(eng, "base_url", DEFAULT_COMFY_URL)),
        "tunnel_active": mgr.tunnel_alive(),
        "vm": vm_info,
        "gcp_account": gcp_account,
        "engine": gpu_info,
        "session": mgr.session_metrics(),
    }


@router.post("/api/cloud/gcp/auth")
async def api_cloud_gcp_auth(request: Request):
    mgr = _manager(request)
    try:
        return mgr.launch_auth_login()
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.put("/api/cloud/config")
async def api_cloud_config(request: Request):
    mgr = _manager(request)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    try:
        cfg = mgr.save(payload)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return {"ok": True, "config": cfg.to_public_dict()}


@router.post("/api/cloud/mode")
async def api_cloud_mode(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    mode = str((payload or {}).get("mode") or "local").strip().lower()
    try:
        res = mgr.apply_mode(
            mode,
            eng,
            local_url,
            remote_url=(payload or {}).get("remote_url"),
            remote_auth=(payload or {}).get("remote_auth"),
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return res


@router.post("/api/cloud/start")
async def api_cloud_start(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    try:
        return await asyncio.to_thread(mgr.start_vm_and_tunnel, eng)
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.post("/api/cloud/stop")
async def api_cloud_stop(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    return await asyncio.to_thread(mgr.stop_vm_and_tunnel, eng, local_url)


@router.post("/api/cloud/probe")
async def api_cloud_probe(request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    url = str((payload or {}).get("url") or "").strip()
    auth = str((payload or {}).get("auth") or "").strip()
    if url:
        if not url.startswith(("http://", "https://")):
            return JSONResponse(status_code=400, content={"error": "URL invalida"})
        probe_eng = ComfyEngine(request.app.state.config, timeout_s=8.0)
        probe_eng.reconfigure(url, is_remote=True, auth_header=auth)
        return extract_gpu_summary(probe_eng)
    eng = getattr(request.app.state, "engine", None)
    return extract_gpu_summary(eng)
