"""Dostawca Google Gemini oparty na oficjalnym SDK `google-genai` (ze streamingiem)."""

from __future__ import annotations

import logging
import threading
from typing import Any, Iterator, Optional, Tuple

from google import genai
from google.genai import types

from screenlens.ai.base import (
    AIConfigError,
    AIError,
    AIProvider,
    AITransientError,
    VisionRequest,
)

logger = logging.getLogger("screenlens.ai.gemini")


def _classify_gemini_exception(exc: Exception) -> AIError:
    msg = str(exc)
    low = msg.lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)

    if code in (401, 403) or "api_key_invalid" in low or "permission_denied" in low or "unauthenticated" in low:
        return AIConfigError(
            "Nieprawidłowy klucz GEMINI_API_KEY lub brak uprawnień (sprawdź ⚙ Ustawienia).",
            status_code=code,
        )
    if code == 404 or "not_found" in low or "not found" in low:
        return AIError(
            "Nie znaleziono wybranego modelu Gemini (sprawdź nazwę modelu w ⚙ Ustawienia).",
            retryable=False,
            status_code=404,
        )
    if code == 429 or "resource_exhausted" in low or "quota" in low or "429" in low:
        return AITransientError(
            "Przekroczono limit zapytań Gemini API (429).",
            status_code=429,
        )
    if code in (500, 502, 503, 504) or "unavailable" in low or "deadline" in low or "timeout" in low or "timed out" in low:
        return AITransientError(
            "Przekroczono czas oczekiwania lub serwer Gemini jest chwilowo przeciążony.",
            status_code=code,
        )
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return AITransientError("Błąd połączenia sieciowego z Gemini API.")

    short = msg.splitlines()[0][:160] if msg else type(exc).__name__
    return AIError(f"Błąd Gemini API: {short}", retryable=False, status_code=code)


class GeminiProvider(AIProvider):
    """Leniwie inicjalizowany klient Google Gemini z obsługą streamingu i tur follow-up."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._client: Optional[genai.Client] = None
        self._client_key: Optional[Tuple[str, int]] = None

    def _get_client(self, api_key: str, timeout_seconds: float) -> genai.Client:
        timeout_ms = max(1000, int(round(timeout_seconds * 1000)))
        cache_key = (api_key, timeout_ms)
        with self._lock:
            if self._client is None or self._client_key != cache_key:
                self._client = genai.Client(
                    api_key=api_key,
                    http_options=types.HttpOptions(timeout=timeout_ms),
                )
                self._client_key = cache_key
            return self._client

    @staticmethod
    def _build_contents(request: VisionRequest) -> list[Any]:
        if request.has_image:
            first_user_parts = [
                types.Part.from_bytes(data=request.image_png_bytes, mime_type="image/png"),
                types.Part.from_text(text=request.initial_prompt),
            ]
        else:
            first_user_parts = [
                types.Part.from_text(text=request.build_text_only_prompt()),
            ]

        if not request.turns:
            return first_user_parts

        contents: list[Any] = [
            types.Content(role="user", parts=first_user_parts),
        ]
        for turn in request.turns:
            role = "model" if turn.role == "assistant" else "user"
            contents.append(
                types.Content(role=role, parts=[types.Part.from_text(text=turn.text)])
            )
        return contents

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        if not request.api_key.strip():
            raise AIConfigError(
                "Brak klucza GEMINI_API_KEY. Kliknij ⚙ Ustawienia lub skonfiguruj plik .env."
            )

        client = self._get_client(request.api_key.strip(), request.timeout_seconds)
        contents = self._build_contents(request)

        try:
            if request.stream:
                stream = client.models.generate_content_stream(
                    model=request.model,
                    contents=contents,
                )
                for chunk in stream:
                    if cancel_event.is_set():
                        break
                    text = getattr(chunk, "text", None)
                    if text:
                        yield text
            else:
                resp = client.models.generate_content(
                    model=request.model,
                    contents=contents,
                )
                text = getattr(resp, "text", None)
                if text:
                    yield text
        except AIError:
            raise
        except Exception as exc:
            logger.warning("Wyjątek Gemini API: %s", exc)
            raise _classify_gemini_exception(exc) from exc

    def close(self) -> None:
        with self._lock:
            self._client = None
            self._client_key = None
