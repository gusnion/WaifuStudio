"""Rutas de escalado e interpolación de vídeo (/api/upscale/models, /api/upscale).

Qué hace: gestiona modelos de escalado, interpolación RIFE y encolado de jobs de upscale.
Qué no hace: no genera fotogramas base ni gestiona checkpoints de difusión.
Dependencias: app.upscale, app.routes.image y el registro de jobs.
"""

from __future__ import annotations

import base64
import binascii
import io
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from PIL import Image

from app.engine import EngineError
from app.routes.image import _decode_image_b64, _write_input_png
from app.routes.jobs import _JOBS
from app.upscale import (
    clamp_or_validate_upscale_dimensions,
    evaluate_upscale_risk,
    fps_ckpt,
    fps_multiplier,
    frame_interpolation,
    get_upscaler,
    list_upscalers,
    list_upscalers_with_availability,
    parse_denoise,
    parse_fps,
    parse_passes,
    parse_sharpen,
    parse_sharpen_method,
    parse_upscale_mode,
    resolve_upscale_model_file,
    validate_video_upscale_dimensions,
)

router = APIRouter()
MAX_LOCAL_VIDEO_BYTES = 1024 * 1024 * 1024
LOCAL_VIDEO_EXTENSIONS = (".mp4", ".webm")


def _image_dimensions(source: Path | bytes) -> tuple[int, int] | None:
    try:
        if isinstance(source, (bytes, bytearray)):
            with Image.open(io.BytesIO(source)) as img:
                return img.size
        with Image.open(Path(source)) as img:
            return img.size
    except Exception:
        return None


def _parse_output_scale(payload: dict, native: int) -> int:
    raw = payload.get("output_scale")
    if raw is None:
        return int(native)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise EngineError("output_scale invalido")
    if value not in (2, 4):
        raise EngineError("output_scale debe ser 2 o 4")
    return value


def _risk_guard(
    payload: dict,
    *,
    width: int,
    height: int,
    scale: int,
    passes: int,
    mode: str,
) -> JSONResponse | None:
    risk = evaluate_upscale_risk(
        width, height, scale=scale, passes=passes, mode=mode
    )
    if risk["risk"] == "blocked" and payload.get("confirm_risk") is not True:
        return JSONResponse(
            status_code=409,
            content={
                "error": (
                    f"Ampliación bloqueada: {risk['output']['megapixels']} MP "
                    f"con {mode} en {risk['vram_gb']} GB de VRAM"
                ),
                "risk": risk,
            },
        )
    return None


def _decode_video_b64(raw: Any, filename: Any) -> tuple[bytes, str, str]:
    """Decodifica un video local base64 y valida nombre/extension/tamano."""
    if not isinstance(raw, str) or not raw.strip():
        raise EngineError("video_b64 invalido o vacio")
    text = raw.strip()
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1]
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise EngineError(f"video_b64 invalido: {exc}") from exc
    if not data:
        raise EngineError("video_b64 vacio")
    if len(data) > MAX_LOCAL_VIDEO_BYTES:
        raise EngineError(
            f"El video local supera {MAX_LOCAL_VIDEO_BYTES // (1024**3)} GB; "
            "recorta el clip antes de subirlo."
        )
    name = Path(str(filename or "local.mp4")).name
    ext = Path(name).suffix.lower()
    if ext not in LOCAL_VIDEO_EXTENSIONS:
        raise EngineError("extension de video local no permitida; usar .mp4 o .webm")
    return data, name, ext


@router.get("/api/upscale/models")
async def api_upscale_models(request: Request) -> dict:
    """Catalogo de upscalers (M10-2d U1/U2/U3): id/label/file/scale/note/available,
    kinds y la seccion ``frame_interpolation`` (ckpts RIFE + multipliers)."""
    cfg = getattr(request.app.state, "config", None)
    items = list_upscalers_with_availability(cfg)
    return {
        "items": items,
        "models": items,
        "kinds": ["image", "video", "fps"],
        "frame_interpolation": frame_interpolation(),
    }


