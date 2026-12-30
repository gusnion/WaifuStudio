"""Control Wan con rutas aiohttp reales, sin abrir puertos ni cargar la GPU."""

import asyncio
import importlib.util
import json
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "tools" / "custom_nodes" / "waifu_video_control" / "__init__.py"
)


class TestVideoControlNode(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        routes = web.RouteTableDef()
        self.interrupt = Mock()
        stubs = {
            "server": SimpleNamespace(PromptServer=SimpleNamespace(
                instance=SimpleNamespace(routes=routes)
            )),
            "comfy.model_management": SimpleNamespace(
                throw_exception_if_processing_interrupted=self.interrupt
            ),
        }
        spec = importlib.util.spec_from_file_location("waifu_video_control", SOURCE)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(self.module)
        self.app = web.Application()
        self.app.add_routes(routes)
        self.node = self.module.NODE_CLASS_MAPPINGS["WaifuVideoControl"]()
        self.out = {"img": object(), "block_index": 0, "transformer_options": {"total_blocks": 40}}

    def attach(self, token="abc"):
        model = Mock()
        (clone,) = self.node.patch(model, token)
        self.assertIs(clone, model.clone.return_value)
        model.set_model_patch.assert_not_called()
        callback, name = clone.set_model_patch.call_args.args
        self.assertEqual(name, "double_block")
        return callback

    async def request(self, suffix="", *, token="abc", status=200):
        method = "POST" if suffix else "GET"
        req = make_mocked_request(method, f"/waifu/video/{token}{suffix}")
        match = await self.app.router.resolve(req)
        res = await match.handler(SimpleNamespace(match_info=match))
        self.assertEqual(res.status, status)
        return json.loads(res.body)

    async def test_isolation_and_block_counts(self):
        await self.request(status=404)
        high = self.attach()
        self.assertIs(high(self.out), self.out)
        high(dict(self.out, block_index=39))
        self.assertEqual(await self.request(), {
            "state": "running", "block": 40, "blocks": 40, "passes": 1,
        })
        low = self.attach()
        low(self.out)
        self.assertEqual((await self.request())["passes"], 2)
        self.attach("def")
        await self.request("/pause", status=404)
        await self.request("/bad", token="def", status=404)
        self.assertEqual((await self.request(token="def"))["block"], 0)
        self.interrupt.assert_not_called()

    async def test_pause_waits_for_block_then_resumes_unchanged(self):
        self.attach()
        self.assertEqual((await self.request("/pause"))["state"], "pausing")
        low = self.attach()
        waiting = threading.Event()
        self.interrupt.side_effect = waiting.set
        worker = asyncio.create_task(asyncio.to_thread(low, self.out))
        try:
            self.assertTrue(await asyncio.to_thread(waiting.wait, 2))
            self.assertFalse(worker.done())
            self.assertEqual((await self.request())["state"], "paused")
            self.assertEqual((await self.request("/pause"))["state"], "paused")
        finally:
            await self.request("/resume")
        self.assertIs(await asyncio.wait_for(worker, 2), self.out)
        self.assertEqual((await self.request())["state"], "running")

    async def test_resume_before_block(self):
        callback = self.attach()
        await self.request("/pause")
        await self.request("/resume")
        self.assertIs(callback(self.out), self.out)
        self.interrupt.assert_not_called()

    async def test_cancel_while_paused(self):
        callback = self.attach()
        await self.request("/pause")
        self.interrupt.side_effect = [None, InterruptedError]
        with self.assertRaises(InterruptedError):
            await asyncio.wait_for(asyncio.to_thread(callback, self.out), 2)
        self.assertEqual((await self.request())["state"], "running")

    async def test_get_extends_pause_until_controller_disappears(self):
        callback = self.attach()
        clock = self.module.monotonic = Mock(return_value=0)
        await self.request("/pause")
        clock.return_value = 50
        await self.request()
        clock.return_value = 65
        waiting = threading.Event()
        self.interrupt.side_effect = waiting.set
        worker = asyncio.create_task(asyncio.to_thread(callback, self.out))
        try:
            self.assertTrue(await asyncio.to_thread(waiting.wait, 2))
            self.assertEqual((await self.request())["state"], "paused")
            clock.return_value = 126
            self.assertIs(await asyncio.wait_for(worker, 2), self.out)
        finally:
            await self.request("/resume")
