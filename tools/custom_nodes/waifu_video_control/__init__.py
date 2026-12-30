"""Control local de una generación Wan entre bloques del modelo."""

from threading import Condition
from time import monotonic

from aiohttp import web
from comfy.model_management import throw_exception_if_processing_interrupted
from server import PromptServer

# ComfyUI ejecuta un único prompt. Sus ramas high y low comparten el control.
_gate = Condition()
_active = None


class _Render:
    def __init__(self, token):
        self.token = token
        self.state = "running"
        self.block = self.blocks = self.passes = 0
        self.deadline = 0.0

    def after_block(self, out):
        with _gate:
            self.block = out["block_index"] + 1
            self.blocks = out["transformer_options"]["total_blocks"]
            if self.block == 1:
                self.passes += 1
            if self.state != "running":
                try:
                    while self.state != "running" and self is _active:
                        throw_exception_if_processing_interrupted()
                        remaining = self.deadline - monotonic()
                        if remaining <= 0:
                            break
                        self.state = "paused"
                        _gate.wait(min(0.25, remaining))
                finally:
                    self.state = "running"
        return out


@PromptServer.instance.routes.get("/waifu/video/{token}")
@PromptServer.instance.routes.post("/waifu/video/{token}/{action}")
async def video_control(request):
    action = request.match_info.get("action")
    with _gate:
        run = _active
        if run is None or run.token != request.match_info["token"]:
            return web.json_response({"error": "Control no disponible"}, status=404)
        if action not in (None, "pause", "resume"):
            return web.json_response({"error": "Acción desconocida"}, status=404)
        now = monotonic()
        if run.state != "running" and (action == "resume" or now >= run.deadline):
            run.state = "running"
            _gate.notify_all()
        if action == "pause" and run.state == "running":
            run.state = "pausing"
            run.deadline = now + 60
        elif action is None and run.state != "running":
            # Sin consultas de la aplicación, la pausa caduca por sí sola.
            run.deadline = now + 60
        data = {
            "state": run.state,
            "block": run.block,
            "blocks": run.blocks,
            "passes": run.passes,
        }
    return web.json_response(data)


class WaifuVideoControl:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model": ("MODEL",), "token": ("STRING",)}}

    RETURN_TYPES = ("MODEL",)
    FUNCTION = "patch"
    CATEGORY = "WAIFU"

    def patch(self, model, token):
        global _active
        patched = model.clone()
        with _gate:
            if _active is None or _active.token != token:
                _active = _Render(token)
                _gate.notify_all()
            patched.set_model_patch(_active.after_block, "double_block")
        return (patched,)


class WaifuWanConditioning:
    """ComfyUI puede conservar los dos resultados sin retener el codificador UMT5."""

    @classmethod
    def INPUT_TYPES(cls):
        import folder_paths

        return {"required": {
            "clip_name": (folder_paths.get_filename_list("text_encoders"),),
            "positive": ("STRING", {"multiline": True}),
            "negative": ("STRING", {"multiline": True}),
        }}

    RETURN_TYPES = ("CONDITIONING", "CONDITIONING")
    RETURN_NAMES = ("positive", "negative")
    FUNCTION = "encode"
    CATEGORY = "WAIFU"

    def __init__(self):
        self._last = None

    @classmethod
    def IS_CHANGED(cls, clip_name, positive, negative):
        import os
        import folder_paths

        # El nombre y los dos textos ya forman parte de la clave de ComfyUI.
        path = folder_paths.get_full_path_or_raise("text_encoders", clip_name)
        stat = os.stat(path)
        return (path, stat.st_size, stat.st_mtime_ns)

    def encode(self, clip_name, positive, negative):
        import gc
        import nodes
        from comfy.model_management import unload_model_and_clones

        key = (self.IS_CHANGED(clip_name, positive, negative), positive, negative)
        if self._last is not None and self._last[0] == key:
            return self._last[1]
        self._last = None

        clip, = nodes.CLIPLoader().load_clip(clip_name, type="wan")
        try:
            encode = nodes.CLIPTextEncode().encode
            pos, = encode(clip, positive)
            throw_exception_if_processing_interrupted()
            neg, = encode(clip, negative)
            # La caché de salidas puede vaciarse durante el muestreo. Conservar
            # solo el último par en CPU durante la vida de este nodo.
            tensors = [
                t for group in (pos, neg) for cond, meta in group
                for t in (cond, *meta.values()) if t is not None
            ]
            if (
                "embedding:" not in positive.lower() and "embedding:" not in negative.lower()
                and all(getattr(getattr(t, "device", None), "type", None) == "cpu" for t in tensors)
                and sum(t.untyped_storage().nbytes() for t in tensors) <= 32 * 1024 * 1024
            ):
                self._last = (key, (pos, neg))
            return pos, neg
        finally:
            # Soltar solo este codificador antes de cargar los pesos de vídeo.
            unload_model_and_clones(clip.patcher, unload_additional_models=False)
            del clip
            gc.collect()


class WaifuWanMotionMask:
    """Conserva la foto fuera del área blanca tras decodificar el vídeo."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"source": ("IMAGE",), "frames": ("IMAGE",), "mask": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "composite"
    CATEGORY = "WAIFU"

    def composite(self, source, frames, mask):
        import torch
        from comfy.utils import common_upscale

        height, width = frames.shape[1:3]
        # Mismo recorte que WanImageToVideo. Un solo fotograma y un canal de máscara.
        original = common_upscale(
            source[:1, ..., :3].movedim(-1, 1), width, height, "bilinear", "center"
        ).movedim(1, -1).to(frames)
        alpha = common_upscale(
            mask[:1, ..., :1].movedim(-1, 1), width, height, "bilinear", "center"
        ).clamp(0, 1)
        # Suavizar solo hacia dentro para no animar píxeles protegidos.
        smooth = torch.nn.functional.avg_pool2d(
            alpha, 3, stride=1, padding=1, count_include_pad=False
        )
        alpha = torch.minimum(alpha, smooth).movedim(1, -1).to(frames)
        return (torch.lerp(original, frames, alpha),)


NODE_CLASS_MAPPINGS = {
    "WaifuVideoControl": WaifuVideoControl,
    "WaifuWanConditioning": WaifuWanConditioning,
    "WaifuWanMotionMask": WaifuWanMotionMask,
}
