"""Model Hub estilo LM Studio: HuggingFace + Civitai + semaforo de hardware + descarga 1-clic (T30-04)."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

HttpFn = Callable[[str, str, dict[str, str], float], tuple[int, bytes]]

SUPPORTED_CIVITAI_BASES = (
    "SDXL 1.0",
    "Illustrious",
    "Pony",
    "NoobAI",
    "Anima",
    "Wan Video",
)

ALLOWED_MODEL_SUBDIRS = frozenset({
    "checkpoints",
    "diffusion_models",
    "unet",
    "loras",
    "vae",
    "text_encoders",
    "clip",
    "clip_projections",
    "upscale_models",
    "llm",
    "vdn",
    "controlnet",
    "embeddings",
    "ipadapter",
    "style_models",
})
ALLOWED_MODEL_EXTENSIONS = frozenset({".safetensors", ".gguf", ".ckpt", ".pth", ".pt", ".bin"})
_MAX_META_HEADER_BYTES = 2 * 1024 * 1024
_VIDEO_MODEL_RE = re.compile(
    r"(?:^|[_\-\s./])(wan(?:\d+(?:\.\d+)?)?|minimax|h3|vdn|ltx|hunyuan)(?:$|[_\-\s./])",
    re.IGNORECASE,
)
_EDITOR_MODEL_RE = re.compile(
    r"(?:^|[_\-\s./])(qwen[_\-]image|edit|flux[_\-]2|kontext|inpaint)(?:$|[_\-\s./])",
    re.IGNORECASE,
)


def _auth_host_matches(url: str, expected_domain: str) -> bool:
    """Devuelve True solo si la URL es HTTPS y pertenece exactamente a expected_domain o subdominio."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    domain = expected_domain.lower().lstrip(".")
    return host == domain or host.endswith("." + domain)


def _validate_model_target(subdir: str, filename: str) -> tuple[str, str]:
    """Valida subdir (allowlist sin '..') y filename (basename limpio + extension permitida)."""
    raw_sub = str(subdir if subdir is not None else "").replace("\\", "/").strip()
    clean_sub = raw_sub.strip("/")
    if not clean_sub or "\x00" in clean_sub:
        raise ValueError(f"subdir invalido: {subdir!r}")
    parts = clean_sub.split("/")
    if any(p in ("", ".", "..") or p.startswith("-") for p in parts):
        raise ValueError(f"subdir invalido: {subdir!r}")
    if parts[0].lower() not in ALLOWED_MODEL_SUBDIRS:
        raise ValueError(f"subdir no permitido: {parts[0]!r}")

    raw_name = str(filename if filename is not None else "").strip()
    clean_name = Path(raw_name).name
    if (
        not raw_name
        or "\x00" in raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or raw_name != clean_name
        or clean_name in (".", "..")
        or clean_name.startswith("-")
    ):
        raise ValueError(f"filename invalido: {filename!r}")
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_MODEL_EXTENSIONS:
        raise ValueError(f"Extension de modelo no permitida: {ext or clean_name!r}")
    return clean_sub, clean_name


def _is_diffusion_models_subdir(subdir: str) -> bool:
    low_sub = str(subdir or "").replace("\\", "/").strip("/").lower()
    return low_sub == "diffusion_models" or low_sub.startswith("diffusion_models/")


def _is_anima_by_metadata(path: Path) -> bool:
    """Detecta arquitectura Anima leyendo solo __metadata__ de un .safetensors."""
    if path.suffix.lower() != ".safetensors" or not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            raw8 = handle.read(8)
            if len(raw8) < 8:
                return False
            (hlen,) = struct.unpack("<Q", raw8)
            if hlen == 0 or hlen > _MAX_META_HEADER_BYTES:
                return False
            body = handle.read(hlen)
            if len(body) < hlen:
                return False
        hdr = json.loads(body.decode("utf-8", "replace"))
        if not isinstance(hdr, dict):
            return False
        meta = hdr.get("__metadata__")
        if not isinstance(meta, dict):
            return False
        arch = str(meta.get("modelspec.architecture") or "").lower()
        base = str(meta.get("ss_base_model_version") or "").lower()
        return "anima" in arch or "anima" in base
    except (OSError, ValueError, struct.error):
        return False


ANIMA_COMPANION_FILES: list[dict[str, str]] = [
    {
        "filename": "qwen_3_06b_base.safetensors",
        "subdir": "text_encoders",
        "url": "https://huggingface.co/circlestone-labs/Anima/resolve/f973fc41ec7545364ac9776c2440285f43ff2a30/split_files/text_encoders/qwen_3_06b_base.safetensors",
    },
    {
        "filename": "qwen_image_vae.safetensors",
        "subdir": "vae",
        "url": "https://huggingface.co/circlestone-labs/Anima/resolve/f973fc41ec7545364ac9776c2440285f43ff2a30/split_files/vae/qwen_image_vae.safetensors",
    },
]

