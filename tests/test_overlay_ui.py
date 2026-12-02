"""Testy integracyjne UI nakładki (offscreen): brak zombie, stałe capture_area, Markdown i stany."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Iterator, Optional
import unittest
from unittest.mock import patch

from PIL import Image
from PyQt6.QtCore import QPoint, QRect, QSettings, QTimer
from PyQt6.QtWidgets import QApplication, QWidget

from screenlens.ai.base import AIProvider, VisionRequest
from screenlens.ai.controller import AIController
from screenlens.capture.base import CaptureBackend
from screenlens.config import ConfigManager
from screenlens.platform.environment import PlatformInfo
from screenlens.ui.overlay import ScreenOverlay


class _DummyCapture(CaptureBackend):
    name = "dummy-test"

    def grab_region(self, widget: QWidget, inner_rect: QRect) -> Optional[Image.Image]:
        return Image.new("RGB", (max(20, inner_rect.width()), max(20, inner_rect.height())), (255, 255, 255))


class _DelayedProvider(AIProvider):
    def __init__(self) -> None:
        self.release_event = threading.Event()

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        self.release_event.wait(timeout=2.0)
        if not cancel_event.is_set():
            yield "Wynik po czasie"


class TestScreenOverlayUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._app = QApplication.instance() or QApplication([])

    def _create_overlay(
        self, tmp_dir: str, ai_ctrl: Optional[AIController] = None
    ) -> ScreenOverlay:
        qset = QSettings(str(Path(tmp_dir) / "ui.ini"), QSettings.Format.IniFormat)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test_key"}, clear=False):
            cfg_mgr = ConfigManager(settings=qset, dotenv_path=Path(tmp_dir) / ".env")
            cfg = cfg_mgr.load()
            cfg.enable_tray = False
            cfg.minimize_to_tray_on_close = False
            cfg_mgr.save(cfg)

        ctrl = ai_ctrl or AIController()
        plat = PlatformInfo(
            os_name="linux",
            is_wayland_session=False,
            has_x11_display=False,
            qt_platform_name="offscreen",
            desktop_env="test",
        )
        return ScreenOverlay(
            config_manager=cfg_mgr,
            capture_backend=_DummyCapture(),
            ai_controller=ctrl,
            platform_info=plat,
        )

    def test_closing_tool_window_quits_event_loop_no_zombie(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()

            timed_out = {"value": False}
            QTimer.singleShot(60, overlay.close)
            safety_timer = QTimer()
            safety_timer.setSingleShot(True)
            safety_timer.timeout.connect(
                lambda: (timed_out.__setitem__("value", True), self._app.quit())
            )
            safety_timer.start(1000)

            self._app.exec()
            safety_timer.stop()
            self.assertFalse(
                timed_out["value"],
                "Zamknięcie okna ScreenOverlay nie zakończyło QApplication.exec() (proces-zombie)!",
            )

    def test_long_answer_and_angle_brackets_never_shrink_capture_area(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()
            QApplication.processEvents()

            cap_before = QRect(overlay.capture_area.geometry())
            self.assertGreater(cap_before.height(), 80)

            long_md = "\n".join(
                [
                    f"Linia {i}: std::vector<int> v; <div>tag</div> oraz a < b && c > d"
                    for i in range(45)
                ]
            )
            overlay.set_answer_markdown(long_md)
            QApplication.processEvents()

            cap_after = QRect(overlay.capture_area.geometry())
            self.assertEqual(
                cap_before,
                cap_after,
                "Długa odpowiedź zmieniła geometrię capture_area (błąd pętli API)!",
            )

            plain = overlay.answer_browser.toPlainText()
            self.assertIn("std::vector<int>", plain)
            self.assertIn("<div>tag</div>", plain)
            overlay.request_quit()

    def test_collapse_and_expand_restores_exact_geometry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()
            QApplication.processEvents()

            h_expanded = overlay.height()
            cap_h_before = overlay.capture_area.height()

            overlay.toggle_collapse()
            QApplication.processEvents()
            self.assertEqual(overlay.height(), overlay.TOP_BAR_HEIGHT)

            overlay.toggle_collapse()
            QApplication.processEvents()
            self.assertEqual(overlay.height(), h_expanded)
            self.assertEqual(overlay.capture_area.height(), cap_h_before)
            overlay.request_quit()

    def test_hit_test_eliminates_dead_zones_and_topbar_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()
            QApplication.processEvents()

            # Środek top_bar (y=14) musi przesuwać okno ("move"), a nie rozciągać ("t")!
            self.assertEqual(overlay._hit_test(QPoint(overlay.width() // 2, 14)), "move")
            # Sama górna krawędź (y=1) rozciąga ("t")
            self.assertEqual(overlay._hit_test(QPoint(overlay.width() // 2, 1)), "t")
            # Namalowany górny pasek ramki capture_area (nie jest już martwą strefą!)
            cap_top = overlay.capture_area.geometry().top() + 3
            self.assertEqual(overlay._hit_test(QPoint(overlay.width() // 2, cap_top)), "move")
            # Pasek splittera
            sp_y = overlay.splitter_bar.geometry().center().y()
            self.assertEqual(overlay._hit_test(QPoint(overlay.width() // 2, sp_y)), "splitter")
            overlay.request_quit()

    def test_toggling_auto_off_during_analysis_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            delayed = _DelayedProvider()
            ctrl = AIController(providers={"gemini": delayed})
            overlay = self._create_overlay(tmp, ai_ctrl=ctrl)
            overlay.show()
            QApplication.processEvents()

            overlay.trigger_manual_solve()
            QApplication.processEvents()

            # Użytkownik wyłącza Auto w trakcie analizy w tle
            self.assertTrue(overlay.config.auto_detect)
            overlay.toggle_auto_detect()
            self.assertFalse(overlay.config.auto_detect)

            # Zwalniamy odpowiedź z wątku tła i czekamy na sygnał zakończenia (deterministycznie)
            finished = []
            ctrl.request_succeeded.connect(lambda _rid, _entry: finished.append(True))
            delayed.release_event.set()
            deadline = time.monotonic() + 5.0
            while not finished and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertTrue(finished, "Wątek AI nie zakończył analizy w oczekiwanym czasie.")
            self.assertEqual(overlay._border_state, "paused")
            status_txt = overlay.status_label.text()
            self.assertTrue(
                "wstrzymane" in status_txt or "paused" in status_txt,
                f"Nieoczekiwany tekst statusu po wstrzymaniu: {status_txt!r}",
            )
            overlay.request_quit()

    def test_settings_dialog_and_copy_clipboard(self) -> None:
        from screenlens.ui.settings_dialog import SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()
            QApplication.processEvents()

            overlay.set_answer_markdown("Wynik testowy: 128")
            overlay.copy_current_answer()
            cb = QApplication.clipboard()
            assert cb is not None
            self.assertIn("128", cb.text())

            dlg = SettingsDialog(
                config=overlay.config,
                diagnostics_provider=overlay.build_diagnostics_summary,
            )
            dlg.edit_gemini_model.setText("gemini-custom-test")
            dlg.spin_font.setValue(16)
            idx_text = dlg.combo_routing.findData("text_only")
            self.assertGreaterEqual(idx_text, 0)
            dlg.combo_routing.setCurrentIndex(idx_text)
            dlg.spin_ocr_conf.setValue(0.75)
            dlg._on_save()
            updated = dlg.result_config()
            self.assertEqual(updated.gemini_model, "gemini-custom-test")
            self.assertEqual(updated.font_size_px, 16)
            self.assertEqual(updated.vision_routing_mode, "text_only")
            self.assertAlmostEqual(updated.ocr_min_confidence, 0.75)

            cap_h_before = overlay.capture_area.height()
            updated.answer_panel_height = overlay.config.answer_panel_height + 40
            overlay.apply_updated_config(updated)
            QApplication.processEvents()
            self.assertEqual(overlay.capture_area.height(), cap_h_before)
            overlay.request_quit()

    def test_wayland_restore_token_from_worker_survives_settings_and_shutdown(self) -> None:
        from screenlens.app import _WaylandTokenBridge
        from screenlens.ui.settings_dialog import SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            qset = QSettings(str(Path(tmp) / "ui_token.ini"), QSettings.Format.IniFormat)
            cfg_mgr = ConfigManager(settings=qset, dotenv_path=Path(tmp) / ".env")

            bridge = _WaylandTokenBridge()
            plat = PlatformInfo(
                os_name="linux",
                is_wayland_session=True,
                has_x11_display=True,
                qt_platform_name="offscreen",
                desktop_env="GNOME",
            )
            overlay = ScreenOverlay(
                config_manager=cfg_mgr,
                capture_backend=_DummyCapture(),
                ai_controller=AIController(),
                platform_info=plat,
            )
            bridge.token_updated.connect(overlay.update_wayland_restore_token)
            overlay.show()
            QApplication.processEvents()

            # Otwórz SettingsDialog ZANIM wątek Wayland dostarczy nowy restore_token
            dlg = SettingsDialog(
                config=overlay.config,
                diagnostics_provider=overlay.build_diagnostics_summary,
            )

            # Wątek roboczy emituje nowy token
            worker = threading.Thread(
                target=bridge.on_token_from_worker,
                args=("wayland_tok_987654",),
            )
            worker.start()
            worker.join(timeout=1.0)
            for _ in range(10):
                QApplication.processEvents()

            self.assertEqual(overlay.config.wayland_restore_token, "wayland_tok_987654")

            # Zapisanie wcześniej otwartych Ustawień NIE może wykasować tokena!
            dlg.spin_font.setValue(15)
            dlg._on_save()
            overlay.apply_updated_config(dlg.result_config())

            # Zamknięcie aplikacji (_save_window_geometry) również musi zachować token!
            overlay.resize(700, 500)
            overlay.shutdown()

            reloaded = cfg_mgr.load()
            self.assertEqual(reloaded.wayland_restore_token, "wayland_tok_987654")
            self.assertEqual(reloaded.font_size_px, 15)

    def test_live_language_switch_english_and_polish(self) -> None:
        from screenlens.ui.settings_dialog import SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            overlay = self._create_overlay(tmp)
            overlay.show()
            QApplication.processEvents()

            dlg = SettingsDialog(
                config=overlay.config,
                diagnostics_provider=overlay.build_diagnostics_summary,
            )
            en_idx = dlg.combo_language.findData("en")
            self.assertGreaterEqual(en_idx, 0)
            dlg.combo_language.setCurrentIndex(en_idx)
            self.assertEqual(dlg.btn_save.text(), "Save Settings")
            dlg._on_save()
            overlay.apply_updated_config(dlg.result_config())

            self.assertEqual(overlay.btn_followup.text(), "✎ Follow up")
            self.assertEqual(overlay.btn_copy.text(), "⎘ Copy")
            self.assertIn("Mode: Concise answer", overlay.btn_preset.text())

            pl_idx = dlg.combo_language.findData("pl")
            self.assertGreaterEqual(pl_idx, 0)
            dlg.combo_language.setCurrentIndex(pl_idx)
            self.assertEqual(dlg.btn_save.text(), "Zapisz ustawienia")
            dlg._on_save()
            overlay.apply_updated_config(dlg.result_config())

            self.assertEqual(overlay.btn_followup.text(), "✎ Doprecyzuj")
            self.assertEqual(overlay.btn_copy.text(), "⎘ Kopiuj")
            self.assertIn("Tryb: Zwięzła odpowiedź", overlay.btn_preset.text())
            overlay.request_quit()


if __name__ == "__main__":
    unittest.main()
