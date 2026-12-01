"""Testy jednostkowe lokalnego OCR (RapidOCR), klasyfikatora tekst-vs-obrazek i routingu w AIController."""

from __future__ import annotations

import os
import threading
import time
from typing import Iterator, List
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw
from PyQt6.QtWidgets import QApplication

from screenlens.ai.base import AIProvider, VisionRequest
from screenlens.ai.controller import AIController
from screenlens.ai.local_ocr import (
    ContentRouteDecision,
    LocalOcrEngine,
    OcrLine,
    _order_ocr_lines,
    inspect_non_text_regions,
)
from screenlens.config import AppConfig


class _StubOcrEngine(LocalOcrEngine):
    """Atrapa LocalOcrEngine wstrzykująca gotowe linie OCR bez ładowania wag ONNX."""

    def __init__(self, lines: List[OcrLine]) -> None:
        super().__init__()
        self._stub_lines = lines

    def recognize(self, img: Image.Image) -> List[OcrLine]:
        return list(self._stub_lines)


class _MissingOcrEngine(LocalOcrEngine):
    def recognize(self, img: Image.Image) -> List[OcrLine]:
        raise RuntimeError("Brak zainstalowanego pakietu RapidOCR")


class _CaptureRequestProvider(AIProvider):
    def __init__(self) -> None:
        self.requests: List[VisionRequest] = []

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        self.requests.append(request)
        yield "OK"


class TestLocalOcrAndClassifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._app = QApplication.instance() or QApplication([])

    @staticmethod
    def _make_text_image(dark_mode: bool = False) -> tuple[Image.Image, List[OcrLine]]:
        bg = (22, 27, 34) if dark_mode else (255, 255, 255)
        fg = (230, 237, 243) if dark_mode else (20, 20, 20)
        img = Image.new("RGB", (600, 320), bg)
        draw = ImageDraw.Draw(img)
        draw.text((40, 40), "Pytanie: Ile wynosi 2 + 2?", fill=fg)
        draw.text((40, 80), "Zaznacz poprawną odpowiedź: A) 3  B) 4", fill=fg)
        # Cienki separator UI (1 px) nie powinien mylić klasyfikatora jako obrazek
        draw.line([(20, 120), (580, 120)], fill=(120, 130, 140), width=1)

        box1 = np.array([[36, 36], [300, 36], [300, 62], [36, 62]], dtype=np.float32)
        box2 = np.array([[36, 76], [380, 76], [380, 102], [36, 102]], dtype=np.float32)
        lines = [
            OcrLine(box=box2, text="Zaznacz poprawną odpowiedź: A) 3  B) 4", confidence=0.96),
            OcrLine(box=box1, text="Pytanie: Ile wynosi 2 + 2?", confidence=0.98),
        ]
        return img, lines

    def test_order_ocr_lines_sorts_top_to_bottom_and_left_to_right(self) -> None:
        l_row2 = OcrLine(np.array([[10, 60], [90, 60], [90, 80], [10, 80]]), "Druga linia", 0.9)
        l_row1_right = OcrLine(np.array([[120, 10], [200, 10], [200, 30], [120, 30]]), "świecie", 0.9)
        l_row1_left = OcrLine(np.array([[10, 12], [100, 12], [100, 32], [10, 32]]), "Witaj", 0.9)

        ordered = _order_ocr_lines([l_row2, l_row1_right, l_row1_left])
        self.assertEqual(ordered, "Witaj świecie\nDruga linia")

    def test_classifier_detects_text_only_on_light_and_dark_themes(self) -> None:
        for dark in (False, True):
            img, lines = self._make_text_image(dark_mode=dark)
            engine = _StubOcrEngine(lines)
            res = engine.analyze_image(img)
            self.assertEqual(res.decision, ContentRouteDecision.TEXT_ONLY)
            self.assertIn("Ile wynosi 2 + 2?", res.extracted_text)
            self.assertGreater(res.mean_confidence, 0.9)

    def test_classifier_detects_embedded_graphic_outside_text_boxes(self) -> None:
        img, lines = self._make_text_image(dark_mode=False)
        draw = ImageDraw.Draw(img)
        # Rysujemy kolorowy wykres / obrazek (120x120 px) poniżej tekstu
        draw.rectangle([200, 150, 340, 280], fill=(35, 110, 220))
        draw.ellipse([225, 175, 315, 255], fill=(240, 180, 40))

        has_graphic, ratio, cluster = inspect_non_text_regions(img, [l.box for l in lines])
        self.assertTrue(has_graphic)
        self.assertGreaterEqual(cluster, 5)
        self.assertGreater(ratio, 0.03)

        engine = _StubOcrEngine(lines)
        res = engine.analyze_image(img)
        self.assertEqual(res.decision, ContentRouteDecision.HAS_IMAGE)

    def test_low_ocr_confidence_falls_back_to_vision_in_hybrid_mode(self) -> None:
        img, lines = self._make_text_image(dark_mode=False)
        low_conf_lines = [OcrLine(l.box, l.text, 0.41) for l in lines]
        engine = _StubOcrEngine(low_conf_lines)
        res = engine.analyze_image(img, min_confidence=0.65)
        self.assertEqual(res.decision, ContentRouteDecision.HAS_IMAGE)
        self.assertIn("Niska pewność OCR", res.reason)

    def test_parse_raw_output_supports_both_rapidocr_v2_and_v1_formats(self) -> None:
        class _V2Output:
            boxes = [np.array([[0, 0], [50, 0], [50, 20], [0, 20]])]
            txts = ("Zażółć gęślą jaźń",)
            scores = (0.97,)

        parsed_v2 = LocalOcrEngine._parse_raw_output(_V2Output())
        self.assertEqual(len(parsed_v2), 1)
        self.assertEqual(parsed_v2[0].text, "Zażółć gęślą jaźń")

        v1_tuple = ([[[[0, 0], [50, 0], [50, 20], [0, 20]], "Linia v1", 0.91]], [0.1])
        parsed_v1 = LocalOcrEngine._parse_raw_output(v1_tuple)
        self.assertEqual(len(parsed_v1), 1)
        self.assertEqual(parsed_v1[0].text, "Linia v1")

    def test_controller_hybrid_text_only_sends_zero_image_bytes_including_followup(self) -> None:
        img, lines = self._make_text_image(dark_mode=False)
        provider = _CaptureRequestProvider()
        ctrl = AIController(
            providers={"gemini": provider},
            ocr_engine=_StubOcrEngine(lines),
        )
        try:
            cfg = AppConfig(
                provider="gemini",
                gemini_api_key="test",
                vision_routing_mode="hybrid",
            )
            modes = []
            finished = []
            ctrl.analysis_mode_resolved.connect(lambda rid, mode: modes.append(mode))
            ctrl.request_succeeded.connect(
                lambda rid, entry: (
                    ctrl.record_completed_entry(entry, is_followup=len(entry.turns) > 1),
                    finished.append(entry),
                )
            )

            ctrl.submit_image_solve(img, fingerprint="fp_txt", cfg=cfg)
            deadline = time.monotonic() + 3.0
            while len(finished) < 1 and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(modes, ["ocr-text"])
            self.assertEqual(len(provider.requests), 1)
            self.assertEqual(provider.requests[0].image_png_bytes, b"")
            self.assertIn("Ile wynosi 2 + 2?", provider.requests[0].extracted_text or "")

            # Kolejne pytanie uzupełniające również nie może wysyłać obrazka!
            ctrl.submit_followup("Wyjaśnij krócej", cfg=cfg)
            while len(finished) < 2 and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(provider.requests), 2)
            self.assertEqual(provider.requests[1].image_png_bytes, b"")
            self.assertEqual(finished[1].input_mode, "ocr-text")
        finally:
            ctrl.shutdown()

    def test_controller_hybrid_with_missing_rapidocr_falls_back_to_vision(self) -> None:
        img, _ = self._make_text_image()
        provider = _CaptureRequestProvider()
        ctrl = AIController(
            providers={"gemini": provider},
            ocr_engine=_MissingOcrEngine(),
        )
        try:
            cfg = AppConfig(
                provider="gemini",
                gemini_api_key="test",
                vision_routing_mode="hybrid",
            )
            finished = []
            ctrl.request_succeeded.connect(lambda rid, entry: finished.append(entry))
            ctrl.submit_image_solve(img, fingerprint="fp_fb", cfg=cfg)

            deadline = time.monotonic() + 3.0
            while not finished and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(provider.requests), 1)
            self.assertTrue(provider.requests[0].has_image)
            self.assertEqual(finished[0].input_mode, "vision")
        finally:
            ctrl.shutdown()

    def test_controller_text_only_mode_requires_rapidocr_when_missing(self) -> None:
        img, _ = self._make_text_image()
        provider = _CaptureRequestProvider()
        ctrl = AIController(
            providers={"gemini": provider},
            ocr_engine=_MissingOcrEngine(),
        )
        try:
            cfg = AppConfig(
                provider="gemini",
                gemini_api_key="test",
                vision_routing_mode="text_only",
            )
            errors = []
            ctrl.request_failed.connect(lambda rid, msg, is_cfg: errors.append((msg, is_cfg)))
            ctrl.submit_image_solve(img, fingerprint="fp_miss", cfg=cfg)

            deadline = time.monotonic() + 2.0
            while not errors and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(provider.requests), 0)
            self.assertEqual(len(errors), 1)
            self.assertTrue(errors[0][1])
            self.assertIn("RapidOCR", errors[0][0])
        finally:
            ctrl.shutdown()

    def test_controller_always_vision_skips_ocr_completely(self) -> None:
        img, _ = self._make_text_image()
        provider = _CaptureRequestProvider()
        with patch.object(LocalOcrEngine, "analyze_image", side_effect=AssertionError("OCR nie powinien biec")):
            ctrl = AIController(providers={"gemini": provider})
            try:
                cfg = AppConfig(
                    provider="gemini",
                    gemini_api_key="test",
                    vision_routing_mode="always_vision",
                )
                finished = []
                ctrl.request_succeeded.connect(lambda rid, entry: finished.append(entry))
                ctrl.submit_image_solve(img, fingerprint="fp_vis", cfg=cfg)

                deadline = time.monotonic() + 3.0
                while not finished and time.monotonic() < deadline:
                    QApplication.processEvents()
                    time.sleep(0.02)

                self.assertEqual(len(provider.requests), 1)
                self.assertTrue(provider.requests[0].has_image)
            finally:
                ctrl.shutdown()

    def test_lazy_candidate_fallback_when_first_config_raises_on_call(self) -> None:
        img, _ = self._make_text_image()

        def failing_engine(_arr):
            raise ValueError("Unsupported rec.lang_type='latin' for PP-OCRv6 small model.")

        def working_engine(_arr):
            return ([[[[10, 10], [100, 10], [100, 30], [10, 30]], "Poprawny tekst", 0.96]], [0.05])

        engine = LocalOcrEngine()
        engine._candidate_configs = [
            ("bad_lazy_cfg", lambda: failing_engine),
            ("good_fallback_cfg", lambda: working_engine),
        ]
        lines = engine.recognize(img)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].text, "Poprawny tekst")
        self.assertEqual(engine._backend_label, "good_fallback_cfg")


if __name__ == "__main__":
    unittest.main()
