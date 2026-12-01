"""Wieloplatformowy menedżer skrótów klawiszowych (Win32 RegisterHotKey, pynput, keyboard, QShortcut)."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QWidget

logger = logging.getLogger("screenlens.platform.hotkeys")


def _parse_win32_hotkey(seq: str) -> Optional[Tuple[int, int]]:
    """Konwertuje zapis np. 'F8' lub 'Ctrl+Shift+F8' na (modifiers, vk_code) dla Win32."""
    if not seq or not seq.strip():
        return None

    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_WIN = 0x0008
    MOD_NOREPEAT = 0x4000

    parts = [p.strip().upper() for p in seq.split("+") if p.strip()]
    if not parts:
        return None

    mods = MOD_NOREPEAT
    key = parts[-1]
    for m in parts[:-1]:
        if m in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif m == "ALT":
            mods |= MOD_ALT
        elif m == "SHIFT":
            mods |= MOD_SHIFT
        elif m in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN

    if key.startswith("F") and key[1:].isdigit():
        fn = int(key[1:])
        if 1 <= fn <= 24:
            return (mods, 0x70 + fn - 1)  # VK_F1 = 0x70
    if len(key) == 1 and ("A" <= key <= "Z" or "0" <= key <= "9"):
        return (mods, ord(key))
    special = {
        "SPACE": 0x20,
        "ESC": 0x1B,
        "ESCAPE": 0x1B,
        "TAB": 0x09,
        "RETURN": 0x0D,
        "ENTER": 0x0D,
    }
    if key in special:
        return (mods, special[key])
    return None


def _to_pynput_combo(seq: str) -> str:
    parts = [p.strip().lower() for p in seq.split("+") if p.strip()]
    mapped = []
    for p in parts:
        if p in ("ctrl", "control"):
            mapped.append("<ctrl>")
        elif p in ("alt", "shift", "cmd", "super"):
            mapped.append(f"<{p}>")
        elif len(p) > 1:
            mapped.append(f"<{p}>")
        else:
            mapped.append(p)
    return "+".join(mapped)


class _Win32HotkeyEventFilter(QAbstractNativeEventFilter):
    WM_HOTKEY = 0x0312

    def __init__(self, callbacks: Dict[int, Callable[[], None]]) -> None:
        super().__init__()
        self._callbacks = callbacks

    def nativeEventFilter(self, event_type: Any, message: Any) -> Tuple[bool, int]:
        try:
            if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == self.WM_HOTKEY:
                    cb = self._callbacks.get(int(msg.wParam))
                    if cb is not None:
                        cb()
                        return True, 0
        except Exception as exc:
            logger.debug("Błąd filtra WM_HOTKEY: %s", exc)
        return False, 0


class HotkeyManager(QObject):
    """Zarządza skrótami globalnymi i lokalnymi z bezpiecznym emitowaniem sygnałów Qt."""

    solve_requested = pyqtSignal()
    toggle_auto_requested = pyqtSignal()
    toggle_collapse_requested = pyqtSignal()

    def __init__(self, parent_widget: QWidget) -> None:
        super().__init__(parent_widget)
        self._widget = parent_widget
        self._local_shortcuts: List[QShortcut] = []
        self._win32_ids: List[int] = []
        self._win32_filter: Optional[_Win32HotkeyEventFilter] = None
        self._pynput_listener: Any = None
        self._keyboard_handles: List[Any] = []

        self.backend_name: str = "lokalne (QShortcut)"
        self.global_active: bool = False

    def register_shortcuts(
        self,
        key_solve: str,
        key_toggle_auto: str,
        key_toggle_collapse: str,
    ) -> None:
        """Rejestruje skróty lokalne i podejmuje próbę rejestracji globalnej."""
        self.unregister_all()

        bindings: List[Tuple[str, Callable[[], None]]] = [
            (key_solve, self.solve_requested.emit),
            (key_toggle_auto, self.toggle_auto_requested.emit),
            (key_toggle_collapse, self.toggle_collapse_requested.emit),
        ]

        # 1. Lokalne skróty Qt (zawsze działają, gdy okno lub dialog ma fokus)
        for seq, callback in bindings:
            if not seq.strip():
                continue
            sc = QShortcut(QKeySequence(seq), self._widget)
            sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(callback)
            self._local_shortcuts.append(sc)

        # W trybie testowym offscreen nie rejestrujemy globalnych hooków sprzętowych
        app = QApplication.instance()
        if app is not None and QApplication.platformName() == "offscreen":
            self.backend_name = "offscreen (QShortcut)"
            self.global_active = False
            return

        # 2. Natywne Win32 RegisterHotKey
        if sys.platform == "win32" and self._try_register_win32(bindings):
            self.backend_name = "Win32 RegisterHotKey (globalne)"
            self.global_active = True
            return

        # 3. Biblioteka pynput (działa na Linux X11 bez roota oraz macOS)
        if self._try_register_pynput(bindings):
            self.backend_name = "pynput (globalne)"
            self.global_active = True
            return

        # 4. Fallback: biblioteka keyboard (jeśli zainstalowana i ma uprawnienia)
        if self._try_register_keyboard_lib(bindings):
            self.backend_name = "keyboard (globalne)"
            self.global_active = True
            return

        self.backend_name = "tylko lokalne QShortcut (brak globalnego hooka)"
        self.global_active = False
        logger.info("Globalne skróty niedostępne — aktywne skróty lokalne aplikacji.")

    def _try_register_win32(
        self, bindings: List[Tuple[str, Callable[[], None]]]
    ) -> bool:
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            reg = user32.RegisterHotKey
            reg.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            reg.restype = wintypes.BOOL

            cb_map: Dict[int, Callable[[], None]] = {}
            registered_ids: List[int] = []

            for idx, (seq, callback) in enumerate(bindings, start=101):
                parsed = _parse_win32_hotkey(seq)
                if parsed is None:
                    continue
                mods, vk = parsed
                if reg(None, idx, mods, vk):
                    registered_ids.append(idx)
                    cb_map[idx] = callback

            if not registered_ids:
                return False

            app = QApplication.instance()
            if app is not None:
                self._win32_filter = _Win32HotkeyEventFilter(cb_map)
                app.installNativeEventFilter(self._win32_filter)
            self._win32_ids = registered_ids
            return True
        except Exception as exc:
            logger.debug("Rejestracja Win32 RegisterHotKey nie powiodła się: %s", exc)
            return False

    def _try_register_pynput(
        self, bindings: List[Tuple[str, Callable[[], None]]]
    ) -> bool:
        try:
            from pynput import keyboard as pynput_kb  # type: ignore

            combo_map: Dict[str, Callable[[], None]] = {}
            for seq, callback in bindings:
                if seq.strip():
                    combo_map[_to_pynput_combo(seq)] = callback
            if not combo_map:
                return False

            listener = pynput_kb.GlobalHotKeys(combo_map)
            listener.daemon = True
            listener.start()
            self._pynput_listener = listener
            return True
        except Exception as exc:
            logger.debug("Rejestracja pynput nie powiodła się: %s", exc)
            return False

    def _try_register_keyboard_lib(
        self, bindings: List[Tuple[str, Callable[[], None]]]
    ) -> bool:
        try:
            import keyboard  # type: ignore

            handles: List[Any] = []
            for seq, callback in bindings:
                if not seq.strip():
                    continue
                h = keyboard.add_hotkey(seq.lower(), callback)
                handles.append(h)
            if not handles:
                return False
            self._keyboard_handles = handles
            return True
        except Exception as exc:
            logger.debug("Rejestracja biblioteki keyboard nie powiodła się: %s", exc)
            return False

    def format_tooltip(self, label: str, key_seq: str) -> str:
        """Pokazuje skrót w tooltipie tylko wtedy, gdy skróty globalne są aktywne."""
        if self.global_active and key_seq.strip():
            return f"{label} ({key_seq.strip()})"
        return label

    def unregister_all(self) -> None:
        """Czysto zwalnia wszystkie skróty globalne i lokalne (brak wycieków przy wyjściu)."""
        for sc in self._local_shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        self._local_shortcuts.clear()

        if self._win32_ids and sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                for hk_id in self._win32_ids:
                    user32.UnregisterHotKey(None, hk_id)
            except Exception as exc:
                logger.debug("Błąd UnregisterHotKey: %s", exc)
            self._win32_ids.clear()

        if self._win32_filter is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._win32_filter)
            self._win32_filter = None

        if self._pynput_listener is not None:
            try:
                self._pynput_listener.stop()
            except Exception:
                pass
            self._pynput_listener = None

        if self._keyboard_handles:
            try:
                import keyboard  # type: ignore

                for h in self._keyboard_handles:
                    try:
                        keyboard.remove_hotkey(h)
                    except Exception:
                        pass
            except Exception:
                pass
            self._keyboard_handles.clear()

        self.global_active = False
