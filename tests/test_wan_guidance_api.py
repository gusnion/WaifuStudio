"""Guía de Wan I2V en la API, con imágenes sintéticas y sin motor."""

import base64
import json
from io import BytesIO

from PIL import Image

from app.motion import MOTION_NEGATIVE, guide_wan_prompt
from tests.test_server_video import RecordingQueue, ServerVideoTestCase


def png_b64(color="black", size=(32, 32), box=None):
    image = Image.new("RGB", size, color)
    if box is not None:
        image.paste("white", box)
    buf = BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class WanGuidanceApiTests(ServerVideoTestCase):
    def setUp(self):
        super().setUp()
        self.queue = RecordingQueue()
        self.client = self.make_client(queue=self.queue)
        self.start = png_b64("steelblue")
        self.mask = png_b64(box=(12, 10, 20, 24))

    def submit(self, **overrides):
        payload = {
            "engine": "wan", "mode": "i2v", "wan_model": "nsfw_aio",
            "image_b64": self.start, "motion_positive": "The coat turns navy blue.",
            **overrides,
        }
        return self.client.post("/api/video/generate", json=payload)

    def test_guia_se_aplica_una_vez_al_reutilizar_desde_la_galeria(self):
        controls = {
            "wan_cfg": 4.5, "motion_strength": 72, "outfit_change": True,
            "preserve_identity": True, "preserve_pose": True, "fixed_camera": True,
        }
        positive = "The coat turns navy blue."
        negative = "striped fabric, lettering"
        response = self.submit(
            **controls, motion_positive=positive, motion_negative=negative,
            motion_mask_b64=self.mask,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["job_id"], "job-1")
        job, = self.queue.jobs
        gallery = self.client.get(f"/api/gallery/{job['gen_id']}")
        self.assertEqual(gallery.status_code, 200, gallery.text)
        row = gallery.json()
        params = row["params"]
        self.assertEqual((row["prompt"], row["negative"]), (positive, negative))
        self.assertEqual(params["motion_negative"], negative)
        for key, value in controls.items():
            self.assertEqual(job[key], value)
            self.assertEqual(params[key], value)
        self.assertEqual(params["image"], job["image_name"])
        self.assertEqual(params["motion_mask"], job["motion_mask"])
        self.assertNotEqual(params["image"], params["motion_mask"])
        self.assertCountEqual(
            [path.name for path in self.input_files()], [params["image"], params["motion_mask"]]
        )
        serialized = json.dumps([job, row])
        for raw in ("motion_mask_b64", "image_b64", self.start, self.mask):
            self.assertNotIn(raw, serialized)

        expected = guide_wan_prompt(positive, negative, {**controls, "motion_mask": params["motion_mask"]})
        self.assertEqual((job["motion_positive"], job["motion_negative"]), expected)
        self.assertNotEqual(job["motion_positive"], positive)
        self.assertIn("navy blue", job["motion_positive"])
        self.assertIn("striped fabric", job["motion_negative"])

        # El cliente recupera la máscara por su nombre, sin guardar base64 en la galería.
        mask = self.client.get(f"/api/refs/{params['motion_mask']}")
        self.assertEqual(mask.status_code, 200)
        with Image.open(BytesIO(mask.content)) as image:
            self.assertEqual(image.size, (32, 32))
            self.assertEqual(image.convert("L").getbbox(), (12, 10, 20, 24))
        reused = self.submit(
            motion_positive=row["prompt"], motion_negative=params["motion_negative"],
            motion_mask_b64=base64.b64encode(mask.content).decode("ascii"),
            **{key: params[key] for key in controls},
        )
        self.assertEqual(reused.status_code, 200, reused.text)
        _, second = self.queue.jobs
        self.assertEqual((second["motion_positive"], second["motion_negative"]), expected)

    def test_sin_controles_conserva_los_textos_de_ambos_modos(self):
        for mode in ("i2v", "flf2v"):
            with self.subTest(mode=mode):
                last = {"last_image_b64": self.start} if mode == "flf2v" else {}
                response = self.submit(mode=mode, **last)
                self.assertEqual(response.status_code, 200, response.text)
                job = self.queue.jobs[-1]
                self.assertEqual(job["motion_positive"], "The coat turns navy blue.")
                self.assertEqual(job["motion_negative"], MOTION_NEGATIVE)
                self.assertNotIn("motion_mask", job)
                self.assertEqual(job.get("motion_strength", 100), 100)

    def assert_rejected(self, **overrides):
        response = self.submit(**overrides)
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("error", response.json())
        self.assertEqual(self.queue.jobs, [])
        self.assertEqual(self.store.count(), 0)
        self.assertEqual(self.input_files(), [])

    def test_rechaza_mascaras_invalidas_antes_de_escribir(self):
        for case, mask in {
            "otro tamaño": png_b64("white", size=(16, 16)),
            "vacía": png_b64(),
            "fuera del recorte vertical": png_b64(box=(0, 0, 2, 32)),
            "png ilegible": base64.b64encode(b"not a PNG").decode("ascii"),
        }.items():
            with self.subTest(case=case):
                self.assert_rejected(motion_mask_b64=mask)

    def test_rechaza_controles_invalidos_antes_de_escribir(self):
        for key, values in {
            "wan_cfg": (0.9, 10.1, True, "4.5"),
            "motion_strength": (-1, 101, True),
            "outfit_change": ("false",),
            "preserve_identity": (1,),
            "preserve_pose": ("true",),
            "fixed_camera": (0,),
        }.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.assert_rejected(motion_mask_b64=self.mask, **{key: value})

    def test_rechaza_guia_de_una_imagen_en_flf2v(self):
        for key, value in (
            ("motion_mask_b64", self.mask), ("motion_strength", 72), ("preserve_pose", True),
        ):
            with self.subTest(key=key):
                self.assert_rejected(mode="flf2v", last_image_b64=self.start, **{key: value})

    def test_rechaza_cfg_y_mascara_wan_en_h3(self):
        for key, value in (("wan_cfg", 4.5), ("motion_mask_b64", self.mask)):
            with self.subTest(key=key):
                self.assert_rejected(
                    engine="h3", wan_model="dual", prompt="A blue coat.", **{key: value}
                )