@router.post("/api/upscale/plan")
async def api_upscale_plan(request: Request, payload: dict = Body(...)) -> Any:
    """Devuelve el plan de tramos de un video sin encolar el job."""
    cfg = request.app.state.config
    st = request.app.state.store
    source_kind = payload.get("kind") or "video"
    if source_kind not in ("video", "fps"):
        raise EngineError("plan solo aplica a kind=video|fps")
    source_gen = payload.get("source_gen")
    if isinstance(source_gen, bool) or not isinstance(source_gen, int):
        raise EngineError("source_gen requerido (entero)")
    row = st.get(source_gen)
    if row is None:
        return JSONResponse(status_code=404, content={"error": "generacion origen desconocida"})
    if row.get("kind") != "video":
        raise EngineError("origen invalido; se requiere una generacion de video")
    file_name = str(payload.get("file") or "").strip()
    if not file_name:
        for output in row.get("outputs") or []:
            candidate = output.get("name") if isinstance(output, dict) else output
            if isinstance(candidate, str) and candidate.strip():
                file_name = candidate.strip()
                break
    gallery_root = (cfg.data_dir / "gallery" / str(source_gen)).resolve()
    source = (gallery_root / file_name).resolve()
    if not source.is_relative_to(gallery_root):
        return JSONResponse(status_code=403, content={"error": "ruta fuera de la galeria"})
    if source.suffix.lower() not in LOCAL_VIDEO_EXTENSIONS or not source.is_file():
        return JSONResponse(status_code=404, content={"error": "archivo de origen no encontrado"})

    if source_kind == "fps":
        scale = 2
        model_file = None
        rife_multiplier = fps_multiplier(payload.get("multiplier") or 2)
    else:
        entry = get_upscaler(payload.get("model"))
        scale = entry["scale"]
        model_file = resolve_upscale_model_file(entry["file"], cfg)
        rife_multiplier = 2 if payload.get("rife_model") else 1
    plan = validate_video_upscale_dimensions(
        source,
        scale=scale,
        model_file=model_file,
        rife_multiplier=rife_multiplier,
    )
    return {"ok": True, **plan}


@router.post("/api/upscale/preflight")
async def api_upscale_preflight(payload: dict = Body(...)) -> Any:
    """Calcula dimensiones y riesgo antes de encolar una ampliacion."""
    try:
        width = int(payload.get("width"))
        height = int(payload.get("height"))
        scale = int(payload.get("scale") or 2)
        passes = parse_passes(payload.get("passes"))
        mode = parse_upscale_mode(payload.get("upscale_mode"))
    except (TypeError, ValueError, EngineError) as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    if width <= 0 or height <= 0:
        return JSONResponse(status_code=400, content={"error": "dimensiones invalidas"})
    output_scale = payload.get("output_scale")
    if output_scale is not None:
        try:
            output_scale = int(output_scale)
        except (TypeError, ValueError):
            return JSONResponse(status_code=400, content={"error": "output_scale invalido"})
        if output_scale not in (2, 4):
            return JSONResponse(status_code=400, content={"error": "output_scale debe ser 2 o 4"})
    return evaluate_upscale_risk(
        width,
        height,
        scale=scale,
        passes=passes,
        mode=mode,
        vram_gb=payload.get("vram_gb"),
        output_scale=output_scale,
    )


