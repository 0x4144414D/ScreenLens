"""Fabryka wieloplatformowych backendów przechwytywania obrazu."""

from __future__ import annotations

import logging
from typing import Callable, Optional

from screenlens.capture.base import (
    CaptureBackend,
    CaptureRect,
    clamp_rect_to_bounds,
    compute_platform_capture_rect,
    encode_image_to_png_bytes,
)
from screenlens.capture.detector import ChangeDetector, DetectorSettings, PollDecision
from screenlens.capture.mss_backend import MssCaptureBackend
from screenlens.capture.wayland_portal import (
    WaylandPortalCaptureBackend,
    is_wayland_portal_supported,
)

logger = logging.getLogger("screenlens.capture")


def create_capture_backend(
    is_wayland_session: bool,
    restore_token: str = "",
    on_token_updated: Optional[Callable[[str], None]] = None,
) -> CaptureBackend:
    """Wybiera optymalny backend zrzutu ekranu dla bieżącej sesji systemowej."""
    if is_wayland_session and is_wayland_portal_supported():
        logger.info("Wykryto sesję Wayland — używam XDG ScreenCast Portal (PipeWire).")
        return WaylandPortalCaptureBackend(
            restore_token=restore_token,
            on_token_updated=on_token_updated,
        )

    if is_wayland_session:
        logger.warning(
            "Wykryto sesję Wayland, ale brak GStreamer pipewiresrc — przełączam na MSS (tylko okna XWayland)."
        )
    return MssCaptureBackend()


__all__ = [
    "CaptureBackend",
    "CaptureRect",
    "ChangeDetector",
    "DetectorSettings",
    "MssCaptureBackend",
    "PollDecision",
    "WaylandPortalCaptureBackend",
    "clamp_rect_to_bounds",
    "compute_platform_capture_rect",
    "create_capture_backend",
    "encode_image_to_png_bytes",
]
