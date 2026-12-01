"""Testy dostawców AI (OpenAI SSE, Anthropic SSE, Gemini) oraz kontrolera z retry i historią."""

from __future__ import annotations

import os
import threading
import time
from typing import Iterator, List
import unittest

from PIL import Image
from PyQt6.QtWidgets import QApplication

from screenlens.ai.anthropic_provider import AnthropicProvider
from screenlens.ai.base import (
    AIConfigError,
    AIProvider,
    AITransientError,
    ConversationTurn,
    VisionRequest,
)
from screenlens.ai.controller import AIController
from screenlens.ai.gemini_provider import GeminiProvider
from screenlens.ai.openai_provider import OpenAICompatibleProvider
from screenlens.config import AppConfig


class _MockStreamingProvider(AIProvider):
    def __init__(self) -> None:
        self.calls: List[VisionRequest] = []
        self.fail_first_transient: bool = False
        self.fail_auth: bool = False
        self.slow_delay: float = 0.0

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        self.calls.append(request)
        if self.fail_auth:
            raise AIConfigError("Brak autoryzacji (401)", status_code=401)
        if self.fail_first_transient and len(self.calls) == 1:
            raise AITransientError("Chwilowy limit (429)", status_code=429)

        parts = ["Odpowiedź: ", "**42**"]
        if request.turns:
            parts = [f"Follow-up ({request.turns[-1].text}): ", "OK"]

        for p in parts:
            if self.slow_delay > 0:
                cancel_event.wait(timeout=self.slow_delay)
            if cancel_event.is_set():
                return
            yield p