FEATURED_PACKS: list[dict[str, Any]] = [
    {
        "id": "animagine-xl-4.0",
        "name": "Animagine XL 4.0 Opt",
        "family": "sdxl",
        "source": "huggingface",
        "repo": "cagliostrolab/animagine-xl-4.0",
        "size_gb": 6.5,
        "min_vram_gb": 8.0,
        "description": "Checkpoint SDXL anime de alta calidad, rapido y compatible con 8-24 GB VRAM.",
        "files": [
            {
                "filename": "animagine-xl-4.0-opt.safetensors",
                "subdir": "checkpoints",
                "url": "https://huggingface.co/cagliostrolab/animagine-xl-4.0/resolve/main/animagine-xl-4.0-opt.safetensors",
            }
        ],
    },
    {
        "id": "anima-base-deps",
        "name": "Anima Base (Text Encoder + VAE)",
        "family": "anima",
        "source": "huggingface",
        "repo": "circlestone-labs/Anima",
        "size_gb": 1.45,
        "min_vram_gb": 8.0,
        "description": "Dependencias obligatorias para cualquier modelo Anima (Qwen 0.6B TE + Qwen Image VAE).",
        "files": [
            {
                "filename": "qwen_3_06b_base.safetensors",
                "subdir": "text_encoders",
                "url": "https://huggingface.co/circlestone-labs/Anima/resolve/f973fc41ec7545364ac9776c2440285f43ff2a30/split_files/text_encoders/qwen_3_06b_base.safetensors",
            },
            {
                "filename": "qwen_image_vae.safetensors",
                "subdir": "vae",
                "url": "https://huggingface.co/circlestone-labs/Anima/resolve/f973fc41ec7545364ac9776c2440285f43ff2a30/split_files/vae/qwen_image_vae.safetensors",
            },
        ],
    },
    {
        "id": "minimax-h3-fp8",
        "name": "MiniMax H3 FL2VA FP8 + Turbo 4-step",
        "family": "h3",
        "source": "huggingface",
        "repo": "Comfy-Org/MiniMax-H3",
        "size_gb": 44.5,
        "min_vram_gb": 22.0,
        "description": "El modelo de video + audio mas popular en HuggingFace (33M+ descargas). Ideal en GPU Nube 24 GB (L4 / RTX 4090).",
        "files": [
            {
                "filename": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
                "subdir": "diffusion_models",
                "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
            },
            {
                "filename": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                "subdir": "text_encoders",
                "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
            },
            {
                "filename": "minimax_h3_video_vae_fp16.safetensors",
                "subdir": "vae",
                "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_video_vae_fp16.safetensors",
            },
            {
                "filename": "minimax_h3_audio_vae_fp32.safetensors",
                "subdir": "vae",
                "url": "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/vae/minimax_h3_audio_vae_fp32.safetensors",
            },
            {
                "filename": "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors",
                "subdir": "loras",
                "url": "https://huggingface.co/lightx2v/Minimax-h3-Turbo/resolve/main/minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors",
            },
        ],
    },
    {
        "id": "realesrgan-x2",
        "name": "RealESRGAN x2 (Upscaler)",
        "family": "upscale",
        "source": "huggingface",
        "repo": "ai-forever/Real-ESRGAN",
        "size_gb": 0.07,
        "min_vram_gb": 4.0,
        "description": "Escalador rapido x2 para imagenes y video.",
        "files": [
            {
                "filename": "RealESRGAN_x2.pth",
                "subdir": "upscale_models",
                "url": "https://huggingface.co/ai-forever/Real-ESRGAN/resolve/main/RealESRGAN_x2.pth",
            }
        ],
    },
    {
        "id": "realvisxl-v5",
        "name": "RealVisXL V5.0 (SDXL Realista)",
        "family": "sdxl",
        "source": "huggingface",
        "repo": "SG161222/RealVisXL_V5.0",
        "size_gb": 6.5,
        "min_vram_gb": 8.0,
        "description": "Checkpoint SDXL fotorrealista con VAE integrado, compatible con 8-24 GB VRAM.",
        "files": [
            {
                "filename": "RealVisXL_V5.0_fp16.safetensors",
                "subdir": "checkpoints",
                "url": "https://huggingface.co/SG161222/RealVisXL_V5.0/resolve/main/RealVisXL_V5.0_fp16.safetensors",
            }
        ],
    },
    {
        "id": "wan22-i2v-aio",
        "name": "Wan 2.1/2.2 VAE (Dependencia Vídeo · 0.25 GB)",
        "family": "wan",
        "source": "huggingface",
        "repo": "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
        "size_gb": 0.25,
        "min_vram_gb": 8.0,
        "description": "VAE oficial compartido requerido por los modelos de vídeo Wan 2.1 y Wan 2.2.",
        "files": [
            {
                "filename": "wan_2.1_vae.safetensors",
                "subdir": "vae",
                "url": "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
            }
        ],
    },
    {
        "id": "qwen-image-2.1-editor",
        "name": "Qwen-Image 2.1 Editor (Pósters + Edición · 24 GB)",
        "family": "editor",
        "source": "huggingface",
        "repo": "Comfy-Org/Qwen-Image-2.1",
        "size_gb": 20.5,
        "min_vram_gb": 22.0,
        "description": "El #1 open-source en edición con referencias y tipografía en pósters. Ideal en GPU Nube 24 GB.",
        "files": [
            {
                "filename": "qwen_image_2.1_fp8_scaled.safetensors",
                "subdir": "diffusion_models",
                "url": "https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_fp8_scaled.safetensors",
            }
        ],
    },
    {
        "id": "qwen-image-2.1-turbo",
        "name": "Qwen-Image 2.1 Turbo GGUF (Editor 12 GB)",
        "family": "editor",
        "source": "huggingface",
        "repo": "unsloth/Qwen-Image-2.1-Turbo-GGUF",
        "size_gb": 11.2,
        "min_vram_gb": 12.0,
        "description": "Alternativa rápida y ligera de Qwen-Image 2.1 cuantizada para GPUs de 12 GB VRAM.",
        "files": [
            {
                "filename": "qwen-image-2.1-turbo-Q4_K_M.gguf",
                "subdir": "diffusion_models",
                "url": "https://huggingface.co/unsloth/Qwen-Image-2.1-Turbo-GGUF/resolve/main/qwen-image-2.1-turbo-Q4_K_M.gguf",
            }
        ],
    },
]