@router.post("/api/upscale")
async def api_upscale(request: Request, payload: dict = Body(...)) -> Any:
    """Encola el escalado de una generacion de imagen (U1), de video (U2)
    o la interpolacion de fotogramas de un video (U3).

    Body: ``{source_gen, model, file?, kind?, passes?, sharpen?}`` con
    ``kind`` ``"image"`` (default) o ``"video"``. Para ``kind="image"`` se
    admite ``image_b64`` (data URI/base64 de un archivo local; exclusivo
    con ``source_gen``), ``passes`` 1|2 (default 1: ×2; 2: ×4 con dos
    ampliaciones encadenadas) y ``sharpen`` 0|1|2 (default 0: sin mejora
    de detalle; 1 suave y 2 fuerte con el nodo core ``ImageSharpen`` tras
    la ultima ampliacion). Para ``kind="fps"`` el body es
    ``{source_gen, ckpt?, multiplier, file?, fps_in?}``: valida que el
    origen sea un video, que ``ckpt`` este en la seccion
    ``frame_interpolation`` del catalogo y que ``multiplier`` sea 2|4.
    Copia el origen (o la imagen subida) a ``ComfyUI/input`` y encola un
    job ``kind="upscale"`` que produce una generacion nueva: imagen
    (``kind="image"``, ``params.task="upscale"``), video con audio del
    origen (``kind="video"``, ``params.task="upscale_video"``) o video
    interpolado (``kind="video"``, ``params.task="rife"``).
    """
    cfg = request.app.state.config
    st = request.app.state.store
    queue = request.app.state.queue

    source_kind = payload.get("kind")
    if source_kind is None:
        source_kind = "image"
    if source_kind == "image":
        label = "imagen"
        extensions = (".png", ".jpg", ".jpeg", ".webp")
    elif source_kind in ("video", "fps"):
        label = "video"
        extensions = (".mp4", ".webm")
    else:
        raise EngineError("kind invalido; usar image|video|fps")
    image_b64 = payload.get("image_b64")
    if image_b64 is not None and source_kind != "image":
        raise EngineError("image_b64 solo aplica a kind=image")
    raw_passes = payload.get("passes")
    if source_kind == "image":
        passes = parse_passes(raw_passes)
    elif raw_passes is not None and not (
        isinstance(raw_passes, int)
        and not isinstance(raw_passes, bool)
        and raw_passes == 1
    ):
        raise EngineError("passes solo aplica a imagen")
    raw_sharpen = payload.get("sharpen")
    if source_kind in ("image", "video"):
        sharpen = parse_sharpen(raw_sharpen)
    elif raw_sharpen is not None and not (
        isinstance(raw_sharpen, int)
        and not isinstance(raw_sharpen, bool)
        and raw_sharpen == 0
    ):
        raise EngineError("sharpen no aplica a fps")
    else:
        sharpen = 0

    sharpen_method = parse_sharpen_method(payload.get("sharpen_method"))
    upscale_mode = parse_upscale_mode(payload.get("upscale_mode"))
    denoise = parse_denoise(payload.get("denoise"))
    rife_model = payload.get("rife_model")
    if rife_model is not None:
        rife_model = fps_ckpt(rife_model)
    output_scale = None

    if source_kind == "image" and image_b64 is not None:
        if payload.get("source_gen") is not None:
            raise EngineError(
                "source_gen y image_b64 son mutuamente excluyentes"
            )
        entry = get_upscaler(payload.get("model"))
        output_scale = _parse_output_scale(payload, entry["scale"])
        raw_bytes = _decode_image_b64(image_b64, "image_b64")
        dims = _image_dimensions(raw_bytes)
        if dims:
            blocked = _risk_guard(
                payload,
                width=dims[0],
                height=dims[1],
                scale=entry["scale"],
                passes=passes,
                mode=upscale_mode,
            )
            if blocked is not None:
                return blocked
        resolved_model = resolve_upscale_model_file(entry["file"], cfg)
        passes = clamp_or_validate_upscale_dimensions(
            raw_bytes,
            scale=entry["scale"],
            passes=passes,
            model_file=resolved_model,
        )
        eng = getattr(request.app.state, "engine", None)
        media_name = _write_input_png(cfg.comfy_root / "input", raw_bytes, engine=eng)
        params = {
            "task": "upscale",
            "source_gen": None,
            "source_file": None,
            "model": entry["id"],
            "scale": entry["scale"],
            "output_scale": output_scale,
            "passes": passes,
            "sharpen": sharpen,
        }
        if sharpen_method != "legacy":
            params["sharpen_method"] = sharpen_method
        if upscale_mode != "fast":
            params["upscale_mode"] = upscale_mode
            params["denoise"] = denoise
        gen_id = st.add(
            "upscale", "upscale archivo local", "", params, kind="image"
        )
        job = {
            "kind": "upscale",
            "gen_id": gen_id,
            "source_gen": None,
            "source_file": None,
            "image_name": media_name,
            "model": entry["id"],
            "model_file": entry["file"],
            "scale": entry["scale"],
            "output_scale": output_scale,
            "passes": passes,
            "sharpen": sharpen,
            "sharpen_method": sharpen_method,
            "upscale_mode": upscale_mode,
            "denoise": denoise,
            "params": dict(params),
        }
        _JOBS[gen_id] = {
            "prompt_id": None,
            "tracker": None,
            "status": "queued",
            "engine": None,
            "kind": "upscale",
        }
        job_id = queue.submit(job)
        request.app.state.jobs[job_id] = job
        return {"job_id": job_id}

    video_b64 = payload.get("video_b64")
    if video_b64 is not None:
        if source_kind == "image":
            raise EngineError("video_b64 solo aplica a kind=video|fps")
        if payload.get("source_gen") is not None:
            raise EngineError("source_gen y video_b64 son mutuamente excluyentes")
        raw_bytes, original_name, ext = _decode_video_b64(video_b64, payload.get("filename"))
        gen_id = st.add(
            "upload", f"video local {original_name}", "", {"task": "local_video"}, kind="video"
        )
        gallery_dir = (cfg.data_dir / "gallery" / str(gen_id)).resolve()
        gallery_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"local_{gen_id}{ext}"
        (gallery_dir / stored_name).write_bytes(raw_bytes)
        st.update(gen_id, status="done", outputs=[stored_name], kind="video")
        payload = {**payload, "source_gen": gen_id, "file": stored_name}

    source_gen = payload.get("source_gen")
    if isinstance(source_gen, bool) or not isinstance(source_gen, int):
        if source_kind == "image":
            raise EngineError("source_gen o image_b64 requerido para imagen")
        raise EngineError("source_gen requerido (entero)")
    row = st.get(source_gen)
    if row is None:
        return JSONResponse(
            status_code=404, content={"error": "generacion origen desconocida"}
        )
    source_expected = "video" if source_kind == "fps" else source_kind
    if row.get("kind") != source_expected:
        raise EngineError(
            f"origen invalido; se requiere una generacion de {label}"
        )
    raw_file = payload.get("file")
    if raw_file is not None and (
        not isinstance(raw_file, str) or not raw_file.strip()
    ):
        raise EngineError("file invalido; usar un nombre de archivo")
    if isinstance(raw_file, str):
        file_name = raw_file.strip()
    else:
        file_name = ""
        for output in row.get("outputs") or []:
            candidate = output.get("name") if isinstance(output, dict) else output
            if isinstance(candidate, str) and candidate.strip():
                file_name = candidate.strip()
                break
        if not file_name:
            return JSONResponse(
                status_code=404,
                content={"error": "la generacion origen no tiene salidas"},
            )
    gallery_root = (cfg.data_dir / "gallery" / str(source_gen)).resolve()
    source = (gallery_root / file_name).resolve()
    if not source.is_relative_to(gallery_root):
        return JSONResponse(
            status_code=403, content={"error": "ruta fuera de la galeria"}
        )
    if source.suffix.lower() not in extensions or not source.is_file():
        return JSONResponse(
            status_code=404, content={"error": "archivo de origen no encontrado"}
        )
    entry = None
    ckpt = None
    multiplier = None
    fps_in = None
    fps_out = None
    if source_kind == "fps":
        ckpt = fps_ckpt(payload.get("rife_model") or payload.get("ckpt"))
        multiplier = fps_multiplier(payload.get("multiplier"))
        fps_in = parse_fps(payload.get("fps_in"), "fps_in")
        fps_out = None if fps_in is None else fps_in * multiplier
    else:
        entry = get_upscaler(payload.get("model"))

    if source_kind == "image":
        output_scale = _parse_output_scale(payload, entry["scale"])
        resolved_model = resolve_upscale_model_file(entry["file"], cfg)
        passes = clamp_or_validate_upscale_dimensions(
            source,
            scale=entry["scale"],
            passes=passes,
            model_file=resolved_model,
        )
        dims = _image_dimensions(source)
        if dims:
            blocked = _risk_guard(
                payload,
                width=dims[0],
                height=dims[1],
                scale=entry["scale"],
                passes=passes,
                mode=upscale_mode,
            )
            if blocked is not None:
                return blocked
    elif source_kind == "video":
        resolved_model = resolve_upscale_model_file(entry["file"], cfg)
        validate_video_upscale_dimensions(
            source,
            scale=entry["scale"],
            model_file=resolved_model,
            rife_multiplier=2 if rife_model else 1,
        )
    elif source_kind == "fps":
        validate_video_upscale_dimensions(
            source,
            scale=2,
            model_file=None,
            rife_multiplier=multiplier or 2,
        )
    input_dir = cfg.comfy_input_dir
    eng = getattr(request.app.state, "engine", None)
    media_name = _write_input_png(
        input_dir,
        source.read_bytes(),
        filename=f"{uuid.uuid4().hex}{source.suffix.lower()}",
        engine=eng,
    )
    if source_kind == "fps":
        params = {
            "task": "rife",
            "source_gen": source_gen,
            "source_file": file_name,
            "ckpt": ckpt,
            "multiplier": multiplier,
            "fps_in": fps_in,
            "fps_out": fps_out,
        }
        gen_id = st.add(
            "upscale",
            f"fps #{source_gen}/{file_name}",
            "",
            params,
            kind="video",
        )
        job = {
            "kind": "upscale",
            "task": "rife",
            "gen_id": gen_id,
            "source_gen": source_gen,
            "source_file": file_name,
            "video_name": media_name,
            "ckpt": ckpt,
            "ckpt_name": ckpt,
            "multiplier": multiplier,
            "fps_in": fps_in,
            "fps_out": fps_out,
            "params": dict(params),
        }
    elif source_kind == "video":
        params = {
            "task": "upscale_video",
            "source_gen": source_gen,
            "source_file": file_name,
            "model": entry["id"],
            "scale": entry["scale"],
            "output_scale": None,
            "fps": None,
        }
        if sharpen != 0:
            params["sharpen"] = sharpen
        if sharpen_method != "legacy":
            params["sharpen_method"] = sharpen_method
        if rife_model:
            params["rife_model"] = rife_model
        gen_id = st.add(
            "upscale",
            f"upscale #{source_gen}/{file_name}",
            "",
            params,
            kind="video",
        )
        job = {
            "kind": "upscale",
            "task": "upscale_video",
            "gen_id": gen_id,
            "source_gen": source_gen,
            "source_file": file_name,
            "video_name": media_name,
            "model": entry["id"],
            "model_file": entry["file"],
            "scale": entry["scale"],
            "output_scale": None,
            "fps": None,
            "sharpen": sharpen,
            "sharpen_method": sharpen_method,
            "rife_model": rife_model,
            "params": dict(params),
        }
    else:
        params = {
            "task": "upscale",
            "source_gen": source_gen,
            "source_file": file_name,
            "model": entry["id"],
            "scale": entry["scale"],
            "output_scale": output_scale,
            "passes": passes,
            "sharpen": sharpen,
        }
        if sharpen_method != "legacy":
            params["sharpen_method"] = sharpen_method
        if upscale_mode != "fast":
            params["upscale_mode"] = upscale_mode
            params["denoise"] = denoise
        gen_id = st.add(
            "upscale",
            f"upscale #{source_gen}/{file_name}",
            "",
            params,
            kind="image",
        )
        job = {
            "kind": "upscale",
            "gen_id": gen_id,
            "source_gen": source_gen,
            "source_file": file_name,
            "image_name": media_name,
            "model": entry["id"],
            "model_file": entry["file"],
            "scale": entry["scale"],
            "output_scale": output_scale,
            "passes": passes,
            "sharpen": sharpen,
            "sharpen_method": sharpen_method,
            "upscale_mode": upscale_mode,
            "denoise": denoise,
            "params": dict(params),
        }
    _JOBS[gen_id] = {
        "prompt_id": None,
        "tracker": None,
        "status": "queued",
        "engine": None,
        "kind": "upscale",
    }
    job_id = queue.submit(job)
    request.app.state.jobs[job_id] = job
    return {"job_id": job_id}
