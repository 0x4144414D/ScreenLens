"""Wykrywanie środowiska graficznego (Windows, macOS, X11, Wayland) i przygotowanie Qt."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import sys

from PyQt6.QtGui import QGuiApplication

logger = logging.getLogger("screenlens.platform.env")

_DETECTED_WAYLAND_AT_BOOT: bool = sys.platform.startswith("linux") and (
    os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    or bool(os.environ.get("WAYLAND_DISPLAY"))
)


def prepare_qt_environment() -> bool:
    """Przygotowuje zmienne środowiskowe Qt przed utworzeniem `QApplication`.

    Na sesjach Linux Wayland z dostępnym XWayland (`DISPLAY`), wymusza wtyczkę `xcb`
    (o ile użytkownik lub testy nie ustawiły wcześniej `QT_QPA_PLATFORM`), co zapewnia
    poprawne działanie `WindowStaysOnTopHint`, globalnych współrzędnych i `setMask()`.
    Samo przechwytywanie ekranu nadal korzysta wtedy z natywnego portalu Wayland PipeWire.
    """
    if (
        _DETECTED_WAYLAND_AT_BOOT
        and bool(os.environ.get("DISPLAY"))
        and "QT_QPA_PLATFORM" not in os.environ
    ):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        return True
    return False


@dataclass(frozen=True)
class PlatformInfo:
    os_name: str
    is_wayland_session: bool
    has_x11_display: bool
    qt_platform_name: str
    desktop_env: str

    def summary(self) -> str:
        return (
            f"OS={self.os_name} | Sesja={'Wayland' if self.is_wayland_session else 'Natywna/X11'} "
            f"| Qt={self.qt_platform_name} | Desktop={self.desktop_env or '-'}"
        )


def detect_platform_info() -> PlatformInfo:
    qt_plat = ""
    try:
        if QGuiApplication.instance() is not None:
            qt_plat = QGuiApplication.platformName()
    except Exception:
        qt_plat = ""

    desktop = (
        os.environ.get("XDG_CURRENT_DESKTOP")
        or os.environ.get("DESKTOP_SESSION")
        or sys.platform
    )
    return PlatformInfo(
        os_name=sys.platform,
        is_wayland_session=_DETECTED_WAYLAND_AT_BOOT,
        has_x11_display=bool(os.environ.get("DISPLAY")),
        qt_platform_name=qt_plat or os.environ.get("QT_QPA_PLATFORM", "default"),
        desktop_env=desktop,
    )