FEATURED_LLMS: list[dict[str, Any]] = [
    {
        "id": "qwen35-4b-danbooru",
        "name": "Qwen3.5-4B Danbooru (Recomendado Todo-en-Uno)",
        "family": "llm",
        "role": "Tags + Prosa + Vídeo + Editor",
        "source": "huggingface",
        "repo": "TRYZER01/Qwen3.5-4B-Danbooru-Prompt-Generator",
        "size_gb": 2.71,
        "min_ram_gb": 6.0,
        "description": "Rápido en CPU (>2x vs 9B). Entiende español/inglés, tags Danbooru sin censura, prosa natural, prompts de vídeo y Editor.",
        "files": [
            {
                "filename": "Qwen3.5-4B-anime.gguf",
                "subdir": "llm/qwen35-4b-danbooru",
                "url": "https://huggingface.co/TRYZER01/Qwen3.5-4B-Danbooru-Prompt-Generator/resolve/main/gguf/Qwen3.5-4B-anime.gguf",
            }
        ],
    },
    {
        "id": "qwen35-9b-captioning",
        "name": "Qwen3.5-9B Captioning v5 + Visión",
        "family": "llm",
        "role": "Máxima Calidad + Visión",
        "source": "huggingface",
        "repo": "mradermacher/qwen3.5-9b-nsfw-captioning-v5-GGUF",
        "size_gb": 6.25,
        "min_ram_gb": 12.0,
        "description": "Máxima calidad en prosa/vídeo + Visión multimodal (Describir imagen con mmproj). Ideal para 16-32 GB RAM.",
        "files": [
            {
                "filename": "qwen3.5-9b-nsfw-captioning-v5.Q4_K_M.gguf",
                "subdir": "llm/qwen35-9b-nsfw-captioning",
                "url": "https://huggingface.co/mradermacher/qwen3.5-9b-nsfw-captioning-v5-GGUF/resolve/main/qwen3.5-9b-nsfw-captioning-v5.Q4_K_M.gguf",
            },
            {
                "filename": "qwen3.5-9b-nsfw-captioning-v5.mmproj-Q8_0.gguf",
                "subdir": "llm/qwen35-9b-nsfw-captioning",
                "url": "https://huggingface.co/mradermacher/qwen3.5-9b-nsfw-captioning-v5-GGUF/resolve/main/qwen3.5-9b-nsfw-captioning-v5.mmproj-Q8_0.gguf",
            },
        ],
    },
    {
        "id": "boorunl-0.8b",
        "name": "BooruNL 0.8B (Ultraligero Tags EN)",
        "family": "llm",
        "role": "Tags Instantáneos EN",
        "source": "huggingface",
        "repo": "cooperdk/BooruNL-0.8B-GGUF",
        "size_gb": 0.63,
        "min_ram_gb": 2.0,
        "description": "Instantáneo en cualquier CPU (<1 GB RAM). Extrae tags Danbooru exactos desde inglés.",
        "files": [
            {
                "filename": "BooruNL-0.8B-Q6_K.gguf",
                "subdir": "llm/boorunl-0.8b",
                "url": "https://huggingface.co/cooperdk/BooruNL-0.8B-GGUF/resolve/main/BooruNL-0.8B-Q6_K.gguf",
            }
        ],
    },
    {
        "id": "tipo-v21-1b",
        "name": "TIPO v2.1 1B MoE (Expansor Tags)",
        "family": "llm",
        "role": "Expansor Danbooru <1s",
        "source": "huggingface",
        "repo": "KBlueLeaf/TIPO-v2.1-1B-A200M",
        "size_gb": 1.07,
        "min_ram_gb": 3.0,
        "description": "Expande pocos tags en prompts Danbooru completos en <1 s (solo 200M parámetros activos).",
        "files": [
            {
                "filename": "TIPO-v2.1-1B-A200M-Q8_0.gguf",
                "subdir": "llm/tipo-v21-1b",
                "url": "https://huggingface.co/KBlueLeaf/TIPO-v2.1-1B-A200M/resolve/main/gguf/TIPO-v2.1-1B-A200M-Q8_0.gguf",
            }
        ],
    },
    {
        "id": "qwen35-2b-heretic",
        "name": "Qwen3.5-2B Heretic (Chat Ligero)",
        "family": "llm",
        "role": "Chat Ligero CPU",
        "source": "huggingface",
        "repo": "Abiray/Qwen3.5-2B-heretic-GGUF",
        "size_gb": 1.56,
        "min_ram_gb": 4.0,
        "description": "Chat general sin censura muy ligero en CPU para asistencia rápida.",
        "files": [
            {
                "filename": "Qwen3.5-2B-heretic-Q6_K.gguf",
                "subdir": "llm/qwen35-2b-heretic",
                "url": "https://huggingface.co/Abiray/Qwen3.5-2B-heretic-GGUF/resolve/main/Qwen3.5-2B-heretic-Q6_K.gguf",
            }
        ],
    },
]


