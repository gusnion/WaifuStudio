"""Tests CPU de la clasificacion BASE de modelos (W1). Sin red ni GPU."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from app.config import EngineConfig
from app.registry import DEFAULT_SUBFAMILY, ModelRegistry, infer_prompt_profile, infer_subfamily
from app.routes.models import read_safetensors_modelspec, scan_disk_models

SDXL_TENSORS = (
    "conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight",
    "conditioner.embedders.1.model.token_embedding.weight",
    "first_stage_model.encoder.conv_in.weight",
    "model.diffusion_model.input_blocks.0.0.weight",
    "model.diffusion_model.output_blocks.0.0.weight",
)
ANIMA_TENSORS = (
    "model.diffusion_model.blocks.0.self_attn.q_proj.weight",
    "model.diffusion_model.blocks.1.self_attn.q_proj.weight",
    "model.diffusion_model.final_layer.linear.weight",
)


class InferSubfamilyBaseTests(unittest.TestCase):
    def test_sdxl_layout_sin_metadata_es_sdxl_base(self):
        self.assertEqual(infer_subfamily({}, SDXL_TENSORS), "sdxl_base")
        self.assertEqual(infer_subfamily(None, list(SDXL_TENSORS), "modelo.safetensors"), "sdxl_base")

    def test_anima_layout_es_anima(self):
        self.assertEqual(infer_subfamily({}, ANIMA_TENSORS), "anima")
        self.assertEqual(infer_subfamily({}, ("net.blocks.0.attn.weight",)), "anima")

    def test_sdxl_layout_no_es_anima_aunque_nombre_diga_anima(self):
        self.assertEqual(infer_subfamily({}, SDXL_TENSORS, "AnimaPencil_anima.safetensors"), "sdxl_base")

    def test_animagine_no_es_anima(self):
        self.assertNotEqual(infer_subfamily({}, None, "animagine-xl-4.safetensors"), "anima")
        self.assertEqual(infer_subfamily({}, None, "animagine-xl-4.safetensors"), "sdxl_base")
        self.assertEqual(infer_subfamily({"ss_base_model_version": "animagine-xl-4"}), "sdxl_base")
        self.assertEqual(infer_subfamily({}, SDXL_TENSORS, "animagine-xl-4.safetensors"), "sdxl_base")

    def test_nombre_anima_solo_es_pista(self):
        self.assertEqual(infer_subfamily({}, None, "anima-preview.safetensors"), "anima")
        self.assertEqual(infer_subfamily({}, ANIMA_TENSORS, "ilustrious-lookalike.safetensors"), "anima")

    def test_nombre_refina_layout_sdxl(self):
        self.assertEqual(infer_subfamily({}, SDXL_TENSORS, "ilxl/Illustrious-XL-v1.safetensors"), "illustrious")

    def test_desconocido_es_sin_clasificar(self):
        self.assertEqual(infer_subfamily(), DEFAULT_SUBFAMILY)
        self.assertEqual(infer_subfamily({}, ("foo.weight", "bar.bias"), "modelo.safetensors"), DEFAULT_SUBFAMILY)
        self.assertEqual(infer_subfamily({}, [], ""), DEFAULT_SUBFAMILY)

    def test_layout_video_no_se_confunde_con_anima(self):
        wan = ("patch_embedding.weight", "blocks.0.self_attn.q.weight", "model.diffusion_model.blocks.0.x")
        self.assertEqual(infer_subfamily({}, wan), DEFAULT_SUBFAMILY)

    def test_metadata_manda_sobre_tensores_y_nombre(self):
        self.assertEqual(
            infer_subfamily({"modelspec.architecture": "pony"}, ANIMA_TENSORS, "anima.safetensors"),
            "pony",
        )
        self.assertEqual(
            infer_subfamily({"ss_base_model_version": "illustrious-xl-v1.0"}, SDXL_TENSORS, "pony.safetensors"),
            "illustrious",
        )

    def test_compat_firma_legacy(self):
        self.assertEqual(infer_subfamily(modelspec_architecture="pony"), "pony")
        self.assertEqual(infer_subfamily("sdxl_v1-0"), "sdxl_base")


class InferPromptProfileSubfamilyTests(unittest.TestCase):
    def test_sdxl_con_nombre_anima_no_usa_perfil_anima(self):
        self.assertEqual(infer_prompt_profile("animapencil", family="sdxl"), "sdxl_tags")

    def test_anima_por_familia_o_subfamilia(self):
        self.assertEqual(infer_prompt_profile("x", family="anima"), "anima")
        self.assertEqual(infer_prompt_profile("x", subfamily="anima"), "anima")

    def test_nombre_manda_para_natural(self):
        self.assertEqual(infer_prompt_profile("realvisxl-v5", family="sdxl", subfamily="sdxl_base"), "sdxl_natural")


class ModelSpecSafetensorsTests(unittest.TestCase):
    def _write_safetensors(self, path: Path, header: dict) -> None:
        raw_hdr = json.dumps(header).encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(struct.pack("<Q", len(raw_hdr)) + raw_hdr + b"\x00" * 16)

    def test_read_safetensors_modelspec_y_scan_disk_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ckpt = root / "ComfyUI" / "models" / "checkpoints" / "demo-sdxl.safetensors"
            header = {
                "__metadata__": {
                    "modelspec.title": "Demo SDXL Model",
                    "modelspec.author": "StudioAuthor",
                    "modelspec.license": "CreativeML-OpenRAIL-M",
                    "modelspec.resolution": "1024x1024",
                    "modelspec.architecture": "stable-diffusion-xl-v1-base",
                    "modelspec.description": "Modelo de prueba con ModelSpec embebido",
                },
                "conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight": {
                    "dtype": "F16",
                    "shape": [1, 1],
                    "data_offsets": [0, 2],
                },
                "model.diffusion_model.input_blocks.0.0.weight": {
                    "dtype": "F16",
                    "shape": [1, 1],
                    "data_offsets": [2, 4],
                },
            }
            self._write_safetensors(ckpt, header)

            spec = read_safetensors_modelspec(ckpt)
            self.assertEqual(spec["title"], "Demo SDXL Model")
            self.assertEqual(spec["author"], "StudioAuthor")
            self.assertEqual(spec["license"], "CreativeML-OpenRAIL-M")
            self.assertEqual(spec["resolution"], "1024x1024")
            self.assertEqual(spec["architecture"], "stable-diffusion-xl-v1-base")
            self.assertEqual(spec["description"], "Modelo de prueba con ModelSpec embebido")

            cfg = EngineConfig(
                comfy_root=root / "ComfyUI",
                comfy_url="http://127.0.0.1:8288",
                data_dir=root / "data",
            )
            reg = ModelRegistry()
            added = scan_disk_models(cfg, reg)
            self.assertEqual(len(added), 1)
            entry = reg.models[0]
            self.assertEqual(entry.license, "CreativeML-OpenRAIL-M")
            self.assertIn("StudioAuthor", entry.notes)
            self.assertIn("ModelSpec embebido", entry.notes)


if __name__ == "__main__":
    unittest.main()
