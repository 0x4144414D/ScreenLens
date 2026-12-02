"""Kontroler zapytań AI: pula wątków, anulowanie strumienia, retry/backoff i historia sesji."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
import copy
import logging
import threading
import time
from typing import Any, Deque, Dict, List, Optional

from PIL import Image
from PyQt6.QtCore import QObject, pyqtSignal

from screenlens.ai.anthropic_provider import AnthropicProvider
from screenlens.ai.base import (
    AIError,
    AIProvider,
    ConversationTurn,
    HistoryEntry,
    VisionRequest,
)
from screenlens.ai.gemini_provider import GeminiProvider
from screenlens.ai.local_ocr import ContentRouteDecision, LocalOcrEngine
from screenlens.ai.openai_provider import OpenAICompatibleProvider
from screenlens.capture.base import encode_image_to_png_bytes
from screenlens.config import AppConfig
from screenlens.i18n import tr

logger = logging.getLogger("screenlens.ai.controller")


class AIController(QObject):
    """Koordynuje asynchroniczne wywołania AI i zarządza historią odpowiedzi."""

    request_started = pyqtSignal(int, bool)          # (req_id, is_followup)
    analysis_mode_resolved = pyqtSignal(int, str)    # (req_id, "ocr-text" | "vision")
    stream_updated = pyqtSignal(int, str)            # (req_id, pelny_markdown_dotad)
    request_succeeded = pyqtSignal(int, object)      # (req_id, HistoryEntry)
    request_failed = pyqtSignal(int, str, bool)      # (req_id, komunikat, is_config_error)
    retry_scheduled = pyqtSignal(int, int, int)      # (req_id, proba, sekundy)
    history_changed = pyqtSignal(int, int)           # (aktualny_indeks_1based, liczba_wpisow)

    STREAM_UI_THROTTLE_S = 0.055

    def __init__(
        self,
        max_history: int = 30,
        providers: Optional[Dict[str, AIProvider]] = None,
        ocr_engine: Optional[LocalOcrEngine] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._providers: Dict[str, AIProvider] = providers or {
            "gemini": GeminiProvider(),
            "openai": OpenAICompatibleProvider(),
            "anthropic": AnthropicProvider(),
        }
        self._ocr_engine = ocr_engine or LocalOcrEngine()
        self._executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="ScreenLensAI"
        )
        self._lock = threading.Lock()
        self._request_id: int = 0
        self._active_cancel: Optional[threading.Event] = None
        self._in_flight_req_id: Optional[int] = None
        self._shutting_down: bool = False

        self._history: Deque[HistoryEntry] = deque(maxlen=max(5, max_history))
        self._history_index: int = -1

    @property
    def current_request_id(self) -> int:
        with self._lock:
            return self._request_id

    def is_busy(self) -> bool:
        with self._lock:
            return self._in_flight_req_id is not None

    def set_max_history(self, max_history: int) -> None:
        new_max = max(5, int(max_history))
        if new_max == self._history.maxlen:
            return
        items = list(self._history)[-new_max:]
        self._history = deque(items, maxlen=new_max)
        self._history_index = min(self._history_index, len(self._history) - 1)
        self._emit_history_state()

    def cancel_active(self) -> int:
        """Unieważnia bieżące zapytanie (np. gdy wykryto nową zmianę w ramce)."""
        with self._lock:
            self._request_id += 1
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
            self._in_flight_req_id = None
            return self._request_id

    # --- Nawigacja po historii ---

    def history_count(self) -> int:
        return len(self._history)

    def history_position(self) -> int:
        """Zwraca pozycję 1-based lub 0, gdy historia jest pusta."""
        if not self._history or self._history_index < 0:
            return 0
        return self._history_index + 1

    def can_go_back(self) -> bool:
        return len(self._history) > 0 and self._history_index > 0

    def can_go_forward(self) -> bool:
        return len(self._history) > 0 and self._history_index < len(self._history) - 1

    def current_entry(self) -> Optional[HistoryEntry]:
        if 0 <= self._history_index < len(self._history):
            return self._history[self._history_index]
        return None

    def go_back(self) -> Optional[HistoryEntry]:
        if self.can_go_back():
            self._history_index -= 1
            self._emit_history_state()
            return self.current_entry()
        return None

    def go_forward(self) -> Optional[HistoryEntry]:
        if self.can_go_forward():
            self._history_index += 1
            self._emit_history_state()
            return self.current_entry()
        return None

    def record_completed_entry(
        self, entry: HistoryEntry, is_followup: bool
    ) -> None:
        """Zapisuje ukończony wpis w historii (wywoływane w wątku głównym)."""
        if is_followup and 0 <= self._history_index < len(self._history):
            self._history[self._history_index] = entry
        else:
            self._history.append(entry)
            self._history_index = len(self._history) - 1
        self._emit_history_state()

    def _emit_history_state(self) -> None:
        self.history_changed.emit(self.history_position(), self.history_count())

    # --- Wysyłanie zapytań ---

    def submit_image_solve(
        self,
        image: Image.Image,
        fingerprint: Any,
        cfg: AppConfig,
    ) -> int:
        entry_template = HistoryEntry(
            timestamp=time.time(),
            provider=cfg.provider,
            model=cfg.active_model(),
            preset_label=cfg.preset_label(),
            initial_prompt=cfg.effective_prompt(),
            image_png_bytes=b"",
            input_mode="vision",
            extracted_text=None,
            turns=[],
            fingerprint=fingerprint,
        )
        return self._start_worker(
            entry_template, cfg=cfg, is_followup=False, image=image.copy()
        )

    def submit_followup(self, question: str, cfg: AppConfig) -> Optional[int]:
        base_entry = self.current_entry()
        clean_q = question.strip()
        if base_entry is None or not clean_q:
            return None

        entry_copy = HistoryEntry(
            timestamp=base_entry.timestamp,
            provider=cfg.provider,
            model=cfg.active_model(),
            preset_label=base_entry.preset_label,
            initial_prompt=base_entry.initial_prompt,
            image_png_bytes=base_entry.image_png_bytes,
            input_mode=base_entry.input_mode,
            extracted_text=base_entry.extracted_text,
            turns=copy.deepcopy(base_entry.turns) + [ConversationTurn(role="user", text=clean_q)],
            fingerprint=base_entry.fingerprint,
        )
        return self._start_worker(entry_copy, cfg=cfg, is_followup=True, image=None)

    def _start_worker(
        self,
        entry: HistoryEntry,
        cfg: AppConfig,
        is_followup: bool,
        image: Optional[Image.Image] = None,
    ) -> int:
        cancel_ev = threading.Event()
        with self._lock:
            if self._shutting_down:
                return self._request_id
            if self._active_cancel is not None:
                self._active_cancel.set()
            self._request_id += 1
            req_id = self._request_id
            self._active_cancel = cancel_ev
            self._in_flight_req_id = req_id

        cfg_snapshot = copy.deepcopy(cfg)
        self.request_started.emit(req_id, is_followup)
        self._executor.submit(
            self._worker_run,
            req_id,
            entry,
            cfg_snapshot,
            is_followup,
            cancel_ev,
            image,
        )
        return req_id

    def _is_still_current(self, req_id: int, cancel_ev: threading.Event) -> bool:
        if cancel_ev.is_set() or self._shutting_down:
            return False
        with self._lock:
            return req_id == self._request_id

    def _resolve_input_route(
        self,
        req_id: int,
        entry: HistoryEntry,
        cfg: AppConfig,
        image: Optional[Image.Image],
        cancel_ev: threading.Event,
    ) -> Optional[bool]:
        """Decyduje lokalnie między OCR-Text a Vision. Zwraca True, jeśli można kontynuować do API."""
        if image is None:
            self.analysis_mode_resolved.emit(req_id, entry.input_mode)
            return True

        mode = cfg.vision_routing_mode
        if mode == "always_vision":
            entry.image_png_bytes = encode_image_to_png_bytes(image, max_dim=cfg.max_image_dim)
            entry.input_mode = "vision"
            self.analysis_mode_resolved.emit(req_id, "vision")
            return True

        try:
            analysis = self._ocr_engine.analyze_image(
                image,
                min_confidence=cfg.ocr_min_confidence,
                non_text_area_threshold=cfg.ocr_non_text_area_threshold,
            )
        except Exception as exc:
            if not self._is_still_current(req_id, cancel_ev):
                return False
            if mode == "text_only":
                self._finish_error(req_id, cancel_ev, str(exc), True)
                return False
            logger.warning("Lokalny OCR niedostępny (%s) — fallback do Vision API.", exc)
            entry.image_png_bytes = encode_image_to_png_bytes(image, max_dim=cfg.max_image_dim)
            entry.input_mode = "vision"
            self.analysis_mode_resolved.emit(req_id, "vision")
            return True

        if not self._is_still_current(req_id, cancel_ev):
            return False

        if mode == "text_only":
            if not analysis.extracted_text.strip():
                entry.input_mode = "ocr-text"
                entry.turns.append(
                    ConversationTurn(
                        role="assistant",
                        text=tr(cfg.effective_language(), "ai_no_text_in_frame"),
                    )
                )
                with self._lock:
                    if req_id != self._request_id or self._shutting_down:
                        return False
                    if self._in_flight_req_id == req_id:
                        self._in_flight_req_id = None
                self.request_succeeded.emit(req_id, entry)
                return False

            logger.info("Routing AI -> OCR-Text [text_only] (%s)", analysis.reason)
            entry.image_png_bytes = b""
            entry.extracted_text = analysis.extracted_text
            entry.input_mode = "ocr-text"
            self.analysis_mode_resolved.emit(req_id, "ocr-text")
            return True

        # Tryb "hybrid"
        if analysis.decision == ContentRouteDecision.TEXT_ONLY:
            logger.info("Routing AI -> OCR-Text [hybrid] (%s)", analysis.reason)
            entry.image_png_bytes = b""
            entry.extracted_text = analysis.extracted_text
            entry.input_mode = "ocr-text"
            self.analysis_mode_resolved.emit(req_id, "ocr-text")
            return True

        logger.info("Routing AI -> Vision [hybrid] (%s)", analysis.reason)
        entry.image_png_bytes = encode_image_to_png_bytes(image, max_dim=cfg.max_image_dim)
        entry.input_mode = "vision"
        self.analysis_mode_resolved.emit(req_id, "vision")
        return True

    def _worker_run(
        self,
        req_id: int,
        entry: HistoryEntry,
        cfg: AppConfig,
        is_followup: bool,
        cancel_ev: threading.Event,
        image: Optional[Image.Image] = None,
    ) -> None:
        lang = cfg.effective_language()
        provider = self._providers.get(cfg.provider)
        if provider is None:
            self._finish_error(
                req_id, cancel_ev, tr(lang, "ai_unknown_provider", provider=cfg.provider), True
            )
            return

        if not self._resolve_input_route(req_id, entry, cfg, image, cancel_ev):
            return

        req = VisionRequest(
            image_png_bytes=entry.image_png_bytes,
            initial_prompt=entry.initial_prompt,
            model=cfg.active_model(),
            api_key=cfg.active_api_key(),
            base_url=cfg.openai_base_url,
            extracted_text=entry.extracted_text,
            turns=list(entry.turns),
            timeout_seconds=cfg.request_timeout_seconds,
            stream=cfg.streaming_enabled,
            language=lang,
        )

        max_attempts = 1 + max(0, cfg.max_retries)
        for attempt in range(1, max_attempts + 1):
            if not self._is_still_current(req_id, cancel_ev):
                return

            chunks: List[str] = []
            last_emit_ts = 0.0
            try:
                for piece in provider.stream_vision(req, cancel_ev):
                    if not self._is_still_current(req_id, cancel_ev):
                        return
                    chunks.append(piece)
                    now = time.monotonic()
                    if (now - last_emit_ts) >= self.STREAM_UI_THROTTLE_S:
                        last_emit_ts = now
                        partial_md = entry.render_markdown(streaming_tail="".join(chunks))
                        self.stream_updated.emit(req_id, partial_md)

                if not self._is_still_current(req_id, cancel_ev):
                    return

                answer = "".join(chunks).strip() or tr(lang, "ai_no_answer")
                entry.turns.append(ConversationTurn(role="assistant", text=answer))

                with self._lock:
                    if req_id != self._request_id or self._shutting_down:
                        return
                    if self._in_flight_req_id == req_id:
                        self._in_flight_req_id = None

                self.request_succeeded.emit(req_id, entry)
                return

            except AIError as exc:
                if not self._is_still_current(req_id, cancel_ev):
                    return
                if exc.retryable and attempt < max_attempts:
                    wait_s = min(8, 2 ** attempt)
                    logger.info(
                        "Przejściowy błąd AI (%s) — ponowienie %d/%d za %ds",
                        exc.user_message,
                        attempt,
                        cfg.max_retries,
                        wait_s,
                    )
                    for remaining in range(wait_s, 0, -1):
                        if not self._is_still_current(req_id, cancel_ev):
                            return
                        self.retry_scheduled.emit(req_id, attempt, remaining)
                        cancel_ev.wait(timeout=1.0)
                    continue

                self._finish_error(req_id, cancel_ev, exc.user_message, exc.is_config_error)
                return

            except Exception as exc:
                logger.exception("Nieoczekiwany wyjątek w wątku AI: %s", exc)
                short = str(exc).splitlines()[0][:140] if str(exc) else type(exc).__name__
                self._finish_error(
                    req_id, cancel_ev, tr(lang, "ai_internal_error", detail=short), False
                )
                return

    def _finish_error(
        self,
        req_id: int,
        cancel_ev: threading.Event,
        message: str,
        is_config_error: bool,
    ) -> None:
        with self._lock:
            if cancel_ev.is_set() or req_id != self._request_id or self._shutting_down:
                return
            if self._in_flight_req_id == req_id:
                self._in_flight_req_id = None
        self.request_failed.emit(req_id, message, is_config_error)

    def shutdown(self) -> None:
        with self._lock:
            self._shutting_down = True
            self._request_id += 1
            if self._active_cancel is not None:
                self._active_cancel.set()
                self._active_cancel = None
            self._in_flight_req_id = None

        self._executor.shutdown(wait=False, cancel_futures=True)
        for prov in self._providers.values():
            try:
                prov.close()
            except Exception:
                pass
