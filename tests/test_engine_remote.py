"""Tests unitarios del modo remoto de ComfyEngine (T-02)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.config import EngineConfig
from app.engine import ComfyEngine, EngineError


class RemoteEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = EngineConfig(
            comfy_root=self.root / "ComfyUI",
            comfy_url="http://127.0.0.1:8288",
            data_dir=self.root / "data",
            comfy_mode="remote",
            comfy_auth_header="Bearer test-token",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_upload_input_remote_multipart(self) -> None:
        calls: list[tuple[str, str, bytes | None, dict | None]] = []

        def transport(method, path, body, headers, timeout):
            calls.append((method, path, body, headers))
            return 200, json.dumps({"name": "ref_01.png", "subfolder": "waifu"}).encode("utf-8")

        engine = ComfyEngine(self.cfg, transport=transport)
        rel = engine.upload_input(b"\x89PNGdata", "ref_01.png", subfolder="waifu")
        self.assertEqual(rel, "waifu/ref_01.png")
        self.assertEqual(calls[0][0], "POST")
        self.assertEqual(calls[0][1], "/upload/image")
        self.assertIn(b'filename="ref_01.png"', calls[0][2] or b"")
        self.assertIn("multipart/form-data", (calls[0][3] or {}).get("Content-Type", ""))

    def test_upload_input_local_writes_file(self) -> None:
        local_cfg = EngineConfig(
            comfy_root=self.root / "ComfyUI",
            comfy_url="http://127.0.0.1:8288",
            data_dir=self.root / "data",
            comfy_mode="local",
        )
        engine = ComfyEngine(local_cfg)
        rel = engine.upload_input(b"hello-img", "sample.png")
        self.assertEqual(rel, "sample.png")
        self.assertEqual((local_cfg.comfy_input_dir / "sample.png").read_bytes(), b"hello-img")

    def test_outputs_remote_downloads_via_view(self) -> None:
        seen_paths: list[str] = []

        def transport(method, path, body, headers, timeout):
            seen_paths.append(path)
            return 200, b"\x89PNG\r\n\x1a\nFAKE"

        engine = ComfyEngine(self.cfg, transport=transport)
        entry = {
            "outputs": {
                "9": {
                    "images": [
                        {"filename": "out_001.png", "subfolder": "sub", "type": "output"}
                    ]
                }
            }
        }
        paths = engine.outputs(entry, expected_ext=("png",))
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0].is_file())
        self.assertEqual(paths[0].read_bytes(), b"\x89PNG\r\n\x1a\nFAKE")
        self.assertIn("/view?", seen_paths[0])
        self.assertIn("filename=out_001.png", seen_paths[0])

    def test_remote_models_snapshot(self) -> None:
        obj_info = {
            "CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["sdxl_a.safetensors"]]}}},
            "UNETLoader": {"input": {"required": {"unet_name": [["minimax_h3_fl2va_pruned_fp8_scaled.safetensors"]]}}},
            "UnetLoaderGGUF": {"input": {"required": {"unet_name": [["wan2.2.gguf"]]}}},
            "LoraLoader": {"input": {"required": {"lora_name": [["turbo_4step.safetensors"]]}}},
            "UpscaleModelLoader": {"input": {"required": {"model_name": [["RealESRGAN_x2plus.pth"]]}}},
            "VAELoader": {"input": {"required": {"vae_name": [["minimax_h3_video_vae_fp16.safetensors"]]}}},
            "CLIPLoader": {"input": {"required": {"clip_name": [["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"]]}}},
        }

        def transport(method, path, body, headers, timeout):
            self.assertEqual(path, "/object_info")
            return 200, json.dumps(obj_info).encode("utf-8")

        engine = ComfyEngine(self.cfg, transport=transport)
        snap = engine.remote_models_snapshot()
        self.assertEqual(snap["checkpoints"], ["sdxl_a.safetensors"])
        self.assertEqual(
            snap["diffusion_models"],
            ["minimax_h3_fl2va_pruned_fp8_scaled.safetensors", "wan2.2.gguf"],
        )
        self.assertEqual(snap["loras"], ["turbo_4step.safetensors"])
        self.assertEqual(snap["upscale_models"], ["RealESRGAN_x2plus.pth"])

    def test_reconfigure_switches_mode(self) -> None:
        engine = ComfyEngine(self.cfg)
        self.assertTrue(engine.is_remote)
        engine.reconfigure("http://127.0.0.1:8288", is_remote=False)
        self.assertFalse(engine.is_remote)
        self.assertEqual(engine.auth_header, "")

    def test_upload_input_remote_error_raises(self) -> None:
        def transport(method, path, body, headers, timeout):
            return 500, b"boom"

        engine = ComfyEngine(self.cfg, transport=transport)
        with self.assertRaises(EngineError):
            engine.upload_input(b"x", "a.png")


if __name__ == "__main__":
    unittest.main()
