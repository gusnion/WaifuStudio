"""Rutas del sistema, cierre local y UI web (GET /).

Qué hace: sirve la plantilla principal HTML de la interfaz (templates/index.html).
Qué no hace: no procesa generación de medios ni lógica de catálogos (la salud del sistema opera vía CLI python -m app.health).
Dependencias: Jinja2Templates, app.config.APP_ROOT.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from app import __version__
from app.config import APP_ROOT
from app.first_run import first_run_report

TEMPLATES_DIR = APP_ROOT / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter()


def _build_stamp() -> tuple[str, str]:
    """Hash corto del árbol servible y fecha del archivo más reciente."""
    digest = hashlib.sha1()
    latest = 0.0
    roots = (APP_ROOT / "app", APP_ROOT / "templates", APP_ROOT / "static")
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".html", ".js", ".css", ".json"}:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            digest.update(f"{path.relative_to(APP_ROOT)}:{stat.st_mtime_ns}:{stat.st_size}".encode())
            latest = max(latest, stat.st_mtime)
    stamp = digest.hexdigest()[:10]
    when = datetime.fromtimestamp(latest, timezone.utc).isoformat(timespec="seconds") if latest else ""
    return stamp, when


BUILD_STAMP, BUILD_MTIME = _build_stamp()
STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds")


@router.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": __version__,
        "build": BUILD_STAMP,
        "build_mtime": BUILD_MTIME,
        "started_at": STARTED_AT,
        "pid": os.getpid(),
    }



def _local_launcher(request: Request) -> bool:
    server = request.scope.get("server")
    if not (request.app.state.shutdown_server and server and request.client):
        return False
    # El puerto procede del socket de Uvicorn, nunca de una cabecera reenviada.
    port = f":{server[1]}" if server[1] != 80 else ""
    return (
        request.client.host == "127.0.0.1"
        and request.headers.get("host") in (f"127.0.0.1{port}", f"localhost{port}")
        and not any(key == "forwarded" or key.startswith("x-forwarded-") for key in request.headers)
    )


@router.post("/api/shutdown")
async def shutdown(request: Request) -> JSONResponse:
    """Cierra únicamente el servidor local y sus servicios, sin tocar la nube."""
    if (
        not _local_launcher(request)
        or request.headers.getlist("origin") != ["http://" + request.headers["host"]]
        or request.headers.get("x-waifu-action") != "shutdown"
    ):
        return JSONResponse({"error": "local_only"}, status_code=403)
    state = request.app.state
    hub = getattr(state, "model_hub", None)
    # La comprobación y el bloqueo de nuevas escrituras son atómicos en este bucle.
    if (
        state.shutting_down or state.active_writes or not state.queue.is_idle()
        or (hub and any(job["status"] == "downloading" for job in hub.list_jobs()))
    ):
        return JSONResponse({"error": "busy"}, status_code=409)
    state.shutting_down = True
    accepted = False
    try:
        # El script comprueba la propiedad del proceso y la cola real de ComfyUI.
        result = await asyncio.to_thread(
            subprocess.run,
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
             str(APP_ROOT / "scripts" / "stop_engine.ps1"), "-ReportBusy"],
            capture_output=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode == 3:
            return JSONResponse({"error": "busy"}, status_code=409)
        result.check_returncode()
        # Uvicorn termina la respuesta y ejecuta el cierre normal del worker y del LLM.
        state.shutdown_server()
        accepted = True
        return JSONResponse({"ok": True}, status_code=202)
    except (OSError, subprocess.SubprocessError):
        return JSONResponse({"error": "engine_stop_failed"}, status_code=503)
    finally:
        if not accepted:
            state.shutting_down = False


@router.get("/api/skill")
async def get_skill() -> FileResponse:
    skill_file = APP_ROOT / "SKILL.md"
    if not skill_file.is_file():
        raise HTTPException(status_code=404, detail="SKILL.md no encontrado")
    return FileResponse(
        path=skill_file,
        media_type="text/markdown",
        filename="SKILL.md",
    )


@router.get("/api/first-run")
async def first_run(request: Request) -> dict:
    return first_run_report(request.app.state.config)


@router.get("/", response_class=HTMLResponse)
async def index(request: Request) -> Any:
    return templates.TemplateResponse(
        request,
        "index.html",
        {"title": "WAIFU", "build": BUILD_STAMP, "build_mtime": BUILD_MTIME,
         "can_shutdown": _local_launcher(request)},
    )
