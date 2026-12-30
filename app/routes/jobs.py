"""Rutas de jobs y estado de ejecución (/api/jobs).

Qué hace: consulta progreso y gestiona pausa, reanudación y cancelación.
Qué no hace: no crea nuevos trabajos ni orquesta flujos de inferencia.
Dependencias: app.jobs.JobQueue, app.store.Store y el registro en memoria _JOBS.
"""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.config import EngineConfig
from app.engine import EngineError

PROGRESS_KEYS = ("step", "total", "percent", "node", "state")
MEDIA_URL = "/media/{gen_id}/{name}"
_TERMINAL = ("done", "error", "cancelled")

_JOBS: dict[int, dict] = {}


def _progress_ws_url(config: EngineConfig) -> str:
    """Deriva la URL WS del engine desde `comfy_url` (http->ws, +/ws)."""
    base = str(config.comfy_url).rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://") :]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://") :]
    return f"{base}/ws"


def _empty_progress() -> dict:
    """Payload de progreso sin tracker: todas las claves a null."""
    return {key: None for key in PROGRESS_KEYS}


router = APIRouter()


def _progress(job: dict, record: dict) -> dict:
    tracker = record.get("tracker")
    snapshot = job.get("progress")
    if tracker is not None and not (job.get("chunks_total") and isinstance(snapshot, dict)):
        snapshot = tracker.snapshot()
        progress = {key: snapshot.get(key) for key in PROGRESS_KEYS}
        progress["percent"] = tracker.percent()
    elif isinstance(snapshot, dict):
        progress = {key: snapshot.get(key) for key in PROGRESS_KEYS}
    else:
        return _empty_progress()
    if "preview_seq" in snapshot:
        progress["preview_seq"] = snapshot["preview_seq"]
    return progress


def _summary(job_id: str, job: dict, status: str) -> dict:
    """La cola indica quién ocupa el worker, incluso durante una pausa del motor."""
    record = _JOBS.get(job.get("gen_id")) or {}
    kind = job.get("kind") or record.get("kind") or "image"
    result = record.get("status")
    if result == "cancelled" or (result in _TERMINAL and status not in _TERMINAL):
        status = result
    if status == "done" and job.get("error"):
        status = "error"
    active = status == "running"
    progress = _progress(job, record)
    elapsed = None
    can_pause = kind == "video" and status == "queued"
    if kind == "video" and active:
        engine = record.get("engine")
        seconds = getattr(engine, "video_elapsed_seconds", None)
        if isinstance(seconds, (float, int)) and seconds >= 0:
            elapsed = int(seconds)
        video = getattr(engine, "video_state", None) or {}
        if video.get("state") in ("running", "pausing", "paused"):
            status = video["state"]
            can_pause = status == "running"
            for key in ("passes", "block", "blocks"):
                if key in video:
                    progress[key] = video[key]
    return {
        "job_id": job_id,
        "gen_id": job.get("gen_id"),
        "kind": kind,
        "status": status,
        "progress": progress,
        "elapsed_seconds": elapsed,
        "is_active": active,
        "can_pause": can_pause,
        "can_resume": kind == "video" and status in ("pausing", "paused"),
        "can_cancel": kind != "train" and status not in _TERMINAL,
    }


def active_job_summaries(request: Request) -> list[dict]:
    """Una instantánea en memoria para la cola y la galería, sin consultar el motor."""
    queue = request.app.state.queue
    jobs = request.app.state.jobs
    if hasattr(queue, "active_jobs"):
        statuses = queue.active_jobs()
    else:
        statuses = {}
        for jid in list(jobs):
            try:
                statuses[jid] = queue.status(jid)
            except EngineError:
                continue
    items = []
    active_states = ("queued", "running", "pausing", "paused")
    for jid, status in statuses.items():
        if jid in jobs and status in active_states:
            item = _summary(jid, jobs[jid], status)
            if item["status"] in active_states:
                items.append(item)
    return items


@router.get("/api/jobs")
def api_jobs_list(request: Request) -> Any:
    items = active_job_summaries(request)
    counts = {"queued": 0, "running": 0, "pausing": 0, "paused": 0}
    for item in items:
        counts[item["status"]] += 1
    return {"items": items, **counts}


