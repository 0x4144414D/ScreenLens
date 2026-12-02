"""Dostawca OpenAI oraz kompatybilnych API (/v1/chat/completions) ze streamingiem SSE."""

from __future__ import annotations

import base64
import json
import logging
import socket
import threading
from typing import Any, Dict, Iterator, List
import urllib.error
import urllib.parse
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
from screenlens.i18n import tr

logger = logging.getLogger("screenlens.ai.openai")


def _is_local_endpoint(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1") or host.startswith("192.168.")
    except Exception:
        return False


def map_http_error(
    provider_label: str, exc: urllib.error.HTTPError, language: str = "pl"
) -> AIError:
    code = exc.code
    detail = ""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        err_obj = parsed.get("error", {})
        if isinstance(err_obj, dict):
            detail = str(err_obj.get("message") or "")
        elif isinstance(err_obj, str):
            detail = err_obj
    except Exception:
        detail = ""

    short_detail = f" ({detail[:110]})" if detail else ""

    if code in (401, 403):
        return AIConfigError(
            tr(language, "ai_auth_error", provider=provider_label, code=code, detail=short_detail),
            status_code=code,
        )
    if code == 404:
        return AIError(
            tr(language, "ai_not_found", provider=provider_label, detail=short_detail),
            retryable=False,
            status_code=404,
        )
    if code == 429:
        return AITransientError(
            tr(language, "ai_rate_limit", provider=provider_label, detail=short_detail),
            status_code=429,
        )
    if code in (408, 500, 502, 503, 504):
        return AITransientError(
            tr(language, "ai_server_unavailable", provider=provider_label, code=code, detail=short_detail),
            status_code=code,
        )
    return AIError(
        tr(language, "ai_http_error", code=code, provider=provider_label, detail=short_detail),
        retryable=False,
        status_code=code,
    )


class OpenAICompatibleProvider(AIProvider):
    """Obsługuje OpenAI, OpenRouter, Groq oraz lokalne serwery kompatybilne (Ollama/LM Studio)."""

    @staticmethod
    def build_messages(request: VisionRequest) -> List[Dict[str, Any]]:
        if request.has_image:
            b64_img = base64.b64encode(request.image_png_bytes).decode("ascii")
            first_content: Any = [
                {"type": "text", "text": request.initial_prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64_img}"},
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
            if payload == "[DONE]":
                break
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue

            if "error" in data and data["error"]:
                err = data["error"]
                msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                raise AIError(f"Błąd strumienia OpenAI: {msg[:140]}")

            choices = data.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            content = delta.get("content")
            if isinstance(content, str) and content:
                yield content

    def stream_vision(
        self, request: VisionRequest, cancel_event: threading.Event
    ) -> Iterator[str]:
        base = (request.base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"

        api_key = request.api_key.strip()
        if not api_key and not _is_local_endpoint(endpoint):
            raise AIConfigError(tr(request.language, "ai_missing_openai_key"))

        body = {
            "model": request.model,
            "messages": self.build_messages(request),
            "stream": bool(request.stream),
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if request.stream else "application/json",
            "User-Agent": f"ScreenLens/{__version__}",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        req = urllib.request.Request(
            endpoint,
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
                    choices = parsed.get("choices") or []
                    if choices:
                        msg = choices[0].get("message") or {}
                        content = msg.get("content", "")
                        if content:
                            yield str(content)
        except AIError:
            raise
        except urllib.error.HTTPError as exc:
            logger.warning("HTTPError OpenAI (%s): %s", endpoint, exc)
            raise map_http_error("OpenAI API", exc, language=request.language) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, OSError) as exc:
            logger.warning("Błąd sieciowy OpenAI (%s): %s", endpoint, exc)
            raise AITransientError(
                tr(request.language, "ai_network_error", provider="OpenAI API")
            ) from exc
