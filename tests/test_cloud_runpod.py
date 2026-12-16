"""Tests unitarios de RunPodClient, GCP quota/auto-zone y endpoints Multi-Cloud (T30-02)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.cloud_gcp import CloudManager
from app.cloud_runpod import RUNPOD_REFERRAL_URL, VAST_REFERRAL_URL, RunPodClient, runpod_proxy_url
from app.config import EngineConfig
from app.server import create_app


class RunPodAndMultiCloudTests(unittest.TestCase):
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

    def test_runpod_validate_and_proxy_url(self) -> None:
        def fake_http(method, url, body, headers, timeout):
            if url.endswith("/pods"):
                return 200, json.dumps([{"id": "pod123", "name": "waifu", "desiredStatus": "RUNNING"}]).encode()
            if "graphql" in url:
                return 200, json.dumps({"data": {"myself": {"clientBalance": 12.5}}}).encode()
            return 404, b""

        cli = RunPodClient("rp_test_key", http_fn=fake_http)
        res = cli.validate()
        self.assertTrue(res["ok"])
        self.assertEqual(res["balance_usd"], 12.5)
        self.assertEqual(res["pods"][0]["proxy_url"], runpod_proxy_url("pod123"))

    def test_runpod_create_start_stop(self) -> None:
        seen: list[tuple[str, str]] = []

        def fake_http(method, url, body, headers, timeout):
            seen.append((method, url))
            if method == "POST" and url.endswith("/pods"):
                return 200, json.dumps({"id": "newpod9"}).encode()
            return 200, b"{}"

        cli = RunPodClient("rp_test_key", http_fn=fake_http)
        created = cli.create_pod()
        self.assertEqual(created["pod_id"], "newpod9")
        self.assertEqual(created["proxy_url"], "https://newpod9-8188.proxy.runpod.net")
        self.assertTrue(cli.start_pod("newpod9")["ok"])
        self.assertTrue(cli.stop_pod("newpod9")["stopped"])
        self.assertEqual(len(seen), 3)

    def test_gcp_check_quota_and_auto_zone_fallback(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd: list[str]) -> subprocess.CompletedProcess:
            calls.append(cmd)
            if "project-info" in cmd:
                payload = {"quotas": [{"metric": "GPUS_ALL_REGIONS", "limit": 1.0, "usage": 0.0}]}
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
            if "create" in cmd:
                if "--zone=us-east4-a" in cmd:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ZONE_RESOURCE_POOL_EXHAUSTED")
                return subprocess.CompletedProcess(cmd, 0, stdout="Created", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        mgr = CloudManager(self.cfg.data_dir, run_fn=fake_run)
        mgr.save({"project_id": "demo-proj", "zone": "us-east4-a"})
        script_dir = self.root / "gcp_scripts"
        script_dir.mkdir(parents=True, exist_ok=True)
        (script_dir / "startup_vm.sh").write_text("#!/bin/bash\n", encoding="utf-8")

        with patch.object(CloudManager, "gcloud_path", return_value="/usr/bin/gcloud"):
            q = mgr.check_quota()
            self.assertTrue(q["ok"])
            self.assertTrue(q["l4_ready"])
            created = mgr.create_vm_auto_zone(script_dir)
            self.assertTrue(created["ok"])
            self.assertEqual(created["zone"], "us-east4-c")

    def test_api_referrals_and_wizard_complete(self) -> None:
        app = create_app(config=self.cfg)
        client = TestClient(app)
        r = client.get("/api/cloud/referrals")
        self.assertEqual(r.status_code, 200)
        provs = r.json()["providers"]
        self.assertEqual(provs["runpod"]["signup_url"], RUNPOD_REFERRAL_URL)
        self.assertEqual(provs["vast"]["signup_url"], VAST_REFERRAL_URL)

        w = client.post("/api/cloud/wizard/complete")
        self.assertEqual(w.status_code, 200)
        self.assertTrue(w.json()["wizard_completed"])


if __name__ == "__main__":
    unittest.main()
