"""Tests unitarios de app/cloud_gcp.py y app/routes/cloud.py (T-04)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.cloud_gcp import CloudManager
from app.config import EngineConfig
from app.engine import ComfyEngine
from app.server import create_app


class _DummyProc:
    def __init__(self) -> None:
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True


class CloudGcpTests(unittest.TestCase):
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

    def test_save_and_load_config(self) -> None:
        mgr = CloudManager(self.cfg.data_dir)
        saved = mgr.save({"project_id": "demo-gcp-project", "machine_type": "g2-standard-12", "idle_shutdown_min": 15})
        self.assertEqual(saved.project_id, "demo-gcp-project")
        self.assertEqual(saved.idle_shutdown_min, 15)
        mgr2 = CloudManager(self.cfg.data_dir)
        self.assertEqual(mgr2.config.idle_shutdown_min, 15)

    def test_rejects_unsafe_instance_name(self) -> None:
        mgr = CloudManager(self.cfg.data_dir)
        with self.assertRaises(ValueError):
            mgr.save({"instance_name": "vm; rm -rf /"})

    def test_start_and_stop_vm_switches_engine_mode(self) -> None:
        cmds: list[list[str]] = []
        dummy_proc = _DummyProc()

        def fake_run(cmd: list[str]) -> subprocess.CompletedProcess:
            cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def fake_popen(cmd: list[str]):
            cmds.append(cmd)
            return dummy_proc

        mgr = CloudManager(self.cfg.data_dir, run_fn=fake_run, popen_fn=fake_popen)
        mgr.save({"project_id": "demo-gcp-project"})
        eng = ComfyEngine(self.cfg)
        with patch.object(CloudManager, "gcloud_path", return_value="/usr/bin/gcloud"):
            res = mgr.start_vm_and_tunnel(eng)
            self.assertTrue(res["ok"])
            self.assertTrue(eng.is_remote)
            self.assertTrue(mgr.tunnel_alive())
            self.assertTrue(any("start" in c for c in cmds))
            self.assertTrue(any("ssh" in c for c in cmds))

            stop_res = mgr.stop_vm_and_tunnel(eng, "http://127.0.0.1:8288")
            self.assertTrue(stop_res["ok"])
            self.assertTrue(stop_res["vm_stopped"])
            self.assertEqual(stop_res["mode"], "gcp")
            self.assertEqual(mgr.config.mode, "gcp")
            self.assertFalse(eng.is_remote)
            self.assertFalse(mgr.tunnel_alive())

    def test_api_cloud_status_and_mode_remote(self) -> None:
        def transport(method, path, body, headers, timeout):
            if path == "/system_stats":
                return 200, json.dumps({
                    "devices": [{"name": "NVIDIA L4", "vram_total": 24 * 1024**3, "vram_free": 22 * 1024**3}]
                }).encode("utf-8")
            return 200, b"{}"

        app = create_app(config=self.cfg)
        app.state.engine = ComfyEngine(self.cfg, transport=transport)
        client = TestClient(app)

        r = client.get("/api/cloud/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["engine"]["gpu"]["name"], "NVIDIA L4")
        self.assertEqual(data["engine"]["gpu"]["vram_total_gb"], 24.0)

        m = client.post("/api/cloud/mode", json={"mode": "remote", "remote_url": "https://example-gpu.proxy.runpod.net"})
        self.assertEqual(m.status_code, 200)
        self.assertEqual(m.json()["mode"], "remote")
        self.assertTrue(app.state.engine.is_remote)

    def test_configured_gpu_spec_standby_and_status(self) -> None:
        mgr = CloudManager(self.cfg.data_dir)
        self.assertEqual(mgr.configured_gpu_spec()["provider"], "local")
        mgr.save({"mode": "gcp", "machine_type": "n1-standard-4-t4"})
        self.assertEqual(mgr.configured_gpu_spec(), {"provider": "gcp", "name": "NVIDIA T4", "vram_gb": 16.0})
        mgr.save({"mode": "gcp", "machine_type": "g2-standard-8"})
        self.assertEqual(mgr.configured_gpu_spec(), {"provider": "gcp", "name": "NVIDIA L4", "vram_gb": 24.0})
        mgr.save({"mode": "gcp", "machine_type": "a2-highgpu-1g"})
        self.assertEqual(mgr.configured_gpu_spec(), {"provider": "gcp", "name": "NVIDIA A100 40GB", "vram_gb": 40.0})
        mgr.save({"mode": "gcp", "machine_type": "a2-ultragpu-1g"})
        self.assertEqual(mgr.configured_gpu_spec(), {"provider": "gcp", "name": "NVIDIA A100 80GB", "vram_gb": 80.0})
        mgr.save({"mode": "runpod", "runpod_gpu_type": "NVIDIA L40S"})
        self.assertEqual(mgr.configured_gpu_spec(), {"provider": "runpod", "name": "NVIDIA L40S", "vram_gb": 48.0})

        def offline_transport(method, path, body, headers, timeout):
            raise OSError("connection refused")

        mgr.save({"mode": "gcp", "machine_type": "g2-standard-12"})
        app = create_app(config=self.cfg)
        app.state.cloud_manager = mgr
        app.state.engine = ComfyEngine(self.cfg, transport=offline_transport)
        client = TestClient(app)
        r = client.get("/api/cloud/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertFalse(data["engine"]["online"])
        self.assertEqual(data["configured_gpu"], {"provider": "gcp", "name": "NVIDIA L4", "vram_gb": 24.0})

    def test_ensure_engine_ready_wakes_gcp_standby(self) -> None:
        dummy_proc = _DummyProc()
        online_flag = {"online": False}

        def fake_run(cmd: list[str]) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def fake_popen(cmd: list[str]):
            online_flag["online"] = True
            return dummy_proc

        def transport(method, path, body, headers, timeout):
            if online_flag["online"] and path == "/system_stats":
                return 200, json.dumps({
                    "devices": [{"name": "NVIDIA L4", "vram_total": 24 * 1024**3, "vram_free": 22 * 1024**3}]
                }).encode("utf-8")
            raise OSError("offline")

        mgr = CloudManager(self.cfg.data_dir, run_fn=fake_run, popen_fn=fake_popen)
        mgr.save({"mode": "gcp", "project_id": "demo-gcp-project", "machine_type": "g2-standard-8"})
        eng = ComfyEngine(self.cfg, transport=transport)
        app = create_app(config=self.cfg)
        app.state.cloud_manager = mgr
        app.state.engine = eng
        client = TestClient(app)

        with patch.object(CloudManager, "gcloud_path", return_value="/usr/bin/gcloud"):
            r = client.post("/api/cloud/ensure_ready", json={"auto_wake_idle_min": 5})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["woke"])
        self.assertEqual(body["idle_min"], 5)
        self.assertIn("5 min", body["message"])

    def test_api_local_engine_start_and_stop(self) -> None:
        cmds: list[list[str]] = []

        def fake_run(cmd: list[str]) -> subprocess.CompletedProcess:
            cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

        mgr = CloudManager(self.cfg.data_dir, run_fn=fake_run)
        mgr.save({"mode": "gcp"})
        eng = ComfyEngine(self.cfg)
        eng.reconfigure("http://127.0.0.1:9999", is_remote=True)
        app = create_app(config=self.cfg)
        app.state.cloud_manager = mgr
        app.state.engine = eng
        client = TestClient(app)

        fake_root = self.root / "fake_app"
        fake_root.mkdir(parents=True, exist_ok=True)
        with patch("app.routes.cloud.APP_ROOT", fake_root):
            r_missing = client.post("/api/cloud/local/start")
            self.assertEqual(r_missing.status_code, 503)

            (fake_root / "ComfyUI").mkdir(parents=True, exist_ok=True)
            (fake_root / "ComfyUI" / "main.py").write_text("# comfy\n", encoding="utf-8")

            r_start = client.post("/api/cloud/local/start")
            self.assertEqual(r_start.status_code, 200)
            self.assertTrue(r_start.json()["ok"])
            self.assertEqual(r_start.json()["mode"], "local")
            self.assertEqual(mgr.config.mode, "local")
            self.assertFalse(eng.is_remote)

            r_stop = client.post("/api/cloud/local/stop")
            self.assertEqual(r_stop.status_code, 200)
            self.assertTrue(r_stop.json()["stopped"])
            self.assertEqual(len(cmds), 2)


if __name__ == "__main__":
    unittest.main()