@router.get("/api/jobs/{job_id}")
def api_job(job_id: str, request: Request) -> Any:
    queue = request.app.state.queue
    try:
        status = queue.status(job_id)
    except EngineError:
        return JSONResponse(status_code=404, content={"error": "job desconocido"})
    job = request.app.state.jobs.get(job_id) or {}
    summary = _summary(job_id, job, status)
    gen_id = job.get("gen_id")
    outputs = [
        {"name": name, "url": MEDIA_URL.format(gen_id=gen_id, name=name)}
        for name in (job.get("outputs") or [])
    ]
    return {
        **summary,
        "outputs": outputs,
        "error": job.get("error"),
        "params": job.get("params") or {},
        "prompt": job.get("prompt"),
        "negative": job.get("negative"),
    }


@router.get("/api/jobs/{job_id}/preview")
async def api_job_preview(job_id: str, request: Request) -> Any:
    job = (getattr(request.app.state, "jobs", None) or {}).get(job_id)
    if not job:
        return Response(status_code=204)
    record = _JOBS.get(job.get("gen_id"))
    tracker = record.get("tracker") if record else None
    if tracker is None or not hasattr(tracker, "snapshot_preview"):
        return Response(status_code=204)
    snap = tracker.snapshot_preview()
    if snap is None:
        return Response(status_code=204)
    raw, mime, _seq = snap
    return Response(content=raw, media_type=mime, headers={"Cache-Control": "no-store"})


def _conflict(message: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"error": message})


def _set_pause(job_id: str, request: Request, paused: bool) -> Any:
    queue = request.app.state.queue
    job = request.app.state.jobs.get(job_id) or {}
    record = _JOBS.get(job.get("gen_id"), {})
    with record.setdefault("lock", threading.RLock()):
        try:
            status = queue.status(job_id)
        except EngineError:
            return JSONResponse(status_code=404, content={"error": "job desconocido"})
        item = _summary(job_id, job, status)
        if not item["can_pause" if paused else "can_resume"]:
            return _conflict("No se puede cambiar la pausa de este trabajo")
        if item["is_active"]:
            try:
                state = record["engine"].set_video_pause(paused)
            except EngineError as exc:
                return _conflict(str(exc))
            return {"status": state["state"]}
        # Si ya arrancó, esta orden para la cola no debe pausar una ejecución.
        change = getattr(queue, "pause" if paused else "resume", None)
        if change is None or not change(job_id):
            return _conflict("El estado del trabajo ha cambiado")
        return {"status": "paused" if paused else "queued"}


@router.post("/api/jobs/{job_id}/pause")
def api_job_pause(job_id: str, request: Request) -> Any:
    return _set_pause(job_id, request, True)


@router.post("/api/jobs/{job_id}/resume")
def api_job_resume(job_id: str, request: Request) -> Any:
    return _set_pause(job_id, request, False)


@router.post("/api/jobs/{job_id}/cancel")
def api_job_cancel(job_id: str, request: Request) -> Any:
    """Serializa la cancelación con el cierre del vídeo, sin bloquear otros trabajos."""
    queue = request.app.state.queue
    job = request.app.state.jobs.get(job_id) or {}
    gen_id = job.get("gen_id")
    record = _JOBS.get(gen_id, {})
    store = request.app.state.store
    with record.setdefault("lock", threading.RLock()):
        try:
            status = queue.status(job_id)
        except EngineError:
            return JSONResponse(status_code=404, content={"error": "job desconocido"})
        row = (store.get(gen_id) or {}) if gen_id is not None else {}
        kinds = (job.get("kind"), record.get("kind"), row.get("kind"))
        if "train" in kinds:
            return _conflict("cancelar train: pendiente (M9-F)")
        if (
            status not in ("queued", "paused", "running")
            or record.get("status") in _TERMINAL
            or row.get("status") in _TERMINAL
        ):
            return _conflict("job no cancelable")
        engine = record.get("engine")
        prompt_id = record.get("prompt_id")
        running = status == "running"
        if running and engine is not None and prompt_id:
            try:
                if hasattr(engine, "cancel_prompt"):
                    if not engine.cancel_prompt(prompt_id):
                        return _conflict("El trabajo ya ha finalizado")
                else:
                    engine.interrupt()
            except EngineError as exc:
                return JSONResponse(status_code=502, content={"error": str(exc)})
        if hasattr(queue, "cancel") and not queue.cancel(job_id, running=running):
            return _conflict("El estado del trabajo ha cambiado")
        if not running and engine is not None and prompt_id:
            # Compatibilidad con motores que ya habían enviado el prompt pendiente.
            try:
                engine.delete_queued(prompt_id)
            except Exception:
                pass
        record["status"] = "cancelled"
        tracker = record.get("tracker")
        if tracker is not None:
            tracker.is_cancelled = True
        if gen_id is not None:
            store.update(gen_id, status="cancelled")
    return {"status": "cancelled"}
