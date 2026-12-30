"""Tests CPU de los endpoints de video (F4). Sin red, GPU ni LLM real."""

from __future__ import annotations

import base64
import json
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import server as server_module
from app.config import EngineConfig
from app.engine import ComfyEngine, EngineError, JobCancelledError
from app.h3_prompt import SYS_PROMPT_H3, SYS_PROMPT_H3_REF2VA, SYS_PROMPT_H3_VISION
from app.h3_presets import h3_template_path, resolve_h3_profile
from app.jobs import JobQueue
from app.motion import MOTION_NEGATIVE, SYS_PROMPT_MOTION
from app.registry import ModelRegistry
from app.server import create_app
from app.store import Store
from app.video import (
    H3_TEMPLATE_PATH,
    WAN_FLF_TEMPLATE_PATH,
    WAN_TEMPLATE_PATH,
    concat_videos,
    extract_last_frame,
    run_video_generation,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"waifu-fake-png"
MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"waifu-fake-mp4"
PNG_B64 = base64.b64encode(PNG_BYTES).decode("ascii")


class FakeLLM:
    def __init__(self, output: str = "She walks slowly.") -> None:
        self.output = output
        self.calls: list[tuple[str, Any]] = []

    def __call__(self, system: str, user: Any) -> str:
        self.calls.append((system, user))
        return self.output


class RecordingQueue:
    """Cola inyectada que solo registra los jobs (no arranca worker)."""

    def __init__(self) -> None:
        self.jobs: list[dict] = []

    def submit(self, job: dict) -> str:
        self.jobs.append(job)
        return f"job-{len(self.jobs)}"


class StatusQueue:
    """Cola inyectada con estados mutables (patron de test_server.py)."""

    def __init__(self) -> None:
        self.jobs: list[dict] = []
        self.statuses: dict[str, str] = {}

    def submit(self, job: dict) -> str:
        self.jobs.append(job)
        job_id = f"job-{len(self.jobs)}"
        self.statuses[job_id] = "queued"
        return job_id

    def status(self, job_id: str) -> str:
        if job_id not in self.statuses:
            raise EngineError(f"job desconocido: {job_id!r}")
        return self.statuses[job_id]


class FakeCancelEngine:
    """Engine falso que registra delete_queued/interrupt sin red."""

    client_id = "cancel-cid"

    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.interrupts = 0

    def delete_queued(self, prompt_id: str) -> bool:
        self.deleted.append(prompt_id)
        return True

    def interrupt(self) -> bool:
        self.interrupts += 1
        return True


class FakeVideoTransport:
    def __init__(self, config, *, output_name="clip.mp4", write_output=True):
        self.config = config
        self.output_name = output_name
        self.write_output = write_output
        self.submits = []

    def __call__(self, method, path, body=None, headers=None, timeout=None):
        if method == "POST" and path == "/prompt":
            self.submits.append(json.loads(body.decode("utf-8")))
            return 200, b'{"prompt_id": "p1"}'
        if method == "GET" and path == "/history/p1":
            if self.write_output:
                self.config.comfy_output_dir.mkdir(parents=True, exist_ok=True)
                (self.config.comfy_output_dir / self.output_name).write_bytes(MP4_BYTES)
            return 200, json.dumps(
                {
                    "p1": {
                        "status": {"status_str": "success"},
                        "outputs": {
                            "92": {
                                "videos": [
                                    {
                                        "filename": self.output_name,
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                }
            ).encode("utf-8")
        raise AssertionError(f"transporte inesperado: {method} {path}")


class ServerVideoTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = EngineConfig(
            comfy_root=self.root / "comfy",
            comfy_url="http://127.0.0.1:1",
            data_dir=self.root / "data",
        )
        self.store = Store(self.config.data_dir / "waifu.db")
        self.store.init()
        self.registry = ModelRegistry.load(
            Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "models.json"
        )
        server_module._JOBS.clear()
        self.addCleanup(server_module._JOBS.clear)

    def make_client(self, **kwargs) -> TestClient:
        kwargs.setdefault("config", self.config)
        kwargs.setdefault("store", self.store)
        kwargs.setdefault("registry", self.registry)
        kwargs.setdefault("start_worker", False)
        client = TestClient(create_app(**kwargs))
        self.addCleanup(client.close)
        return client

    def input_files(self) -> list[Path]:
        input_dir = self.config.comfy_root / "input"
        return sorted(input_dir.glob("*.png")) if input_dir.is_dir() else []


class MotionRouteTests(ServerVideoTestCase):
    def test_la_cola_responde_mientras_el_llm_genera_movimiento(self):
        started = threading.Event()
        release = threading.Event()

        def slow_llm(*args, **kwargs):
            started.set()
            release.wait(5)
            return "Slow zoom."

        # El contexto comparte el mismo bucle de eventos entre las dos peticiones.
        with self.make_client(llm=slow_llm) as client, ThreadPoolExecutor(max_workers=2) as pool:
            motion = pool.submit(client.post, "/api/motion", json={"text": "zoom"})
            try:
                self.assertTrue(started.wait(2))
                queue = pool.submit(client.get, "/api/jobs").result(timeout=2)
                self.assertEqual(queue.status_code, 200)
                self.assertIn("items", queue.json())
                self.assertFalse(motion.done())
            finally:
                release.set()
            self.assertEqual(motion.result(timeout=2).status_code, 200)

    def test_sin_llm_503(self):
        response = self.make_client().post("/api/motion", json={"text": "la chica camina"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "LLM no disponible"})

    def test_ok_devuelve_positivo_y_negativo_fijo(self):
        llm = FakeLLM()
        client = self.make_client(llm=llm)
        response = client.post(
            "/api/motion", json={"text": "la chica camina", "rating": "nsfw"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"motion_positive": "She walks slowly.", "motion_negative": MOTION_NEGATIVE},
        )
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_MOTION)
        self.assertIn("movimiento: la chica camina", user)

    def test_rating_por_defecto_nsfw(self):
        llm = FakeLLM()
        response = self.make_client(llm=llm).post("/api/motion", json={"text": "camina"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("rating: nsfw", llm.calls[0][1])

    def test_texto_vacio_400(self):
        client = self.make_client(llm=FakeLLM())
        for text in ("", "   "):
            with self.subTest(text=text):
                response = client.post("/api/motion", json={"text": text})
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())

    def test_rating_invalido_400(self):
        response = self.make_client(llm=FakeLLM()).post(
            "/api/motion", json={"text": "camina", "rating": "explicit"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


class H3PromptRouteTests(ServerVideoTestCase):
    H3_OUTPUT = (
        "integrated_multimodal_description: 1girl walks by the sea at sunset\n"
        "overall_soundscape: waves and wind\n"
        "non_diegetic_music: None"
    )

    def test_sin_llm_503(self):
        response = self.make_client().post(
            "/api/video/h3_prompt", json={"text": "la chica camina"}
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "LLM no disponible"})

    def test_ok_devuelve_tres_bloques(self):
        llm = FakeLLM(self.H3_OUTPUT)
        response = self.make_client(llm=llm).post(
            "/api/video/h3_prompt",
            json={"text": "la chica camina", "rating": "nsfw"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"h3_prompt": self.H3_OUTPUT})
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_H3)
        self.assertIn("escena: la chica camina", user)
        self.assertIn("rating: nsfw", user)

    def test_rating_por_defecto_nsfw(self):
        llm = FakeLLM(self.H3_OUTPUT)
        response = self.make_client(llm=llm).post(
            "/api/video/h3_prompt", json={"text": "camina"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("rating: nsfw", llm.calls[0][1])

    def test_texto_vacio_400(self):
        client = self.make_client(llm=FakeLLM(self.H3_OUTPUT))
        for text in ("", "   "):
            with self.subTest(text=text):
                response = client.post("/api/video/h3_prompt", json={"text": text})
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())

    def test_rating_invalido_400(self):
        response = self.make_client(llm=FakeLLM(self.H3_OUTPUT)).post(
            "/api/video/h3_prompt", json={"text": "camina", "rating": "explicit"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

    def test_strength_invalido_400(self):
        response = self.make_client(llm=FakeLLM(self.H3_OUTPUT)).post(
            "/api/video/h3_prompt", json={"text": "camina", "strength": "desconocido"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())
        self.assertIn("strength invalido", response.json()["error"])

    def test_strength_presets_ok(self):
        for st in ("fiel", "balanceado", "creativo"):
            with self.subTest(strength=st):
                llm = FakeLLM(self.H3_OUTPUT)
                response = self.make_client(llm=llm).post(
                    "/api/video/h3_prompt", json={"text": "camina", "strength": st}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"h3_prompt": self.H3_OUTPUT})
                self.assertIn(f"Modo: {st}", llm.calls[0][1])

    def test_ok_con_image_b64_envia_multimodal(self):
        llm = FakeLLM(self.H3_OUTPUT)
        response = self.make_client(llm=llm).post(
            "/api/video/h3_prompt",
            json={"text": "la chica camina", "rating": "nsfw", "image_b64": "abc123test"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"h3_prompt": self.H3_OUTPUT})
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_H3_VISION)
        self.assertIsInstance(user, list)
        self.assertEqual(len(user), 2)
        self.assertEqual(user[0]["type"], "text")
        self.assertIn("escena: la chica camina", user[0]["text"])
        self.assertIn("primer fotograma", user[0]["text"])
        self.assertEqual(user[1]["type"], "image_url")
        self.assertEqual(user[1]["image_url"]["url"], "data:image/jpeg;base64,abc123test")

    def test_image_b64_null_o_vacio_mantiene_texto_plano(self):
        for img_val in (None, "", "   "):
            with self.subTest(img_val=img_val):
                llm = FakeLLM(self.H3_OUTPUT)
                response = self.make_client(llm=llm).post(
                    "/api/video/h3_prompt",
                    json={"text": "camina", "image_b64": img_val},
                )
                self.assertEqual(response.status_code, 200)
                system, user = llm.calls[0]
                self.assertEqual(system, SYS_PROMPT_H3)
                self.assertIsInstance(user, str)
                self.assertIn("escena: camina", user)

    def test_image_b64_no_string_coaccionado_a_texto(self):
        llm = FakeLLM(self.H3_OUTPUT)
        response = self.make_client(llm=llm).post(
            "/api/video/h3_prompt",
            json={"text": "camina", "image_b64": 12345},
        )
        self.assertEqual(response.status_code, 200)
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_H3)
        self.assertIsInstance(user, str)

    def test_ok_con_images_b64_multiples_envia_ref2va(self):
        llm = FakeLLM(self.H3_OUTPUT)
        response = self.make_client(llm=llm).post(
            "/api/video/h3_prompt",
            json={
                "text": "la waifu sonríe en la playa",
                "rating": "nsfw",
                "images_b64": ["img_a_b64", "img_b_b64"],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"h3_prompt": self.H3_OUTPUT})
        system, user = llm.calls[0]
        self.assertEqual(system, SYS_PROMPT_H3_REF2VA)
        self.assertIsInstance(user, list)
        self.assertEqual(len(user), 3)
        self.assertEqual(user[0]["type"], "text")
        self.assertIn("escena: la waifu sonríe en la playa", user[0]["text"])
        self.assertEqual(user[1]["type"], "image_url")
        self.assertEqual(user[1]["image_url"]["url"], "data:image/jpeg;base64,img_a_b64")
        self.assertEqual(user[2]["type"], "image_url")
        self.assertEqual(user[2]["image_url"]["url"], "data:image/jpeg;base64,img_b_b64")



class VideoGenerateValidationTests(ServerVideoTestCase):
    def payload(self, **overrides) -> dict:
        data = {
            "engine": "wan",
            "image_b64": PNG_B64,
            "motion_positive": "She walks slowly.",
            "aspect": "vertical",
            "seed": 5,
        }
        data.update(overrides)
        return data

    def assert_400(self, payload: dict) -> None:
        response = self.make_client().post("/api/video/generate", json=payload)
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())

    def test_engine_invalido_400(self):
        self.assert_400(self.payload(engine="nope"))
        self.assert_400(self.payload(engine=None))

    def test_wan_sin_motion_positive_400(self):
        for value in (None, "", "   "):
            with self.subTest(value=value):
                self.assert_400(self.payload(motion_positive=value))

    def test_wan_optimize_solo_acepta_booleanos(self):
        for value in ("false", 1, None):
            self.assert_400(self.payload(wan_optimize=value))

    def test_aspect_invalido_400(self):
        self.assert_400(self.payload(aspect="cuadrado"))

    def test_image_b64_requerida_o_invalida_400(self):
        self.assert_400(self.payload(image_b64=None))
        self.assert_400(self.payload(image_b64="  "))
        self.assert_400(self.payload(image_b64="%%%no-base64%%%"))

    def test_h3_sin_prompt_400(self):
        self.assert_400(
            self.payload(
                engine="h3", last_image_b64=PNG_B64, prompt="", motion_positive=""
            )
        )

    def test_h3_i2v_sin_last_es_valido_y_un_solo_frame(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json=self.payload(
                engine="h3", last_image_b64=None, prompt="p descripcion"
            ),
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["mode"], "i2v")
        self.assertIsNone(job["last_image_name"])
        self.assertEqual(len(self.input_files()), 1)
        self.assertEqual(self.store.list()[0]["params"]["mode"], "i2v")

    def test_h3_flf2v_last_invalida_400(self):
        self.assert_400(
            self.payload(
                engine="h3", mode="flf2v", last_image_b64="%%%mal%%%", prompt="p"
            )
        )

    def test_seed_invalida_400(self):
        self.assert_400(self.payload(seed="abc"))
        self.assert_400(self.payload(seed=True))

    def test_validaciones_no_escriben_imagenes(self):
        client = self.make_client()
        client.post("/api/video/generate", json=self.payload(engine="nope"))
        client.post("/api/video/generate", json=self.payload(image_b64="%%%mal%%%"))
        client.post("/api/video/generate", json=self.payload(engine="h3", prompt=""))
        self.assertEqual(self.input_files(), [])
        self.assertEqual(self.store.count(), 0)

    def test_mode_invalido_400(self):
        for value in ("nope", 5):
            with self.subTest(value=value):
                self.assert_400(self.payload(mode=value))

    def test_flf2v_sin_last_image_400(self):
        self.assert_400(
            {
                "mode": "flf2v",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
            }
        )
        self.assert_400(self.payload(mode="flf2v", last_image_b64=None))
        self.assert_400(self.payload(mode="flf2v", last_image_b64="%%%mal%%%"))

    def test_ref2va_sin_referencias_400(self):
        self.assert_400(
            {
                "engine": "h3",
                "mode": "ref2va",
                "prompt": "prompt de prueba",
                "image_b64": None,
                "ref_images_b64": [],
            }
        )


    def test_h3_flf2v_encola_dos_frames(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json=self.payload(
                engine="h3", mode="flf2v", last_image_b64=PNG_B64, prompt="p"
            ),
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["mode"], "flf2v")
        self.assertIsNotNone(job["last_image_name"])
        self.assertEqual(len(self.input_files()), 2)
        self.assertNotEqual(job["image_name"], job["last_image_name"])

    def test_seconds_fuera_de_rango_o_invalidos_400(self):
        for value in (0, 0.5, 16, 20, -1, "abc", True):
            with self.subTest(value=value):
                self.assert_400(self.payload(seconds=value))

    def test_motion_negative_no_str_400(self):
        self.assert_400(self.payload(motion_negative=123))

    def test_preset_desconocido_o_no_str_400(self):
        for value in ("nope", "RAPIDO", 5, True):
            with self.subTest(value=value):
                self.assert_400(self.payload(preset=value))

    def test_h3_con_preset_400(self):
        self.assert_400(
            self.payload(
                engine="h3", preset="rapido", last_image_b64=PNG_B64, prompt="p"
            )
        )
        self.assert_400(self.payload(engine="h3", preset="calidad"))

    def test_h3_profile_invalido_400(self):
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        for value in ("nope", "REFERENCIA", 5, True):
            with self.subTest(value=value):
                self.assert_400(self.payload(**base, profile=value))

    def test_h3_variant_invalido_400(self):
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        for value in ("nope", "TURBO8", 5, True, ["turbo8"]):
            with self.subTest(value=value):
                self.assert_400(self.payload(**base, variant=value))

    def test_h3_sage_invalido_400(self):
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        for value in (1, "si", "true", []):
            with self.subTest(value=value):
                self.assert_400(self.payload(**base, sage=value))

    def test_h3_seconds_no_permitidos_400(self):
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        for value in (0, 6, 7, 15.5, 16, -1, "8", True, "abc"):
            with self.subTest(value=value):
                self.assert_400(self.payload(**base, seconds=value))

    def test_h3_tamano_invalido_400(self):
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        for override in (
            {"width": 600, "height": 1024},
            {"width": 4096, "height": 1024},
            {"width": 1024, "height": 1024},
            {"width": 576},
            {"height": 1024},
            {"width": "576", "height": 1024},
            {"width": 576, "height": "1024"},
        ):
            with self.subTest(override=override):
                self.assert_400(self.payload(**base, **override))

    def test_h3_validaciones_no_escriben_imagenes(self):
        client = self.make_client()
        base = {"engine": "h3", "last_image_b64": PNG_B64, "prompt": "p"}
        client.post("/api/video/generate", json=self.payload(**base, profile="nope"))
        client.post("/api/video/generate", json=self.payload(**base, seconds=6))
        client.post(
            "/api/video/generate",
            json=self.payload(**base, width=4096, height=1024),
        )
        client.post("/api/video/generate", json=self.payload(**base, variant="nope"))
        client.post("/api/video/generate", json=self.payload(**base, sage="si"))
        self.assertEqual(self.input_files(), [])
        self.assertEqual(self.store.count(), 0)

    def test_overrides_de_muestreo_invalidos_400(self):
        cases = (
            {"sampler_name": "nope"},
            {"scheduler": "nope"},
            {"steps": 0},
            {"steps": 201},
            {"steps": True},
            {"steps": 20.5},
            {"shift": 0},
            {"shift": -1},
            {"shift": True},
            {"shift": "8"},
        )
        for override in cases:
            with self.subTest(override=override):
                self.assert_400(self.payload(**override))

    def test_preset_y_overrides_validos_no_escriben_si_falla_otra_cosa(self):
        self.assert_400(self.payload(preset="calidad", image_b64="%%%mal%%%"))
        self.assertEqual(self.input_files(), [])
        self.assertEqual(self.store.count(), 0)

    def test_h3_perfil_variante_incompatible_400(self):
        # vdn sólo acepta vdn8
        self.assert_400(
            self.payload(
                engine="h3",
                prompt="p",
                profile="vdn",
                variant="turbo4",
            )
        )
        # referencia no acepta vdn8
        self.assert_400(
            self.payload(
                engine="h3",
                prompt="p",
                profile="referencia",
                variant="vdn8",
            )
        )
        # calidad no acepta vdn8
        self.assert_400(
            self.payload(
                engine="h3",
                prompt="p",
                profile="calidad",
                variant="vdn8",
            )
        )

    def test_h3_vdn_sin_pesos_instalados_400(self):
        with patch("app.server.is_vdn_installed", return_value=False):
            res = self.make_client().post(
                "/api/video/generate",
                json=self.payload(
                    engine="h3",
                    prompt="p",
                    profile="vdn",
                    variant="vdn8",
                ),
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn("pesos de VDN deben instalarse previamente", res.json()["error"])


class VideoPresetsApiTests(ServerVideoTestCase):
    def test_lista_de_presets(self):
        response = self.make_client().get("/api/video/presets")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        items = data["items"]
        self.assertEqual(data["presets"], items)
        self.assertEqual([item["id"] for item in items], ["rapido", "estandar", "calidad"])
        for item in items:
            with self.subTest(preset=item["id"]):
                for field in (
                    "id",
                    "label",
                    "note",
                    "sampler",
                    "scheduler",
                    "steps",
                    "shift",
                    "profile",
                    "vertical",
                    "horizontal",
                ):
                    self.assertIn(field, item)
                self.assertIn("pasos", item["note"])
                self.assertEqual(
                    item["profile"],
                    {
                        "sampler": item["sampler"],
                        "scheduler": item["scheduler"],
                        "steps": item["steps"],
                        "shift": item["shift"],
                    },
                )
        self.assertEqual(items[0]["label"], "Rápido")
        self.assertEqual(items[0]["profile"]["steps"], 4)
        self.assertEqual(items[1]["label"], "Estándar")
        self.assertEqual(items[1]["profile"]["steps"], 12)
        self.assertEqual(items[2]["label"], "Calidad")
        self.assertEqual(items[2]["profile"]["sampler"], "er_sde")
        self.assertEqual(items[2]["profile"]["steps"], 30)


class H3ProfilesApiTests(ServerVideoTestCase):
    def test_catalogo_de_perfiles(self):
        response = self.make_client().get("/api/video/h3_profiles")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["profiles"], data["items"])
        self.assertEqual(
            [item["id"] for item in data["items"]],
            [
                "rapido",
                "estandar",
                "calidad",
                "ultra",
                "personalizado",
                "ref2va",
                "referencia",
                "vdn",
                "ligero",
            ],
        )
        self.assertEqual(data["seconds"], [5, 8, 10, 12, 15, 20, 24, 25, 30])
        self.assertEqual(
            [(r["width"], r["height"]) for r in data["resolutions"]["vertical"]],
            [(480, 864), (576, 1024), (768, 1344), (896, 1600), (1152, 2048)],
        )
        self.assertEqual(
            [(r["width"], r["height"]) for r in data["resolutions"]["horizontal"]],
            [(864, 480), (1024, 576), (1344, 768), (1600, 896), (2048, 1152)],
        )
        for item in data["items"]:
            with self.subTest(profile=item["id"]):
                for field in (
                    "id",
                    "label",
                    "note",
                    "template",
                    "dit",
                    "vae_video",
                    "vae_audio",
                    "encoder",
                    "projection",
                    "lora",
                    "seconds_recomendados",
                ):
                    self.assertIn(field, item)
        by_id = {item["id"]: item for item in data["items"]}
        self.assertIsNone(by_id["ultra"]["projection"])
        self.assertEqual(by_id["calidad"]["label"], "Calidad")
        self.assertEqual(
            by_id["calidad"]["projection"], "mmh3-4b-ClipProj-v3.1.safetensors"
        )
        self.assertEqual(by_id["calidad"]["seconds_recomendados"], [8, 10, 12])

    def test_variantes_expuestas(self):
        data = self.make_client().get("/api/video/h3_profiles").json()
        self.assertEqual(
            [item["id"] for item in data["variants"]], ["turbo4", "turbo8", "vdn8"]
        )
        self.assertEqual(data["variants"][0]["steps"], 4)
        self.assertEqual(data["variants"][1]["steps"], 8)
        self.assertEqual(data["variants"][2]["steps"], 8)
        self.assertIsNone(data["variants"][2]["lora"])
        for item in data["variants"]:
            with self.subTest(variant=item["id"]):
                for field in ("id", "label", "lora", "steps"):
                    self.assertIn(field, item)


class VideoGenerateEnqueueTests(ServerVideoTestCase):
    def test_wan_encola_job_y_registra_kind_video(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "aspect": "horizontal",
                "seed": 13,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["job_id"], "job-1")
        self.assertEqual(data["frames"], 81)
        self.assertIn("cabe en 12 GB (perfil certificado)", data["vram_hint"])
        self.assertEqual(len(queue.jobs), 1)
        job = queue.jobs[0]
        self.assertEqual(job["kind"], "video")
        self.assertEqual(job["engine"], "wan")
        self.assertEqual(job["mode"], "i2v")
        self.assertEqual(job["template"], str(WAN_TEMPLATE_PATH))
        self.assertEqual(job["aspect"], "horizontal")
        self.assertEqual(job["seed"], 13)
        self.assertEqual(job["seconds"], 5.0)
        self.assertEqual(job["frames"], 81)
        self.assertEqual(job["motion_positive"], "She walks slowly.")
        self.assertEqual(job["motion_negative"], MOTION_NEGATIVE)
        self.assertIsNone(job["last_image_name"])
        files = self.input_files()
        self.assertEqual([path.name for path in files], [job["image_name"]])
        self.assertEqual(files[0].read_bytes(), PNG_BYTES)
        row = self.store.list()[0]
        self.assertEqual(row["kind"], "video")
        self.assertEqual(row["model_id"], "wan")
        self.assertEqual(row["prompt"], "She walks slowly.")
        self.assertEqual(row["params"]["engine"], "wan")
        self.assertEqual(row["params"]["mode"], "i2v")
        self.assertEqual(row["params"]["aspect"], "horizontal")
        self.assertEqual(row["params"]["seed"], 13)
        self.assertEqual(row["params"]["frames"], 81)
        self.assertEqual(row["params"]["seconds"], 5.0)

    def test_seconds_6_encola_frames_97_y_hint_ajustado(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "seconds": 6,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["frames"], 97)
        self.assertIn("ajustado, más lento", data["vram_hint"])
        self.assertEqual(queue.jobs[0]["frames"], 97)

    def test_seconds_8_encola_frames_129_y_hint_oom(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["frames"], 129)
        self.assertIn("riesgo de OOM en 12 GB; no certificado", data["vram_hint"])
        self.assertEqual(queue.jobs[0]["frames"], 129)

    def test_flf2v_sin_engine_usa_plantilla_flf_y_dos_frames(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "mode": "flf2v",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "seconds": 5,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["frames"], 81)
        self.assertIn("cabe en 12 GB (perfil certificado)", data["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual(job["engine"], "wan")
        self.assertEqual(job["mode"], "flf2v")
        self.assertEqual(job["template"], str(WAN_FLF_TEMPLATE_PATH))
        self.assertEqual(job["frames"], 81)
        files = self.input_files()
        self.assertEqual(len(files), 2)
        self.assertEqual(
            {job["image_name"], job["last_image_name"]},
            {path.name for path in files},
        )
        row = self.store.list()[0]
        self.assertEqual(row["params"]["mode"], "flf2v")
        self.assertEqual(row["params"]["seconds"], 5.0)

    def test_sin_preset_guarda_manual_y_perfil_certificado(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("81 frames a 432x768", response.json()["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual(job["preset"], "manual")
        self.assertEqual(job["sampler_name"], "euler")
        self.assertEqual(job["scheduler"], "simple")
        self.assertEqual(job["steps"], 20)
        self.assertEqual(job["shift"], 8.0)
        params = self.store.list()[0]["params"]
        self.assertEqual(params["preset"], "manual")
        self.assertEqual(params["sampler_name"], "euler")
        self.assertEqual(params["scheduler"], "simple")
        self.assertEqual(params["steps"], 20)
        self.assertEqual(params["shift"], 8.0)

    def test_preset_calidad_usa_tamano_y_perfil_efectivos(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "aspect": "horizontal",
                "preset": "calidad",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("81 frames a 1024x576", response.json()["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual(job["template"], str(WAN_TEMPLATE_PATH))
        self.assertEqual(job["preset"], "calidad")
        self.assertEqual(job["sampler_name"], "er_sde")
        self.assertEqual(job["scheduler"], "simple")
        self.assertEqual(job["steps"], 30)
        self.assertEqual(job["shift"], 5.0)
        params = self.store.list()[0]["params"]
        self.assertEqual(params["preset"], "calidad")
        self.assertEqual(params["aspect"], "horizontal")
        self.assertEqual(params["sampler_name"], "er_sde")
        self.assertEqual(params["steps"], 30)
        self.assertEqual(params["shift"], 5.0)

    def test_preset_rapido_es_el_certificado(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "preset": "rapido",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("81 frames a 432x768", response.json()["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual(job["preset"], "rapido")
        self.assertEqual(job["sampler_name"], "euler")
        self.assertEqual(job["steps"], 4)
        self.assertEqual(job["shift"], 5.0)

    def test_overrides_explicitos_ganan_al_preset(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "preset": "calidad",
                "sampler_name": "euler",
                "scheduler": "karras",
                "steps": 4,
                "shift": 5.0,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("81 frames a 576x1024", response.json()["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual(job["preset"], "calidad")
        self.assertEqual(job["sampler_name"], "euler")
        self.assertEqual(job["scheduler"], "karras")
        self.assertEqual(job["steps"], 4)
        self.assertEqual(job["shift"], 5.0)

    def test_preset_manual_equivale_a_sin_preset(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "preset": "manual",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(queue.jobs[0]["preset"], "manual")
        self.assertEqual(queue.jobs[0]["steps"], 20)

    def test_wan_aio_selecciona_plantilla_y_modelo(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "wan_model": "nsfw_aio",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "preset": "rapido",
                "aspect": "vertical",
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["wan_model"], "nsfw_aio")
        self.assertIn("wan22_aio_i2v_nsfw_432x768.api.json", job["template"])
        params = self.store.list()[0]["params"]
        self.assertEqual(params["wan_model"], "nsfw_aio")

    def test_wan_optimize_se_conserva_en_la_cola_y_galeria(self):
        queue = RecordingQueue()
        client = self.make_client(queue=queue)
        for options in ({}, {"wan_optimize": True}, {"wan_optimize": False}):
            response = client.post("/api/video/generate", json={
                "engine": "wan", "wan_model": "nsfw_aio", "image_b64": PNG_B64,
                "motion_positive": "Slow zoom.", "preset": "calidad", "seconds": 15,
                **options,
            })
            self.assertEqual(response.status_code, 200)
            job = queue.jobs[-1]
            self.assertEqual(job["frames"], 241)
            self.assertIs(job["wan_optimize"], options.get("wan_optimize", False))
            params = self.store.get(job["gen_id"])["params"]
            self.assertIs(params["wan_optimize"], job["wan_optimize"])

    def test_wan_aio_rechaza_flf2v_e_invalido(self):
        flf = self.make_client().post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "wan_model": "nsfw_aio",
                "mode": "flf2v",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
            },
        )
        self.assertEqual(flf.status_code, 200)
        invalid = self.make_client().post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "wan_model": "nope",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
            },
        )
        self.assertEqual(invalid.status_code, 400)

    def test_manual_acepta_resolucion_explicita(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "wan",
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "preset": "manual",
                "aspect": "vertical",
                "width": 640,
                "height": 1152,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("81 frames a 640x1152", response.json()["vram_hint"])
        job = queue.jobs[0]
        self.assertEqual((job["width"], job["height"]), (640, 1152))
        params = self.store.list()[0]["params"]
        self.assertEqual((params["width"], params["height"]), (640, 1152))

    def test_manual_rechaza_resolucion_invalida(self):
        for width, height in ((640, None), (641, 1152), (640, 1151)):
            with self.subTest(width=width, height=height):
                response = self.make_client().post(
                    "/api/video/generate",
                    json={
                        "engine": "wan",
                        "image_b64": PNG_B64,
                        "motion_positive": "She walks slowly.",
                        "preset": "manual",
                        "width": width,
                        "height": height,
                    },
                )
                self.assertEqual(response.status_code, 400)

    def test_h3_acepta_preset_manual_y_no_guarda_perfil(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "integrated_multimodal_description: test",
                "preset": "manual",
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["preset"], "manual")
        self.assertNotIn("sampler_name", job)
        params = self.store.list()[0]["params"]
        self.assertEqual(params["preset"], "manual")
        self.assertNotIn("sampler_name", params)

    def test_negativo_editable_se_usa_y_se_guarda(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "image_b64": PNG_B64,
                "motion_positive": "She walks slowly.",
                "motion_negative": "custom negative",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(queue.jobs[0]["motion_negative"], "custom negative")
        self.assertEqual(self.store.list()[0]["negative"], "custom negative")

    def test_h3_encola_job_con_dos_frames(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "mode": "flf2v",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "integrated_multimodal_description: test",
                "seed": 2,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["engine"], "h3")
        self.assertEqual(job["template"], str(H3_TEMPLATE_PATH))
        self.assertEqual(job["prompt"], "integrated_multimodal_description: test")
        files = self.input_files()
        self.assertEqual(len(files), 2)
        self.assertEqual(
            {job["image_name"], job["last_image_name"]},
            {path.name for path in files},
        )
        self.assertNotEqual(job["image_name"], job["last_image_name"])
        row = self.store.list()[0]
        self.assertEqual(row["kind"], "video")
        self.assertEqual(row["model_id"], "h3")
        self.assertEqual(row["prompt"], "integrated_multimodal_description: test")

    def test_h3_sin_profile_usa_referencia(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "seed": 2,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["frames"], 192)
        job = queue.jobs[0]
        self.assertEqual(job["engine"], "h3")
        self.assertEqual(job["template"], str(H3_TEMPLATE_PATH))
        self.assertEqual(job["profile"], "referencia")
        self.assertEqual(job["seconds"], 8.0)
        self.assertEqual((job["width"], job["height"]), (576, 1024))
        params = self.store.list()[0]["params"]
        self.assertEqual(params["profile"], "referencia")
        self.assertEqual(params["frames"], 192)
        self.assertEqual(params["seconds"], 8.0)
        self.assertEqual((params["width"], params["height"]), (576, 1024))

    def test_h3_perfil_calidad_con_segundos_y_tamano(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "profile": "calidad",
                "seconds": 12,
                "width": 768,
                "height": 1344,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["frames"], 294)
        job = queue.jobs[0]
        self.assertEqual(
            job["template"], str(h3_template_path(resolve_h3_profile("calidad")))
        )
        self.assertEqual(job["profile"], "calidad")
        self.assertEqual((job["width"], job["height"]), (768, 1344))
        params = self.store.list()[0]["params"]
        self.assertEqual(params["profile"], "calidad")
        self.assertEqual(params["frames"], 294)
        self.assertEqual((params["width"], params["height"]), (768, 1344))

    def test_h3_ligero_horizontal_y_segundos_5(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "profile": "ligero",
                "seconds": 5,
                "width": 1344,
                "height": 768,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["frames"], 124)
        job = queue.jobs[0]
        self.assertEqual(
            job["template"], str(h3_template_path(resolve_h3_profile("ligero")))
        )
        self.assertEqual(job["profile"], "ligero")
        self.assertEqual((job["width"], job["height"]), (1344, 768))

    def test_h3_vdn_profile_y_variante_vdn8(self):
        (self.config.comfy_root / "models" / "vdn" / "linear_branch").mkdir(
            parents=True, exist_ok=True
        )
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "profile": "vdn",
                "variant": "vdn8",
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(
            job["template"], str(h3_template_path(resolve_h3_profile("vdn")))
        )
        self.assertEqual(job["profile"], "vdn")
        self.assertEqual(job["variant"], "vdn8")

    def test_h3_personalizado_opciones_avanzadas(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "profile": "personalizado",
                "encoder": "32b",
                "lora_strength": 0.85,
                "denoise": 0.9,
                "sampler_name": "euler",
                "scheduler": "karras",
                "tile_size": 192,
                "include_audio": False,
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["profile"], "personalizado")
        self.assertEqual(job["encoder"], "32b")
        self.assertIn("h3_fl2va_vertical.api.json", job["template"])
        self.assertEqual(job["lora_strength"], 0.85)
        self.assertEqual(job["denoise"], 0.9)
        self.assertEqual(job["sampler_name"], "euler")
        self.assertEqual(job["scheduler"], "karras")
        self.assertEqual(job["tile_size"], 192)
        self.assertFalse(job["include_audio"])
        params = self.store.list()[0]["params"]
        self.assertEqual(params["encoder"], "32b")
        self.assertEqual(params["lora_strength"], 0.85)
        self.assertEqual(params["sampler_name"], "euler")

    def test_h3_ref2va_profile(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "profile": "ref2va",
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(
            job["template"], str(h3_template_path(resolve_h3_profile("ref2va")))
        )
        self.assertEqual(job["profile"], "ref2va")

    def test_video_generate_ref2va_con_ref_images_b64(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "mode": "ref2va",
                "prompt": "integrated_multimodal_description: test",
                "ref_images_b64": [PNG_B64, PNG_B64],
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["engine"], "h3")
        self.assertEqual(job["mode"], "ref2va")
        self.assertEqual(job["profile"], "ref2va")
        self.assertEqual(len(job["ref_image_names"]), 2)
        for name in job["ref_image_names"]:
            self.assertTrue(
                re.match(r"^ref_[0-9a-f]{32}_\d+\.png$", name),
                f"Nombre no esperado: {name}",
            )
        self.assertEqual(job["image_name"], job["ref_image_names"][0])
        self.assertEqual(job["last_image_name"], job["ref_image_names"][1])
        files = self.input_files()
        self.assertEqual(len(files), 2)
        row = self.store.list()[0]
        self.assertEqual(row["params"]["mode"], "ref2va")
        self.assertEqual(row["params"]["profile"], "ref2va")
        self.assertEqual(row["params"]["ref_images"], job["ref_image_names"])

    def test_video_generate_v2v_fuerza_ref2va_y_vdn8_incluso_con_rapido_turbo4(self):
        queue = RecordingQueue()
        vid_b64 = base64.b64encode(MP4_BYTES).decode("ascii")
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "mode": "v2v",
                "profile": "rapido",
                "variant": "turbo4",
                "ref_video_b64": vid_b64,
                "prompt": "prompt cinematografico",
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["mode"], "v2v")
        self.assertEqual(job["profile"], "ref2va")
        self.assertEqual(job["variant"], "vdn8")
        row = self.store.list()[0]
        self.assertEqual(row["params"]["mode"], "v2v")
        self.assertEqual(row["params"]["profile"], "ref2va")
        self.assertEqual(row["params"]["variant"], "vdn8")

    def test_video_generate_i2v_rechaza_variante_invalida_para_rapido(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "mode": "i2v",
                "profile": "rapido",
                "variant": "vdn8",
                "image_b64": PNG_B64,
                "prompt": "prompt test",
                "seconds": 8,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


    def test_h3_sin_variant_usa_turbo4_y_sage_false(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["variant"], "turbo4")
        self.assertIs(job["sage"], False)
        params = self.store.list()[0]["params"]
        self.assertEqual(params["variant"], "turbo4")
        self.assertIs(params["sage"], False)

    def test_h3_variant_turbo8_y_sage_true(self):
        queue = RecordingQueue()
        response = self.make_client(queue=queue).post(
            "/api/video/generate",
            json={
                "engine": "h3",
                "image_b64": PNG_B64,
                "last_image_b64": PNG_B64,
                "prompt": "p descripcion",
                "variant": "turbo8",
                "sage": True,
            },
        )
        self.assertEqual(response.status_code, 200)
        job = queue.jobs[0]
        self.assertEqual(job["variant"], "turbo8")
        self.assertIs(job["sage"], True)
        params = self.store.list()[0]["params"]
        self.assertEqual(params["variant"], "turbo8")
        self.assertIs(params["sage"], True)


class VideoCancelTests(ServerVideoTestCase):
    def payload(self) -> dict:
        return {
            "engine": "wan",
            "image_b64": PNG_B64,
            "motion_positive": "She walks slowly.",
        }

    def test_cancel_video_queued_200_y_delete_queued(self):
        queue = StatusQueue()
        engine = FakeCancelEngine()
        client = self.make_client(queue=queue, engine_factory=lambda: engine)
        job_id = client.post("/api/video/generate", json=self.payload()).json()["job_id"]
        gen_id = queue.jobs[0]["gen_id"]
        record = server_module._JOBS[gen_id]
        self.assertEqual(record["kind"], "video")
        record["engine"] = engine
        record["prompt_id"] = "p1"
        response = client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "cancelled"})
        self.assertEqual(engine.deleted, ["p1"])
        self.assertEqual(engine.interrupts, 0)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(self.store.get(gen_id)["status"], "cancelled")
        self.assertEqual(client.get(f"/api/jobs/{job_id}").json()["status"], "cancelled")

    def test_cancel_video_running_200_e_interrupt(self):
        queue = StatusQueue()
        engine = FakeCancelEngine()
        client = self.make_client(queue=queue, engine_factory=lambda: engine)
        job_id = client.post("/api/video/generate", json=self.payload()).json()["job_id"]
        gen_id = queue.jobs[0]["gen_id"]
        queue.statuses[job_id] = "running"
        record = server_module._JOBS[gen_id]
        record["engine"] = engine
        record["prompt_id"] = "p1"
        record["status"] = "running"
        response = client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(engine.deleted, [])
        self.assertEqual(engine.interrupts, 1)
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(self.store.get(gen_id)["status"], "cancelled")

    def test_cancel_video_terminado_409(self):
        queue = StatusQueue()
        client = self.make_client(queue=queue)
        job_id = client.post("/api/video/generate", json=self.payload()).json()["job_id"]
        queue.statuses[job_id] = "done"
        response = client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(response.status_code, 409)
        self.assertIn("error", response.json())

    def test_cancel_train_sigue_409(self):
        queue = StatusQueue()
        client = self.make_client(queue=queue)
        gen_id = self.store.add("oc-1", "aiko", "", {}, kind="train")
        job_id = "job-train"
        queue.statuses[job_id] = "running"
        client.app.state.jobs[job_id] = {"kind": "train", "gen_id": gen_id}
        response = client.post(f"/api/jobs/{job_id}/cancel")
        self.assertEqual(response.status_code, 409)
        self.assertIn("train", response.json()["error"])
        self.assertEqual(self.store.get(gen_id)["status"], "queued")


class VideoQueueIntegrationTests(ServerVideoTestCase):
    def test_flujo_http_completo_con_worker(self):
        transport = FakeVideoTransport(self.config)
        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=transport, poll_s=0.01, history_timeout_s=5.0
        )

        def run_job(job):
            run_video_generation(
                job, config=self.config, store=self.store, engine_factory=factory
            )

        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(run_job),
            start_worker=True,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "wan",
                    "image_b64": PNG_B64,
                    "motion_positive": "She walks slowly.",
                    "seed": 3,
                },
            )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["job_id"]
            app.state.queue.wait(job_id, 5)
            status = client.get(f"/api/jobs/{job_id}").json()
            self.assertEqual(status["status"], "done")
            self.assertEqual(status["outputs"][0]["name"], "clip.mp4")
            media = client.get(status["outputs"][0]["url"])
            self.assertEqual(media.status_code, 200)
            self.assertEqual(media.headers["content-type"], "video/mp4")
            self.assertEqual(media.content, MP4_BYTES)
            gallery = client.get("/api/gallery").json()
            self.assertEqual(gallery["count"], 1)
            self.assertEqual(gallery["items"][0]["kind"], "video")
            self.assertEqual(gallery["items"][0]["urls"], [status["outputs"][0]["url"]])


    def test_preset_fin_a_fin_en_el_grafo_construido(self):
        transport = FakeVideoTransport(self.config)
        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=transport, poll_s=0.01, history_timeout_s=5.0
        )

        def run_job(job):
            run_video_generation(
                job, config=self.config, store=self.store, engine_factory=factory
            )

        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(run_job),
            start_worker=True,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "wan",
                    "image_b64": PNG_B64,
                    "motion_positive": "She walks slowly.",
                    "preset": "calidad",
                    "aspect": "vertical",
                },
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn("81 frames a 576x1024", response.json()["vram_hint"])
            job_id = response.json()["job_id"]
            app.state.queue.wait(job_id, 5)
            self.assertEqual(client.get(f"/api/jobs/{job_id}").json()["status"], "done")
        self.assertEqual(len(transport.submits), 1)
        graph = transport.submits[0]["prompt"]
        self.assertEqual(graph["9"]["inputs"]["width"], 576)
        self.assertEqual(graph["9"]["inputs"]["height"], 1024)
        for node_id in ("12", "13"):
            with self.subTest(node_id=node_id):
                self.assertEqual(graph[node_id]["inputs"]["sampler_name"], "er_sde")
                self.assertEqual(graph[node_id]["inputs"]["steps"], 30)
        self.assertEqual(graph["12"]["inputs"]["end_at_step"], 15)
        self.assertEqual(graph["13"]["inputs"]["start_at_step"], 15)
        self.assertEqual(graph["10"]["inputs"]["shift"], 5.0)
        self.assertEqual(graph["11"]["inputs"]["shift"], 5.0)
        row = self.store.get(1)
        self.assertEqual(row["params"]["preset"], "calidad")

    def test_h3_variant_y_sage_fin_a_fin_en_el_grafo(self):
        transport = FakeVideoTransport(self.config)
        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=transport, poll_s=0.01, history_timeout_s=5.0
        )

        def run_job(job):
            run_video_generation(
                job, config=self.config, store=self.store, engine_factory=factory
            )

        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(run_job),
            start_worker=True,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "h3",
                    "image_b64": PNG_B64,
                    "last_image_b64": PNG_B64,
                    "prompt": "integrated_multimodal_description: test",
                    "variant": "turbo8",
                    "sage": True,
                },
            )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["job_id"]
            app.state.queue.wait(job_id, 5)
            self.assertEqual(client.get(f"/api/jobs/{job_id}").json()["status"], "done")
        self.assertEqual(len(transport.submits), 1)
        graph = transport.submits[0]["prompt"]
        self.assertEqual(
            graph["134"]["inputs"]["lora_name"],
            "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        )
        self.assertEqual(graph["124"]["inputs"]["steps"], 8)
        sage_id = next(
            node_id
            for node_id, node in graph.items()
            if node.get("class_type") == "PathchSageAttentionKJ"
        )
        self.assertEqual(
            graph[sage_id]["inputs"],
            {"model": ["134", 0], "sage_attention": "auto"},
        )
        self.assertEqual(graph["126"]["inputs"]["model"], [sage_id, 0])
        self.assertEqual(graph["124"]["inputs"]["model"], [sage_id, 0])

    @patch("app.video.find_ffmpeg", return_value="fake_ffmpeg")
    @patch("subprocess.run")
    def test_h3_extended_seconds_chaining(self, mock_run, mock_ffmpeg):
        def fake_ffmpeg_run(cmd, *args, **kwargs):
            out_file = Path(cmd[-1])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            if out_file.suffix == ".png":
                out_file.write_bytes(PNG_BYTES)
            elif out_file.suffix in (".mp4", ".webm"):
                out_file.write_bytes(MP4_BYTES)
            proc = MagicMock()
            proc.returncode = 0
            proc.stderr = ""
            return proc

        mock_run.side_effect = fake_ffmpeg_run
        transport = FakeVideoTransport(self.config)
        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=transport, poll_s=0.01, history_timeout_s=5.0
        )

        def run_job(job):
            run_video_generation(
                job, config=self.config, store=self.store, engine_factory=factory
            )

        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(run_job),
            start_worker=True,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "h3",
                    "image_b64": PNG_B64,
                    "prompt": "integrated_multimodal_description: test",
                    "seconds": 20,
                },
            )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["job_id"]
            app.state.queue.wait(job_id, 5)
            status = client.get(f"/api/jobs/{job_id}").json()
            self.assertEqual(status["status"], "done")
            self.assertEqual(len(status["outputs"]), 1)
            # 20s se divide en [10, 10] -> 2 submits
            self.assertEqual(len(transport.submits), 2)
            row = self.store.list()[0]
            self.assertEqual(row["status"], "done")
            self.assertEqual(row["params"]["seconds"], 20.0)

    @patch("app.video.find_ffmpeg", return_value="fake_ffmpeg")
    @patch("subprocess.run")
    def test_h3_flf2v_extended_seconds_last_image_propagation(
        self, mock_run, mock_ffmpeg
    ):
        def fake_ffmpeg_run(cmd, *args, **kwargs):
            out_file = Path(cmd[-1])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            if out_file.suffix == ".png":
                out_file.write_bytes(PNG_BYTES)
            elif out_file.suffix in (".mp4", ".webm"):
                out_file.write_bytes(MP4_BYTES)
            proc = MagicMock()
            proc.returncode = 0
            proc.stderr = ""
            return proc

        mock_run.side_effect = fake_ffmpeg_run
        transport = FakeVideoTransport(self.config)
        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=transport, poll_s=0.01, history_timeout_s=5.0
        )

        def run_job(job):
            run_video_generation(
                job, config=self.config, store=self.store, engine_factory=factory
            )

        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(run_job),
            start_worker=True,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "h3",
                    "mode": "flf2v",
                    "image_b64": PNG_B64,
                    "last_image_b64": PNG_B64,
                    "prompt": "integrated_multimodal_description: test",
                    "seconds": 20,
                },
            )
            self.assertEqual(response.status_code, 200)
            job_id = response.json()["job_id"]
            app.state.queue.wait(job_id, 5)
            status = client.get(f"/api/jobs/{job_id}").json()
            self.assertEqual(status["status"], "done")
            self.assertEqual(len(transport.submits), 2)

            # Segmento 0: no debe tener last_frame conectado
            seg0 = transport.submits[0]["prompt"]
            self.assertNotIn("141", seg0)
            self.assertNotIn("last_frame", seg0["131"]["inputs"])

            # Segmento 1 (último): sí debe tener last_frame conectado
            seg1 = transport.submits[1]["prompt"]
            self.assertIn("141", seg1)
            self.assertIn("last_frame", seg1["131"]["inputs"])

    @patch("app.video.find_ffmpeg", return_value="fake_ffmpeg")
    @patch("subprocess.run")
    def test_chained_cancellation_preserves_status_cancelled(
        self, mock_run, mock_ffmpeg
    ):
        def fake_ffmpeg_run(cmd, *args, **kwargs):
            out_file = Path(cmd[-1])
            out_file.parent.mkdir(parents=True, exist_ok=True)
            if out_file.suffix == ".png":
                out_file.write_bytes(PNG_BYTES)
            elif out_file.suffix in (".mp4", ".webm"):
                out_file.write_bytes(MP4_BYTES)
            proc = MagicMock()
            proc.returncode = 0
            proc.stderr = ""
            return proc

        mock_run.side_effect = fake_ffmpeg_run
        transport = FakeVideoTransport(self.config)
        call_count = [0]

        def cancel_transport(method, path, body=None, headers=None, timeout=None):
            res = transport(method, path, body=body, headers=headers, timeout=timeout)
            if method == "POST" and path == "/prompt":
                call_count[0] += 1
                if call_count[0] == 1:
                    record["status"] = "cancelled"
                    if record.get("tracker"):
                        record["tracker"].is_cancelled = True
            return res

        factory = lambda: ComfyEngine(  # noqa: E731
            self.config, transport=cancel_transport, poll_s=0.01, history_timeout_s=5.0
        )
        gen_id = self.store.add("h3", "prompt", kind="video", status="queued")
        record = {
            "prompt_id": None,
            "tracker": None,
            "status": "queued",
            "engine": None,
            "kind": "video",
        }
        job = {
            "kind": "video",
            "gen_id": gen_id,
            "engine": "h3",
            "image_name": "first.png",
            "prompt": "prompt",
            "seconds": 20,
            "seed": 42,
        }
        self.config.comfy_input_dir.mkdir(parents=True, exist_ok=True)
        (self.config.comfy_input_dir / "first.png").write_bytes(PNG_BYTES)

        run_video_generation(
            job,
            config=self.config,
            store=self.store,
            engine_factory=factory,
            record=record,
        )
        row = self.store.get(gen_id)
        self.assertEqual(row["status"], "cancelled")
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(job.get("outputs"), [])

    def test_job_cancelled_error_preserves_status_cancelled(self):
        gen_id = self.store.add("h3", "prompt", kind="video", status="queued")
        record = {
            "prompt_id": None,
            "tracker": None,
            "status": "running",
            "engine": None,
            "kind": "video",
        }
        job = {
            "kind": "video",
            "gen_id": gen_id,
            "engine": "h3",
            "image_name": "first.png",
            "prompt": "prompt",
            "seconds": 8,
            "seed": 42,
        }
        self.config.comfy_input_dir.mkdir(parents=True, exist_ok=True)
        (self.config.comfy_input_dir / "first.png").write_bytes(PNG_BYTES)

        mock_engine = MagicMock()
        mock_engine.client_id = "test-cid"
        mock_engine.submit.return_value = "p1"
        mock_engine.wait.side_effect = JobCancelledError("ejecucion interrumpida")

        run_video_generation(
            job,
            config=self.config,
            store=self.store,
            engine_factory=lambda: mock_engine,
            record=record,
        )
        row = self.store.get(gen_id)
        self.assertEqual(row["status"], "cancelled")
        self.assertEqual(record["status"], "cancelled")
        self.assertEqual(job.get("outputs"), [])
        self.assertIsNone(job.get("error"))

    @patch("app.video.find_ffmpeg", return_value=None)
    def test_h3_extended_seconds_without_ffmpeg_returns_400(self, mock_ffmpeg):
        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(lambda job: None),
            start_worker=False,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "h3",
                    "image_b64": PNG_B64,
                    "prompt": "test prompt",
                    "seconds": 20,
                },
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("requiere ffmpeg", response.json()["error"].lower())

    def test_h3_ref2va_extended_seconds_returns_400(self):
        app = create_app(
            config=self.config,
            store=self.store,
            registry=self.registry,
            queue=JobQueue(lambda job: None),
            start_worker=False,
        )
        with TestClient(app) as client:
            response = client.post(
                "/api/video/generate",
                json={
                    "engine": "h3",
                    "mode": "ref2va",
                    "ref_images_b64": [PNG_B64],
                    "prompt": "test prompt",
                    "seconds": 20,
                },
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("ref2va", response.json()["error"].lower())
            self.assertIn("<= 15 s", response.json()["error"])


class FfmpegErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.video_file = self.tmp / "test.mp4"
        self.video_file.write_bytes(MP4_BYTES)
        self.out_png = self.tmp / "out.png"
        self.out_mp4 = self.tmp / "out.mp4"

    def tearDown(self):
        self._tmp.cleanup()

    def test_extract_last_frame_sin_ffmpeg_lanza_engine_error(self):
        with patch("app.video.find_ffmpeg", return_value=None):
            with self.assertRaises(EngineError) as ctx:
                extract_last_frame(self.video_file, self.out_png, ffmpeg_exe=None)
            self.assertIn("ffmpeg no encontrado", str(ctx.exception))

    def test_extract_last_frame_subprocess_falla_lanza_engine_error(self):
        bad_proc = MagicMock()
        bad_proc.returncode = 1
        bad_proc.stderr = "codec error"
        with patch("app.video.find_ffmpeg", return_value="fake_ffmpeg"):
            with patch("subprocess.run", return_value=bad_proc):
                with self.assertRaises(EngineError) as ctx:
                    extract_last_frame(self.video_file, self.out_png)
                self.assertIn(
                    "error de ffmpeg al extraer ultimo frame", str(ctx.exception)
                )

    def test_concat_videos_sin_ffmpeg_lanza_engine_error(self):
        with patch("app.video.find_ffmpeg", return_value=None):
            with self.assertRaises(EngineError) as ctx:
                concat_videos(
                    [self.video_file, self.video_file],
                    self.out_mp4,
                    ffmpeg_exe=None,
                )
            self.assertIn("ffmpeg no encontrado", str(ctx.exception))

    def test_concat_videos_subprocess_falla_lanza_engine_error(self):
        bad_proc = MagicMock()
        bad_proc.returncode = 1
        bad_proc.stderr = "demuxer error"
        with patch("app.video.find_ffmpeg", return_value="fake_ffmpeg"):
            with patch("subprocess.run", return_value=bad_proc):
                with self.assertRaises(EngineError) as ctx:
                    concat_videos([self.video_file, self.video_file], self.out_mp4)
                self.assertIn(
                    "error de ffmpeg al concatenar videos", str(ctx.exception)
                )



class VideoMediaTests(ServerVideoTestCase):
    def add_gallery_file(self, gen_id: int, name: str) -> Path:
        directory = self.config.data_dir / "gallery" / str(gen_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(MP4_BYTES)
        return path

    def test_sirve_webm(self):
        gen_id = self.store.add("h3", "p", kind="video")
        self.add_gallery_file(gen_id, "clip.webm")
        response = self.make_client().get(f"/media/{gen_id}/clip.webm")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "video/webm")
        self.assertEqual(response.content, MP4_BYTES)

    def test_extension_no_soportada_404(self):
        gen_id = self.store.add("wan", "p", kind="video")
        self.add_gallery_file(gen_id, "clip.avi")
        response = self.make_client().get(f"/media/{gen_id}/clip.avi")
        self.assertEqual(response.status_code, 404)

    def test_traversal_video_403(self):
        gen_id = self.store.add("wan", "p", kind="video")
        (self.config.data_dir / "secret.mp4").write_bytes(MP4_BYTES)
        response = self.make_client().get(f"/media/{gen_id}/..%2F..%2Fsecret.mp4")
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
