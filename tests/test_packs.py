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


if __name__ == "__main__":
    unittest.main()
