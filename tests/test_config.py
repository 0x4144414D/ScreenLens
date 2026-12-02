"""Testy jednostkowe konfiguracji, parsera .env oraz braku zaszytych kluczy API."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QSettings

from screenlens.config import AppConfig, ConfigManager, parse_dotenv


class TestConfigAndSecurity(unittest.TestCase):
    def test_no_hardcoded_api_keys_in_codebase(self) -> None:
        root = Path(__file__).resolve().parent.parent
        cfg = AppConfig()
        self.assertEqual(cfg.gemini_api_key, "")
        self.assertEqual(cfg.openai_api_key, "")
        self.assertEqual(cfg.anthropic_api_key, "")

        # Upewnij się, że stary token AQ.Ab8... nie występuje w żadnym pliku .py
        for py_file in list((root / "screenlens").rglob("*.py")) + [root / "script.py"]:
            text = py_file.read_text(encoding="utf-8")
            self.assertNotIn("AQ.Ab8", text, f"Znaleziono zaszyty klucz w {py_file}")

    def test_parse_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "# komentarz\n"
                "GEMINI_API_KEY=test_gem_123 # komentarz inline\n"
                'export OPENAI_API_KEY="sk-openai-456"\n'
                "ANTHROPIC_API_KEY='ant-789'\n",
                encoding="utf-8",
            )
            parsed = parse_dotenv(env_file)
            self.assertEqual(parsed["GEMINI_API_KEY"], "test_gem_123")
            self.assertEqual(parsed["OPENAI_API_KEY"], "sk-openai-456")
            self.assertEqual(parsed["ANTHROPIC_API_KEY"], "ant-789")

    def test_config_manager_roundtrip_and_clamp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ini_path = str(Path(tmp) / "settings.ini")
            dotenv_path = Path(tmp) / ".env"
            dotenv_path.write_text("GEMINI_API_KEY=from_dotenv\n", encoding="utf-8")

            with patch.dict(os.environ, {}, clear=True):
                qset = QSettings(ini_path, QSettings.Format.IniFormat)
                mgr = ConfigManager(settings=qset, dotenv_path=dotenv_path)

                cfg = mgr.load()
                self.assertEqual(cfg.gemini_api_key, "from_dotenv")

                cfg.language = "pl"
                cfg.provider = "anthropic"
                cfg.vision_routing_mode = "text_only"
                cfg.ocr_min_confidence = 0.1  # powinno zostać przycięte do 0.30
                cfg.font_size_px = 99  # powinno zostać przycięte do 26
                cfg.window_opacity = 0.1  # powinno zostać przycięte do 0.35
                cfg.prompt_preset = "step_by_step"
                mgr.save(cfg)

                reloaded = mgr.load()
                self.assertEqual(reloaded.language, "pl")
                self.assertEqual(reloaded.provider, "anthropic")
                self.assertEqual(reloaded.vision_routing_mode, "text_only")
                self.assertAlmostEqual(reloaded.ocr_min_confidence, 0.30)
                self.assertEqual(reloaded.font_size_px, 26)
                self.assertAlmostEqual(reloaded.window_opacity, 0.35)
                self.assertEqual(reloaded.prompt_preset, "step_by_step")
                self.assertIn("krok po kroku", reloaded.effective_prompt().lower())

                reloaded.language = "en"
                self.assertEqual(reloaded.preset_label(), "Step by step")
                self.assertIn("step by step", reloaded.effective_prompt().lower())

    def test_language_auto_detection(self) -> None:
        cfg = AppConfig(language="auto")
        with patch.dict(os.environ, {"LC_ALL": "en_US.UTF-8"}, clear=True):
            self.assertEqual(cfg.effective_language(), "en")
            self.assertEqual(cfg.preset_label(), "Concise answer")
        with patch.dict(os.environ, {"LC_ALL": "pl_PL.UTF-8"}, clear=True):
            self.assertEqual(cfg.effective_language(), "pl")
            self.assertEqual(cfg.preset_label(), "Zwięzła odpowiedź")


if __name__ == "__main__":
    unittest.main()
