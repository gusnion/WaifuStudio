"""Cierre local desde el navegador. Nunca se detienen servicios reales."""

import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from tests.test_server import ServerTestCase


class ShutdownTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        app = self.make_client().app
        self.state = app.state
        self.state.shutdown_server = Mock()
        self.headers = {"Origin": "http://127.0.0.1:8765", "X-Waifu-Action": "shutdown"}
        self.client = TestClient(app, base_url=self.headers["Origin"], client=("127.0.0.1", 49900))
        self.addCleanup(self.client.close)
        command = patch("app.routes.system.subprocess.run")
        self.stop = command.start()
        self.addCleanup(command.stop)
        self.stop.return_value = subprocess.CompletedProcess([], 0)

    def shutdown(self):
        return self.client.post("/api/shutdown", headers=self.headers)

    def test_solo_lanzador_local_y_mismo_origen(self):
        self.assertIn('id="btn-shutdown"', self.client.get("/").text)
        self.assertEqual(self.client.get("/api/shutdown").status_code, 405)
        for extra in (
            {"Origin": "null"}, {"Origin": "http://127.0.0.1:8188"},
            {"Host": "external.invalid", "Origin": "http://external.invalid"},
            {"X-Forwarded-For": "127.0.0.1"}, {"X-Waifu-Action": "other"},
        ):
            with self.subTest(extra=extra):
                response = self.client.post("/api/shutdown", headers={**self.headers, **extra})
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post("/api/shutdown").status_code, 403)
        with TestClient(self.client.app, base_url=self.headers["Origin"], client=("192.0.2.1", 4000)) as remote:
            self.assertEqual(remote.post("/api/shutdown", headers=self.headers).status_code, 403)
            self.assertNotIn('id="btn-shutdown"', remote.get("/").text)
        self.state.shutdown_server = None
        self.assertNotIn('id="btn-shutdown"', self.client.get("/").text)
        self.assertEqual(self.shutdown().status_code, 403)
        self.stop.assert_not_called()

    def test_bloquea_cola_pausa_y_descarga(self):
        job = self.state.queue.submit({})
        self.assertEqual(self.shutdown().status_code, 409)
        self.state.queue.pause(job)
        self.assertEqual(self.shutdown().status_code, 409)
        self.state.queue.cancel(job)
        self.state.model_hub = Mock()
        self.state.model_hub.list_jobs.return_value = [{"status": "downloading"}]
        self.assertEqual(self.shutdown().status_code, 409)
        self.stop.assert_not_called()
        self.state.shutdown_server.assert_not_called()

    def test_error_o_cola_comfy_ocupada_permite_reintentar(self):
        self.stop.side_effect = [
            subprocess.CompletedProcess([], 3), subprocess.CompletedProcess([], 1),
            subprocess.TimeoutExpired("powershell", 25), OSError(), subprocess.CompletedProcess([], 0),
        ]
        for expected in (409, 503, 503, 503):
            self.assertEqual(self.shutdown().status_code, expected)
            self.assertFalse(self.state.shutting_down)
            self.state.shutdown_server.assert_not_called()
        self.assertEqual(self.shutdown().status_code, 202)
        self.state.shutdown_server.assert_called_once_with()
        self.assertTrue(self.stop.call_args.args[0][-2].endswith("stop_engine.ps1"))

    def test_cierre_y_escritura_se_excluyen(self):
        entered = threading.Event()
        release = threading.Event()

        def block(*args, **kwargs):
            entered.set()
            release.wait(5)
            return subprocess.CompletedProcess([], 0)

        @self.client.app.post("/test/submit")
        def submit():
            block()
            return {"ok": True}

        with self.client, ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.client.post, "/test/submit")
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.shutdown().status_code, 409)
                self.stop.assert_not_called()
            finally:
                release.set()
            self.assertEqual(future.result().status_code, 200)
            entered.clear()
            release.clear()
            self.stop.side_effect = block
            future = pool.submit(self.shutdown)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.shutdown().status_code, 409)
                self.assertEqual(self.client.post("/test/submit").status_code, 503)
            finally:
                release.set()
            response = future.result()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"ok": True})
        self.state.shutdown_server.assert_called_once_with()
        self.stop.assert_called_once()
