"""Router HTTP para control de GPU Local / Google Cloud / Remoto Generico (T-04)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.cloud_gcp import CloudManager, extract_gpu_summary
from app.cloud_runpod import (
    DEFAULT_RUNPOD_GPU,
    RUNPOD_REFERRAL_URL,
    VAST_REFERRAL_URL,
    RunPodClient,
    runpod_proxy_url,
)
from app.config import APP_ROOT, DEFAULT_COMFY_URL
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
        "configured_gpu": mgr.configured_gpu_spec(),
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
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    mode = str(payload.get("mode") or "local").strip().lower()
    try:
        res = mgr.apply_mode(
            mode,
            eng,
            local_url,
            remote_url=payload.get("remote_url"),
            remote_auth=payload.get("remote_auth"),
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


@router.post("/api/cloud/ensure_ready")
async def api_cloud_ensure_ready(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    try:
        idle_min = max(1, int(payload.get("auto_wake_idle_min") or 5))
    except (TypeError, ValueError):
        idle_min = 5

    if mgr.config.mode == "runpod":
        gpu_info = await asyncio.to_thread(extract_gpu_summary, eng)
        if gpu_info.get("online"):
            return {"ok": True, "woke": False, "idle_min": mgr.config.idle_shutdown_min}
        api_key = str(mgr.config.runpod_api_key or "").strip()
        if not api_key:
            return JSONResponse(status_code=503, content={"error": "Configura tu RunPod API Key primero"})
        pod_id = str(mgr.config.runpod_pod_id or "").strip()
        gpu_type = str(mgr.config.runpod_gpu_type or DEFAULT_RUNPOD_GPU).strip()
        try:
            client = RunPodClient(api_key)
            if pod_id:
                res = await asyncio.to_thread(client.start_pod, pod_id)
            else:
                res = await asyncio.to_thread(client.create_pod, gpu_type=gpu_type)
                pod_id = res["pod_id"]
                mgr.save({"runpod_pod_id": pod_id})
            proxy = res.get("proxy_url") or runpod_proxy_url(pod_id)
            if eng is not None and hasattr(eng, "reconfigure"):
                eng.reconfigure(proxy, is_remote=True)
            for _ in range(22):
                info = await asyncio.to_thread(extract_gpu_summary, eng)
                if info.get("online"):
                    return {
                        "ok": True,
                        "woke": True,
                        "idle_min": idle_min,
                        "message": f"Pod RunPod activado automáticamente (auto-apagado de seguridad en {idle_min} min)",
                    }
                await asyncio.sleep(2.0)
            return JSONResponse(status_code=503, content={"error": "El Pod RunPod arrancó, pero ComfyUI aún no responde tras esperar."})
        except Exception as exc:
            return JSONResponse(status_code=503, content={"error": str(exc)})

    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    try:
        return await asyncio.to_thread(
            mgr.ensure_engine_ready,
            eng,
            auto_wake_idle_min=idle_min,
            app_root=APP_ROOT,
            local_url=local_url,
        )
    except (RuntimeError, ValueError) as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.post("/api/cloud/local/start")
async def api_cloud_local_start(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    try:
        return await asyncio.to_thread(mgr.start_local_engine, APP_ROOT, eng, local_url)
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.post("/api/cloud/local/stop")
async def api_cloud_local_stop(request: Request):
    mgr = _manager(request)
    try:
        return await asyncio.to_thread(mgr.stop_local_engine, APP_ROOT)
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.post("/api/cloud/stop")
async def api_cloud_stop(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    return await asyncio.to_thread(mgr.stop_vm_and_tunnel, eng, local_url)


@router.get("/api/cloud/referrals")
async def api_cloud_referrals() -> dict:
    return {
        "ok": True,
        "providers": {
            "gcp": {
                "name": "Google Cloud (NVIDIA L4 24 GB)",
                "signup_url": "https://console.cloud.google.com/",
                "referral": False,
                "note": "Ideal si tienes creditos de Google Cloud / Google AI Ultra.",
            },
            "runpod": {
                "name": "RunPod (RTX 4090 / L40S 24-48 GB)",
                "signup_url": RUNPOD_REFERRAL_URL,
                "referral": True,
                "note": "Enlace de apoyo: te da bono de $5-$500 al cargar $10 y te cuesta exactamente lo mismo.",
            },
            "vast": {
                "name": "Vast.ai (Marketplace GPU economico)",
                "signup_url": VAST_REFERRAL_URL,
                "referral": True,
                "note": "Enlace de apoyo: te cuesta exactamente lo mismo y ayuda a mantener WaifuStudio gratis.",
            },
        },
    }


@router.get("/api/cloud/gcp/quota")
async def api_cloud_gcp_quota(request: Request):
    mgr = _manager(request)
    return await asyncio.to_thread(mgr.check_quota)


@router.post("/api/cloud/gcp/create")
async def api_cloud_gcp_create(request: Request):
    mgr = _manager(request)
    try:
        return await asyncio.to_thread(mgr.create_vm_auto_zone, APP_ROOT / "cloud" / "gcp")
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})


@router.post("/api/cloud/runpod/validate")
async def api_cloud_runpod_validate(request: Request):
    mgr = _manager(request)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    api_key = str(payload.get("api_key") or mgr.config.runpod_api_key or "").strip()
    if not api_key:
        return JSONResponse(status_code=400, content={"error": "Ingresa tu RunPod API Key"})
    try:
        client = RunPodClient(api_key)
        res = await asyncio.to_thread(client.validate)
    except Exception as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    if payload.get("save", True):
        mgr.save({"runpod_api_key": api_key})
    return res


@router.post("/api/cloud/runpod/start")
async def api_cloud_runpod_start(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    api_key = str(payload.get("api_key") or mgr.config.runpod_api_key or "").strip()
    pod_id = str(payload.get("pod_id") or mgr.config.runpod_pod_id or "").strip()
    gpu_type = str(payload.get("gpu_type") or mgr.config.runpod_gpu_type or DEFAULT_RUNPOD_GPU).strip()
    create_if_missing = bool(payload.get("create_if_missing", False))
    if not api_key:
        return JSONResponse(status_code=400, content={"error": "Configura tu RunPod API Key primero"})
    try:
        client = RunPodClient(api_key)
        if pod_id:
            res = await asyncio.to_thread(client.start_pod, pod_id)
        elif create_if_missing:
            res = await asyncio.to_thread(client.create_pod, gpu_type=gpu_type)
            pod_id = res["pod_id"]
        else:
            return JSONResponse(status_code=400, content={"error": "Selecciona un Pod existente o activa crear nuevo Pod"})
    except Exception as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})
    proxy = res.get("proxy_url") or runpod_proxy_url(pod_id)
    mgr.save({"mode": "runpod", "runpod_api_key": api_key, "runpod_pod_id": pod_id, "runpod_gpu_type": gpu_type})
    if eng is not None and hasattr(eng, "reconfigure"):
        eng.reconfigure(proxy, is_remote=True)
    return {"ok": True, "mode": "runpod", "pod_id": pod_id, "comfy_url": proxy}


@router.post("/api/cloud/runpod/stop")
async def api_cloud_runpod_stop(request: Request):
    mgr = _manager(request)
    eng = getattr(request.app.state, "engine", None)
    local_url = str(getattr(request.app.state.config, "comfy_url", DEFAULT_COMFY_URL))
    api_key = mgr.config.runpod_api_key
    pod_id = mgr.config.runpod_pod_id
    if not api_key or not pod_id:
        return JSONResponse(status_code=400, content={"error": "No hay Pod RunPod configurado"})
    try:
        client = RunPodClient(api_key)
        await asyncio.to_thread(client.stop_pod, pod_id)
    except Exception as exc:
        return JSONResponse(status_code=503, content={"error": str(exc)})
    if eng is not None and hasattr(eng, "reconfigure"):
        eng.reconfigure(local_url, is_remote=False)
    return {"ok": True, "mode": mgr.config.mode, "pod_stopped": True, "comfy_url": local_url}


@router.post("/api/cloud/wizard/complete")
async def api_cloud_wizard_complete(request: Request):
    mgr = _manager(request)
    mgr.save({"wizard_completed": True})
    return {"ok": True, "wizard_completed": True}


@router.post("/api/cloud/probe")
async def api_cloud_probe(request: Request):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    url = str(payload.get("url") or "").strip()
    auth = str(payload.get("auth") or "").strip()
    if url:
        if not url.startswith(("http://", "https://")):
            return JSONResponse(status_code=400, content={"error": "URL invalida"})
        probe_eng = ComfyEngine(request.app.state.config, timeout_s=8.0)
        probe_eng.reconfigure(url, is_remote=True, auth_header=auth)
        return extract_gpu_summary(probe_eng)
    eng = getattr(request.app.state, "engine", None)
    return extract_gpu_summary(eng)