def _default_http(method: str, url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:
        raise RuntimeError(f"Error de red ({url}): {exc}") from exc


def evaluate_fit(
    size_gb: float,
    vram_gb: float | None,
    *,
    min_vram_gb: float | None = None,
) -> dict[str, Any]:
    """Semaforo de compatibilidad estilo LM Studio: optimal | offload | too_large | unknown."""
    req_vram = float(min_vram_gb) if min_vram_gb is not None else max(4.0, round(size_gb * 1.15, 1))
    if not vram_gb or vram_gb <= 0:
        return {
            "level": "unknown",
            "label": "Sin GPU detectada",
            "min_vram_gb": req_vram,
            "recommend_cloud": req_vram > 8.0,
        }
    if vram_gb >= max(req_vram, size_gb * 1.2):
        return {
            "level": "optimal",
            "label": "Compatible · Fluido",
            "min_vram_gb": req_vram,
            "recommend_cloud": False,
        }
    if vram_gb >= req_vram * 0.75:
        return {
            "level": "offload",
            "label": "Compatible con Offload",
            "min_vram_gb": req_vram,
            "recommend_cloud": False,
        }
    return {
        "level": "too_large",
        "label": f"Requiere ~{req_vram:.0f} GB VRAM (usar Nube)",
        "min_vram_gb": req_vram,
        "recommend_cloud": True,
    }


def detect_local_vram_gb() -> float | None:
    """Detecta VRAM local via nvidia-smi si ComfyUI no esta online."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        proc = subprocess.run(
            [smi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            mb = float(proc.stdout.strip().splitlines()[0].strip())
            return round(mb / 1024.0, 1)
    except Exception:
        pass
    return None


def detect_local_ram_gb() -> float | None:
    """Detecta RAM total del sistema en GB."""
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    kb = float(line.split()[1])
                    return round(kb / (1024.0 * 1024.0), 1)
        except Exception:
            pass
    if hasattr(os, "sysconf"):
        try:
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            pages = int(os.sysconf("SC_PHYS_PAGES"))
            if page_size > 0 and pages > 0:
                return round((page_size * pages) / (1024.0**3), 1)
        except Exception:
            pass
    return None


VALID_LLM_TARGETS = ("local", "gcp", "external")


class _StripAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Elimina el header Authorization al redirigir a otro host (p. ej. CDN R2/S3 de Civitai/HF)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        old_host = urllib.parse.urlparse(req.full_url).netloc.lower()
        new_host = urllib.parse.urlparse(newurl).netloc.lower()
        if old_host != new_host:
            for key in list(new_req.headers.keys()):
                if key.lower() == "authorization":
                    del new_req.headers[key]
            for key in list(new_req.unredirected_hdrs.keys()):
                if key.lower() == "authorization":
                    del new_req.unredirected_hdrs[key]
        return new_req


class ModelHub:
    """Gestor de tokens locales, busqueda HF/Civitai y descargas 1-clic (Local o GCP)."""

    def __init__(self, data_dir: Path, models_root: Path, *, http_fn: HttpFn | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.models_root = Path(models_root)
        self.config_path = self.data_dir / "hub_config.json"
        self._http = http_fn if http_fn is not None else _default_http
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def load_tokens(self) -> dict[str, str]:
        defaults = {
            "hf_token": "",
            "civitai_api_key": "",
            "llm_target": "local",
            "llm_external_url": "",
            "llm_active_model": "",
        }
        if not self.config_path.is_file():
            return defaults
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return defaults
        llm_target = str(raw.get("llm_target") or "local").strip().lower()
        if llm_target not in VALID_LLM_TARGETS:
            llm_target = "local"
        return {
            "hf_token": str(raw.get("hf_token") or "").strip(),
            "civitai_api_key": str(raw.get("civitai_api_key") or "").strip(),
            "llm_target": llm_target,
            "llm_external_url": str(raw.get("llm_external_url") or "").strip(),
            "llm_active_model": str(raw.get("llm_active_model") or "").strip(),
        }

    def public_config(self) -> dict[str, Any]:
        tok = self.load_tokens()
        return {
            "has_hf_token": bool(tok["hf_token"]),
            "has_civitai_key": bool(tok["civitai_api_key"]),
            "llm_target": tok["llm_target"],
            "llm_external_url": tok["llm_external_url"],
            "llm_active_model": tok["llm_active_model"],
        }

    def _write_config(self, cur: dict[str, str]) -> dict[str, Any]:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        try:
            os.chmod(self.config_path, 0o600)
        except OSError:
            pass
        return self.public_config()

    def save_tokens(self, *, hf_token: str | None = None, civitai_api_key: str | None = None) -> dict[str, Any]:
        cur = self.load_tokens()
        if hf_token is not None:
            cur["hf_token"] = str(hf_token).strip()
        if civitai_api_key is not None:
            cur["civitai_api_key"] = str(civitai_api_key).strip()
        return self._write_config(cur)

    def save_llm_env(
        self,
        *,
        llm_target: str | None = None,
        llm_external_url: str | None = None,
        llm_active_model: str | None = None,
    ) -> dict[str, Any]:
        cur = self.load_tokens()
        if llm_target is not None:
            tgt = str(llm_target).strip().lower()
            if tgt not in VALID_LLM_TARGETS:
                raise ValueError(f"llm_target invalido: {tgt!r}")
            cur["llm_target"] = tgt
        if llm_external_url is not None:
            cur["llm_external_url"] = str(llm_external_url).strip()
        if llm_active_model is not None:
            cur["llm_active_model"] = str(llm_active_model).strip()
        return self._write_config(cur)

    def search_huggingface(
        self,
        query: str,
        *,
        category: str = "all",
        limit: int = 12,
        vram_gb: float | None = None,
    ) -> list[dict[str, Any]]:
        tok = self.load_tokens()["hf_token"]
        headers = {"User-Agent": "WaifuStudio/3.0"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        clean_q = query.strip()
        if not clean_q:
            cat = str(category or "all").strip().lower()
            if cat == "editor":
                clean_q = "qwen-image"
            elif cat == "video":
                clean_q = "wan2.2"
            elif cat == "imagen":
                clean_q = "sdxl anime"
            else:
                clean_q = "sdxl anime"
        url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(
            {"search": clean_q, "sort": "downloads", "direction": "-1", "limit": max(1, min(30, int(limit)))}
        )
        status, raw = self._http("GET", url, headers, 20.0)
        if not (200 <= status < 300):
            raise RuntimeError(f"HuggingFace HTTP {status}")
        items = json.loads(raw.decode("utf-8", "replace"))
        results: list[dict[str, Any]] = []
        for it in items if isinstance(items, list) else []:
            mid = str(it.get("id") or "")
            if not mid:
                continue
            tags = [str(t).lower() for t in (it.get("tags") or [])]
            family = "h3" if "minimax" in mid.lower() else ("wan" if "wan" in mid.lower() else ("anima" if "anima" in mid.lower() else "sdxl"))
            est_gb = 20.0 if family == "h3" else (11.0 if family == "wan" else 6.5)
            results.append({
                "id": mid,
                "name": mid,
                "source": "huggingface",
                "family": family,
                "downloads": int(it.get("downloads") or 0),
                "likes": int(it.get("likes") or 0),
                "size_gb": est_gb,
                "url": f"https://huggingface.co/{mid}",
                "tags": tags[:6],
                "fit": evaluate_fit(est_gb, vram_gb),
            })
        return results

    def search_llm_gguf(self, query: str, *, limit: int = 12, ram_gb: float | None = None) -> list[dict[str, Any]]:
        tok = self.load_tokens()["hf_token"]
        headers = {"User-Agent": "WaifuStudio/3.0"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        url = "https://huggingface.co/api/models?" + urllib.parse.urlencode(
            {
                "filter": "gguf",
                "search": query.strip() or "qwen gguf",
                "sort": "downloads",
                "direction": "-1",
                "limit": max(1, min(30, int(limit))),
            }
        )
        status, raw = self._http("GET", url, headers, 20.0)
        if not (200 <= status < 300):
            raise RuntimeError(f"HuggingFace HTTP {status}")
        items = json.loads(raw.decode("utf-8", "replace"))
        results: list[dict[str, Any]] = []
        for it in items if isinstance(items, list) else []:
            mid = str(it.get("id") or "")
            if not mid:
                continue
            low = mid.lower()
            if "32b" in low or "30b" in low:
                est_gb = 20.0
            elif "14b" in low or "13b" in low:
                est_gb = 9.2
            elif "7b" in low or "8b" in low or "9b" in low:
                est_gb = 5.8
            elif "3b" in low or "4b" in low:
                est_gb = 2.6
            elif "2b" in low or "1.5b" in low:
                est_gb = 1.6
            elif "1b" in low or "0.8b" in low or "0.5b" in low:
                est_gb = 0.9
            else:
                est_gb = 4.5
            tags = [str(t).lower() for t in (it.get("tags") or [])]
            results.append({
                "id": mid,
                "name": mid,
                "source": "huggingface",
                "family": "llm",
                "role": "GGUF · HuggingFace",
                "downloads": int(it.get("downloads") or 0),
                "likes": int(it.get("likes") or 0),
                "size_gb": est_gb,
                "url": f"https://huggingface.co/{mid}",
                "tags": tags[:6],
                "fit": evaluate_fit(est_gb, ram_gb),
            })
        return results

    def search_civitai(
        self,
        query: str,
        *,
        model_type: str = "Checkpoint",
        limit: int = 12,
        all_families: bool = False,
        vram_gb: float | None = None,
    ) -> list[dict[str, Any]]:
        key = self.load_tokens()["civitai_api_key"]
        params: list[tuple[str, str]] = [
            ("limit", str(max(1, min(30, int(limit))))),
            ("sort", "Most Downloaded"),
        ]
        if query.strip():
            params.append(("query", query.strip()))
        if model_type in ("Checkpoint", "LORA"):
            params.append(("types", model_type))
        if not all_families:
            for bm in SUPPORTED_CIVITAI_BASES:
                params.append(("baseModels", bm))
        headers = {"User-Agent": "WaifuStudio/3.0"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        url = "https://civitai.com/api/v1/models?" + urllib.parse.urlencode(params)
        status, raw = self._http("GET", url, headers, 20.0)
        if not (200 <= status < 300):
            raise RuntimeError(f"Civitai HTTP {status}")
        payload = json.loads(raw.decode("utf-8", "replace"))
        out: list[dict[str, Any]] = []
        for item in (payload.get("items") or []):
            versions = item.get("modelVersions") or []
            ver = versions[0] if versions else {}
            files = ver.get("files") or []
            primary = next((f for f in files if f.get("primary")), files[0] if files else {})
            size_kb = float(primary.get("sizeKB") or 0)
            size_gb = round(size_kb / (1024 * 1024), 2) if size_kb > 0 else (0.2 if model_type == "LORA" else 6.5)
            imgs = ver.get("images") or []
            thumb = str(imgs[0].get("url") or "") if imgs and isinstance(imgs[0], dict) else ""
            base_model = str(ver.get("baseModel") or "")
            subdir = "loras" if str(item.get("type") or "").upper() == "LORA" else "checkpoints"
            out.append({
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or ""),
                "source": "civitai",
                "type": str(item.get("type") or model_type),
                "base_model": base_model,
                "author": str((item.get("creator") or {}).get("username") or ""),
                "downloads": int((item.get("stats") or {}).get("downloadCount") or 0),
                "thumbnail": thumb,
                "triggers": [str(t) for t in (ver.get("trainedWords") or []) if isinstance(t, str)],
                "filename": Path(str(primary.get("name") or f"model_{item.get('id')}.safetensors")).name,
                "subdir": subdir,
                "download_url": str(primary.get("downloadUrl") or ver.get("downloadUrl") or ""),
                "size_gb": size_gb,
                "url": f"https://civitai.com/models/{item.get('id')}",
                "fit": evaluate_fit(size_gb, vram_gb, min_vram_gb=(4.0 if subdir == "loras" else None)),
            })
        return out

    def expand_with_dependencies(
        self,
        files: list[dict[str, str]],
        *,
        target: str = "local",
        label: str = "",
    ) -> list[dict[str, str]]:
        """Añade dependencias obligatorias faltantes (p. ej. TE + VAE para modelos Anima)."""
        expanded = list(files)
        existing_names = {Path(str(it.get("filename") or "")).name.lower() for it in expanded}
        needs_anima = False
        for it in expanded:
            sub = str(it.get("subdir") or "")
            if not _is_diffusion_models_subdir(sub):
                continue
            fname = Path(str(it.get("filename") or "")).name
            if "anima" in fname.lower() or "anima" in (label or "").lower():
                needs_anima = True
                break
            resolved = self.resolve_installed_file(sub, fname)
            if resolved is not None and _is_anima_by_metadata(resolved):
                needs_anima = True
                break
        if needs_anima:
            for dep in ANIMA_COMPANION_FILES:
                dep_name = dep["filename"]
                if dep_name.lower() in existing_names:
                    continue
                if target != "gcp" and self.is_file_installed(dep["subdir"], dep_name):
                    continue
                expanded.append(dict(dep))
                existing_names.add(dep_name.lower())
        return expanded

    def start_install(
        self,
        *,
        files: list[dict[str, str]],
        target: str = "local",
        gcp_cfg: dict[str, Any] | None = None,
        label: str = "Modelo",
    ) -> dict[str, Any]:
        if not isinstance(files, list) or not files:
            raise ValueError("Lista de archivos vacia")
        validated_files: list[dict[str, str]] = []
        for item in files:
            if not isinstance(item, dict):
                raise ValueError(f"Elemento de archivo invalido: {item!r}")
            clean_sub, clean_name = _validate_model_target(
                str(item.get("subdir") or "checkpoints"),
                str(item.get("filename") or ""),
            )
            url = str(item.get("url") or "").strip()
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(f"URL invalida: {url!r}")
            validated_files.append({
                "filename": clean_name,
                "subdir": clean_sub,
                "url": url,
            })
        files = self.expand_with_dependencies(validated_files, target=target, label=label)
        job_id = uuid.uuid4().hex[:12]
        rec: dict[str, Any] = {
            "id": job_id,
            "label": label,
            "target": target,
            "status": "downloading",
            "files_total": len(files),
            "files_done": 0,
            "bytes_done": 0,
            "bytes_total": 0,
            "percent": 0,
            "current_file": "",
            "error": "",
        }
        with self._lock:
            self._jobs[job_id] = rec

        def _on_progress(done: int, total: int) -> None:
            with self._lock:
                rec["bytes_done"] = done
                rec["bytes_total"] = total
                rec["percent"] = round(done * 100 / total, 1) if total > 0 else 0

        def _worker() -> None:
            tokens = self.load_tokens()
            try:
                for idx, item in enumerate(files):
                    subdir, fname = _validate_model_target(
                        str(item.get("subdir") or "checkpoints"),
                        str(item.get("filename") or ""),
                    )
                    url = str(item.get("url") or "").strip()
                    if not url.startswith(("http://", "https://")):
                        raise ValueError(f"Archivo o URL invalida: {item!r}")
                    with self._lock:
                        rec["current_file"] = fname
                        rec["bytes_done"] = 0
                        rec["bytes_total"] = 0
                        rec["percent"] = 0
                    if target == "gcp":
                        self._download_on_gcp(url, subdir, fname, tokens, gcp_cfg or {})
                    else:
                        self._download_local(url, subdir, fname, tokens, progress_cb=_on_progress)
                    with self._lock:
                        rec["files_done"] = idx + 1
                with self._lock:
                    rec["status"] = "done"
                    rec["current_file"] = ""
                    rec["percent"] = 100
            except Exception as exc:
                with self._lock:
                    rec["status"] = "error"
                    rec["error"] = str(exc)[:300]

        threading.Thread(target=_worker, daemon=True).start()
        return dict(rec)

    def _download_local(
        self,
        url: str,
        subdir: str,
        filename: str,
        tokens: dict[str, str],
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> None:
        clean_sub, clean_name = _validate_model_target(subdir, filename)
        dest_dir = (self.models_root / clean_sub).resolve()
        if not dest_dir.is_relative_to(self.models_root.resolve()):
            raise ValueError(f"subdir invalido: {subdir!r}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / clean_name
        req = urllib.request.Request(url, headers={"User-Agent": "WaifuStudio/3.0"})
        if _auth_host_matches(url, "huggingface.co") and tokens["hf_token"]:
            req.add_header("Authorization", f"Bearer {tokens['hf_token']}")
        elif _auth_host_matches(url, "civitai.com") and tokens["civitai_api_key"]:
            req.add_header("Authorization", f"Bearer {tokens['civitai_api_key']}")
        tmp = dest.with_suffix(dest.suffix + ".part")
        opener = urllib.request.build_opener(_StripAuthRedirectHandler)
        with opener.open(req, timeout=300) as resp, tmp.open("wb") as handle:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            if progress_cb is not None:
                progress_cb(0, total)
            while True:
                chunk = resp.read(512 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if progress_cb is not None:
                    progress_cb(done, total)
        tmp.replace(dest)

    def _download_on_gcp(
        self,
        url: str,
        subdir: str,
        filename: str,
        tokens: dict[str, str],
        gcp_cfg: dict[str, Any],
    ) -> None:
        clean_sub, clean_name = _validate_model_target(subdir, filename)
        parsed = urllib.parse.urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"URL invalida: {url!r}")
        gcloud = shutil.which("gcloud") or str(Path.home() / ".local" / "bin" / "gcloud")
        project = str(gcp_cfg.get("project_id") or "").strip()
        zone = str(gcp_cfg.get("zone") or "").strip()
        instance = str(gcp_cfg.get("instance_name") or "").strip()
        if not (project and zone and instance):
            raise RuntimeError("Configura Proyecto, Zona e Instancia GCP antes de descargar en la nube")
        auth_arg = ""
        if _auth_host_matches(url, "huggingface.co") and tokens["hf_token"]:
            auth_arg = f"-H {shlex.quote('Authorization: Bearer ' + tokens['hf_token'])}"
        elif _auth_host_matches(url, "civitai.com") and tokens["civitai_api_key"]:
            auth_arg = f"-H {shlex.quote('Authorization: Bearer ' + tokens['civitai_api_key'])}"
        remote_dir = f"/opt/waifu-cloud/ComfyUI/models/{clean_sub}"
        remote_out = f"{remote_dir}/{clean_name}"
        remote_cmd = (
            f"set -euo pipefail; "
            f"sudo systemctl stop waifu-idle-shutdown.timer 2>/dev/null || true; "
            f"trap 'sudo date +%s | sudo tee /var/run/waifu-last-active >/dev/null 2>&1 || true; "
            f"sudo systemctl start waifu-idle-shutdown.timer 2>/dev/null || true' EXIT; "
            f"sudo mkdir -p {shlex.quote(remote_dir)}; "
            f"sudo curl -fSL -C - {auth_arg} -o {shlex.quote(remote_out)} {shlex.quote(url)}"
        )
        proc = subprocess.run(
            [gcloud, "compute", "ssh", instance, f"--zone={zone}", f"--project={project}", "--quiet", "--", remote_cmd],
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Descarga en VM fallo: {(proc.stderr or proc.stdout or '')[:260]}")

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._jobs.values()]

    def _candidate_model_roots(self) -> list[Path]:
        roots = [self.models_root]
        shared = self.models_root.parent.parent / "models"
        if shared != self.models_root and shared.is_dir():
            roots.append(shared)
        return roots

    def resolve_installed_file(self, subdir: str, filename: str) -> Path | None:
        clean_sub = str(subdir or "").strip().strip("/\\")
        raw_name = str(filename or "").strip()
        clean_name = Path(raw_name).name
        if not clean_sub or not clean_name or raw_name != clean_name or clean_name in (".", ".."):
            return None
        for root in self._candidate_model_roots():
            try:
                root_res = root.resolve()
                cand = (root_res / clean_sub / clean_name).resolve()
                if cand.is_relative_to(root_res) and cand.is_file() and cand.stat().st_size > 0:
                    return cand
            except OSError:
                continue
        return None

    def is_file_installed(self, subdir: str, filename: str) -> bool:
        return self.resolve_installed_file(subdir, filename) is not None

    def is_pack_installed(self, files: list[dict[str, str]]) -> bool:
        if not files:
            return False
        return all(
            self.is_file_installed(str(item.get("subdir") or "checkpoints"), str(item.get("filename") or ""))
            for item in files
        )

    def delete_files(self, files: list[dict[str, str]]) -> dict[str, Any]:
        if not isinstance(files, list) or not files:
            raise ValueError("Lista de archivos vacia")
        root_res = self.models_root.resolve()
        deleted = 0
        for item in files:
            if not isinstance(item, dict):
                raise ValueError(f"Ruta de modelo invalida: {item!r}")
            clean_sub = str(item.get("subdir") or "").replace("\\", "/").strip().strip("/")
            raw_name = str(item.get("filename") or "").strip()
            clean_name = Path(raw_name).name
            if (
                not clean_name
                or "/" in raw_name
                or "\\" in raw_name
                or raw_name != clean_name
                or clean_name in (".", "..")
                or (clean_sub and ".." in clean_sub.split("/"))
            ):
                raise ValueError(f"Ruta de modelo invalida: {item!r}")
            dest = (root_res / clean_sub / clean_name).resolve() if clean_sub else (root_res / clean_name).resolve()
            if not dest.is_relative_to(root_res):
                raise ValueError(f"Ruta fuera de models: {clean_sub}/{clean_name}")
            if dest.is_file():
                dest.unlink()
                deleted += 1
                try:
                    if dest.parent != root_res and not any(dest.parent.iterdir()):
                        dest.parent.rmdir()
                except OSError:
                    pass
        return {"ok": True, "deleted": deleted}

    @staticmethod
    def _classify_installed_model(subdir: str, filename: str) -> str:
        low_name = filename.lower()
        low_sub = subdir.replace("\\", "/").strip("/").lower()
        top = low_sub.split("/")[0] if low_sub else ""
        if top in ("vae", "text_encoders", "clip_projections", "clip"):
            return "dependencias"
        if _VIDEO_MODEL_RE.search(low_name) or top == "vdn":
            return "video"
        if _EDITOR_MODEL_RE.search(low_name):
            return "editor"
        if top == "llm":
            return "llm"
        if top == "upscale_models":
            return "upscale"
        if top in ("checkpoints", "diffusion_models", "loras", "unet"):
            return "imagen"
        return "otros"

    def missing_dependencies_for(self, subdir: str, filename: str) -> list[dict[str, str]]:
        """Devuelve la lista de dependencias obligatorias faltantes para un modelo instalado."""
        if not _is_diffusion_models_subdir(subdir):
            return []
        low_name = filename.lower()
        is_anima = "anima" in low_name
        if not is_anima:
            resolved = self.resolve_installed_file(subdir, filename)
            if resolved is not None and _is_anima_by_metadata(resolved):
                is_anima = True
        if is_anima:
            return [
                dict(dep)
                for dep in ANIMA_COMPANION_FILES
                if not self.is_file_installed(dep["subdir"], dep["filename"])
            ]
        return []

    def list_installed_models(self) -> list[dict[str, Any]]:
        exts = {".safetensors", ".gguf", ".ckpt", ".pth", ".pt"}
        seen: set[tuple[str, str]] = set()
        items: list[dict[str, Any]] = []
        roots = [("local", self.models_root)]
        shared = self.models_root.parent.parent / "models"
        if shared != self.models_root and shared.is_dir():
            roots.append(("shared", shared))

        for location, root in roots:
            if not root.is_dir():
                continue
            root_res = root.resolve()
            for path in sorted(root_res.rglob("*")):
                if not path.is_file():
                    continue
                if path.name.endswith((".part", ".cache")) or ".cache" in path.parts:
                    continue
                if path.suffix.lower() not in exts:
                    continue
                rel = path.relative_to(root_res)
                rel_subdir = rel.parent.as_posix() if rel.parent != Path(".") else ""
                key = (rel_subdir.lower(), path.name.lower())
                if key in seen:
                    continue
                seen.add(key)
                try:
                    size_gb = round(path.stat().st_size / (1024**3), 2)
                except OSError:
                    size_gb = 0.0
                items.append({
                    "filename": path.name,
                    "subdir": rel_subdir,
                    "category": self._classify_installed_model(rel_subdir, path.name),
                    "size_gb": size_gb,
                    "location": location,
                    "deletable": location == "local",
                    "missing_deps": self.missing_dependencies_for(rel_subdir, path.name),
                })
        return items
