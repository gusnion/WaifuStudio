"""Control Wan con rutas aiohttp reales, sin abrir puertos ni cargar la GPU."""

import asyncio
import importlib.util
import json
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch, sentinel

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
        self.wan = self.module.NODE_CLASS_MAPPINGS["WaifuWanConditioning"]()
        self.out = {"img": object(), "block_index": 0, "transformer_options": {"total_blocks": 40}}

    @unittest.skipUnless(importlib.util.find_spec("torch"), "Requiere PyTorch de ComfyUI")
    def test_mascara_recorta_y_conserva_el_exterior_en_cada_fotograma(self):
        import torch

        node = self.module.NODE_CLASS_MAPPINGS["WaifuWanMotionMask"]()
        source = torch.linspace(0.1, 0.4, 12).view(1, 1, 12, 1).expand(1, 8, 12, 3)
        frames = torch.tensor([0.7, 0.9]).view(2, 1, 1, 1).expand(2, 8, 8, 3)
        mask = torch.zeros_like(source)
        mask[:, :, 6:] = 1

        def crop(image, width, height, method, mode):
            self.assertEqual((width, height, method, mode), (8, 8, "bilinear", "center"))
            self.assertEqual(image.shape[0], 1)
            return image[..., 2:-2]

        with patch.dict(sys.modules, {"comfy.utils": SimpleNamespace(common_upscale=crop)}):
            (output,) = node.composite(source, frames, mask)
            (white,) = node.composite(source, frames, torch.ones_like(mask))
        self.assertTrue(torch.equal(white, frames))
        self.assertEqual(output.shape, frames.shape)
        self.assertTrue(torch.equal(output[:, :, :4], source[:, :, 2:6].expand(2, -1, -1, -1)))
        self.assertTrue(torch.equal(output[:, :, 5:], frames[:, :, 5:]))
        self.assertTrue((output[:, :, 4] > source[:, :, 6]).all())
        self.assertTrue((output[:, :, 4] < frames[:, :, 4]).all())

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

    def encode_wan(self, *results, positive="positivo", negative="negativo", model=1):
        self.clip = SimpleNamespace(patcher=object())
        self.load_clip = Mock(return_value=(self.clip,))
        self.encode = Mock(side_effect=results)
        self.unload = Mock()
        stubs = {
            "nodes": SimpleNamespace(
                CLIPLoader=Mock(return_value=SimpleNamespace(load_clip=self.load_clip)),
                CLIPTextEncode=Mock(return_value=SimpleNamespace(encode=self.encode)),
            ),
            "comfy.model_management": SimpleNamespace(unload_model_and_clones=self.unload),
        }
        with patch.dict(sys.modules, stubs), patch("gc.collect"), patch.object(
            self.wan, "IS_CHANGED", return_value=("umt5.safetensors", 1024, model)
        ):
            return self.wan.encode("umt5.safetensors", positive, negative)

    def test_wan_reuses_only_last_cpu_pair_for_same_texts_and_model(self):
        tensor = Mock()
        tensor.device.type = "cpu"
        tensor.untyped_storage.return_value.nbytes.return_value = 4096
        results = ([[tensor, {"pooled_output": None}]],), ([[tensor, {}]],)
        first = self.encode_wan(*results)
        self.assertEqual(self.encode_wan(), first)
        self.load_clip.assert_not_called()
        for changes in ({"positive": "otro"}, {}, {"negative": "otro"}, {}, {"model": 2}):
            with self.subTest(changes=changes):
                self.encode_wan(*results, **changes)
                self.load_clip.assert_called_once()

    def test_wan_does_not_keep_device_tensors_large_storage_or_embeddings(self):
        cpu, other = Mock(), Mock()
        cpu.device.type = "cpu"
        cpu.untyped_storage.return_value.nbytes.return_value = 4096
        for device, size, text in (
            ("cuda", 4096, "texto"),
            ("cpu", 32 * 1024 * 1024, "texto"),
            ("cpu", 4096, "embedding:prueba"),
        ):
            with self.subTest(device=device, size=size, text=text):
                other.device.type = device
                other.untyped_storage.return_value.nbytes.return_value = size
                results = ([[cpu, {"pooled_output": other}]],), ([[cpu, {}]],)
                self.encode_wan(*results, positive=text)
                self.encode_wan(*results, positive=text)
                self.load_clip.assert_called_once()

    def test_wan_returns_original_conditioning_and_releases_only_encoder(self):
        positive = [[sentinel.positive, {"pooled_output": sentinel.pooled}]]
        negative = [[sentinel.negative, {}]]
        pos, neg = self.encode_wan((positive,), (negative,))
        self.load_clip.assert_called_once_with("umt5.safetensors", type="wan")
        self.assertEqual(self.encode.call_args_list, [
            call(self.clip, "positivo"), call(self.clip, "negativo"),
        ])
        self.assertIs(pos, positive)
        self.assertIs(neg, negative)
        self.assertIs(pos[0][0], sentinel.positive)
        self.assertIs(neg[0][0], sentinel.negative)
        self.unload.assert_called_once_with(self.clip.patcher, unload_additional_models=False)

    def test_wan_interrupt_between_prompts_releases_encoder(self):
        self.interrupt.side_effect = InterruptedError("cancelado")
        with self.assertRaisesRegex(InterruptedError, "cancelado"):
            self.encode_wan((sentinel.positive,))
        self.encode.assert_called_once_with(self.clip, "positivo")
        self.unload.assert_called_once_with(self.clip.patcher, unload_additional_models=False)

    def test_wan_encode_error_releases_encoder(self):
        with self.assertRaisesRegex(RuntimeError, "fallo del codificador"):
            self.encode_wan((sentinel.positive,), RuntimeError("fallo del codificador"))
        self.unload.assert_called_once_with(self.clip.patcher, unload_additional_models=False)

    def test_wan_fingerprint_changes_when_encoder_is_replaced(self):
        node = self.module.NODE_CLASS_MAPPINGS["WaifuWanConditioning"]
        resolve = Mock(return_value="modelos/umt5.safetensors")
        stat = SimpleNamespace(st_size=1024, st_mtime_ns=100)
        args = ("umt5.safetensors", "positivo", "negativo")
        with patch.dict(sys.modules, {
            "folder_paths": SimpleNamespace(get_full_path_or_raise=resolve),
        }), patch("os.stat", return_value=stat):
            original = node.IS_CHANGED(*args)
            resolve.assert_called_once_with("text_encoders", args[0])
            self.assertEqual(original, node.IS_CHANGED(*args))
            stat.st_mtime_ns += 1
            self.assertNotEqual(original, node.IS_CHANGED(*args))
            stat.st_mtime_ns -= 1
            stat.st_size += 1
            self.assertNotEqual(original, node.IS_CHANGED(*args))
