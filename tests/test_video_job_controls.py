"""Controles por vídeo con la cola real y un motor local simulado."""

import threading
from unittest.mock import Mock, patch

from app.engine import EngineError
from app.jobs import JobQueue
from app.routes.jobs import _JOBS
from tests.test_server_video import PNG_B64, ServerVideoTestCase


class VideoJobControlsTests(ServerVideoTestCase):
    def setUp(self):
        super().setUp()
        self.started = threading.Event()
        self.release = threading.Event()
        self.engine = Mock(video_state={"state": "running", "block": 3, "blocks": 40, "passes": 2})
        self.engine.cancel_prompt.return_value = True
        self.queue = JobQueue(self.run_video)
        self.addCleanup(self.queue.stop)
        self.addCleanup(self.release.set)
        self.client = self.make_client(queue=self.queue)

    def run_video(self, job):
        record = _JOBS[job["gen_id"]]
        tracker = Mock()
        tracker.snapshot.return_value = {"step": 2, "total": 8, "preview_seq": 7}
        tracker.percent.return_value = 25.0
        record.update(engine=self.engine, tracker=tracker, prompt_id="p1", status="running")
        self.started.set()
        self.release.wait(5)

    def submit(self):
        response = self.client.post("/api/video/generate", json={
            "engine": "wan", "image_b64": PNG_B64, "motion_positive": "She walks slowly."
        })
        self.assertEqual(response.status_code, 200)
        return response.json()["job_id"]

    def start_video(self):
        jid = self.submit()
        self.queue.start()
        self.assertTrue(self.started.wait(5))
        return jid

    def detail(self, jid):
        return self.client.get(f"/api/jobs/{jid}").json()

    def test_reanudar_un_video_pendiente_lo_mueve_al_final(self):
        first, second = self.submit(), self.submit()
        item = self.detail(first)
        self.assertEqual(item["kind"], "video")
        self.assertTrue(item["can_pause"])
        self.assertFalse(item["can_resume"])
        self.assertTrue(item["can_cancel"])
        self.assertFalse(item["is_active"])
        self.assertEqual(self.client.post(f"/api/jobs/{first}/pause").json(), {"status": "paused"})
        self.assertEqual(self.client.post(f"/api/jobs/{first}/pause").status_code, 409)
        body = self.client.get("/api/jobs").json()
        self.assertEqual((body["paused"], body["queued"], body["running"]), (1, 1, 0))
        held = body["items"][1]
        self.assertEqual(held["job_id"], first)
        self.assertTrue(held["can_resume"])
        self.assertFalse(held["is_active"])
        self.assertEqual(self.client.post(f"/api/jobs/{first}/resume").json(), {"status": "queued"})
        self.assertEqual(self.client.post(f"/api/jobs/{first}/resume").status_code, 409)
        items = self.client.get("/api/jobs").json()["items"]
        self.assertEqual([job["job_id"] for job in items], [second, first])

    def test_cancelar_en_espera_no_interrumpe_el_video_activo(self):
        active = self.start_video()
        held, ready = self.submit(), self.submit()
        self.client.post(f"/api/jobs/{held}/pause")
        for jid in (held, ready):
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").json(), {"status": "cancelled"})
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/resume").status_code, 409)
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 409)
            item = self.detail(jid)
            self.assertEqual(item["status"], "cancelled")
            self.assertEqual(self.store.get(item["gen_id"])["status"], "cancelled")
        self.assertEqual(self.queue.active_jobs(), {active: "running"})
        self.engine.interrupt.assert_not_called()
        self.engine.cancel_prompt.assert_not_called()

    def test_orden_de_cola_que_llega_tarde_no_interrumpe_el_motor(self):
        jid = self.submit()
        cancel = self.queue.cancel

        def after_start(*args, **kwargs):
            self.queue.start()
            self.assertTrue(self.started.wait(5))
            return cancel(*args, **kwargs)

        with patch.object(self.queue, "cancel", side_effect=after_start):
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 409)
        self.assertEqual(self.queue.status(jid), "running")
        self.engine.cancel_prompt.assert_not_called()
        self.engine.interrupt.assert_not_called()

    def test_tiempo_y_progreso_coinciden_en_cola_detalle_y_galeria(self):
        jid = self.start_video()
        pending = self.submit()
        self.assertIsNone(self.detail(jid)["elapsed_seconds"])
        self.engine.video_elapsed_seconds = 0.0
        self.assertEqual(self.detail(jid)["elapsed_seconds"], 0)
        self.engine.video_elapsed_seconds = 545.7
        self.engine.video_state["state"] = "paused"
        jobs = self.client.get("/api/jobs").json()["items"]
        gallery = self.client.get("/api/gallery?kind=video").json()["items"]
        live = {item["live_job"]["job_id"]: item["live_job"] for item in gallery}
        self.assertEqual(live, {item["job_id"]: item for item in jobs})
        self.assertEqual(live[jid]["status"], "paused")
        self.assertEqual(live[jid]["elapsed_seconds"], 545)
        self.assertEqual(live[jid]["elapsed_seconds"], self.detail(jid)["elapsed_seconds"])
        self.assertEqual(live[jid]["progress"]["percent"], 25.0)
        self.assertIsNone(live[pending]["elapsed_seconds"])

    def test_pausa_solicitada_confirmada_y_reanudada(self):
        jid = self.start_video()
        pending = self.submit()
        for state in ("pausing", "paused"):
            self.engine.set_video_pause.return_value = {"state": "pausing"}
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/pause").json(), {"status": "pausing"})
            self.engine.set_video_pause.assert_called_with(True)
            self.engine.video_state["state"] = state
            body = self.client.get("/api/jobs").json()
            self.assertEqual(body[state], 1)
            self.assertEqual(body["queued"], 1)
            item = body["items"][0]
            self.assertEqual(item["job_id"], jid)
            self.assertEqual(item["status"], state)
            self.assertTrue(item["is_active"])
            self.assertTrue(item["can_resume"])
            self.assertFalse(item["can_pause"])
            detail = self.detail(jid)
            self.assertEqual(detail["progress"], item["progress"])
            self.assertEqual(detail["progress"]["percent"], 25.0)
            self.assertEqual(detail["progress"]["passes"], 2)
            self.assertEqual(detail["progress"]["preview_seq"], 7)
            self.assertEqual(detail["progress"]["block"], 3)
            self.assertEqual(detail["progress"]["blocks"], 40)
            self.assertEqual(self.queue.status(pending), "queued")
            self.engine.set_video_pause.return_value = {"state": "running"}
            self.assertEqual(self.client.post(f"/api/jobs/{jid}/resume").json(), {"status": "running"})
            self.engine.set_video_pause.assert_called_with(False)
            self.engine.video_state["state"] = "running"

    def test_cancelar_video_activo_solo_dirige_la_orden_a_su_prompt(self):
        jid = self.start_video()
        self.engine.video_state["state"] = "paused"
        gen_id = self.detail(jid)["gen_id"]
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 200)
        self.engine.cancel_prompt.assert_called_once_with("p1")
        self.engine.interrupt.assert_not_called()
        self.assertTrue(_JOBS[gen_id]["tracker"].is_cancelled)
        self.release.set()
        self.queue.stop()
        self.assertEqual(self.detail(jid)["status"], "cancelled")
        self.assertEqual(self.store.get(gen_id)["status"], "cancelled")
        self.assertEqual(self.client.get("/api/jobs").json()["items"], [])

    def test_motor_sin_pausa_o_cancelacion_rechazada(self):
        jid = self.start_video()
        self.engine.video_state = {}
        self.assertFalse(self.detail(jid)["can_pause"])
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/pause").status_code, 409)
        self.engine.set_video_pause.assert_not_called()
        self.engine.video_state = {"state": "running"}
        self.engine.set_video_pause.side_effect = EngineError("No disponible")
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/pause").status_code, 409)
        self.engine.cancel_prompt.return_value = False
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 409)
        self.engine.cancel_prompt.side_effect = EngineError("Sin respuesta")
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 502)
        self.engine.interrupt.assert_not_called()
        self.assertEqual(self.detail(jid)["status"], "running")
        self.assertEqual(self.queue.status(jid), "running")

    def test_solo_videos_pendientes_o_en_ejecucion(self):
        job = {"gen_id": self.store.add("m", "p")}
        image = self.queue.submit(job)
        self.client.app.state.jobs[image] = job
        self.assertFalse(self.detail(image)["can_pause"])
        for action in ("pause", "resume"):
            self.assertEqual(self.client.post(f"/api/jobs/inexistente/{action}").status_code, 404)
            self.assertEqual(self.client.post(f"/api/jobs/{image}/{action}").status_code, 409)
        jid = self.submit()
        self.store.update(self.detail(jid)["gen_id"], status="done")
        self.assertEqual(self.client.post(f"/api/jobs/{jid}/cancel").status_code, 409)


