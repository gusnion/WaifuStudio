"""Tests unitarios de rutas con ComfyEngine en modo remoto (T-03)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import EngineConfig
from app.engine import ComfyEngine
from app.routes.image import _write_input_png
from app.server import create_app


class RemoteRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = EngineConfig(
            comfy_root=self.root / "ComfyUI",
            comfy_url="http://127.0.0.1:8288",
            data_dir=self.root / "data",
            comfy_mode="remote",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_write_input_png_uploads_when_remote(self) -> None:
        uploaded: list[str] = []

        def transport(method, path, body, headers, timeout):
            uploaded.append(f"{method} {path}")
            return 200, json.dumps({"name": "remote_abc.png", "subfolder": ""}).encode("utf-8")

        engine = ComfyEngine(self.cfg, transport=transport)
        name = _write_input_png(self.cfg.comfy_input_dir, b"PNG", filename="abc.png", engine=engine)
        self.assertEqual(name, "remote_abc.png")
        self.assertEqual(uploaded, ["POST /upload/image"])

    def test_api_models_remote_returns_snapshot(self) -> None:
        obj_info = {
            "CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["animagine.safetensors"]]}}},
            "UNETLoader": {"input": {"required": {"unet_name": [["minimax_h3_fl2va_pruned_fp8_scaled.safetensors"]]}}},
            "LoraLoader": {"input": {"required": {"lora_name": [["minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors"]]}}},
            "UpscaleModelLoader": {"input": {"required": {"model_name": [["RealESRGAN_x2plus.pth"]]}}},
        }

        def transport(method, path, body, headers, timeout):
            return 200, json.dumps(obj_info).encode("utf-8")

        engine = ComfyEngine(self.cfg, transport=transport)
        app = create_app(config=self.cfg)
        app.state.engine = engine
        client = TestClient(app)
        resp = client.get("/api/models/remote")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["is_remote"])
        self.assertIn("minimax_h3_fl2va_pruned_fp8_scaled.safetensors", data["models"]["diffusion_models"])
        self.assertIn("animagine.safetensors", data["models"]["checkpoints"])


if __name__ == "__main__":
    unittest.main()
