"""Modele danych, wyjątki i wspólny interfejs dostawców AI."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import ssl
import threading
from typing import Any, Iterator, List, Optional

from screenlens.i18n import tr


def get_ssl_context() -> Optional[ssl.SSLContext]:
    """Zwraca kontekst SSL z bazą certyfikatów `certifi` (niezawodny w paczkach PyInstaller)."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


class AIError(Exception):
    """Bazowy wyjątek warstwy AI ze zwięzłym komunikatem dla interfejsu."""

    def __init__(
        self,
        user_message: str,
        *,
        retryable: bool = False,
        is_config_error: bool = False,
        status_code: Optional[int] = None,
    ) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.retryable = retryable
        self.is_config_error = is_config_error
        self.status_code = status_code


class AIConfigError(AIError):
    """Błąd klucza API lub autoryzacji (nie podlega automatycznemu ponawianiu)."""

    def __init__(self, user_message: str, status_code: Optional[int] = None) -> None:
        super().__init__(
            user_message,
            retryable=False,
            is_config_error=True,
            status_code=status_code,
        )


class AITransientError(AIError):
    """Przejściowy błąd sieci, limit 429 lub przeciążenie serwera (podlega retry/backoff)."""

    def __init__(self, user_message: str, status_code: Optional[int] = None) -> None:
        super().__init__(
            user_message,
            retryable=True,
            is_config_error=False,
            status_code=status_code,
        )


@dataclass
class ConversationTurn:
    role: str  # "user" | "assistant"
    text: str


@dataclass
class VisionRequest:
    image_png_bytes: bytes
    initial_prompt: str
    model: str
    api_key: str
    base_url: str = ""
    extracted_text: Optional[str] = None
    turns: List[ConversationTurn] = field(default_factory=list)
    timeout_seconds: float = 30.0
    stream: bool = True
    language: str = "pl"

    @property
    def has_image(self) -> bool:
        return bool(self.image_png_bytes)

    def build_text_only_prompt(self) -> str:
        text = (self.extracted_text or "").strip()
        if not text:
            return self.initial_prompt
        prefix = tr(self.language, "ai_text_prompt_prefix")
        return f"{self.initial_prompt}\n\n---\n{prefix}\n{text}"


@dataclass
class HistoryEntry:
    timestamp: float
    provider: str
    model: str
    preset_label: str
    initial_prompt: str
    image_png_bytes: bytes
    input_mode: str = "vision"  # "vision" | "ocr-text"
    extracted_text: Optional[str] = None
    turns: List[ConversationTurn] = field(default_factory=list)
    fingerprint: Optional[Any] = None

    def render_markdown(self, streaming_tail: Optional[str] = None) -> str:
        """Buduje sformatowany dokument Markdown dla odpowiedzi i ewentualnych dopytań."""
        blocks: List[str] = []
        for idx, turn in enumerate(self.turns):
            if idx == 0 and turn.role == "assistant":
                blocks.append(turn.text)
            elif turn.role == "user":
                blocks.append(f"---\n**Ty:** {turn.text}")
            else:
                blocks.append(turn.text)

        if streaming_tail is not None:
            blocks.append(streaming_tail)

        return "\n\n".join(b for b in blocks if b is not None).strip()

    def latest_answer_text(self) -> str:
        for turn in reversed(self.turns):
            if turn.role == "assistant":
                return turn.text
        return ""


class AIProvider(ABC):
    """Abstrakcyjny dostawca modeli wizyjnych z obsługą streamingu."""

    @abstractmethod
    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        """Zwraca kolejne fragmenty tekstu odpowiedzi."""

    def close(self) -> None:
        """Zwalnia zasoby połączeń HTTP."""
