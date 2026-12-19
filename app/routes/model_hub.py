"""Router HTTP del Model Hub estilo LM Studio (HuggingFace + Civitai + 1-clic, T30-04)."""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.cloud_gcp import CloudManager, extract_gpu_summary
from app.model_hub import FEATURED_LLMS, FEATURED_PACKS, ModelHub, detect_local_ram_gb, detect_local_vram_gb, evaluate_fit

router = APIRouter()


def _hub(request: Request) -> ModelHub:
    hub = getattr(request.app.state, "model_hub", None)
    if hub is None:
        cfg = request.app.state.config
        hub = ModelHub(cfg.data_dir, cfg.comfy_models_dir)
        request.app.state.model_hub = hub
    return hub


def _active_vram_gb(request: Request) -> tuple[float | None, str]:
    eng = getattr(request.app.state, "engine", None)
    summary = extract_gpu_summary(eng)
    if summary.get("online") and summary.get("gpu"):
        return float(summary["gpu"]["vram_total_gb"]), str(summary["gpu"]["name"])
    mgr = getattr(request.app.state, "cloud_manager", None) or CloudManager(request.app.state.config.data_dir)
    if mgr.config.mode in ("gcp", "runpod"):
        spec = mgr.configured_gpu_spec()
        return spec.get("vram_gb"), f'{spec["provider"].upper()} · {spec["name"]} (Standby)'
    local_vram = detect_local_vram_gb()
    return local_vram, ("GPU Local" if local_vram else "Sin GPU")


@router.get("/api/hub/config")
async def api_hub_config(request: Request) -> dict:
    return {"ok": True, **_hub(request).public_config()}


