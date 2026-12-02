"""Narzędzia logowania z buforem kołowym i rotowanym plikiem logów dla Diagnostyki."""

from __future__ import annotations

from collections import deque
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
from typing import Deque, List, Optional


class RingBufferLogHandler(logging.Handler):
    """Przechowuje ostatnie N sformatowanych wpisów logu w pamięci (thread-safe)."""

    def __init__(self, max_records: int = 250) -> None:
        super().__init__()
        self._records: Deque[str] = deque(maxlen=max_records)
        self._buf_lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            with self._buf_lock:
                self._records.append(msg)
        except Exception:
            self.handleError(record)

    def get_records(self) -> List[str]:
        with self._buf_lock:
            return list(self._records)

    def clear(self) -> None:
        with self._buf_lock:
            self._records.clear()


_ring_handler: Optional[RingBufferLogHandler] = None
_file_handler: Optional[RotatingFileHandler] = None
_log_file_path: Optional[Path] = None


def default_log_file_path() -> Path:
    """Zwraca natywną dla systemu ścieżkę pliku logów użytkownika."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "ScreenLens" / "logs" / "screenlens.log"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "ScreenLens" / "screenlens.log"

    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    state_dir = Path(xdg_state) if xdg_state else (Path.home() / ".local" / "state")
    return state_dir / "screenlens" / "screenlens.log"


def setup_logging(
    debug: bool = False,
    log_file: Optional[Path] = None,
    enable_file: bool = True,
) -> RingBufferLogHandler:
    """Konfiguruje logger pakietu `screenlens` (bufor RAM, stderr oraz plik rotowany)."""
    global _ring_handler, _file_handler, _log_file_path

    level = logging.DEBUG if debug else logging.INFO
    logger = logging.getLogger("screenlens")
    logger.setLevel(level)
    logger.propagate = False

    ring_fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    file_fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s (%(threadName)s): %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if _ring_handler is None:
        _ring_handler = RingBufferLogHandler(max_records=250)
        _ring_handler.setFormatter(ring_fmt)

    if _ring_handler not in logger.handlers:
        logger.addHandler(_ring_handler)

    has_stream = any(
        isinstance(h, logging.StreamHandler)
        and not isinstance(h, (RingBufferLogHandler, RotatingFileHandler))
        for h in logger.handlers
    )
    if not has_stream and sys.stderr is not None:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(ring_fmt)
        logger.addHandler(sh)

    if enable_file:
        target_path = (log_file or default_log_file_path()).expanduser()
        if _file_handler is not None and _log_file_path != target_path:
            logger.removeHandler(_file_handler)
            try:
                _file_handler.close()
            except Exception:
                pass
            _file_handler = None
            _log_file_path = None

        if _file_handler is None:
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                fh = RotatingFileHandler(
                    target_path,
                    maxBytes=1_048_576,  # 1 MiB na plik
                    backupCount=3,
                    encoding="utf-8",
                )
                fh.setFormatter(file_fmt)
                logger.addHandler(fh)
                _file_handler = fh
                _log_file_path = target_path
            except OSError as exc:
                logger.warning("Nie udało się otworzyć pliku logów (%s): %s", target_path, exc)

    for handler in logger.handlers:
        handler.setLevel(level)

    return _ring_handler


def get_recent_logs() -> List[str]:
    """Zwraca listę ostatnich wpisów logu dla widoku Diagnostyka."""
    if _ring_handler is None:
        return []
    return _ring_handler.get_records()


def get_log_file_path() -> Optional[Path]:
    """Zwraca aktywną ścieżkę pliku logów na dysku (lub None, jeśli wyłączono/niedostępny)."""
    return _log_file_path
