"""Garantias de la instalacion automatica de FFmpeg/FFprobe."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install" / "install.ps1"


class FfmpegInstallTests(unittest.TestCase):
    def test_url_y_hash_fijados(self):
        text = INSTALL.read_text(encoding="utf-8")
        self.assertNotIn("-Sha256 ''", text)
        ffmpeg = text.split("function Install-Ffmpeg {", 1)[1].split("\n}", 1)[0]
        self.assertIn(
            "$url = 'https://github.com/GyanD/codexffmpeg/releases/download/"
            "9.0.2/ffmpeg-9.0.2-essentials_build.zip'",
            ffmpeg,
        )
        self.assertIn(
            "$sha256 = '60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba'",
            ffmpeg,
        )
        self.assertIn("$bytes = 114768076\n", ffmpeg)
        self.assertIn("Get-VerifiedFile -Url $url -Destination $zip -Sha256 $sha256 -Bytes $bytes", ffmpeg)

    def test_pendientes_siguen_admitiendo_modelos_tras_un_fallo(self):
        text = INSTALL.read_text(encoding="utf-8")
        # En Windows PowerShell, += convierte la lista en un array de tamaño fijo.
        self.assertNotRegex(text, r"(?i)\$script:Pending\s*\+=")
        self.assertIn("$script:Pending.Add('ffmpeg/ffprobe')", text)
        self.assertIn("$script:Pending.Add('acceso directo WAIFUSTUDIO.lnk')", text)

    def test_mensajes_bat_no_cierran_el_bloque_if(self):
        text = (ROOT / "install.bat").read_text(encoding="utf-8")
        for command in ("start.bat", "healthcheck.bat", "stop.bat"):
            line = next(s for s in text.splitlines() if s.lstrip().startswith("echo ") and command in s)
            self.assertNotRegex(line, r"(?<!\^)[()]")

    def test_aviso_gpl(self):
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("FFmpeg", notices)
        self.assertIn("GPL", notices)


if __name__ == "__main__":
    unittest.main()