@router.put("/api/hub/config")
async def api_hub_config_put(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    res = _hub(request).save_tokens(
        hf_token=payload.get("hf_token"),
        civitai_api_key=payload.get("civitai_api_key"),
    )
    return {"ok": True, **res}


@router.get("/api/hub/featured")
async def api_hub_featured(request: Request) -> dict:
    hub = _hub(request)
    vram_gb, gpu_name = await asyncio.to_thread(_active_vram_gb, request)
    packs = [
        {
            **p,
            "installed": hub.is_pack_installed(p["files"]),
            "fit": evaluate_fit(p["size_gb"], vram_gb, min_vram_gb=p["min_vram_gb"]),
        }
        for p in FEATURED_PACKS
    ]
    return {"ok": True, "vram_gb": vram_gb, "gpu_name": gpu_name, "packs": packs}


def _llm_env_ram(request: Request, hub: ModelHub) -> tuple[float | None, str, dict[str, str]]:
    cfg = hub.load_tokens()
    tgt = cfg["llm_target"]
    if tgt == "gcp":
        mgr = getattr(request.app.state, "cloud_manager", None) or CloudManager(request.app.state.config.data_dir)
        mt = str(mgr.config.machine_type or "")
        if mt == "n1-standard-4-t4":
            vram = 16.0
        elif mt == "a2-highgpu-1g":
            vram = 40.0
        elif mt == "a2-ultragpu-1g":
            vram = 80.0
        else:
            vram = 24.0
        return vram, f"GPU Nube GCP ({vram:.0f} GB VRAM)", cfg
    if tgt == "external":
        return None, "Servidor externo", cfg
    ram_gb = detect_local_ram_gb()
    label = f"CPU Local ({ram_gb} GB RAM)" if ram_gb else "CPU Local"
    return ram_gb, label, cfg


@router.get("/api/hub/llms")
async def api_hub_llms(request: Request) -> dict:
    hub = _hub(request)
    ram_gb, env_label, cfg = await asyncio.to_thread(_llm_env_ram, request, hub)
    llms = [
        {
            **m,
            "installed": hub.is_pack_installed(m["files"]),
            "active": cfg["llm_active_model"] == m["id"],
            "fit": evaluate_fit(m["size_gb"], ram_gb, min_vram_gb=m["min_ram_gb"]),
        }
        for m in FEATURED_LLMS
    ]
    return {
        "ok": True,
        "llm_target": cfg["llm_target"],
        "llm_external_url": cfg["llm_external_url"],
        "llm_active_model": cfg["llm_active_model"],
        "ram_gb": ram_gb,
        "env_label": env_label,
        "llms": llms,
    }


@router.put("/api/hub/llm_env")
async def api_hub_llm_env(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    hub = _hub(request)
    active_id = payload.get("llm_active_model")
    try:
        res = hub.save_llm_env(
            llm_target=payload.get("llm_target"),
            llm_external_url=payload.get("llm_external_url"),
            llm_active_model=active_id,
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    if active_id:
        llm = next((m for m in FEATURED_LLMS if m["id"] == str(active_id).strip()), None)
        if llm and hub.is_pack_installed(llm["files"]):
            gguf_path = None
            mmproj_path = None
            for f in llm["files"]:
                fname = str(f.get("filename") or "")
                sub = str(f.get("subdir") or "")
                resolved = hub.resolve_installed_file(sub, fname)
                if not resolved:
                    continue
                if "mmproj" in fname.lower():
                    mmproj_path = resolved
                elif fname.lower().endswith(".gguf") and gguf_path is None:
                    gguf_path = resolved
            if gguf_path is not None:
                os.environ["WAIFU_LLM_MODEL"] = str(gguf_path)
                if mmproj_path is not None:
                    os.environ["WAIFU_LLM_MMPROJ"] = str(mmproj_path)
                else:
                    os.environ.pop("WAIFU_LLM_MMPROJ", None)
                from app.routes import prompt as prompt_routes

                prompt_routes._get_manager().reconfigure(gguf_path, mmproj_path)
    return {"ok": True, **res}


@router.get("/api/hub/search")
async def api_hub_search(
    request: Request,
    source: str = "civitai",
    q: str = "",
    type: str = "Checkpoint",
    category: str = "all",
    all_families: bool = False,
    limit: int = 12,
):
    hub = _hub(request)
    if source == "llm":
        ram_gb, env_label, _cfg = await asyncio.to_thread(_llm_env_ram, request, hub)
        try:
            items = await asyncio.to_thread(hub.search_llm_gguf, q, limit=limit, ram_gb=ram_gb)
        except Exception as exc:
            return JSONResponse(status_code=502, content={"error": str(exc)})
        return {"ok": True, "source": "llm", "vram_gb": ram_gb, "gpu_name": env_label, "items": items}

    vram_gb, gpu_name = await asyncio.to_thread(_active_vram_gb, request)
    try:
        if source == "huggingface":
            items = await asyncio.to_thread(hub.search_huggingface, q, category=category, limit=limit, vram_gb=vram_gb)
        else:
            items = await asyncio.to_thread(
                hub.search_civitai,
                q,
                model_type=type,
                limit=limit,
                all_families=all_families,
                vram_gb=vram_gb,
            )
    except Exception as exc:
        return JSONResponse(status_code=502, content={"error": str(exc)})
    for it in items:
        fname = str(it.get("filename") or "")
        sub = str(it.get("subdir") or "")
        it["installed"] = hub.is_file_installed(sub, fname) if (fname and sub) else False
    return {"ok": True, "source": source, "vram_gb": vram_gb, "gpu_name": gpu_name, "items": items}


@router.post("/api/hub/install")
async def api_hub_install(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    pack_id = str(payload.get("pack_id") or "").strip()
    raw_files = payload.get("files")
    if raw_files is not None and not isinstance(raw_files, list):
        return JSONResponse(status_code=400, content={"error": "files debe ser una lista"})
    files = raw_files if isinstance(raw_files, list) else []
    if any(not isinstance(it, dict) for it in files):
        return JSONResponse(status_code=400, content={"error": "Cada elemento de files debe ser un objeto JSON"})
    label = str(payload.get("label") or pack_id or "Modelo").strip()
    target = str(payload.get("target") or "auto").strip().lower()

    if pack_id and not files:
        pack = next((p for p in FEATURED_PACKS if p["id"] == pack_id), None) or next(
            (m for m in FEATURED_LLMS if m["id"] == pack_id), None
        )
        if not pack:
            return JSONResponse(status_code=404, content={"error": f"Pack no encontrado: {pack_id}"})
        files = pack["files"]
        label = pack["name"]

    eng = getattr(request.app.state, "engine", None)
    mgr = getattr(request.app.state, "cloud_manager", None) or CloudManager(request.app.state.config.data_dir)
    if target == "auto":
        target = "gcp" if (getattr(eng, "is_remote", False) and mgr.config.mode == "gcp") else "local"

    gcp_cfg = None
    if target == "gcp":
        gcp_cfg = {
            "project_id": mgr.config.project_id,
            "zone": mgr.config.zone,
            "instance_name": mgr.config.instance_name,
        }
    try:
        job = _hub(request).start_install(files=files, target=target, gcp_cfg=gcp_cfg, label=label)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return {"ok": True, "job": job}


@router.get("/api/hub/jobs")
async def api_hub_jobs(request: Request) -> dict:
    return {"ok": True, "jobs": _hub(request).list_jobs()}


@router.get("/api/hub/installed")
async def api_hub_installed(request: Request, category: str = "") -> dict:
    hub = _hub(request)
    all_items = await asyncio.to_thread(hub.list_installed_models)
    counts: dict[str, int] = {
        "imagen": 0,
        "editor": 0,
        "video": 0,
        "llm": 0,
        "dependencias": 0,
        "upscale": 0,
        "otros": 0,
    }
    for it in all_items:
        cat = str(it.get("category") or "otros")
        counts[cat] = counts.get(cat, 0) + 1
    cat_filter = str(category or "").strip().lower()
    if cat_filter and cat_filter != "all":
        if cat_filter == "otros":
            filtered = [it for it in all_items if it.get("category") in ("otros", "upscale")]
        else:
            filtered = [it for it in all_items if it.get("category") == cat_filter]
    else:
        filtered = all_items
    return {"ok": True, "total": len(all_items), "counts": counts, "items": filtered}


@router.post("/api/hub/delete")
async def api_hub_delete(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "JSON invalido"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Se esperaba objeto JSON"})
    pack_id = str(payload.get("pack_id") or "").strip()
    files = payload.get("files") or []
    if pack_id and not files:
        pack = next((p for p in FEATURED_PACKS if p["id"] == pack_id), None) or next(
            (m for m in FEATURED_LLMS if m["id"] == pack_id), None
        )
        if not pack:
            return JSONResponse(status_code=404, content={"error": f"Pack no encontrado: {pack_id}"})
        files = pack["files"]
    if not isinstance(files, list) or not files or any(not isinstance(it, dict) for it in files):
        return JSONResponse(status_code=400, content={"error": "Indica pack_id o files"})
    try:
        res = _hub(request).delete_files(files)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return res
