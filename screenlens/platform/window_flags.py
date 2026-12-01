"""Natywne flagi okien dla Windows (64-bit ctypes), macOS (Cocoa/NSPanel) oraz Linux X11."""

from __future__ import annotations

import ctypes
import logging
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget

logger = logging.getLogger("screenlens.platform.window_flags")


def configure_overlay_widget_attributes(
    widget: QWidget, quit_on_close: bool = True
) -> None:
    """Konfiguruje bazowe flagi i atrybuty Qt okna nakładki (bez błędu procesu-zombie)."""
    widget.setWindowFlags(
        Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.WindowStaysOnTopHint
        | Qt.WindowType.Tool
        | Qt.WindowType.WindowDoesNotAcceptFocus
    )
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    # Naprawa błędu zombie: Qt.WindowType.Tool domyślnie wyłącza WA_QuitOnClose!
    widget.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, quit_on_close)

    if sys.platform == "darwin":
        # Zapobiega znikaniu okna Tool (NSPanel) po kliknięciu w przeglądarkę na macOS
        widget.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
    elif sys.platform.startswith("linux"):
        widget.setAttribute(Qt.WidgetAttribute.WA_X11DoNotAcceptFocus, True)


def apply_platform_window_flags(widget: QWidget, stealth_mode: bool = True) -> str:
    """Stosuje natywne flagi systemowe (brak kradzieży fokusu, opcjonalne ukrycie na zrzutach)."""
    from PyQt6.QtGui import QGuiApplication

    if QGuiApplication.platformName() == "offscreen":
        return "offscreen: pominięto natywne uchwyty okien"
    if sys.platform == "win32":
        return _apply_win32_flags(widget, stealth_mode=stealth_mode)
    if sys.platform == "darwin":
        return _apply_macos_flags(widget, stealth_mode=stealth_mode)
    if sys.platform.startswith("linux"):
        return "Linux: WA_X11DoNotAcceptFocus + _NET_WM_STATE_ABOVE (Qt)"
    return f"{sys.platform}: standardowe flagi Qt"


def _apply_win32_flags(widget: QWidget, stealth_mode: bool) -> str:
    try:
        from ctypes import wintypes

        hwnd = wintypes.HWND(int(widget.winId()))
        user32 = ctypes.windll.user32
        LONG_PTR = ctypes.c_ssize_t

        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        get_long.restype = LONG_PTR
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
        set_long.restype = LONG_PTR

        set_pos = user32.SetWindowPos
        set_pos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        set_pos.restype = wintypes.BOOL

        set_affinity = user32.SetWindowDisplayAffinity
        set_affinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        set_affinity.restype = wintypes.BOOL

        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        ex_style = get_long(hwnd, GWL_EXSTYLE)
        set_long(hwnd, GWL_EXSTYLE, ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)

        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        set_pos(
            hwnd,
            None,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )

        WDA_NONE = 0x00000000
        WDA_MONITOR = 0x00000001
        WDA_EXCLUDEFROMCAPTURE = 0x00000011

        affinity_status = "wyłączone"
        if stealth_mode:
            if set_affinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
                affinity_status = "WDA_EXCLUDEFROMCAPTURE"
            elif set_affinity(hwnd, WDA_MONITOR):
                affinity_status = "WDA_MONITOR (fallback < Win10 2004)"
            else:
                affinity_status = "nieobsługiwane przez system"
        else:
            set_affinity(hwnd, WDA_NONE)

        msg = f"Win32: WS_EX_NOACTIVATE, affinity={affinity_status}"
        logger.debug(msg)
        return msg
    except Exception as exc:
        logger.warning("Nie udało się zastosować flag Win32: %s", exc)
        return f"Win32: błąd flag ({exc})"


def _apply_macos_flags(widget: QWidget, stealth_mode: bool) -> str:
    try:
        import objc  # type: ignore
        from AppKit import (  # type: ignore
            NSWindowCollectionBehaviorCanJoinAllSpaces,
            NSWindowCollectionBehaviorFullScreenAuxiliary,
            NSWindowSharingNone,
            NSWindowSharingReadOnly,
        )

        view = objc.objc_object(c_void_p=int(widget.winId()))
        ns_window = view.window()
        if ns_window is None:
            return "macOS: brak obiektu NSWindow"

        ns_window.setHidesOnDeactivate_(False)
        behavior = (
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        ns_window.setCollectionBehavior_(behavior)
        ns_window.setSharingType_(
            NSWindowSharingNone if stealth_mode else NSWindowSharingReadOnly
        )
        msg = f"macOS: NSPanel all-spaces, stealth={'ON' if stealth_mode else 'OFF'}"
        logger.debug(msg)
        return msg
    except ImportError:
        logger.info("Brak pakietu pyobjc-framework-Cocoa — używam flag Qt WA_MacAlwaysShowToolWindow.")
        return "macOS: podstawowe flagi Qt (zainstaluj pyobjc-framework-Cocoa dla NSWindowSharingNone)"
    except Exception as exc:
        logger.warning("Nie udało się zastosować flag macOS: %s", exc)
        return f"macOS: błąd flag ({exc})"
