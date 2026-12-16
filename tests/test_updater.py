"""Tests unitarios del actualizador seguro y sus rutas HTTP."""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import EngineConfig
from app.server import create_app
from app.updater import apply_update, backup_user_state, check_for_update


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


class UpdaterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app_root = self.root / "app_root"
        self.data_dir = self.app_root / "data"
        self.app_root.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "waifu.db").write_bytes(b"SQLITE_USER_DATA")
        (self.data_dir / "cloud_config.json").write_text('{"mode":"gcp"}', encoding="utf-8")
        (self.data_dir / "gallery" / "g1").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "gallery" / "g1" / "img.png").write_bytes(b"PNGDATA")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_backup_user_state_copies_only_config_and_db(self) -> None:
        backup_dir = backup_user_state(self.data_dir)
        self.assertTrue(backup_dir.is_dir())
        self.assertTrue(backup_dir.name.startswith("pre-update-"))
        self.assertEqual((backup_dir / "waifu.db").read_bytes(), b"SQLITE_USER_DATA")
        self.assertEqual((backup_dir / "cloud_config.json").read_text(encoding="utf-8"), '{"mode":"gcp"}')
        self.assertFalse((backup_dir / "gallery").exists())
        self.assertEqual((self.data_dir / "gallery" / "g1" / "img.png").read_bytes(), b"PNGDATA")

    def test_check_for_update_available_and_up_to_date(self) -> None:
        (self.app_root / ".git").mkdir()

        def newer_http(method, url, headers, timeout):
            return 200, json.dumps({
                "tag_name": "v3.1.0",
                "html_url": "https://github.com/gusnion/WaifuStudio/releases/tag/v3.1.0",
                "zipball_url": "https://api.github.com/repos/gusnion/WaifuStudio/zipball/v3.1.0",
            }).encode("utf-8")

        res = check_for_update(current_version="3.0.0", app_root=self.app_root, http_fn=newer_http)
        self.assertTrue(res["ok"])
        self.assertTrue(res["update_available"])
        self.assertEqual(res["latest"], "v3.1.0")
        self.assertEqual(res["install_kind"], "git")

        def same_http(method, url, headers, timeout):
            if url.endswith("/releases/latest"):
                return 404, b"{}"
            return 200, json.dumps([
                {"name": "v3.0.0", "zipball_url": "https://api.github.com/repos/gusnion/WaifuStudio/zipball/v3.0.0"}
            ]).encode("utf-8")

        res2 = check_for_update(current_version="3.0.0", app_root=self.app_root, http_fn=same_http)
        self.assertTrue(res2["ok"])
        self.assertFalse(res2["update_available"])
        self.assertEqual(res2["latest"], "v3.0.0")

    def test_apply_update_git_mode(self) -> None:
        (self.app_root / ".git").mkdir()
        cmds: list[list[str]] = []

        def fake_run(cmd: list[str]) -> subprocess.CompletedProcess:
            cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="Already up to date.", stderr="")

        res = apply_update(self.app_root, self.data_dir, run_fn=fake_run)
        self.assertTrue(res["ok"])
        self.assertEqual(res["install_kind"], "git")
        self.assertTrue(res["restart_required"])
        self.assertTrue(Path(res["backup_dir"]).is_dir())
        self.assertEqual(cmds, [["git", "-C", str(self.app_root), "pull", "--ff-only"]])

    def test_apply_update_zip_mode_protects_user_data_and_validates_url(self) -> None:
        with self.assertRaises(ValueError):
            apply_update(self.app_root, self.data_dir, zipball_url="http://evil.example/update.zip")

        zip_bytes = _make_zip({
            "gusnion-WaifuStudio-abc/app/server.py": b"# new server\n",
            "gusnion-WaifuStudio-abc/static/js/main.js": b"// new js\n",
            "gusnion-WaifuStudio-abc/start.sh": b"#!/usr/bin/env bash\n",
            "gusnion-WaifuStudio-abc/data/waifu.db": b"OVERWRITTEN",
            "gusnion-WaifuStudio-abc/ComfyUI/models/evil.txt": b"evil",
            "gusnion-WaifuStudio-abc/.venv-linux/bin/python": b"evil",
            "gusnion-WaifuStudio-abc/tools/hack.exe": b"evil",
            "gusnion-WaifuStudio-abc/../escape.txt": b"evil",
        })

        def fake_http(method, url, headers, timeout):
            return 200, zip_bytes

        res = apply_update(
            self.app_root,
            self.data_dir,
            zipball_url="https://api.github.com/repos/gusnion/WaifuStudio/zipball/v3.1.0",
            http_fn=fake_http,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["install_kind"], "zip")
        self.assertEqual(res["updated_files"], 3)
        self.assertEqual((self.app_root / "app" / "server.py").read_bytes(), b"# new server\n")
        self.assertEqual((self.app_root / "static" / "js" / "main.js").read_bytes(), b"// new js\n")
        self.assertEqual((self.app_root / "start.sh").read_bytes(), b"#!/usr/bin/env bash\n")

        # Datos de usuario y carpetas protegidas intactos
        self.assertEqual((self.data_dir / "waifu.db").read_bytes(), b"SQLITE_USER_DATA")
        self.assertEqual((Path(res["backup_dir"]) / "waifu.db").read_bytes(), b"SQLITE_USER_DATA")
        self.assertFalse((self.app_root / "ComfyUI").exists())
        self.assertFalse((self.app_root / ".venv-linux").exists())
        self.assertFalse((self.app_root / "tools").exists())
        self.assertFalse((self.root / "escape.txt").exists())

    def test_api_update_check_and_apply_routes(self) -> None:
        api_data_dir = self.root / "api_data"
        cfg = EngineConfig(
            comfy_root=self.root / "ComfyUI",
            comfy_url="http://127.0.0.1:8288",
            data_dir=api_data_dir,
        )
        app = create_app(config=cfg)
        client = TestClient(app)

        with patch(
            "app.routes.updater.check_for_update",
            return_value={
                "ok": True,
                "current": "3.0.0",
                "latest": "v3.1.0",
                "update_available": True,
                "install_kind": "git",
                "release_url": "https://github.com/gusnion/WaifuStudio/releases/tag/v3.1.0",
                "zipball_url": "https://api.github.com/repos/gusnion/WaifuStudio/zipball/v3.1.0",
            },
        ):
            r = client.get("/api/update/check")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["update_available"])

        with patch(
            "app.routes.updater.apply_update",
            return_value={
                "ok": True,
                "install_kind": "git",
                "backup_dir": str(api_data_dir / "backups" / "pre-update-test"),
                "restart_required": True,
                "message": "Actualizacion aplicada",
            },
        ):
            r2 = client.post("/api/update/apply", json={})
            self.assertEqual(r2.status_code, 200)
            self.assertTrue(r2.json()["ok"])
            self.assertTrue(r2.json()["restart_required"])


if __name__ == "__main__":
    unittest.main()