class VideoSubmitRaceTests(ServerVideoTestCase):
    @patch("app.video.ProgressTracker")
    def test_cancelar_durante_submit_espera_el_prompt_correcto(self, tracker):
        submitting = threading.Event()
        release = threading.Event()

        def submit(_graph):
            submitting.set()
            release.wait(5)
            return "prompt-tardio"

        tracker.return_value.snapshot.return_value = {}
        tracker.return_value.percent.return_value = None
        engine = Mock(video_state={}, is_remote=False)
        engine.submit.side_effect = submit
        engine.cancel_prompt.return_value = True
        client = self.make_client(engine_factory=lambda: engine)
        queue = client.app.state.queue
        queue.start()
        try:
            response = client.post("/api/video/generate", json={
                "engine": "wan", "image_b64": PNG_B64, "motion_positive": "She walks slowly."
            })
            jid = response.json()["job_id"]
            self.assertTrue(submitting.wait(5))
            self.assertEqual(client.post(f"/api/jobs/{jid}/cancel").status_code, 200)
            engine.cancel_prompt.assert_not_called()
        finally:
            release.set()
            queue.stop()
        engine.cancel_prompt.assert_called_once_with("prompt-tardio")
        engine.interrupt.assert_not_called()
        engine.wait.assert_not_called()
        item = client.get(f"/api/jobs/{jid}").json()
        self.assertEqual(item["status"], "cancelled")
        self.assertEqual(item["outputs"], [])
        self.assertEqual(self.store.get(item["gen_id"])["status"], "cancelled")
