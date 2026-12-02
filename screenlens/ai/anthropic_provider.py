"""Dostawca Anthropic Claude Vision (/v1/messages) ze streamingiem SSE."""

from __future__ import annotations

import base64
import json
import logging
import socket
import threading
from typing import Any, Dict, Iterator, List
import urllib.error
import urllib.request

from screenlens import __version__
from screenlens.ai.base import (
    AIConfigError,
    AIError,
    AIProvider,
    AITransientError,
    VisionRequest,
    get_ssl_context,
)
from screenlens.ai.openai_provider import map_http_error
from screenlens.i18n import tr

logger = logging.getLogger("screenlens.ai.anthropic")


class AnthropicProvider(AIProvider):
    """Klient HTTPS SSE dla modeli wizyjnych Anthropic Claude."""

    API_URL = "https://api.anthropic.com/v1/messages"
    ANTHROPIC_VERSION = "2023-06-01"

    @staticmethod
    def build_messages(request: VisionRequest) -> List[Dict[str, Any]]:
        if request.has_image:
            b64_img = base64.b64encode(request.image_png_bytes).decode("ascii")
            first_content: Any = [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": b64_img,
                    },
                },
                {
                    "type": "text",
                    "text": request.initial_prompt,
                },
            ]
        else:
            first_content = request.build_text_only_prompt()

        messages: List[Dict[str, Any]] = [
            {
                "role": "user",
                "content": first_content,
            }
        ]
        for turn in request.turns:
            messages.append({"role": turn.role, "content": turn.text})
        return messages

    @staticmethod
    def parse_sse_lines(
        lines: Iterator[bytes], cancel_event: threading.Event
    ) -> Iterator[str]:
        for raw_line in lines:
            if cancel_event.is_set():
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue

            ev_type = data.get("type")
            if ev_type == "content_block_delta":
                delta = data.get("delta") or {}
                if delta.get("type") == "text_delta":
                    text = delta.get("text")
                    if isinstance(text, str) and text:
                        yield text
            elif ev_type == "error":
                err = data.get("error") or {}
                msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                raise AIError(f"Błąd strumienia Anthropic: {msg[:140]}")
            elif ev_type == "message_stop":
                break

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        api_key = request.api_key.strip()
        if not api_key:
            raise AIConfigError(tr(request.language, "ai_missing_anthropic_key"))

        body = {
            "model": request.model,
            "max_tokens": 2048,
            "messages": self.build_messages(request),
            "stream": bool(request.stream),
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if request.stream else "application/json",
            "x-api-key": api_key,
            "anthropic-version": self.ANTHROPIC_VERSION,
            "User-Agent": f"ScreenLens/{__version__}",
        }

        req = urllib.request.Request(
            self.API_URL,
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        try:
            with urllib.request.urlopen(
                req, timeout=request.timeout_seconds, context=get_ssl_context()
            ) as resp:
                if request.stream:
                    yield from self.parse_sse_lines(resp, cancel_event)
                else:
                    parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                    blocks = parsed.get("content") or []
                    for block in blocks:
                        if isinstance(block, dict) and block.get("type") == "text":
                            txt = block.get("text", "")
                            if txt:
                                yield str(txt)
        except AIError:
            raise
        except urllib.error.HTTPError as exc:
            logger.warning("HTTPError Anthropic: %s", exc)
            raise map_http_error("Anthropic API", exc, language=request.language) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
            logger.warning("Błąd sieciowy Anthropic: %s", exc)
            raise AITransientError(
                tr(request.language, "ai_network_error", provider="Anthropic API")
            ) from exc
