"""Backend przechwytywania oparty o bibliotekę `mss` (Windows, macOS, Linux X11)."""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys
from typing import Any, Optional
import warnings

import mss
from PIL import Image
from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtWidgets import QApplication, QWidget

from screenlens.capture.base import (
    CaptureBackend,
    CaptureRect,
    clamp_rect_to_bounds,
    compute_platform_capture_rect,
    match_physical_monitor_origin,
)

logger = logging.getLogger("screenlens.capture.mss")


def create_mss_instance() -> Any:
    """Tworzy instancję MSS kompatybilną zarówno z mss >= 10.2.0, jak i starszymi wersjami."""
    mss_cls = getattr(mss, "MSS", None)
    if mss_cls is not None:
        return mss_cls()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return mss.mss()


def check_macos_screen_recording_permission() -> bool:
    """Sprawdza uprawnienie Screen Recording na macOS 10.15+ przez CoreGraphics."""
    if sys.platform != "darwin":
        return True
    try:
        cg_path = ctypes.util.find_library("CoreGraphics")
        if not cg_path:
            return True
        cg = ctypes.cdll.LoadLibrary(cg_path)
        if not hasattr(cg, "CGPreflightScreenCaptureAccess"):
            return True
        cg.CGPreflightScreenCaptureAccess.argtypes = []
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception as exc:
        logger.debug("Nie udało się sprawdzić CGPreflightScreenCaptureAccess: %s", exc)
        return True


class MssCaptureBackend(CaptureBackend):
    """Wieloplatformowy backend MSS z poprawną obsługą DPI i przycinaniem granic ekranu."""

    def __init__(self) -> None:
        self.name = f"mss ({sys.platform})"
        self._sct: Optional[Any] = None
        self._warning: Optional[str] = None
        self._win32_client_to_screen = None

        try:
            self._sct = create_mss_instance()
        except Exception as exc:
            self._warning = f"Nie udało się zainicjować MSS: {exc}"
            logger.error("Błąd inicjalizacji MSS: %s", exc)

        if sys.platform == "darwin" and not check_macos_screen_recording_permission():
            self._warning = (
                "Brak uprawnienia 'Nagrywanie ekranu' w Ustawieniach systemu macOS "
                "(Prywatność i ochrona → Nagrywanie ekranu)."
            )
            logger.warning(self._warning)

        if sys.platform == "win32":
            self._setup_win32_dpi_helpers()

    def _setup_win32_dpi_helpers(self) -> None:
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            func = user32.ClientToScreen
            func.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
            func.restype = wintypes.BOOL
            self._win32_client_to_screen = func
        except Exception as exc:
            logger.debug("Inicjalizacja Win32 ClientToScreen nie powiodła się: %s", exc)

    def status_warning(self) -> Optional[str]:
        return self._warning

    def _win32_rect_via_client_to_screen(
        self, widget: QWidget, inner_rect: QRect, dpr: float
    ) -> Optional[CaptureRect]:
        if self._win32_client_to_screen is None:
            return None
        try:
            from ctypes import wintypes

            hwnd = int(widget.winId())
            pt_tl = wintypes.POINT(
                int(round(inner_rect.left() * dpr)),
                int(round(inner_rect.top() * dpr)),
            )
            pt_br = wintypes.POINT(
                int(round((inner_rect.left() + inner_rect.width()) * dpr)),
                int(round((inner_rect.top() + inner_rect.height()) * dpr)),
            )
            ok1 = self._win32_client_to_screen(hwnd, ctypes.byref(pt_tl))
            ok2 = self._win32_client_to_screen(hwnd, ctypes.byref(pt_br))
            if ok1 and ok2:
                return CaptureRect(
                    left=int(pt_tl.x),
                    top=int(pt_tl.y),
                    width=max(1, int(pt_br.x - pt_tl.x)),
                    height=max(1, int(pt_br.y - pt_tl.y)),
                )
        except Exception as exc:
            logger.debug("Win32 ClientToScreen fallback: %s", exc)
        return None

    def grab_region(self, widget: QWidget, inner_rect: QRect) -> Optional[Image.Image]:
        if self._sct is None:
            return None
        if inner_rect.width() < 16 or inner_rect.height() < 16:
            return None

        try:
            monitors = self._sct.monitors
        except Exception as exc:
            logger.debug("Nie udało się pobrać listy monitorów MSS: %s", exc)
            return None

        if not monitors:
            return None

        vmon = monitors[0]
        virtual_bounds = CaptureRect(
            left=int(vmon["left"]),
            top=int(vmon["top"]),
            width=int(vmon["width"]),
            height=int(vmon["height"]),
        )

        dpr = widget.devicePixelRatioF() or 1.0
        target_rect: Optional[CaptureRect] = None

        if sys.platform == "win32":
            win_rect = self._win32_rect_via_client_to_screen(widget, inner_rect, dpr)
            if win_rect is not None:
                target_rect = clamp_rect_to_bounds(win_rect, virtual_bounds, min_size=12)

        if target_rect is None:
            top_left: QPoint = widget.mapToGlobal(inner_rect.topLeft())
            screen = widget.screen() or QApplication.primaryScreen()
            screens = QApplication.screens()
            screen_idx = screens.index(screen) if (screen and screen in screens) else 0
            screen_geo = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
            screen_dpr = (screen.devicePixelRatio() if screen else dpr) or 1.0

            phys_ox, phys_oy = match_physical_monitor_origin(
                screen_idx,
                screen_geo.x(),
                screen_geo.y(),
                monitors,
            )

            target_rect = compute_platform_capture_rect(
                platform_name=sys.platform,
                logical_global_x=top_left.x(),
                logical_global_y=top_left.y(),
                logical_width=inner_rect.width(),
                logical_height=inner_rect.height(),
                dpr=screen_dpr,
                screen_logical_origin_x=screen_geo.x(),
                screen_logical_origin_y=screen_geo.y(),
                screen_physical_origin_x=phys_ox,
                screen_physical_origin_y=phys_oy,
                virtual_bounds=virtual_bounds,
                min_size=12,
            )

        if target_rect is None:
            return None

        try:
            sct_img = self._sct.grab(target_rect.to_mss_dict())
            return Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
        except Exception as exc:
            logger.debug("Błąd przechwytywania MSS dla %s: %s", target_rect, exc)
            return None

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception as exc:
                logger.debug("Błąd zamykania MSS: %s", exc)
            self._sct = None
