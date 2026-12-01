"""Natywny backend przechwytywania dla Linux Wayland przez XDG ScreenCast Portal + PipeWire."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable, Optional, Tuple
import uuid

from PIL import Image
from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtWidgets import QApplication, QWidget

from screenlens.capture.base import CaptureBackend, CaptureRect, clamp_rect_to_bounds

logger = logging.getLogger("screenlens.capture.wayland")

PORTAL_PENDING_WARNING = "Oczekiwanie na zgodę udostępniania ekranu Wayland..."


def is_wayland_portal_supported() -> bool:
    """Sprawdza dostępność wiązań Gio (DBus) oraz GStreamer `pipewiresrc`."""
    try:
        import gi

        gi.require_version("Gio", "2.0")
        gi.require_version("GLib", "2.0")
        gi.require_version("Gst", "1.0")
        from gi.repository import Gio, Gst  # noqa: F401

        Gst.init(None)
        return (
            Gst.ElementFactory.find("pipewiresrc") is not None
            and Gst.ElementFactory.find("videoconvert") is not None
            and Gst.ElementFactory.find("appsink") is not None
        )
    except Exception as exc:
        logger.debug("Wayland portal / PipeWire niedostępny: %s", exc)
        return False


class WaylandPortalCaptureBackend(CaptureBackend):
    """Przechwytuje strumień kompozytora Wayland w tle bez migania ekranu."""

    PORTAL_BUS = "org.freedesktop.portal.Desktop"
    PORTAL_PATH = "/org/freedesktop/portal/desktop"
    SCREENCAST_IFACE = "org.freedesktop.portal.ScreenCast"
    REQUEST_IFACE = "org.freedesktop.portal.Request"
    SESSION_IFACE = "org.freedesktop.portal.Session"

    def __init__(
        self,
        restore_token: str = "",
        on_token_updated: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.name = "wayland-portal (PipeWire)"
        self._restore_token = restore_token.strip()
        self._on_token_updated = on_token_updated

        self._bus: Any = None
        self._owns_bus_connection: bool = False
        self._session_handle: Optional[str] = None
        self._pw_fd: Optional[int] = None
        self._pipeline: Any = None
        self._appsink: Any = None

        self._stream_pos: Tuple[int, int] = (0, 0)
        self._stream_logical_size: Optional[Tuple[int, int]] = None

        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._closed = False
        self._ready = False
        self._warning: Optional[str] = PORTAL_PENDING_WARNING

        self._init_thread = threading.Thread(
            target=self._initialize_portal_stream,
            name="WaylandPortalInit",
            daemon=True,
        )
        self._init_thread.start()

    def status_warning(self) -> Optional[str]:
        with self._lock:
            return self._warning

    def _open_isolated_session_bus(self, Gio: Any) -> Tuple[Any, bool]:
        """Tworzy prywatne połączenie DBus, aby nie współdzielić stanu z pętlą główną Qt."""
        try:
            addr = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
            flags = (
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
            )
            bus = Gio.DBusConnection.new_for_address_sync(addr, flags, None, None)
            return bus, True
        except Exception as exc:
            logger.debug("Fallback do Gio.bus_get_sync dla Wayland Portal: %s", exc)
            return Gio.bus_get_sync(Gio.BusType.SESSION, None), False

    def _initialize_portal_stream(self) -> None:
        worker_ctx: Any = None
        try:
            import gi

            gi.require_version("Gio", "2.0")
            gi.require_version("GLib", "2.0")
            gi.require_version("Gst", "1.0")
            from gi.repository import Gio, GLib, Gst

            Gst.init(None)

            # Własny kontekst GLib dla wątku roboczego — brak kolizji z QEventDispatcherGlib!
            worker_ctx = GLib.MainContext.new()
            worker_ctx.push_thread_default()

            bus, owns_bus = self._open_isolated_session_bus(Gio)
            with self._lock:
                self._bus = bus
                self._owns_bus_connection = owns_bus

            if self._cancel_event.is_set():
                return

            # 1. CreateSession
            session_token = f"screenlens_sess_{uuid.uuid4().hex[:10]}"
            resp_code, results = self._call_portal_request(
                bus,
                worker_ctx,
                "CreateSession",
                GLib.Variant(
                    "(a{sv})",
                    (
                        {
                            "session_handle_token": GLib.Variant("s", session_token),
                        },
                    ),
                ),
            )
            if self._cancel_event.is_set():
                return
            if resp_code != 0 or "session_handle" not in results:
                logger.warning("Portal CreateSession zakończony kodem %s", resp_code)
                self._set_error("Odrzucono utworzenie sesji XDG ScreenCast.")
                return

            session_handle = str(results["session_handle"])
            with self._lock:
                self._session_handle = session_handle

            # 2. SelectSources (types=1: MONITOR, persist_mode=2: zapamiętaj token)
            select_opts = {
                "types": GLib.Variant("u", 1),
                "multiple": GLib.Variant("b", False),
                "persist_mode": GLib.Variant("u", 2),
            }
            if self._restore_token:
                logger.info("Przekazuję zapisany wayland_restore_token do SelectSources.")
                select_opts["restore_token"] = GLib.Variant("s", self._restore_token)

            resp_code, _ = self._call_portal_request(
                bus,
                worker_ctx,
                "SelectSources",
                GLib.Variant("(oa{sv})", (session_handle, select_opts)),
            )
            if self._cancel_event.is_set():
                return
            if resp_code != 0:
                logger.warning("Portal SelectSources zakończony kodem %s", resp_code)
                self._set_error("Anulowano wybór ekranu w oknie systemowym Wayland.")
                return

            # 3. Start
            resp_code, start_results = self._call_portal_request(
                bus,
                worker_ctx,
                "Start",
                GLib.Variant("(osa{sv})", (session_handle, "", {})),
            )
            if self._cancel_event.is_set():
                return
            if resp_code != 0 or "streams" not in start_results:
                logger.warning("Portal Start zakończony kodem %s", resp_code)
                self._set_error("Udostępnianie ekranu Wayland nie zostało uruchomione.")
                return

            new_token = str(start_results.get("restore_token", "") or "").strip()
            if new_token and new_token != self._restore_token and self._on_token_updated:
                self._restore_token = new_token
                try:
                    self._on_token_updated(new_token)
                except Exception as exc:
                    logger.warning("Błąd przekazywania restore_token: %s", exc)

            streams = start_results["streams"]
            if not streams:
                self._set_error("Portal ScreenCast nie zwrócił żadnego strumienia.")
                return

            node_id, stream_props = streams[0]
            if isinstance(stream_props, dict):
                pos = stream_props.get("position")
                size = stream_props.get("size")
                if isinstance(pos, (tuple, list)) and len(pos) == 2:
                    self._stream_pos = (int(pos[0]), int(pos[1]))
                if isinstance(size, (tuple, list)) and len(size) == 2 and size[0] > 0 and size[1] > 0:
                    self._stream_logical_size = (int(size[0]), int(size[1]))

            # 4. OpenPipeWireRemote -> deskryptor pliku PipeWire
            reply, fd_list = bus.call_with_unix_fd_list_sync(
                self.PORTAL_BUS,
                self.PORTAL_PATH,
                self.SCREENCAST_IFACE,
                "OpenPipeWireRemote",
                GLib.Variant("(oa{sv})", (session_handle, {})),
                GLib.VariantType("(h)"),
                Gio.DBusCallFlags.NONE,
                15000,
                None,
                None,
            )
            fd_index = reply.unpack()[0]
            pw_fd = fd_list.get(fd_index)
            with self._lock:
                self._pw_fd = pw_fd

            if self._cancel_event.is_set():
                self._close_fd()
                return

            # 5. Potok GStreamer z buforem ostatniej klatki
            pipeline_desc = (
                f"pipewiresrc fd={pw_fd} path={int(node_id)} do-timestamp=true keepalive-time=1000 "
                "! videoconvert "
                "! video/x-raw,format=BGRx "
                "! appsink name=sink max-buffers=1 drop=true sync=false enable-last-sample=true"
            )
            pipeline = Gst.parse_launch(pipeline_desc)
            appsink = pipeline.get_by_name("sink")
            ret = pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                pipeline.set_state(Gst.State.NULL)
                self._set_error("Potok GStreamer pipewiresrc nie mógł wystartować.")
                return

            with self._lock:
                if self._closed:
                    pipeline.set_state(Gst.State.NULL)
                    return
                self._pipeline = pipeline
                self._appsink = appsink
                self._ready = True
                self._warning = None
            logger.info("Uruchomiono przechwytywanie Wayland PipeWire (node=%s)", node_id)

        except Exception as exc:
            if not self._cancel_event.is_set():
                logger.error("Inicjalizacja Wayland Portal nie powiodła się: %s", exc)
                self._set_error(f"Błąd Wayland ScreenCast: {exc}")
        finally:
            if worker_ctx is not None:
                try:
                    worker_ctx.pop_thread_default()
                except Exception:
                    pass

    def _call_portal_request(
        self, bus: Any, worker_ctx: Any, method: str, params_variant: Any
    ) -> Tuple[int, dict]:
        from gi.repository import Gio, GLib

        req_token = f"screenlens_req_{uuid.uuid4().hex[:10]}"
        raw_children = [
            params_variant.get_child_value(i)
            for i in range(params_variant.n_children() - 1)
        ]
        orig_opts_variant = params_variant.get_child_value(
            params_variant.n_children() - 1
        )
        new_opts: dict[str, Any] = {}
        for i in range(orig_opts_variant.n_children()):
            entry = orig_opts_variant.get_child_value(i)
            k = entry.get_child_value(0).get_string()
            v = entry.get_child_value(1).get_variant()
            new_opts[k] = v
        new_opts["handle_token"] = GLib.Variant("s", req_token)

        rebuilt = GLib.Variant.new_tuple(
            *raw_children,
            GLib.Variant("a{sv}", new_opts),
        )

        unique_name = bus.get_unique_name().lstrip(":").replace(".", "_")
        expected_req_path = f"/org/freedesktop/portal/desktop/request/{unique_name}/{req_token}"

        done_event = threading.Event()
        response_holder: list[Tuple[int, dict]] = []

        def on_response(
            _conn: Any,
            _sender: str,
            _path: str,
            _iface: str,
            _sig: str,
            parameters: Any,
        ) -> None:
            code, res_dict = parameters.unpack()
            response_holder.append((int(code), dict(res_dict)))
            done_event.set()

        sub_id = bus.signal_subscribe(
            self.PORTAL_BUS,
            self.REQUEST_IFACE,
            "Response",
            expected_req_path,
            None,
            Gio.DBusSignalFlags.NO_MATCH_RULE,
            on_response,
        )

        actual_path = expected_req_path
        try:
            reply = bus.call_sync(
                self.PORTAL_BUS,
                self.PORTAL_PATH,
                self.SCREENCAST_IFACE,
                method,
                rebuilt,
                GLib.VariantType("(o)"),
                Gio.DBusCallFlags.NONE,
                30000,
                None,
            )
            actual_path = reply.unpack()[0]
            if actual_path != expected_req_path:
                bus.signal_unsubscribe(sub_id)
                sub_id = bus.signal_subscribe(
                    self.PORTAL_BUS,
                    self.REQUEST_IFACE,
                    "Response",
                    actual_path,
                    None,
                    Gio.DBusSignalFlags.NO_MATCH_RULE,
                    on_response,
                )

            deadline = time.monotonic() + 120.0
            while (
                not done_event.is_set()
                and not self._cancel_event.is_set()
                and time.monotonic() < deadline
            ):
                while worker_ctx.pending():
                    worker_ctx.iteration(False)
                if done_event.is_set() or self._cancel_event.is_set():
                    break
                self._cancel_event.wait(timeout=0.025)

            # Jeśli aplikacja jest zamykana w trakcie otwartego okna portalu,
            # jawnie zamknij najpierw Request (chroni xdg-desktop-portal-gnome przed SIGSEGV przy Session.Close).
            if self._cancel_event.is_set() and not done_event.is_set():
                try:
                    bus.call_sync(
                        self.PORTAL_BUS,
                        actual_path,
                        self.REQUEST_IFACE,
                        "Close",
                        None,
                        None,
                        Gio.DBusCallFlags.NONE,
                        1000,
                        None,
                    )
                    end_drain = time.monotonic() + 0.08
                    while time.monotonic() < end_drain and worker_ctx.pending():
                        worker_ctx.iteration(False)
                except Exception as exc:
                    logger.debug("Anulowanie aktywnego Request portalu (%s): %s", method, exc)
        finally:
            try:
                bus.signal_unsubscribe(sub_id)
            except Exception:
                pass

        if not response_holder:
            return (2, {})
        return response_holder[0]

    def _set_error(self, msg: str) -> None:
        with self._lock:
            self._ready = False
            self._warning = msg

    def grab_region(self, widget: QWidget, inner_rect: QRect) -> Optional[Image.Image]:
        with self._lock:
            if not self._ready or self._appsink is None:
                return None
            appsink = self._appsink

        if inner_rect.width() < 16 or inner_rect.height() < 16:
            return None

        try:
            from gi.repository import Gst

            # Opróżnij kolejkę appsink, aby zawsze mieć najświeższą klatkę z PipeWire
            sample = appsink.emit("try-pull-sample", 0)
            if sample is None:
                sample = appsink.get_property("last-sample")
            if sample is None:
                return None

            caps = sample.get_caps()
            if caps is None or caps.get_size() == 0:
                return None
            struct = caps.get_structure(0)
            ok_w, frame_w = struct.get_int("width")
            ok_h, frame_h = struct.get_int("height")
            if not (ok_w and ok_h) or frame_w <= 0 or frame_h <= 0:
                return None

            buf = sample.get_buffer()
            if buf is None:
                return None

            ok_map, map_info = buf.map(Gst.MapFlags.READ)
            if not ok_map:
                return None

            try:
                crop = self._compute_stream_crop(widget, inner_rect, frame_w, frame_h)
                if crop is None:
                    return None

                stride = len(map_info.data) // frame_h if frame_h > 0 else frame_w * 4
                full_img = Image.frombuffer(
                    "RGB",
                    (frame_w, frame_h),
                    bytes(map_info.data),
                    "raw",
                    "BGRX",
                    stride,
                    1,
                )
                return full_img.crop((crop.left, crop.top, crop.right, crop.bottom)).copy()
            finally:
                buf.unmap(map_info)
        except Exception as exc:
            logger.debug("Błąd odczytu klatki PipeWire: %s", exc)
            return None

    def _compute_stream_crop(
        self,
        widget: QWidget,
        inner_rect: QRect,
        frame_w: int,
        frame_h: int,
    ) -> Optional[CaptureRect]:
        top_left: QPoint = widget.mapToGlobal(inner_rect.topLeft())
        screen = widget.screen() or QApplication.primaryScreen()
        screen_geo = screen.geometry() if screen else QRect(0, 0, frame_w, frame_h)

        if self._stream_logical_size is not None:
            log_w, log_h = self._stream_logical_size
            origin_x, origin_y = self._stream_pos
        else:
            log_w = max(1, screen_geo.width())
            log_h = max(1, screen_geo.height())
            origin_x = screen_geo.x()
            origin_y = screen_geo.y()

        scale_x = frame_w / float(max(1, log_w))
        scale_y = frame_h / float(max(1, log_h))

        raw = CaptureRect(
            left=int(round((top_left.x() - origin_x) * scale_x)),
            top=int(round((top_left.y() - origin_y) * scale_y)),
            width=max(1, int(round(inner_rect.width() * scale_x))),
            height=max(1, int(round(inner_rect.height() * scale_y))),
        )
        bounds = CaptureRect(left=0, top=0, width=frame_w, height=frame_h)
        return clamp_rect_to_bounds(raw, bounds, min_size=12)

    def _close_fd(self) -> None:
        with self._lock:
            pw_fd = self._pw_fd
            self._pw_fd = None
        if pw_fd is not None:
            try:
                os.close(pw_fd)
            except OSError:
                pass

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._ready = False
            pipeline = self._pipeline
            self._pipeline = None
            self._appsink = None

        self._cancel_event.set()
        if (
            self._init_thread.is_alive()
            and threading.current_thread() is not self._init_thread
        ):
            self._init_thread.join(timeout=2.0)

        if pipeline is not None:
            try:
                from gi.repository import Gst

                pipeline.set_state(Gst.State.NULL)
            except Exception as exc:
                logger.debug("Błąd zatrzymywania GStreamer: %s", exc)

        self._close_fd()

        with self._lock:
            bus = self._bus
            owns_bus = self._owns_bus_connection
            session_handle = self._session_handle
            self._bus = None
            self._session_handle = None

        if bus is not None and session_handle:
            try:
                from gi.repository import Gio

                bus.call_sync(
                    self.PORTAL_BUS,
                    session_handle,
                    self.SESSION_IFACE,
                    "Close",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    1000,
                    None,
                )
            except Exception as exc:
                logger.debug("Błąd zamykania sesji Wayland Portal: %s", exc)

        if bus is not None and owns_bus:
            try:
                bus.flush_sync(None)
                bus.close_sync(None)
            except Exception as exc:
                logger.debug("Błąd zamykania prywatnego połączenia DBus: %s", exc)
