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


if __name__ == "__main__":
    unittest.main()
