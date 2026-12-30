"""Integración local de control de vídeo. No requiere GPU ni servidor."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.engine import ComfyEngine, EngineError, JobCancelledError
from app.video import _attach_wan_control


class VideoEngineControlTests(unittest.TestCase):
    def setUp(self):
        config = SimpleNamespace(comfy_url="http://localhost:8288", comfy_output_dir=Path("."))
        self.calls = []
        self.responses = []

        def transport(method, path, body, headers, timeout):
            self.calls.append((method, path))
            code, data = self.responses.pop(0)
            return code, json.dumps(data).encode()

        self.engine = ComfyEngine(config, transport=transport, poll_s=0, history_timeout_s=5)

    def enable(self):
        self.responses.append((200, {"WaifuVideoControl": {}}))
        token = self.engine.enable_video_control()
        self.assertTrue(token)
        return token

    def test_wan_connects_both_models_without_changing_sampler_options(self):
        token = self.enable()
        graph = {
            "12": {"class_type": "KSamplerAdvanced", "inputs": {"model": ["10", 0], "steps": 30}},
            "13": {"class_type": "KSamplerAdvanced", "inputs": {"model": ["11", 0], "steps": 30}},
            "32": {"class_type": "MMAudioSampler", "inputs": {}},
        }
        _attach_wan_control(graph, token)
        for sampler, source in (("12", "10"), ("13", "11")):
            target = graph[sampler]["inputs"]
            control = graph[target["model"][0]]
            self.assertEqual(target["steps"], 30)
            self.assertEqual(control["class_type"], "WaifuVideoControl")
            self.assertEqual(control["inputs"], {"model": [source, 0], "token": token})
        self.assertEqual(graph["32"]["inputs"], {})

    def test_legacy_and_remote_fallback(self):
        self.responses.append((200, {}))
        self.assertIsNone(self.engine.enable_video_control())
        self.engine.is_remote = True
        self.assertIsNone(self.engine.enable_video_control())
        with self.assertRaises(EngineError):
            self.engine.set_video_pause(True)
        self.assertEqual(self.calls, [("GET", "/object_info/WaifuVideoControl")])

    def test_pause_ack_and_progress_prevent_false_timeout(self):
        token = self.enable()
        self.responses.extend([
            (200, {"state": "pausing"}),
            (200, {}), (200, {"state": "paused", "block": 7, "blocks": 40}),
            (200, {}), (200, {"state": "paused", "block": 7, "blocks": 40}),
            (200, {}), (200, {"state": "running", "block": 8, "blocks": 40}),
            (200, {"p": {"status": {"status_str": "success"}}}),
        ])
        self.assertEqual(self.engine.set_video_pause(True)["state"], "pausing")
        self.assertEqual(self.calls[-1], ("POST", f"/waifu/video/{token}/pause"))
        with patch("app.engine.time.monotonic", side_effect=[0, 1, 1, 11, 11, 15, 17]):
            self.engine.wait("p")
        self.assertEqual(self.engine.video_state["block"], 8)
        self.assertEqual(self.calls.count(("GET", f"/waifu/video/{token}")), 3)

    def test_cancelling_one_prompt_never_interrupts_the_next(self):
        self.responses.extend([(200, {"cancelled": False}), (200, {"cancelled": True})])
        self.assertFalse(self.engine.cancel_prompt("finished"))
        self.assertTrue(self.engine.cancel_prompt("one/only"))
        with self.assertRaises(JobCancelledError):
            self.engine.wait("one/only")
        self.assertEqual(self.calls, [
            ("POST", "/api/jobs/finished/cancel"),
            ("POST", "/api/jobs/one%2Fonly/cancel"),
        ])
