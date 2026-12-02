"""Punkt startowy aplikacji ScreenLens: QApplication, zasobnik systemowy i obsługa sygnałów."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from typing import List, Optional

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from screenlens.ai.controller import AIController
from screenlens.ai.local_ocr import LocalOcrEngine, is_rapidocr_available
from screenlens.capture import create_capture_backend
from screenlens.config import AppConfig, ConfigManager
from screenlens.i18n import tr
from screenlens.logging_utils import get_log_file_path, setup_logging
from screenlens.platform.environment import detect_platform_info, prepare_qt_environment
from screenlens.ui.overlay import ScreenOverlay

logger = logging.getLogger("screenlens.app")


class _WaylandTokenBridge(QObject):
    """Bezpiecznie przekazuje token sesji Wayland z wątku tła do głównego wątku GUI Qt."""

    token_updated = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._latest_token: str = ""

    def on_token_from_worker(self, new_token: str) -> None:
        cleaned = new_token.strip()
        if not cleaned:
            return
        with self._lock:
            self._latest_token = cleaned
        self.token_updated.emit(cleaned)

    def latest_token(self) -> str:
        with self._lock:
            return self._latest_token


def build_app_icon() -> QIcon:
    """Tworzy wektorową ikonę ramki wizyjnej w pamięci (bez zewnętrznych plików graficznych)."""
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor(18, 22, 28, 235))
    painter.setPen(QPen(QColor(0, 220, 140), 2.5))
    painter.drawRoundedRect(3, 3, 26, 26, 6, 6)

    painter.setPen(QPen(QColor(88, 166, 255), 2.2))
    painter.drawEllipse(10, 10, 12, 12)
    painter.end()
    return QIcon(pix)


class TrayController:
    """Zarządza ikoną i menu w zasobniku systemowym (System Tray)."""

    def __init__(self, app_icon: QIcon, overlay: ScreenOverlay) -> None:
        self._overlay = overlay
        self._tray: Optional[QSystemTrayIcon] = None

        if QApplication.platformName() == "offscreen":
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QSystemTrayIcon(app_icon, overlay)

        menu = QMenu()
        self._act_toggle_vis = QAction("", menu)
        self._act_toggle_vis.triggered.connect(self._toggle_visibility)
        menu.addAction(self._act_toggle_vis)

        self._act_solve = QAction("", menu)
        self._act_solve.triggered.connect(self._solve_from_tray)
        menu.addAction(self._act_solve)

        self._act_auto = QAction("", menu)
        self._act_auto.triggered.connect(overlay.toggle_auto_detect)
        menu.addAction(self._act_auto)

        menu.addSeparator()

        self._act_settings = QAction("", menu)
        self._act_settings.triggered.connect(overlay.open_settings_dialog)
        menu.addAction(self._act_settings)

        menu.addSeparator()

        self._act_quit = QAction("", menu)
        self._act_quit.triggered.connect(overlay.request_quit)
        menu.addAction(self._act_quit)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_activated)
        self._tray = tray
        self.apply_config(overlay.config)

    def is_active(self) -> bool:
        return self._tray is not None and self._tray.isVisible()

    def apply_config(self, cfg: AppConfig) -> None:
        if self._tray is None:
            return
        lang = cfg.effective_language()
        self._tray.setToolTip(tr(lang, "tray_tooltip"))
        self._act_toggle_vis.setText(tr(lang, "tray_show_hide"))
        self._act_solve.setText(tr(lang, "tray_analyze"))
        self._act_auto.setText(tr(lang, "tray_toggle_auto"))
        self._act_settings.setText(tr(lang, "tray_settings"))
        self._act_quit.setText(tr(lang, "tray_quit"))
        self._tray.setVisible(bool(cfg.enable_tray))

    def _toggle_visibility(self) -> None:
        if self._overlay.isVisible():
            self._overlay.hide()
        else:
            self._overlay.show()
            self._overlay.raise_()

    def _solve_from_tray(self) -> None:
        if not self._overlay.isVisible():
            self._overlay.show()
        QTimer.singleShot(60, self._overlay.trigger_manual_solve)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_visibility()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="screenlens",
        description="ScreenLens — cross-platform AI vision overlay frame",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable verbose diagnostic logging (DEBUG).",
    )
    parser.add_argument(
        "--provider",
        choices=["gemini", "openai", "anthropic"],
        help="Override active AI provider for the current session.",
    )
    parser.add_argument(
        "--model",
        help="Override model name for the active provider.",
    )
    parser.add_argument(
        "--lang",
        choices=["auto", "en", "pl"],
        help="Override UI language (auto, en, pl).",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Disable the system tray icon.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run a headless startup and bundled-OCR verification check, then exit.",
    )
    return parser.parse_known_args(argv)[0]


def _run_smoke_test(argv: Optional[List[str]] = None) -> int:
    """Weryfikuje uruchomienie Qt GUI oraz lokalnego OCR w paczce wykonywalnej."""
    import os
    from PIL import Image, ImageDraw

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt_argv = [sys.argv[0]] + (argv if argv is not None else sys.argv[1:])
    app = QApplication.instance() or QApplication(qt_argv)
    app.setApplicationName("ScreenLens")
    app.setOrganizationName("ScreenLens")

    if is_rapidocr_available():
        img = Image.new("RGB", (320, 80), "white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 24), "ScreenLens OCR OK", fill="black")
        engine = LocalOcrEngine()
        engine.recognize(img)

    app.quit()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    setup_logging(debug=args.debug)

    if args.smoke_test:
        return _run_smoke_test(argv)

    forced_xcb = prepare_qt_environment()
    if forced_xcb:
        logger.info("Ustawiono QT_QPA_PLATFORM=xcb dla stabilnej nakładki pod sesją Wayland.")

    qt_argv = [sys.argv[0]] + (argv if argv is not None else sys.argv[1:])
    app = QApplication.instance() or QApplication(qt_argv)
    app.setApplicationName("ScreenLens")
    app.setOrganizationName("ScreenLens")

    icon = build_app_icon()
    app.setWindowIcon(icon)

    platform_info = detect_platform_info()
    log_path = get_log_file_path()
    logger.info(
        "Start ScreenLens (%s) | log=%s",
        platform_info.summary(),
        str(log_path) if log_path else "brak pliku",
    )

    cfg_mgr = ConfigManager()
    initial_cfg = cfg_mgr.load()

    if args.lang:
        initial_cfg.language = args.lang
    if args.provider:
        initial_cfg.provider = args.provider
    if args.model:
        if initial_cfg.provider == "gemini":
            initial_cfg.gemini_model = args.model
        elif initial_cfg.provider == "openai":
            initial_cfg.openai_model = args.model
        elif initial_cfg.provider == "anthropic":
            initial_cfg.anthropic_model = args.model
    if args.no_tray:
        initial_cfg.enable_tray = False
    cfg_mgr.save(initial_cfg)

    token_bridge = _WaylandTokenBridge()

    capture_backend = create_capture_backend(
        is_wayland_session=platform_info.is_wayland_session,
        restore_token=initial_cfg.wayland_restore_token,
        on_token_updated=token_bridge.on_token_from_worker,
    )
    ai_controller = AIController(max_history=initial_cfg.max_history)

    tray_holder: List[TrayController] = []

    overlay = ScreenOverlay(
        config_manager=cfg_mgr,
        capture_backend=capture_backend,
        ai_controller=ai_controller,
        platform_info=platform_info,
        tray_available_fn=lambda: bool(tray_holder and tray_holder[0].is_active()),
        on_config_changed=lambda cfg: tray_holder[0].apply_config(cfg) if tray_holder else None,
    )
    token_bridge.token_updated.connect(overlay.update_wayland_restore_token)
    if token_bridge.latest_token():
        overlay.update_wayland_restore_token(token_bridge.latest_token())

    tray_ctrl = TrayController(icon, overlay)
    tray_holder.append(tray_ctrl)

    app.aboutToQuit.connect(overlay.shutdown)

    # Czysta obsługa Ctrl+C (SIGINT / SIGTERM) bez zawieszania pętli C++ Qt
    def _handle_sigint(_signum: int, _frame: object) -> None:
        logger.info("Otrzymano sygnał zakończenia — zamykam ScreenLens...")
        overlay.request_quit()

    signal.signal(signal.SIGINT, _handle_sigint)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sigint)

    sig_wakeup = QTimer(overlay)
    sig_wakeup.timeout.connect(lambda: None)
    sig_wakeup.start(450)

    overlay.show()
    return int(app.exec())