class TestAIProvidersAndController(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls._app = QApplication.instance() or QApplication([])

    def test_openai_sse_parser_and_cancellation(self) -> None:
        sse = [
            b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"Wynik: "}}]}\n',
            b'data: {"choices":[{"delta":{"content":"123"}}]}\n',
            b"data: [DONE]\n",
        ]
        ev = threading.Event()
        chunks = list(OpenAICompatibleProvider.parse_sse_lines(iter(sse), ev))
        self.assertEqual("".join(chunks), "Wynik: 123")

        ev_cancel = threading.Event()
        ev_cancel.set()
        self.assertEqual(
            list(OpenAICompatibleProvider.parse_sse_lines(iter(sse), ev_cancel)), []
        )

    def test_anthropic_sse_parser_and_multiturn_messages(self) -> None:
        sse = [
            b"event: content_block_start\n",
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Cześć "}}\n'.encode("utf-8"),
            b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude"}}\n',
            b'data: {"type":"message_stop"}\n',
        ]
        ev = threading.Event()
        chunks = list(AnthropicProvider.parse_sse_lines(iter(sse), ev))
        self.assertEqual("".join(chunks), "Cześć Claude")

        req = VisionRequest(
            image_png_bytes=b"fake_png",
            initial_prompt="Rozwiąż",
            model="claude-3-7-sonnet-latest",
            api_key="key",
            turns=[
                ConversationTurn("assistant", "4"),
                ConversationTurn("user", "Dlaczego?"),
            ],
        )
        msgs = AnthropicProvider.build_messages(req)
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[0]["content"][0]["type"], "image")
        self.assertEqual(msgs[2]["content"], "Dlaczego?")

    def test_text_only_requests_omit_image_across_all_providers(self) -> None:
        req = VisionRequest(
            image_png_bytes=b"",
            initial_prompt="Odpowiedz krótko.",
            model="test-model",
            api_key="key",
            extracted_text="Jakie jest największe miasto w Polsce?",
            turns=[
                ConversationTurn("assistant", "Warszawa."),
                ConversationTurn("user", "A drugie?"),
            ],
        )
        self.assertFalse(req.has_image)

        oai_msgs = OpenAICompatibleProvider.build_messages(req)
        self.assertIsInstance(oai_msgs[0]["content"], str)
        self.assertIn("Jakie jest największe miasto w Polsce?", oai_msgs[0]["content"])

        ant_msgs = AnthropicProvider.build_messages(req)
        self.assertIsInstance(ant_msgs[0]["content"], str)
        self.assertIn("Jakie jest największe miasto w Polsce?", ant_msgs[0]["content"])

        gem_contents = GeminiProvider._build_contents(req)
        self.assertEqual(len(gem_contents), 3)
        self.assertEqual(len(gem_contents[0].parts), 1)
        self.assertIn("Jakie jest największe miasto w Polsce?", gem_contents[0].parts[0].text)

    def test_gemini_missing_key_raises_non_retryable_config_error(self) -> None:
        prov = GeminiProvider()
        req = VisionRequest(
            image_png_bytes=b"png",
            initial_prompt="Test",
            model="gemini-3.8-flash",
            api_key="",
        )
        with self.assertRaises(AIConfigError) as ctx:
            list(prov.stream_vision(req, threading.Event()))
        self.assertFalse(ctx.exception.retryable)

    def test_controller_streaming_history_and_followup(self) -> None:
        mock_prov = _MockStreamingProvider()
        ctrl = AIController(max_history=10, providers={"gemini": mock_prov})
        try:
            cfg = AppConfig(provider="gemini", gemini_api_key="k", max_retries=1)
            finished = []
            ctrl.request_succeeded.connect(
                lambda req_id, entry: (
                    ctrl.record_completed_entry(entry, is_followup=len(entry.turns) > 1),
                    finished.append((req_id, entry)),
                )
            )

            img = Image.new("RGB", (100, 80), color=(255, 255, 255))
            ctrl.submit_image_solve(img, fingerprint="fp1", cfg=cfg)

            deadline = time.monotonic() + 3.0
            while not finished and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(finished), 1)
            self.assertEqual(ctrl.history_count(), 1)
            entry1 = ctrl.current_entry()
            self.assertIsNotNone(entry1)
            assert entry1 is not None
            self.assertEqual(entry1.latest_answer_text(), "Odpowiedź: **42**")

            # Dopytanie (follow-up) dopisuje się do tego samego wpisu w historii
            ctrl.submit_followup("krócej", cfg=cfg)
            while len(finished) < 2 and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(finished), 2)
            self.assertEqual(ctrl.history_count(), 1)
            updated = ctrl.current_entry()
            assert updated is not None
            self.assertEqual(len(updated.turns), 3)
            self.assertIn("Follow-up (krócej): OK", updated.render_markdown())
        finally:
            ctrl.shutdown()

    def test_controller_does_not_retry_auth_error_but_cancels_cleanly(self) -> None:
        mock_prov = _MockStreamingProvider()
        mock_prov.fail_auth = True
        ctrl = AIController(providers={"gemini": mock_prov})
        try:
            cfg = AppConfig(provider="gemini", gemini_api_key="bad", max_retries=2)
            errors = []
            ctrl.request_failed.connect(lambda rid, msg, is_cfg: errors.append((rid, msg, is_cfg)))

            img = Image.new("RGB", (80, 80))
            ctrl.submit_image_solve(img, fingerprint=None, cfg=cfg)

            deadline = time.monotonic() + 2.0
            while not errors and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.02)

            self.assertEqual(len(mock_prov.calls), 1)  # brak zbędnych retry przy 401!
            self.assertEqual(len(errors), 1)
            self.assertTrue(errors[0][2])
        finally:
            ctrl.shutdown()

    def test_controller_retries_transient_429_and_succeeds(self) -> None:
        mock_prov = _MockStreamingProvider()
        mock_prov.fail_first_transient = True
        ctrl = AIController(providers={"gemini": mock_prov})
        try:
            cfg = AppConfig(provider="gemini", gemini_api_key="ok", max_retries=1)
            finished = []
            retries = []
            ctrl.retry_scheduled.connect(lambda rid, att, rem: retries.append((att, rem)))
            ctrl.request_succeeded.connect(lambda rid, entry: finished.append(entry))

            img = Image.new("RGB", (80, 80))
            ctrl.submit_image_solve(img, fingerprint="fp_retry", cfg=cfg)

            deadline = time.monotonic() + 5.0
            while not finished and time.monotonic() < deadline:
                QApplication.processEvents()
                time.sleep(0.05)

            self.assertEqual(len(mock_prov.calls), 2)
            self.assertGreaterEqual(len(retries), 1)
            self.assertEqual(len(finished), 1)
            self.assertEqual(finished[0].latest_answer_text(), "Odpowiedź: **42**")
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
