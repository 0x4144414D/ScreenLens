"""Testy regresyjne logowania plikowego oraz bezpiecznego zamykania Wayland Portal."""

from __future__ import annotations

import logging
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, List, Tuple
import unittest
from unittest.mock import patch

from screenlens.capture.wayland_portal import WaylandPortalCaptureBackend
from screenlens.logging_utils import get_log_file_path, setup_logging


class _FakeWorkerContext:
    def pending(self) -> bool:
        return False

    def iteration(self, _may_block: bool) -> bool:
        return False


class _FakeVariantUnpack:
    def __init__(self, value: Any) -> None:
        self._value = value

    def unpack(self) -> Any:
        return self._value


class _FakeDBusConnection:
    """Atrapa prywatnego połączenia GDBus rejestrująca kolejność wywołań przy anulowaniu."""

    def __init__(self) -> None:
        self.calls: List[Tuple[str, str, str]] = []
        self.closed: bool = False

    def get_unique_name(self) -> str:
        return ":1.999"

    def signal_subscribe(self, *args: Any) -> int:
        return 42

    def signal_unsubscribe(self, _sub_id: int) -> None:
        return None

    def call_sync(
        self,
        _bus_name: str,
        obj_path: str,
        iface: str,
        method: str,
        *_rest: Any,
    ) -> _FakeVariantUnpack:
        self.calls.append((obj_path, iface, method))
        return _FakeVariantUnpack(("/org/freedesktop/portal/desktop/request/1_999/test_req",))

    def flush_sync(self, _cancellable: Any) -> None:
        return None

    def close_sync(self, _cancellable: Any) -> None:
        self.closed = True


class TestLoggingAndWaylandCleanup(unittest.TestCase):
    def test_rotating_file_logger_writes_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "screenlens.log"
            setup_logging(debug=True, log_file=log_path, enable_file=True)
            self.assertEqual(get_log_file_path(), log_path)

            test_logger = logging.getLogger("screenlens.test_file")
            test_logger.info("Testowy komunikat diagnostyczny 12345")

            for h in logging.getLogger("screenlens").handlers:
                h.flush()

            self.assertTrue(log_path.is_file())
            content = log_path.read_text(encoding="utf-8")
            self.assertIn("Testowy komunikat diagnostyczny 12345", content)

            # Przełącz z powrotem na domyślną ścieżkę użytkownika po teście
            setup_logging(debug=False)

    def test_wayland_close_cancels_pending_request_before_closing_session(self) -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            gi.require_version("GLib", "2.0")
            from gi.repository import GLib
        except Exception:
            self.skipTest("Brak PyGObject (gi) w tym środowisku testowym")

        fake_bus = _FakeDBusConnection()
        fake_ctx = _FakeWorkerContext()
        entered_request = threading.Event()

        # Tworzymy instancję bez uruchamiania prawdziwego demona DBus w konstruktorze
        with patch.object(
            WaylandPortalCaptureBackend,
            "_initialize_portal_stream",
            lambda self_obj: None,
        ):
            backend = WaylandPortalCaptureBackend()

        backend._bus = fake_bus
        backend._owns_bus_connection = True
        backend._session_handle = "/org/freedesktop/portal/desktop/session/1_999/sess1"

        def stuck_portal_worker() -> None:
            entered_request.set()
            backend._call_portal_request(
                fake_bus,
                fake_ctx,
                "Start",
                GLib.Variant("(osa{sv})", (backend._session_handle, "", {})),
            )

        t = threading.Thread(target=stuck_portal_worker, name="MockPortalInit", daemon=True)
        backend._init_thread = t
        t.start()

        self.assertTrue(entered_request.wait(timeout=1.0))
        time.sleep(0.05)

        # Zamknięcie aplikacji w trakcie wiszącego okna Start portalu
        backend.close()
        self.assertFalse(t.is_alive(), "Wątek portalu nie zakończył się po close()!")
        self.assertTrue(fake_bus.closed)

        # Kolejność wywołań MUSI być: Start -> Request.Close -> Session.Close!
        methods = [(iface, method) for (_path, iface, method) in fake_bus.calls]
        self.assertEqual(
            methods,
            [
                ("org.freedesktop.portal.ScreenCast", "Start"),
                ("org.freedesktop.portal.Request", "Close"),
                ("org.freedesktop.portal.Session", "Close"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
