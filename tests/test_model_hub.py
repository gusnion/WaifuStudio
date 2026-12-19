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
from app.model_hub import FEATURED_LLMS, ModelHub, evaluate_fit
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

    def test_api_hub_llms_and_independent_llm_env(self) -> None:
        mgr = CloudManager(self.cfg.data_dir)
        mgr.save({"mode": "local", "machine_type": "g2-standard-8"})
        app = create_app(config=self.cfg)
        app.state.cloud_manager = mgr
        client = TestClient(app)

        r = client.get("/api/hub/llms")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["llm_target"], "local")
        self.assertEqual(len(data["llms"]), 5)
        self.assertEqual(data["llms"][0]["id"], "qwen35-4b-danbooru")
        self.assertIn("fit", data["llms"][0])

        u = client.put(
            "/api/hub/llm_env",
            json={
                "llm_target": "gcp",
                "llm_external_url": "http://127.0.0.1:8080/v1",
                "llm_active_model": "qwen35-4b-danbooru",
            },
        )
        self.assertEqual(u.status_code, 200)
        self.assertEqual(u.json()["llm_target"], "gcp")
        self.assertEqual(u.json()["llm_active_model"], "qwen35-4b-danbooru")
        # El modo GPU de imagen/video sigue intacto en local
        self.assertEqual(mgr.config.mode, "local")

        r2 = client.get("/api/hub/llms")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()["llm_target"], "gcp")
        self.assertEqual(r2.json()["ram_gb"], 24.0)

        bad = client.put("/api/hub/llm_env", json={"llm_target": "invalid"})
        self.assertEqual(bad.status_code, 400)

    def test_api_hub_search_llm_gguf_mocked(self) -> None:
        captured_urls: list[str] = []

        def fake_http(method, url, headers, timeout):
            captured_urls.append(url)
            return 200, json.dumps([
                {"id": "Qwen/Qwen3-4B-GGUF", "downloads": 120000, "likes": 450, "tags": ["gguf", "qwen"]}
            ]).encode("utf-8")

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir, http_fn=fake_http)
        app = create_app(config=self.cfg)
        app.state.model_hub = hub
        client = TestClient(app)

        r = client.get("/api/hub/search?source=llm&q=qwen+4b")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["source"], "llm")
        self.assertTrue(any("filter=gguf" in u for u in captured_urls))
        self.assertEqual(data["items"][0]["id"], "Qwen/Qwen3-4B-GGUF")
        self.assertEqual(data["items"][0]["family"], "llm")
        self.assertEqual(data["items"][0]["size_gb"], 2.6)

    def test_installed_detection_delete_guard_and_active_llm(self) -> None:
        import os

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir)
        llm_file = FEATURED_LLMS[0]["files"][0]
        llm_dir = self.cfg.comfy_models_dir / llm_file["subdir"]
        llm_dir.mkdir(parents=True, exist_ok=True)
        gguf = llm_dir / llm_file["filename"]
        gguf.write_bytes(b"GGUF")

        ckpt_dir = self.cfg.comfy_models_dir / "checkpoints"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        (ckpt_dir / "animagine-xl-4.0-opt.safetensors").write_bytes(b"CKPT")

        # Guard de path traversal en delete_files
        with self.assertRaises(ValueError):
            hub.delete_files([{"subdir": "../data", "filename": "waifu.db"}])
        with self.assertRaises(ValueError):
            hub.delete_files([{"subdir": "checkpoints", "filename": "../secret.txt"}])

        self.assertTrue(hub.is_file_installed("checkpoints", "animagine-xl-4.0-opt.safetensors"))
        self.assertFalse(hub.is_file_installed("checkpoints", "missing.safetensors"))

        app = create_app(config=self.cfg)
        app.state.model_hub = hub
        client = TestClient(app)

        f = client.get("/api/hub/featured")
        self.assertEqual(f.status_code, 200)
        by_pack = {p["id"]: p for p in f.json()["packs"]}
        self.assertTrue(by_pack["animagine-xl-4.0"]["installed"])
        self.assertFalse(by_pack["realesrgan-x2"]["installed"])

        # Seleccionar LLM instalado como activo actualiza WAIFU_LLM_MODEL
        old_env = os.environ.get("WAIFU_LLM_MODEL")
        try:
            u = client.put("/api/hub/llm_env", json={"llm_active_model": "qwen35-4b-danbooru"})
            self.assertEqual(u.status_code, 200)
            self.assertEqual(os.environ.get("WAIFU_LLM_MODEL"), str(gguf.resolve()))

            llms_res = client.get("/api/hub/llms")
            by_llm = {m["id"]: m for m in llms_res.json()["llms"]}
            self.assertTrue(by_llm["qwen35-4b-danbooru"]["installed"])
            self.assertTrue(by_llm["qwen35-4b-danbooru"]["active"])
            self.assertFalse(by_llm["boorunl-0.8b"]["active"])
        finally:
            if old_env is None:
                os.environ.pop("WAIFU_LLM_MODEL", None)
            else:
                os.environ["WAIFU_LLM_MODEL"] = old_env

        # Borrar pack instalado via POST /api/hub/delete
        d = client.post("/api/hub/delete", json={"pack_id": "animagine-xl-4.0"})
        self.assertEqual(d.status_code, 200)
        self.assertEqual(d.json()["deleted"], 1)
        self.assertFalse((ckpt_dir / "animagine-xl-4.0-opt.safetensors").exists())

        # Path traversal via endpoint devuelve 400
        bad_del = client.post("/api/hub/delete", json={"files": [{"subdir": "../data", "filename": "waifu.db"}]})
        self.assertEqual(bad_del.status_code, 400)

    def test_list_installed_models_classification_and_hf_categories(self) -> None:
        captured_urls: list[str] = []

        def fake_http(method, url, headers, timeout):
            captured_urls.append(url)
            return 200, json.dumps([]).encode("utf-8")

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir, http_fn=fake_http)
        mroot = self.cfg.comfy_models_dir
        for rel in (
            "checkpoints/animagine-xl.safetensors",
            "diffusion_models/qwen_image_2.1_fp8.safetensors",
            "diffusion_models/wan22_rapid.safetensors",
            "llm/qwen35-4b/Qwen3.5-4B-anime.gguf",
            "upscale_models/RealESRGAN_x2plus.pth",
            "vae/qwen_vae.safetensors",
            "checkpoints/downloading.safetensors.part",
        ):
            p = mroot / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"data")

        # Biblioteca compartida ../models/
        shared = mroot.parent.parent / "models" / "loras" / "shared_style.safetensors"
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_bytes(b"shared")

        items = hub.list_installed_models()
        by_name = {it["filename"]: it for it in items}
        self.assertNotIn("downloading.safetensors.part", by_name)
        self.assertEqual(by_name["animagine-xl.safetensors"]["category"], "imagen")
        self.assertEqual(by_name["qwen_image_2.1_fp8.safetensors"]["category"], "editor")
        self.assertEqual(by_name["wan22_rapid.safetensors"]["category"], "video")
        self.assertEqual(by_name["Qwen3.5-4B-anime.gguf"]["category"], "llm")
        self.assertEqual(by_name["RealESRGAN_x2plus.pth"]["category"], "upscale")
        self.assertEqual(by_name["qwen_vae.safetensors"]["category"], "dependencias")
        self.assertTrue(by_name["animagine-xl.safetensors"]["deletable"])
        self.assertEqual(by_name["shared_style.safetensors"]["location"], "shared")
        self.assertFalse(by_name["shared_style.safetensors"]["deletable"])

        app = create_app(config=self.cfg)
        app.state.model_hub = hub
        client = TestClient(app)

        r_all = client.get("/api/hub/installed")
        self.assertEqual(r_all.status_code, 200)
        body = r_all.json()
        self.assertEqual(body["total"], 7)
        self.assertEqual(body["counts"]["editor"], 1)
        self.assertEqual(body["counts"]["video"], 1)
        self.assertEqual(body["counts"]["llm"], 1)

        r_ed = client.get("/api/hub/installed?category=editor")
        self.assertEqual(r_ed.status_code, 200)
        self.assertEqual([x["filename"] for x in r_ed.json()["items"]], ["qwen_image_2.1_fp8.safetensors"])

        # Busqueda inteligente HF por ambito (sin operador OR)
        client.get("/api/hub/search?source=huggingface&category=editor")
        client.get("/api/hub/search?source=huggingface&category=video")
        self.assertTrue(any("qwen-image" in u for u in captured_urls))
        self.assertTrue(any("wan2.2" in u for u in captured_urls))
        self.assertFalse(any("OR" in u for u in captured_urls))

    def test_anima_auto_dependencies_and_friendly_engine_error(self) -> None:
        from app.engine import ComfyEngine

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir)
        base_file = [
            {
                "filename": "Anima-Gem-2.9B-v1.1.safetensors",
                "subdir": "diffusion_models",
                "url": "https://civitai.com/api/download/models/3522105",
            }
        ]
        # Sin dependencias en disco: añade TE + VAE automaticamente
        expanded = hub.expand_with_dependencies(base_file, target="local")
        names = [f["filename"] for f in expanded]
        self.assertEqual(
            names,
            [
                "Anima-Gem-2.9B-v1.1.safetensors",
                "qwen_3_06b_base.safetensors",
                "qwen_image_vae.safetensors",
            ],
        )

        # Si el VAE ya esta instalado, solo añade el TE faltante
        vae = self.cfg.comfy_models_dir / "vae" / "qwen_image_vae.safetensors"
        vae.parent.mkdir(parents=True, exist_ok=True)
        vae.write_bytes(b"vae")
        expanded2 = hub.expand_with_dependencies(base_file, target="local")
        self.assertEqual(
            [f["filename"] for f in expanded2],
            ["Anima-Gem-2.9B-v1.1.safetensors", "qwen_3_06b_base.safetensors"],
        )

        # Mensaje humano en ComfyEngine cuando falta qwen_image_vae.safetensors
        raw_err = json.dumps(
            {
                "error": {"type": "prompt_outputs_failed_validation"},
                "node_errors": {
                    "3": {
                        "errors": [
                            {
                                "type": "value_not_in_list",
                                "message": "Value not in list",
                                "details": "vae_name: 'qwen_image_vae.safetensors' not in ['wan_2.1_vae.safetensors']",
                            }
                        ]
                    }
                },
            }
        ).encode("utf-8")
        msg = ComfyEngine._error_detail(raw_err)
        self.assertIn("qwen_image_vae.safetensors", msg)
        self.assertIn("Anima", msg)

    def test_security_validation_and_regressions(self) -> None:
        from unittest.mock import patch
        import subprocess
        from app.model_hub import FEATURED_PACKS, _auth_host_matches, _validate_model_target

        # BUG-02: validacion estricta de host HTTPS para tokens
        self.assertTrue(_auth_host_matches("https://huggingface.co/repo/file.safetensors", "huggingface.co"))
        self.assertTrue(_auth_host_matches("https://cdn.huggingface.co/file.safetensors", "huggingface.co"))
        self.assertFalse(_auth_host_matches("http://huggingface.co/file.safetensors", "huggingface.co"))
        self.assertFalse(_auth_host_matches("https://evil.example/?next=huggingface.co", "huggingface.co"))
        self.assertFalse(_auth_host_matches("https://evil-huggingface.co/file.safetensors", "huggingface.co"))
        self.assertTrue(_auth_host_matches("https://civitai.com/api/download/models/1", "civitai.com"))
        self.assertFalse(_auth_host_matches("https://civitai.com.evil.example/x", "civitai.com"))

        # BUG-01 & BUG-11: allowlist subdir + extension + shlex.quote en GCP
        self.assertEqual(_validate_model_target("checkpoints/anime", "model.safetensors"), ("checkpoints/anime", "model.safetensors"))
        for bad_sub, bad_name in (
            ("../data", "m.safetensors"),
            ("checkpoints/../data", "m.safetensors"),
            ("unknown_dir", "m.safetensors"),
            ("checkpoints", "evil.sh"),
            ("checkpoints", "a;rm -rf /.safetensors"),
            ("checkpoints", "../m.safetensors"),
        ):
            if bad_name == "a;rm -rf /.safetensors":
                with self.assertRaises(ValueError):
                    _validate_model_target(bad_sub, bad_name)
            else:
                with self.assertRaises(ValueError):
                    _validate_model_target(bad_sub, bad_name)

        hub = ModelHub(self.cfg.data_dir, self.cfg.comfy_models_dir)
        captured_cmds: list[list[str]] = []

        def fake_run(cmd, capture_output, text, timeout):
            captured_cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with patch("app.model_hub.subprocess.run", side_effect=fake_run):
            hub._download_on_gcp(
                "https://huggingface.co/org/repo/resolve/main/m.safetensors?a=1&b=2",
                "checkpoints",
                "m.safetensors",
                {"hf_token": "hf_abc'def", "civitai_api_key": ""},
                {"project_id": "p", "zone": "z", "instance_name": "vm"},
            )
        remote_cmd = captured_cmds[0][-1]
        self.assertIn("-o /opt/waifu-cloud/ComfyUI/models/checkpoints/m.safetensors", remote_cmd)
        self.assertIn("'https://huggingface.co/org/repo/resolve/main/m.safetensors?a=1&b=2'", remote_cmd)
        self.assertIn("'Authorization: Bearer hf_abc'\"'\"'def'", remote_cmd)

        # BUG-06 & BUG-07: FEATURED_PACKS honestos
        by_pack = {p["id"]: p for p in FEATURED_PACKS}
        self.assertEqual(by_pack["realesrgan-x2"]["files"][0]["filename"], "RealESRGAN_x2.pth")
        self.assertEqual(by_pack["wan22-i2v-aio"]["size_gb"], 0.25)
        self.assertEqual(by_pack["wan22-i2v-aio"]["min_vram_gb"], 8.0)

        # BUG-09: archivos de 0 bytes NO se consideran instalados
        ckpt_dir = self.cfg.comfy_models_dir / "checkpoints"
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        (ckpt_dir / "empty.safetensors").write_bytes(b"")
        self.assertFalse(hub.is_file_installed("checkpoints", "empty.safetensors"))

        # BUG-14: subrutas diffusion_models + deteccion Case-Insensitive
        self.assertTrue(len(hub.missing_dependencies_for("Diffusion_Models/anime", "my_anima_v1.safetensors")) == 2)

        # BUG-15: borrar archivo suelto en raiz de models/
        self.cfg.comfy_models_dir.mkdir(parents=True, exist_ok=True)
        loose = self.cfg.comfy_models_dir / "loose.safetensors"
        loose.write_bytes(b"DATA")
        del_res = hub.delete_files([{"subdir": "", "filename": "loose.safetensors"}])
        self.assertEqual(del_res["deleted"], 1)
        self.assertFalse(loose.exists())

        # BUG-20: sin falsos positivos de palabra parcial
        self.assertEqual(ModelHub._classify_installed_model("checkpoints", "taiwan_anime_mix.safetensors"), "imagen")
        self.assertEqual(ModelHub._classify_installed_model("checkpoints", "swan_lake_xl.safetensors"), "imagen")
        self.assertEqual(ModelHub._classify_installed_model("diffusion_models", "wan22_rapid.safetensors"), "video")

        # BUG-08 & BUG-11: validacion HTTP 400 sincrona antes de crear job
        app = create_app(config=self.cfg)
        app.state.model_hub = hub
        client = TestClient(app)
        self.assertEqual(client.post("/api/hub/install", json=[]).status_code, 400)
        self.assertEqual(client.post("/api/hub/install", json={"files": "bad"}).status_code, 400)
        self.assertEqual(client.post("/api/hub/install", json={"files": ["bad"]}).status_code, 400)
        self.assertEqual(
            client.post("/api/hub/install", json={"files": [{"subdir": "../x", "filename": "a.safetensors", "url": "https://huggingface.co/a"}]}).status_code,
            400,
        )
        self.assertEqual(
            client.post("/api/hub/install", json={"files": [{"subdir": "checkpoints", "filename": "a.sh", "url": "https://huggingface.co/a"}]}).status_code,
            400,
        )
        self.assertEqual(client.put("/api/hub/config", json=["bad"]).status_code, 400)
        self.assertEqual(client.post("/api/cloud/mode", json=["bad"]).status_code, 400)


if __name__ == "__main__":
    unittest.main()
