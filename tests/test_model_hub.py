"""Tests unitarios del Model Hub estilo LM Studio (T30-04)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.cloud_gcp import CloudManager
from app.config import EngineConfig
from app.engine import ComfyEngine
from app.model_hub import ModelHub, evaluate_fit
from app.server import create_app


class ModelHubTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = EngineConfig(
            comfy_root=self.root / "ComfyUI",
            comfy_url="http://127.0.0.1:8288",
            data_dir=self.root / "data",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_evaluate_fit_levels(self) -> None:
        self.assertEqual(evaluate_fit(6.5, 24.0)["level"], "optimal")
        self.assertEqual(evaluate_fit(18.0, 16.0, min_vram_gb=20.0)["level"], "offload")
        too = evaluate_fit(21.0, 6.0, min_vram_gb=22.0)
        self.assertEqual(too["level"], "too_large")
        self.assertTrue(too["recommend_cloud"])

    def test_tokens_saved_and_redacted(self) -> None:
        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir)
        pub = hub.save_tokens(hf_token="hf_secret", civitai_api_key="civ_secret")
        self.assertTrue(pub["has_hf_token"])
        self.assertTrue(pub["has_civitai_key"])
        self.assertNotIn("hf_token", pub)
        self.assertNotIn("civitai_api_key", pub)

    def test_search_huggingface_and_civitai_mocked(self) -> None:
        def fake_http(method, url, headers, timeout):
            if "huggingface.co" in url:
                return 200, json.dumps([
                    {"id": "Comfy-Org/MiniMax-H3", "downloads": 33000000, "likes": 2800, "tags": ["video"]}
                ]).encode()
            if "civitai.com" in url:
                return 200, json.dumps({
                    "items": [{
                        "id": 999,
                        "name": "Anima Test",
                        "type": "Checkpoint",
                        "creator": {"username": "artist"},
                        "stats": {"downloadCount": 5000},
                        "modelVersions": [{
                            "baseModel": "SDXL 1.0",
                            "trainedWords": ["anime_style"],
                            "images": [{"url": "https://img/a.jpg"}],
                            "files": [{"primary": True, "name": "anima.safetensors", "sizeKB": 6 * 1024 * 1024, "downloadUrl": "https://civitai.com/api/download/models/999"}],
                        }],
                    }]
                }).encode()
            return 404, b""

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir, http_fn=fake_http)
        hf = hub.search_huggingface("minimax", vram_gb=6.0)
        self.assertEqual(hf[0]["id"], "Comfy-Org/MiniMax-H3")
        self.assertEqual(hf[0]["fit"]["level"], "too_large")

        civ = hub.search_civitai("anima", vram_gb=24.0)
        self.assertEqual(civ[0]["name"], "Anima Test")
        self.assertEqual(civ[0]["triggers"], ["anime_style"])
        self.assertEqual(civ[0]["fit"]["level"], "optimal")

    def test_api_hub_featured_and_config(self) -> None:
        app = create_app(config=self.cfg)
        client = TestClient(app)
        r = client.get("/api/hub/featured")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(len(r.json()["packs"]), 3)
        c = client.put("/api/hub/config", json={"hf_token": "hf_demo"})
        self.assertEqual(c.status_code, 200)
        self.assertTrue(c.json()["has_hf_token"])

    def test_api_hub_featured_uses_configured_cloud_gpu_in_standby(self) -> None:
        def offline_transport(method, path, body, headers, timeout):
            raise OSError("vm off")

        mgr = CloudManager(self.cfg.data_dir)
        mgr.save({"mode": "gcp", "machine_type": "g2-standard-12"})
        app = create_app(config=self.cfg)
        app.state.cloud_manager = mgr
        app.state.engine = ComfyEngine(self.cfg, transport=offline_transport)
        client = TestClient(app)

        r = client.get("/api/hub/featured")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["vram_gb"], 24.0)
        self.assertEqual(data["gpu_name"], "GCP · NVIDIA L4 (Standby)")
        by_id = {p["id"]: p for p in data["packs"]}
        self.assertEqual(by_id["animagine-xl-4.0"]["fit"]["level"], "optimal")
        self.assertEqual(by_id["minimax-h3-fp8"]["fit"]["level"], "offload")
        self.assertFalse(by_id["minimax-h3-fp8"]["fit"]["recommend_cloud"])


if __name__ == "__main__":
    unittest.main()
