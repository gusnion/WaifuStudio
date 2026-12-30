"""Catálogo portátil de LoRAs para las pruebas sin modelos instalados."""

import tempfile
from pathlib import Path
from unittest import mock

from app import loras

LORA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "loras.json"


class LoraFixtureMixin:
    def setUp(self):
        super().setUp()
        # No mezclar el catálogo de pruebas con el de WAIFU_DATA_DIR.
        user = tempfile.TemporaryDirectory()
        self.addCleanup(user.cleanup)
        registry = mock.patch.multiple(
            loras,
            DEFAULT_PATH=LORA_FIXTURE,
            user_registry_path=lambda: Path(user.name) / "loras.json",
        )
        registry.start()
        self.addCleanup(registry.stop)
