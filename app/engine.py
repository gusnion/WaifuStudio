"""Cliente API del engine ComfyUI con transporte inyectable (contrato M8-03)."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

from app.config import EngineConfig, load_config

Transport = Callable[
    [str, str, "bytes | None", "dict[str, str] | None", float],
    "tuple[int, bytes]",
]

_NET_ERRORS = (urllib.error.URLError, OSError, socket.timeout, TimeoutError)


class EngineError(RuntimeError):
    """Fallo generico del cliente del engine."""


class JobCancelledError(EngineError):
    """Ejecucion cancelada o interrumpida en ComfyUI."""


class EngineRejected(EngineError):
    """Rechazo 4xx al enviar un grafo (submit)."""


class EngineTimeout(EngineError):
    """El prompt no termino antes de history_timeout_s."""


class ComfyEngine:
    """Cliente HTTP minimo de la API de ComfyUI, sin dependencias externas."""

    def __init__(
        self,
        config: EngineConfig | None = None,
        *,
        transport: Transport | None = None,
        client_id: str | None = None,
        timeout_s: float = 30.0,
        poll_s: float = 1.0,
        history_timeout_s: float = 1800.0,
    ) -> None:
        self.config = config if config is not None else load_config()
        self.base_url = str(self.config.comfy_url).rstrip("/")
        self.output_dir = Path(self.config.comfy_output_dir)
        self.is_remote = bool(getattr(self.config, "is_remote", False))
        self.auth_header = str(getattr(self.config, "comfy_auth_header", "") or "").strip()
        self.client_id = client_id if client_id is not None else uuid.uuid4().hex
        self.timeout_s = float(timeout_s)
        self.poll_s = float(poll_s)
        self.history_timeout_s = float(history_timeout_s)
        self._transport = transport if transport is not None else self._urllib_transport
        self._cancelled_prompt: str | None = None
        self._video_token: str | None = None
        self._video_lock = threading.Lock()
        self.video_state: dict = {}
        self.video_elapsed_seconds: float | None = None

    def reconfigure(
        self,
        base_url: str,
        *,
        is_remote: bool,
        auth_header: str = "",
    ) -> None:
        """Cambia en caliente el destino del engine (local <-> remoto)."""
        self.base_url = str(base_url).rstrip("/")
        self.is_remote = bool(is_remote)
        self.auth_header = str(auth_header or "").strip()

    def _urllib_transport(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, bytes]:
        """Transporte por defecto: urllib contra base_url."""
        request = urllib.request.Request(
            self.base_url + path,
            method=method,
            data=body if body is not None else None,
        )
        merged_headers = dict(headers or {})
        if self.auth_header and not any(k.lower() == "authorization" for k in merged_headers):
            merged_headers["Authorization"] = self.auth_header
        for key, value in merged_headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(
                request, timeout=(timeout if timeout is not None else self.timeout_s)
            ) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except _NET_ERRORS as exc:
            raise EngineError(
                f"transporte fallo {method} {self.base_url}{path}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    def submit(
        self,
        graph: dict,
        *,
        partial_execution_targets: list[str] | None = None,
    ) -> str:
        """POST /prompt: encola el grafo y devuelve el prompt_id."""
        payload: dict[str, Any] = {"prompt": graph, "client_id": self.client_id}
        if partial_execution_targets is not None:
            payload["partial_execution_targets"] = list(partial_execution_targets)
        body = json.dumps(payload).encode("utf-8")
        status, raw = self._transport(
            "POST", "/prompt", body, {"Content-Type": "application/json"}, self.timeout_s
        )
        if 200 <= status < 300:
            data = self._json(raw)
            prompt_id = data.get("prompt_id") if isinstance(data, dict) else None
            if isinstance(prompt_id, str) and prompt_id.strip():
                return prompt_id
            raise EngineError(f"POST /prompt 2xx sin prompt_id valido: {raw[:300]!r}")
        if 400 <= status < 500:
            raise EngineRejected(
                f"POST /prompt rechazado (HTTP {status}): {self._error_detail(raw)}"
            )
        raise EngineError(f"POST /prompt responde HTTP {status}: {raw[:300]!r}")

    def history_entry(self, prompt_id: str) -> dict | None:
        """GET /history/<id>: entry terminada, o None si aun no existe (404/vacio)."""
        quoted = urllib.parse.quote(prompt_id, safe="")
        status, raw = self._transport(
            "GET", f"/history/{quoted}", None, None, self.timeout_s
        )
        if status == 404:
            return None
        if not (200 <= status < 300):
            raise EngineError(f"history {status} para {prompt_id}: {raw[:300]!r}")
        data = self._json(raw)
        entry = data.get(prompt_id) if isinstance(data, dict) else None
        return entry if isinstance(entry, dict) else None

    def cancel_prompt(self, prompt_id: str) -> bool:
        """Cancela solo este prompt, incluso si otro acaba de empezar."""
        quoted = urllib.parse.quote(prompt_id, safe="")
        status, raw = self._transport(
            "POST", f"/api/jobs/{quoted}/cancel", b"{}", {"Content-Type": "application/json"}, self.timeout_s
        )
        if not 200 <= status < 300:
            raise EngineError(f"cancel HTTP {status}")
        response = self._json(raw)
        if not isinstance(response, dict) or response.get("cancelled") is not True:
            return False
        # Un prompt que se elimina antes de ejecutarse no deja historial.
        self._cancelled_prompt = prompt_id
        return True

    def enable_video_control(self) -> str | None:
        """Un identificador por vídeo, nunca una pausa global del engine."""
        if self.is_remote:
            return None
        try:
            if "WaifuVideoControl" not in self.object_info("WaifuVideoControl"):
                return None
        except EngineError:
            return None
        self._video_token = uuid.uuid4().hex
        self.video_state = {}
        return self._video_token

    def _video_request(self, action: str = "") -> dict:
        if not self._video_token:
            raise EngineError("Pausa no disponible para este vídeo")
        with self._video_lock:
            path = f"/waifu/video/{self._video_token}"
            if action:
                path += "/" + action
            status, raw = self._transport(
                "POST" if action else "GET", path, None, None, min(self.timeout_s, 3.0)
            )
            if status == 404 and not action:
                # El nodo todavía no se ha ejecutado.
                self.video_state = {}
            elif status != 200:
                raise EngineError(f"Control de vídeo HTTP {status}")
            else:
                data = self._json(raw)
                if not isinstance(data, dict) or data.get("state") not in ("running", "pausing", "paused"):
                    raise EngineError("Estado de vídeo no válido")
                self.video_state = data
            return self.video_state

    def set_video_pause(self, paused: bool) -> dict:
        return self._video_request("pause" if paused else "resume")

    def wait(self, prompt_id: str, *, track_video: bool = False) -> dict:
        """Sondea el history hasta success; error, cancelado o timeout lanzan EngineError."""
        deadline = time.monotonic() + self.history_timeout_s
        last_block = None
        # Cada segmento H3 espera su propio turno y conserva el tiempo de los anteriores.
        started = False
        last_tick = None
        elapsed = self.video_elapsed_seconds or 0.0
        while True:
            if self._cancelled_prompt == prompt_id:
                raise JobCancelledError("Generación cancelada")
            try:
                entry = self.history_entry(prompt_id)
            except EngineError:
                entry = None
            status = entry.get("status") if isinstance(entry, dict) else None
            state = status.get("status_str") if isinstance(status, dict) else None
            finished = state in ("success", "cancelled", "error")
            if self._video_token and not finished:
                try:
                    video = self._video_request()
                except EngineError:
                    video = {}
                if video:
                    # El límite mide inactividad, no trabajo útil ni pausas confirmadas.
                    block = (video.get("passes"), video.get("block"))
                    if video["state"] == "paused" or block != last_block:
                        deadline = time.monotonic() + self.history_timeout_s
                    last_block = block
            if track_video:
                if not started and not finished:
                    try:
                        started = bool(self.video_state) or self.queue_state(prompt_id) == "running"
                    except EngineError:
                        pass  # La consulta de tiempo nunca debe abortar una generación.
                if started:
                    now = time.monotonic()
                    if last_tick is not None:
                        elapsed += now - last_tick
                    self.video_elapsed_seconds = elapsed
                    # Mientras se solicita la pausa, el modelo sigue trabajando.
                    last_tick = None if self.video_state.get("state") == "paused" else now
            if state == "success":
                return entry
            if state == "cancelled":
                raise JobCancelledError(self._execution_detail(entry))
            if state == "error":
                raise EngineError(self._execution_detail(entry))
            if time.monotonic() >= deadline:
                raise EngineTimeout(
                    f"prompt {prompt_id} no termino en {self.history_timeout_s:.0f}s "
                    f"(poll={self.poll_s}s)"
                )
            time.sleep(self.poll_s)

    def queue_state(self, prompt_id: str) -> str:
        """'running' | 'pending' | 'absent': posicion del prompt en /queue."""
        status, raw = self._transport("GET", "/queue", None, None, min(self.timeout_s, 3.0))
        if not (200 <= status < 300):
            raise EngineError(f"queue {status}: {raw[:300]!r}")
        data = self._json(raw)
        if not isinstance(data, dict):
            raise EngineError(f"queue sin objeto JSON: {raw[:120]!r}")
        for key, label in (("queue_running", "running"), ("queue_pending", "pending")):
            items = data.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if (
                    isinstance(item, (list, tuple))
                    and len(item) > 1
                    and item[1] == prompt_id
                ):
                    return label
        return "absent"

    def delete_queued(self, prompt_id: str) -> bool:
        """POST /queue: borra el prompt de la cola; True si responde 2xx."""
        body = json.dumps({"delete": [prompt_id]}).encode("utf-8")
        status, _ = self._transport(
            "POST", "/queue", body, {"Content-Type": "application/json"}, self.timeout_s
        )
        return 200 <= status < 300

    def interrupt(self) -> bool:
        """POST /interrupt: cancela la ejecucion en curso; True si responde 2xx."""
        status, _ = self._transport("POST", "/interrupt", None, None, self.timeout_s)
        return 200 <= status < 300

    def outputs(
        self,
        entry: dict,
        *,
        node_id: str | None = None,
        expected_ext: tuple[str, ...] = ("png",),
    ) -> list[Path]:
        """Rutas confinadas de los items type=output, filtradas por extension."""
        nodes = entry.get("outputs") or {}
        if not isinstance(nodes, dict):
            return []
        selected = [node_id] if node_id is not None else list(nodes)
        wanted = tuple("." + str(ext).lstrip(".").lower() for ext in expected_ext)
        result: list[Path] = []
        for current in selected:
            node_outputs = nodes.get(current)
            if not isinstance(node_outputs, dict):
                continue
            for items in node_outputs.values():
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict) or item.get("type") != "output":
                        continue
                    filename = item.get("filename")
                    if not isinstance(filename, str) or not filename:
                        raise EngineError(
                            f"output del nodo {current} sin filename valido: {item!r}"
                        )
                    subfolder = item.get("subfolder")
                    subfolder = subfolder if isinstance(subfolder, str) else ""
                    if Path(filename).suffix.lower() not in wanted:
                        continue
                    if self.is_remote:
                        result.append(
                            self.fetch_output(
                                filename,
                                subfolder=subfolder,
                                output_type=str(item.get("type") or "output"),
                            )
                        )
                    else:
                        path = self._confine_output(subfolder, filename)
                        if not path.is_file():
                            raise EngineError(f"output reportado no existe: {path}")
                        result.append(path)
        return result

    def upload_input(
        self,
        data: bytes,
        filename: str,
        *,
        subfolder: str = "",
        overwrite: bool = True,
    ) -> str:
        """Sube un archivo de entrada al engine (disco local o POST /upload/image remoto)."""
        safe_name = Path(filename).name
        if not safe_name or safe_name in (".", ".."):
            raise EngineError(f"nombre de archivo invalido para upload_input: {filename!r}")
        clean_sub = subfolder.strip().strip("/\\")
        if not self.is_remote:
            root = self.config.comfy_input_dir.resolve()
            target_dir = (root / clean_sub).resolve() if clean_sub else root
            if not target_dir.is_relative_to(root):
                raise EngineError(f"subfolder fuera de comfy_input_dir: {subfolder!r}")
            target_dir.mkdir(parents=True, exist_ok=True)
            (target_dir / safe_name).write_bytes(data)
            return f"{clean_sub}/{safe_name}" if clean_sub else safe_name

        boundary = f"----WaifuBoundary{uuid.uuid4().hex}"
        parts: list[bytes] = []
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{safe_name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
            + data
            + b"\r\n"
        )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
            f"{'true' if overwrite else 'false'}\r\n".encode("utf-8")
        )
        if clean_sub:
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="subfolder"\r\n\r\n'
                f"{clean_sub}\r\n".encode("utf-8")
            )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        status, raw = self._transport(
            "POST", "/upload/image", body, headers, max(self.timeout_s, 120.0)
        )
        if not (200 <= status < 300):
            raise EngineError(f"POST /upload/image HTTP {status}: {raw[:300]!r}")
        payload = self._json(raw)
        if not isinstance(payload, dict) or not payload.get("name"):
            raise EngineError(f"POST /upload/image respuesta invalida: {raw[:300]!r}")
        remote_name = str(payload["name"])
        remote_sub = str(payload.get("subfolder") or "").strip().strip("/\\")
        return f"{remote_sub}/{remote_name}" if remote_sub else remote_name

    def fetch_output(
        self,
        filename: str,
        *,
        subfolder: str = "",
        output_type: str = "output",
    ) -> Path:
        """Descarga un artefacto generado desde GET /view hacia data/tmp_remote."""
        safe_name = Path(filename).name
        if not safe_name or safe_name in (".", ".."):
            raise EngineError(f"output filename invalido: {filename!r}")
        query = urllib.parse.urlencode(
            {
                "filename": safe_name,
                "subfolder": subfolder or "",
                "type": output_type or "output",
            }
        )
        status, raw = self._transport(
            "GET", f"/view?{query}", None, None, max(self.timeout_s, 180.0)
        )
        if not (200 <= status < 300):
            raise EngineError(f"GET /view HTTP {status} para {safe_name}: {raw[:200]!r}")
        staging = Path(self.config.data_dir) / "tmp_remote"
        staging.mkdir(parents=True, exist_ok=True)
        dest = staging / f"{uuid.uuid4().hex[:10]}_{safe_name}"
        dest.write_bytes(raw)
        return dest

    def object_info(self, node_class: str | None = None) -> dict:
        """GET /object_info (o /object_info/<node_class>) para descubrir modelos remotos."""
        path = (
            f"/object_info/{urllib.parse.quote(node_class, safe='')}"
            if node_class
            else "/object_info"
        )
        status, raw = self._transport("GET", path, None, None, max(self.timeout_s, 60.0))
        if not (200 <= status < 300):
            raise EngineError(f"object_info {status}: {raw[:300]!r}")
        data = self._json(raw)
        if not isinstance(data, dict):
            raise EngineError(f"object_info sin objeto JSON: {raw[:120]!r}")
        return data

    def remote_models_snapshot(self) -> dict[str, list[str]]:
        """Extrae listas de modelos disponibles en el engine remoto desde /object_info."""
        info = self.object_info()

        def _choices(node_name: str, field_name: str) -> list[str]:
            node = info.get(node_name)
            if not isinstance(node, dict):
                return []
            inp = node.get("input") or {}
            req = inp.get("required") or {}
            spec = req.get(field_name)
            if isinstance(spec, list) and spec and isinstance(spec[0], list):
                return [str(x).replace("\\", "/") for x in spec[0] if isinstance(x, str)]
            return []

        def _merge(*lists: list[str]) -> list[str]:
            seen: set[str] = set()
            out: list[str] = []
            for lst in lists:
                for item in lst:
                    if item not in seen:
                        seen.add(item)
                        out.append(item)
            return out

        return {
            "checkpoints": _choices("CheckpointLoaderSimple", "ckpt_name"),
            "diffusion_models": _merge(
                _choices("UNETLoader", "unet_name"),
                _choices("UnetLoaderGGUF", "unet_name"),
            ),
            "loras": _merge(
                _choices("LoraLoader", "lora_name"),
                _choices("LoraLoaderModelOnly", "lora_name"),
            ),
            "upscale_models": _choices("UpscaleModelLoader", "model_name"),
            "vae": _choices("VAELoader", "vae_name"),
            "text_encoders": _merge(
                _choices("CLIPLoader", "clip_name"),
                _choices("DualCLIPLoader", "clip_name1"),
            ),
        }

    def system_stats(self) -> dict:
        """GET /system_stats: estado del engine como dict."""
        status, raw = self._transport("GET", "/system_stats", None, None, self.timeout_s)
        if not (200 <= status < 300):
            raise EngineError(f"system_stats {status}: {raw[:300]!r}")
        data = self._json(raw)
        if not isinstance(data, dict):
            raise EngineError(f"system_stats sin objeto JSON: {raw[:120]!r}")
        return data

    def _confine_output(self, subfolder: str, filename: str) -> Path:
        if Path(filename).is_absolute():
            raise EngineError(f"output con filename absoluto: {filename!r}")
        relative = Path(subfolder) / filename if subfolder else Path(filename)
        root = self.output_dir.resolve()
        resolved = (root / relative).resolve()
        if not resolved.is_relative_to(root):
            raise EngineError(f"output fuera de output_dir: {relative!s}")
        return resolved

    @staticmethod
    def _json(raw: bytes) -> Any:
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return None

    @staticmethod
    def _format_prompt_validation_error(data: dict) -> str | None:
        node_errors = data.get("node_errors")
        if not isinstance(node_errors, dict):
            return None
        watched_fields = ("vae_name", "clip_name", "unet_name", "ckpt_name", "lora_name")
        anima_deps = {"qwen_image_vae.safetensors", "qwen_3_06b_base.safetensors"}
        for node_info in node_errors.values():
            if not isinstance(node_info, dict):
                continue
            for err in node_info.get("errors") or []:
                if not isinstance(err, dict) or err.get("type") != "value_not_in_list":
                    continue
                details = str(err.get("details") or "")
                for field in watched_fields:
                    if not details.startswith(f"{field}:"):
                        continue
                    missing = ""
                    if "'" in details:
                        parts = details.split("'")
                        if len(parts) >= 2:
                            missing = parts[1].strip()
                    if missing in anima_deps:
                        return (
                            f"Falta el archivo base de Anima ('{missing}'). "
                            "Ábrelo en Modelos → Destacados (Anima Base) o reinstala el modelo "
                            "desde el Model Hub para descargarlo automáticamente."
                        )
                    if missing:
                        return (
                            f"Falta el archivo de modelo '{missing}' en ComfyUI. "
                            "Descárgalo desde Modelos o verifica que esté en la carpeta correcta."
                        )
        return None

    @staticmethod
    def _error_detail(raw: bytes) -> str:
        text = raw[:300].decode("utf-8", "replace")
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return text
        if isinstance(data, dict):
            friendly = ComfyEngine._format_prompt_validation_error(data)
            if friendly:
                return friendly
            parts = []
            if data.get("error"):
                parts.append(f"error={data['error']}")
            if data.get("node_errors"):
                parts.append(f"node_errors={data['node_errors']}")
            if parts:
                return "; ".join(parts)[:300]
        return str(data)[:300]

    @staticmethod
    def _execution_detail(entry: dict) -> str:
        status = entry.get("status")
        messages = status.get("messages") if isinstance(status, dict) else None
        if messages:
            return f"prompt termino en error: {str(messages)[:300]}"
        return f"prompt termino en error: {str(entry)[:300]}"


def load_graph(path: str | Path) -> dict:
    """Carga un grafo API-format desde JSON UTF-8 y valida su forma basica."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EngineError(f"grafo ilegible {path}: {type(exc).__name__}: {exc}") from exc
    if not isinstance(payload, dict) or not payload:
        raise EngineError(f"grafo invalido {path}: se esperaba dict no vacio")
    for node_id, node in payload.items():
        if not isinstance(node, dict) or not isinstance(node.get("class_type"), str):
            raise EngineError(
                f"grafo invalido {path}: nodo {node_id!r} sin class_type str"
            )
    return payload


__all__ = [
    "ComfyEngine",
    "EngineError",
    "EngineRejected",
    "EngineTimeout",
    "JobCancelledError",
    "load_graph",
]
