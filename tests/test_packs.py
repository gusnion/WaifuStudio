"""Tests unitarios de Packs Curados (.zip con pack.json, T30-06)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import EngineConfig
from app.engine import EngineError
from app.packs import delete_pack, import_pack_zip, list_packs
from app.server import create_app


def _make_pack_zip(manifest: dict, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("pack.json", json.dumps(manifest))
        for k, v in (extra or {}).items():
            zf.writestr(k, v)
    return buf.getvalue()


class CuratedPacksTests(unittest.TestCase):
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

    def test_import_list_and_delete_pack(self) -> None:
        raw = _make_pack_zip({
            "id": "styles-anime-90s",
            "name": "Estilos Anime 90s",
            "version": "1.0.0",
            "type": "styles",
            "author": "gusnon",
            "items": [{"name": "cel_90s", "preprompt": "1990s anime style, cel shading"}],
        })
        res = import_pack_zip(self.cfg.data_dir, raw)
        self.assertEqual(res["id"], "styles-anime-90s")
        self.assertEqual(res["item_count"], 1)
        listed = list_packs(self.cfg.data_dir)
        self.assertEqual(len(listed), 1)
        self.assertTrue(delete_pack(self.cfg.data_dir, "styles-anime-90s"))
        self.assertEqual(list_packs(self.cfg.data_dir), [])

    def test_rejects_zip_traversal(self) -> None:
        raw = _make_pack_zip(
            {"id": "evil-pack", "name": "Evil", "version": "1.0.0", "type": "styles", "items": []},
            extra={"../escape.txt": b"nope"},
        )
        with self.assertRaises(EngineError):
            import_pack_zip(self.cfg.data_dir, raw)

    def test_api_packs_endpoints(self) -> None:
        app = create_app(config=self.cfg)
        client = TestClient(app)
        raw = _make_pack_zip({
            "id": "video-cam-pack",
            "name": "Camaras Minimax H3",
            "version": "1.0.0",
            "type": "video_prompts",
            "items": [{"name": "slow_pan", "prompt": "slow cinematic camera pan, wind in hair"}],
        })
        r = client.post("/api/packs/import", content=raw, headers={"Content-Type": "application/zip"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["pack"]["id"], "video-cam-pack")

        g = client.get("/api/packs")
        self.assertEqual(g.status_code, 200)
        self.assertEqual(len(g.json()["packs"]), 1)

        d = client.delete("/api/packs/video-cam-pack")
        self.assertEqual(d.status_code, 200)
        self.assertTrue(d.json()["deleted"])

    def test_structured_pack_items_normalization_and_backcompat(self) -> None:
        raw = _make_pack_zip({
            "id": "patreon-starter-pack",
            "name": "Patreon Starter Pack",
            "version": "1.2.0",
            "type": "mixed",
            "author": "gusnon",
            "items": [
                {
                    "id": "golden-anime",
                    "label": "Hora Dorada Anime",
                    "category": "lighting",
                    "keywords": ["golden hour", "rim lighting", "backlighting"],
                    "description": "warm sunset backlighting with golden rim glow",
                    "negative": "flat lighting, dull colors",
                    "strength": 0.65,
                    "notes": "Ideal para retratos exteriores",
                },
                {
                    "name": "slow_orbit_cam",
                    "category": "video_prompts",
                    "description": "slow 360 orbital camera around character",
                    "motion_focus": "camara",
                },
                "plain fallback prompt text",
            ],
        })
        res = import_pack_zip(self.cfg.data_dir, raw)
        self.assertEqual(res["item_count"], 3)
        items = res["items"]
        self.assertEqual(items[0]["id"], "golden-anime")
        self.assertEqual(items[0]["name"], "Hora Dorada Anime")
        self.assertEqual(items[0]["label"], "Hora Dorada Anime")
        self.assertEqual(items[0]["category"], "lighting")
        self.assertEqual(items[0]["keywords"], "golden hour, rim lighting, backlighting")
        self.assertEqual(items[0]["description"], "warm sunset backlighting with golden rim glow")
        self.assertEqual(items[0]["negative"], "flat lighting, dull colors")
        self.assertEqual(items[0]["strength"], 0.65)
        self.assertEqual(items[1]["motion_focus"], "camara")
        self.assertEqual(items[2]["prompt"], "plain fallback prompt text")
        self.assertEqual(items[2]["category"], "mixed")

        listed = list_packs(self.cfg.data_dir)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["items"][0]["keywords"], "golden hour, rim lighting, backlighting")


if __name__ == "__main__":
    unittest.main()
