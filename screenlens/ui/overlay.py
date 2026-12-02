"""Główne okno nakładki ScreenOverlay ze stałym panelem Markdown, historią i dopytywaniem."""

from __future__ import annotations

import logging
import re
from typing import Callable, Optional

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QGuiApplication,
    QPainter,
    QPen,
    QRegion,
)
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from screenlens.ai.base import HistoryEntry
from screenlens.ai.controller import AIController
from screenlens.ai.local_ocr import is_rapidocr_available
from screenlens.capture.base import CaptureBackend
from screenlens.capture.detector import ChangeDetector, DetectorSettings, PollDecision
from screenlens.capture.wayland_portal import PORTAL_PENDING_WARNING
from screenlens.config import PROMPT_PRESETS, AppConfig, ConfigManager
from screenlens.i18n import get_prompt_presets, tr
from screenlens.logging_utils import get_log_file_path
from screenlens.platform.environment import PlatformInfo
from screenlens.platform.hotkeys import HotkeyManager
from screenlens.platform.window_flags import (
    apply_platform_window_flags,
    configure_overlay_widget_attributes,
)
from screenlens.ui.followup_popup import FollowUpPopup
from screenlens.ui.settings_dialog import SettingsDialog

logger = logging.getLogger("screenlens.ui.overlay")

_CODE_SPAN_RE = re.compile(r"(`{3,}[\s\S]*?(?:`{3,}|$)|`+[^`\n]*(?:`+|$))")


def escape_markdown_angle_brackets(markdown_text: str) -> str:
    """Chroni nawiasy `<...>` poza blokami kodu przed zjedzeniem jako surowy HTML w QTextBrowser."""
    parts = _CODE_SPAN_RE.split(markdown_text)
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].replace("<", r"\<")
    return "".join(parts)


class ScreenOverlay(QWidget):
    """Przezroczysta ramka wizyjna AI z click-through i przewijanym panelem odpowiedzi."""

    TOP_BAR_HEIGHT = 28
    SPLITTER_HEIGHT = 6
    BORDER_GRAB_WIDTH = 8
    RESIZE_MARGIN = 5
    CORNER_ACCENT_LEN = 16
    MIN_WINDOW_WIDTH = 340
    MIN_CAPTURE_HEIGHT = 90

    def __init__(
        self,
        config_manager: ConfigManager,
        capture_backend: CaptureBackend,
        ai_controller: AIController,
        platform_info: PlatformInfo,
        tray_available_fn: Optional[Callable[[], bool]] = None,
        on_config_changed: Optional[Callable[[AppConfig], None]] = None,
    ) -> None:
        super().__init__()
        self._cfg_mgr = config_manager
        self._cfg: AppConfig = self._cfg_mgr.load()
        self._capture = capture_backend
        self._ai = ai_controller
        self._platform_info = platform_info
        self._tray_available_fn = tray_available_fn or (lambda: False)
        self._on_config_changed = on_config_changed

        self._force_quit: bool = False
        self._shutting_down: bool = False
        self._is_collapsed: bool = False
        self._expanded_height: int = self._cfg.window_height
        self._native_flags_summary: str = tr(self._cfg.effective_language(), "diag_waiting_show")

        # Stan przeciągania / rozciągania
        self._drag_mode: Optional[str] = None
        self._drag_start_global: Optional[QPoint] = None
        self._start_geometry: Optional[QRect] = None
        self._start_panel_height: int = self._cfg.answer_panel_height

        # Stan obramowania: idle | detecting | analyzing | paused | error
        self._border_state: str = "idle" if self._cfg.auto_detect else "paused"
        self._is_followup_active: bool = False
        self._raw_answer_markdown: str = ""
        self._last_capture_warning: Optional[str] = self._capture.status_warning()
        self._native_flags_summary: str = tr(self._cfg.effective_language(), "diag_waiting_show")

        # Detektor zmian
        self._detector = ChangeDetector(self._make_detector_settings())

        configure_overlay_widget_attributes(
            self, quit_on_close=not self._should_hide_to_tray_on_close()
        )
        self.setMouseTracking(True)
        self.setWindowOpacity(self._cfg.window_opacity)

        self._build_ui()
        self._apply_initial_geometry()

        # Powiązanie sygnałów AI
        self._ai.set_max_history(self._cfg.max_history)
        self._ai.request_started.connect(self._on_ai_started)
        self._ai.analysis_mode_resolved.connect(self._on_ai_mode_resolved)
        self._ai.stream_updated.connect(self._on_ai_stream_updated)
        self._ai.request_succeeded.connect(self._on_ai_succeeded)
        self._ai.request_failed.connect(self._on_ai_failed)
        self._ai.retry_scheduled.connect(self._on_ai_retry_scheduled)
        self._ai.history_changed.connect(self._on_history_changed)

        # Okienko dopytywania (follow-up)
        self._followup_popup = FollowUpPopup(language=self._cfg.language)
        self._followup_popup.submitted.connect(self._on_followup_submitted)

        # Skróty klawiszowe
        self._hotkeys = HotkeyManager(self)
        self._hotkeys.solve_requested.connect(self.trigger_manual_solve)
        self._hotkeys.toggle_auto_requested.connect(self.toggle_auto_detect)
        self._hotkeys.toggle_collapse_requested.connect(self.toggle_collapse)
        self.retranslate_ui()

        # Timer odpytywania ekranu
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_screen)
        self._poll_timer.start(self._cfg.poll_interval_ms)

        self._sync_status_to_mode()
        self._show_welcome_or_key_hint()

    @property
    def config(self) -> AppConfig:
        return self._cfg

    def _should_hide_to_tray_on_close(self) -> bool:
        return bool(
            self._cfg.enable_tray
            and self._cfg.minimize_to_tray_on_close
            and self._tray_available_fn()
        )

    def _min_expanded_height(self) -> int:
        return (
            self.TOP_BAR_HEIGHT
            + self.MIN_CAPTURE_HEIGHT
            + self.SPLITTER_HEIGHT
            + self._cfg.answer_panel_height
        )

    def _make_detector_settings(self) -> DetectorSettings:
        return DetectorSettings(
            debounce_seconds=self._cfg.debounce_seconds,
            cooldown_seconds=self._cfg.cooldown_seconds,
            pixel_diff_threshold=self._cfg.pixel_diff_threshold,
            tile_changed_ratio_threshold=self._cfg.tile_changed_ratio_threshold,
            global_changed_ratio_threshold=self._cfg.global_changed_ratio_threshold,
            mean_diff_threshold=self._cfg.mean_diff_threshold,
            ignore_blinking_tiles=self._cfg.ignore_blinking_tiles,
            solve_on_startup=self._cfg.solve_on_startup,
        )

    def _apply_initial_geometry(self) -> None:
        min_h = self._min_expanded_height()
        self.setMinimumSize(self.MIN_WINDOW_WIDTH, min_h)

        w = max(self.MIN_WINDOW_WIDTH, self._cfg.window_width)
        h = max(min_h, self._cfg.window_height)
        x, y = self._cfg.window_x, self._cfg.window_y

        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.width() > 100 and avail.height() > 100:
                w = min(w, avail.width() - 20)
                h = min(h, avail.height() - 20)
                x = max(avail.left(), min(x, avail.right() - w))
                y = max(avail.top(), min(y, avail.bottom() - h))

        self.setGeometry(x, y, w, h)
        self._expanded_height = h

    def _build_ui(self) -> None:
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # 1. Górny pasek narzędzi
        self.top_bar = QWidget(self)
        self.top_bar.setObjectName("topBar")
        self.top_bar.setFixedHeight(self.TOP_BAR_HEIGHT)
        self.top_bar.setMouseTracking(True)
        self.top_bar.setStyleSheet(
            """
            #topBar {
                background-color: rgba(18, 18, 24, 228);
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
            }
            QLabel {
                color: #D0D7DE;
                font-size: 11px;
                font-weight: 600;
                background: transparent;
            }
            QPushButton {
                background-color: rgba(255, 255, 255, 22);
                color: #E6EDF3;
                border: none;
                border-radius: 3px;
                padding: 2px 7px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 48);
            }
            QPushButton#closeTopBtn:hover {
                background-color: rgba(248, 81, 73, 190);
                color: #FFFFFF;
            }
            """
        )

        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(8, 2, 6, 2)
        top_layout.setSpacing(5)

        self.status_label = QLabel("● Auto: aktywne")
        self.status_label.setMouseTracking(True)
        top_layout.addWidget(self.status_label)
        top_layout.addStretch(1)

        self.btn_preset = self._create_bar_button(f"Tryb: {self._cfg.preset_label()} ▾")
        self.btn_preset.setToolTip("Wybierz tryb analizy (preset promptu)")
        self.btn_preset.clicked.connect(self._open_preset_menu)
        top_layout.addWidget(self.btn_preset)

        self.btn_auto = self._create_bar_button(
            "Auto: ON" if self._cfg.auto_detect else "Auto: OFF"
        )
        self.btn_auto.clicked.connect(self.toggle_auto_detect)
        top_layout.addWidget(self.btn_auto)

        self.btn_refresh = self._create_bar_button("↻")
        self.btn_refresh.clicked.connect(self.trigger_manual_solve)
        top_layout.addWidget(self.btn_refresh)

        self.btn_collapse = self._create_bar_button("▲")
        self.btn_collapse.clicked.connect(self.toggle_collapse)
        top_layout.addWidget(self.btn_collapse)

        self.btn_settings = self._create_bar_button("⚙")
        self.btn_settings.setToolTip("Ustawienia i Diagnostyka")
        self.btn_settings.clicked.connect(self.open_settings_dialog)
        top_layout.addWidget(self.btn_settings)

        self.btn_close = self._create_bar_button("×")
        self.btn_close.setObjectName("closeTopBtn")
        self.btn_close.setToolTip("Zamknij aplikację")
        self.btn_close.clicked.connect(self.close)
        top_layout.addWidget(self.btn_close)

        self.main_layout.addWidget(self.top_bar)

        # 2. Przezroczysty obszar przechwytywania (środek wycięty maską setMask)
        self.capture_area = QWidget(self)
        self.capture_area.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.capture_area.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.main_layout.addWidget(self.capture_area, stretch=1)

        # 3. Uchwyt zmiany wysokości panelu odpowiedzi (nie zmienia wysokości capture_area!)
        self.splitter_bar = QWidget(self)
        self.splitter_bar.setObjectName("splitterBar")
        self.splitter_bar.setFixedHeight(self.SPLITTER_HEIGHT)
        self.splitter_bar.setMouseTracking(True)
        self.splitter_bar.setToolTip(
            "Przeciągnij w pionie, aby zmienić wysokość panelu odpowiedzi"
        )
        self.splitter_bar.setStyleSheet(
            """
            #splitterBar {
                background-color: rgba(35, 38, 46, 225);
                border-top: 1px solid rgba(255, 255, 255, 22);
            }
            """
        )
        self.main_layout.addWidget(self.splitter_bar)

        # 4. Stały, przewijany panel odpowiedzi (nigdy nie kurczy capture_area!)
        self.answer_panel = QWidget(self)
        self.answer_panel.setObjectName("answerPanel")
        self.answer_panel.setFixedHeight(self._cfg.answer_panel_height)
        self.answer_panel.setMouseTracking(True)
        self.answer_panel.setStyleSheet(
            """
            #answerPanel {
                background-color: rgba(16, 18, 23, 236);
                border-bottom-left-radius: 6px;
                border-bottom-right-radius: 6px;
            }
            QLabel {
                color: #8B949E;
                font-size: 11px;
                background: transparent;
            }
            QPushButton {
                background-color: rgba(255, 255, 255, 18);
                color: #C9D1D9;
                border: none;
                border-radius: 3px;
                padding: 1px 6px;
                font-size: 11px;
            }
            QPushButton:hover:enabled {
                background-color: rgba(255, 255, 255, 42);
                color: #FFFFFF;
            }
            QPushButton:disabled {
                color: rgba(201, 209, 217, 70);
                background-color: rgba(255, 255, 255, 8);
            }
            """
        )

        ans_layout = QVBoxLayout(self.answer_panel)
        ans_layout.setContentsMargins(8, 3, 8, 6)
        ans_layout.setSpacing(3)

        self.answer_header = QWidget(self.answer_panel)
        self.answer_header.setFixedHeight(22)
        self.answer_header.setMouseTracking(True)
        hdr_layout = QHBoxLayout(self.answer_header)
        hdr_layout.setContentsMargins(0, 0, 0, 0)
        hdr_layout.setSpacing(4)

        self.btn_prev = self._create_bar_button("◀")
        self.btn_prev.setToolTip("Poprzednia odpowiedź z historii")
        self.btn_prev.setEnabled(False)
        self.btn_prev.clicked.connect(self._on_history_prev)
        hdr_layout.addWidget(self.btn_prev)

        self.history_label = QLabel("0/0")
        hdr_layout.addWidget(self.history_label)

        self.btn_next = self._create_bar_button("▶")
        self.btn_next.setToolTip("Następna odpowiedź z historii")
        self.btn_next.setEnabled(False)
        self.btn_next.clicked.connect(self._on_history_next)
        hdr_layout.addWidget(self.btn_next)

        self.meta_label = QLabel("")
        hdr_layout.addWidget(self.meta_label)
        hdr_layout.addStretch(1)

        self.btn_followup = self._create_bar_button("✎ Doprecyzuj")
        self.btn_followup.setToolTip("Zadaj pytanie uzupełniające do bieżącego zrzutu")
        self.btn_followup.setEnabled(False)
        self.btn_followup.clicked.connect(self._open_followup_popup)
        hdr_layout.addWidget(self.btn_followup)

        self.btn_copy = self._create_bar_button("⎘ Kopiuj")
        self.btn_copy.setToolTip("Kopiuj odpowiedź do schowka")
        self.btn_copy.clicked.connect(self.copy_current_answer)
        hdr_layout.addWidget(self.btn_copy)

        ans_layout.addWidget(self.answer_header)

        self.answer_browser = QTextBrowser(self.answer_panel)
        self.answer_browser.setOpenExternalLinks(False)
        self.answer_browser.setReadOnly(True)
        self.answer_browser.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.answer_browser.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.answer_browser.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._apply_answer_font_style()
        ans_layout.addWidget(self.answer_browser, stretch=1)

        self.main_layout.addWidget(self.answer_panel)

    @staticmethod
    def _create_bar_button(text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def _apply_answer_font_style(self) -> None:
        px = self._cfg.font_size_px
        self.answer_browser.setStyleSheet(
            f"""
            QTextBrowser {{
                background: transparent;
                color: #00FF9C;
                font-size: {px}px;
                selection-background-color: #1F6FEB;
                selection-color: #FFFFFF;
            }}
            """
        )

    def _show_welcome_or_key_hint(self) -> None:
        lang = self._cfg.effective_language()
        warn = self._capture.status_warning()
        if not self._cfg.active_api_key() and self._cfg.provider != "openai":
            self.set_answer_markdown(tr(lang, "hint_missing_key"))
            return
        if not self._cfg.active_api_key() and "localhost" not in self._cfg.openai_base_url and "127.0.0.1" not in self._cfg.openai_base_url:
            self.set_answer_markdown(tr(lang, "hint_missing_key"))
            return
        if warn:
            self.set_answer_markdown(tr(lang, "hint_system_info", warn=warn))
        else:
            self.set_answer_markdown(tr(lang, "hint_ready"))

    def retranslate_ui(self) -> None:
        lang = self._cfg.effective_language()
        self.btn_preset.setText(tr(lang, "mode_btn", label=self._cfg.preset_label()))
        self.btn_preset.setToolTip(tr(lang, "mode_tooltip"))
        self.btn_auto.setText(
            tr(lang, "auto_btn_on" if self._cfg.auto_detect else "auto_btn_off")
        )
        self.btn_settings.setToolTip(tr(lang, "tip_settings"))
        self.btn_close.setToolTip(tr(lang, "tip_close"))
        self.splitter_bar.setToolTip(tr(lang, "tip_splitter"))
        self.btn_prev.setToolTip(tr(lang, "tip_prev_history"))
        self.btn_next.setToolTip(tr(lang, "tip_next_history"))
        self.btn_followup.setText(tr(lang, "btn_followup"))
        self.btn_followup.setToolTip(tr(lang, "tip_followup"))
        self.btn_copy.setText(tr(lang, "btn_copy"))
        self.btn_copy.setToolTip(tr(lang, "tip_copy"))
        self._followup_popup.retranslate_ui(self._cfg.language)
        self._refresh_hotkeys_and_tooltips()
        if not self._ai.is_busy():
            self._sync_status_to_mode()
            if self._ai.current_entry() is None:
                self._show_welcome_or_key_hint()

    def _refresh_hotkeys_and_tooltips(self) -> None:
        lang = self._cfg.effective_language()
        self._hotkeys.register_shortcuts(
            self._cfg.hotkey_solve,
            self._cfg.hotkey_toggle_auto,
            self._cfg.hotkey_toggle_collapse,
        )
        self.btn_refresh.setToolTip(
            self._hotkeys.format_tooltip(tr(lang, "tip_analyze"), self._cfg.hotkey_solve)
        )
        self.btn_auto.setToolTip(
            self._hotkeys.format_tooltip(tr(lang, "tip_toggle_auto"), self._cfg.hotkey_toggle_auto)
        )
        self.btn_collapse.setToolTip(
            self._hotkeys.format_tooltip(tr(lang, "tip_collapse"), self._cfg.hotkey_toggle_collapse)
        )

    # --- Zdarzenia cyklu życia okna ---

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._native_flags_summary = apply_platform_window_flags(
            self, stealth_mode=self._cfg.stealth_mode
        )
        QTimer.singleShot(0, self._update_mask)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_mask()

    def leaveEvent(self, event) -> None:
        if self._drag_mode is None:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
        super().leaveEvent(event)

    def closeEvent(self, event) -> None:
        if not self._force_quit and self._should_hide_to_tray_on_close():
            self._save_window_geometry()
            self.hide()
            event.ignore()
            return

        self.shutdown()
        super().closeEvent(event)
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def request_quit(self) -> None:
        """Wymusza całkowite zamknięcie aplikacji (np. z menu zasobnika lub SIGINT)."""
        self._force_quit = True
        self.close()

    def shutdown(self) -> None:
        """Bezpiecznie zwalnia wszystkie timery, wątki, skróty i backendy ekranu."""
        if self._shutting_down:
            return
        self._shutting_down = True

        self._poll_timer.stop()
        self._save_window_geometry()
        self._followup_popup.close()
        self._hotkeys.unregister_all()
        self._ai.shutdown()
        self._capture.close()

    def _save_window_geometry(self) -> None:
        geo = self.geometry()
        self._cfg.window_x = geo.x()
        self._cfg.window_y = geo.y()
        self._cfg.window_width = geo.width()
        if not self._is_collapsed:
            self._cfg.window_height = geo.height()
        else:
            self._cfg.window_height = self._expanded_height
        self._cfg_mgr.save(self._cfg)

    # --- Geometria ramki, maska click-through i malowanie ---

    def get_inner_capture_rect(self) -> QRect:
        cap = self.capture_area.geometry()
        return cap.adjusted(
            self.BORDER_GRAB_WIDTH,
            self.BORDER_GRAB_WIDTH,
            -self.BORDER_GRAB_WIDTH,
            -self.BORDER_GRAB_WIDTH,
        )

    def _update_mask(self) -> None:
        if self._is_collapsed:
            self.clearMask()
            return
        inner = self.get_inner_capture_rect()
        full = QRegion(self.rect())
        if inner.width() > 8 and inner.height() > 8:
            self.setMask(full.subtracted(QRegion(inner)))
        else:
            self.clearMask()

    def _border_color(self) -> QColor:
        palette = {
            "idle": QColor(0, 220, 140, 215),
            "detecting": QColor(255, 196, 0, 230),
            "analyzing": QColor(70, 175, 255, 235),
            "paused": QColor(140, 145, 155, 185),
            "error": QColor(255, 75, 75, 235),
        }
        return palette.get(self._border_state, palette["idle"])

    def paintEvent(self, event) -> None:
        if self._is_collapsed:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cap = self.capture_area.geometry()
        if cap.width() <= 0 or cap.height() <= 0:
            return

        color = self._border_color()
        fill = QColor(color.red(), color.green(), color.blue(), 42)
        bw = self.BORDER_GRAB_WIDTH

        painter.fillRect(QRect(cap.left(), cap.top(), cap.width(), bw), fill)
        painter.fillRect(
            QRect(cap.left(), cap.bottom() - bw + 1, cap.width(), bw), fill
        )
        mid_h = max(0, cap.height() - 2 * bw)
        painter.fillRect(QRect(cap.left(), cap.top() + bw, bw, mid_h), fill)
        painter.fillRect(
            QRect(cap.right() - bw + 1, cap.top() + bw, bw, mid_h), fill
        )

        pen = QPen(color, 2)
        painter.setPen(pen)
        border_rect = cap.adjusted(1, 1, -1, -1)
        painter.drawRect(border_rect)

        accent_pen = QPen(color, 3)
        painter.setPen(accent_pen)
        x1, y1 = border_rect.left(), border_rect.top()
        x2, y2 = border_rect.right(), border_rect.bottom()
        L = min(
            self.CORNER_ACCENT_LEN,
            border_rect.width() // 3,
            border_rect.height() // 3,
        )
        painter.drawLine(x1, y1, x1 + L, y1)
        painter.drawLine(x1, y1, x1, y1 + L)
        painter.drawLine(x2, y1, x2 - L, y1)
        painter.drawLine(x2, y1, x2, y1 + L)
        painter.drawLine(x1, y2, x1 + L, y2)
        painter.drawLine(x1, y2, x1, y2 - L)
        painter.drawLine(x2, y2, x2 - L, y2)
        painter.drawLine(x2, y2, x2, y2 - L)

        # Subtelny uchwyt na pasku splittera
        sp = self.splitter_bar.geometry()
        grip_pen = QPen(QColor(200, 208, 218, 95), 2)
        painter.setPen(grip_pen)
        cx = sp.center().x()
        cy = sp.center().y()
        painter.drawLine(cx - 18, cy, cx + 18, cy)

    # --- Obsługa myszy: przesuwanie, 8-kierunkowe rozciąganie i splitter ---

    def _hit_test(self, pos: QPoint) -> Optional[str]:
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        rm = self.RESIZE_MARGIN

        if self._is_collapsed:
            if x < rm:
                return "l"
            if x >= w - rm:
                return "r"
            return "move"

        on_left = x < rm
        on_right = x >= w - rm
        on_top = y < 4  # Wąska 4px krawędź górna, aby nie kolidować z top_bar (28px)
        on_bottom = y >= h - rm

        if on_top and on_left:
            return "tl"
        if on_top and on_right:
            return "tr"
        if on_bottom and on_left:
            return "bl"
        if on_bottom and on_right:
            return "br"
        if on_left:
            return "l"
        if on_right:
            return "r"
        if on_top:
            return "t"
        if on_bottom:
            return "b"

        if self.splitter_bar.geometry().contains(pos):
            return "splitter"

        if self.top_bar.geometry().contains(pos):
            return "move"

        # Wewnętrzne paski namalowanej ramki (brak martwej strefy!)
        cap = self.capture_area.geometry()
        inner = self.get_inner_capture_rect()
        if cap.contains(pos) and not inner.contains(pos):
            if x < cap.left() + self.BORDER_GRAB_WIDTH:
                return "l"
            if x > cap.right() - self.BORDER_GRAB_WIDTH:
                return "r"
            return "move"

        if self.answer_header.geometry().translated(self.answer_panel.pos()).contains(pos):
            return "move"

        return None

    @staticmethod
    def _cursor_for_mode(mode: Optional[str]) -> Qt.CursorShape:
        mapping = {
            "tl": Qt.CursorShape.SizeFDiagCursor,
            "br": Qt.CursorShape.SizeFDiagCursor,
            "tr": Qt.CursorShape.SizeBDiagCursor,
            "bl": Qt.CursorShape.SizeBDiagCursor,
            "l": Qt.CursorShape.SizeHorCursor,
            "r": Qt.CursorShape.SizeHorCursor,
            "t": Qt.CursorShape.SizeVerCursor,
            "b": Qt.CursorShape.SizeVerCursor,
            "splitter": Qt.CursorShape.SizeVerCursor,
            "move": Qt.CursorShape.SizeAllCursor,
        }
        return mapping.get(mode or "", Qt.CursorShape.ArrowCursor)

    def _try_native_wayland_move_or_resize(self, mode: str) -> bool:
        """Na czystym Waylandzie bez XWayland deleguje ruch/rozmiar do kompozytora."""
        if not QGuiApplication.platformName().startswith("wayland"):
            return False
        wh = self.windowHandle()
        if wh is None:
            return False
        if mode == "move":
            return bool(wh.startSystemMove())

        edge_map = {
            "l": Qt.Edge.LeftEdge,
            "r": Qt.Edge.RightEdge,
            "t": Qt.Edge.TopEdge,
            "b": Qt.Edge.BottomEdge,
            "tl": Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
            "tr": Qt.Edge.TopEdge | Qt.Edge.RightEdge,
            "bl": Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
            "br": Qt.Edge.BottomEdge | Qt.Edge.RightEdge,
        }
        edges = edge_map.get(mode)
        if edges is not None:
            return bool(wh.startSystemResize(edges))
        return False

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            mode = self._hit_test(pos)
            if mode is not None:
                if mode != "splitter" and self._try_native_wayland_move_or_resize(mode):
                    event.accept()
                    return
                self._drag_mode = mode
                self._drag_start_global = event.globalPosition().toPoint()
                self._start_geometry = QRect(self.geometry())
                self._start_panel_height = self._cfg.answer_panel_height
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_mode is not None:
            # Jeśli zgubiono mouseReleaseEvent (np. Alt+Tab), zakończ przeciąganie
            if not (event.buttons() & Qt.MouseButton.LeftButton):
                self._finish_drag()
                return

            if self._drag_start_global is not None and self._start_geometry is not None:
                delta = event.globalPosition().toPoint() - self._drag_start_global
                geo = QRect(self._start_geometry)

                if self._drag_mode == "move":
                    geo.translate(delta)
                    self.setGeometry(geo)
                elif self._drag_mode == "splitter":
                    new_panel_h = max(64, min(420, self._start_panel_height + delta.y()))
                    diff_h = new_panel_h - self._start_panel_height
                    self._cfg.answer_panel_height = new_panel_h
                    self.answer_panel.setFixedHeight(new_panel_h)
                    self.setMinimumHeight(self._min_expanded_height())
                    self.resize(geo.width(), geo.height() + diff_h)
                    self._expanded_height = self.height()
                else:
                    min_w = self.MIN_WINDOW_WIDTH
                    min_h = (
                        self.TOP_BAR_HEIGHT
                        if self._is_collapsed
                        else self._min_expanded_height()
                    )
                    if "l" in self._drag_mode:
                        new_left = min(geo.right() - min_w + 1, geo.left() + delta.x())
                        geo.setLeft(new_left)
                    if "r" in self._drag_mode:
                        new_right = max(geo.left() + min_w - 1, geo.right() + delta.x())
                        geo.setRight(new_right)
                    if not self._is_collapsed:
                        if "t" in self._drag_mode:
                            new_top = min(geo.bottom() - min_h + 1, geo.top() + delta.y())
                            geo.setTop(new_top)
                        if "b" in self._drag_mode:
                            new_bottom = max(geo.top() + min_h - 1, geo.bottom() + delta.y())
                            geo.setBottom(new_bottom)
                    self.setGeometry(geo)
                    if not self._is_collapsed:
                        self._expanded_height = self.height()

                event.accept()
                return

        mode = self._hit_test(event.position().toPoint())
        self.setCursor(QCursor(self._cursor_for_mode(mode)))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_mode is not None:
            self._finish_drag()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _finish_drag(self) -> None:
        was_splitter = self._drag_mode == "splitter"
        self._drag_mode = None
        self._drag_start_global = None
        self._start_geometry = None
        self._update_mask()
        if not was_splitter and not self._is_collapsed:
            # Przesunięcie/zmiana rozmiaru ramki przygotowuje detektor na nowy obszar
            self._detector.reset_after_geometry_change()

    # --- Akcje użytkownika i menu ---

    def _open_preset_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #161B22;
                color: #E6EDF3;
                border: 1px solid #30363D;
                font-size: 12px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
            }
            """
        )
        for key, (label, _) in get_prompt_presets(self._cfg.effective_language()).items():
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(key == self._cfg.prompt_preset)
            act.triggered.connect(lambda _chk=False, k=key: self.set_prompt_preset(k))
            menu.addAction(act)

        pos = self.btn_preset.mapToGlobal(QPoint(0, self.btn_preset.height() + 2))
        menu.exec(pos)

    def set_prompt_preset(self, preset_key: str) -> None:
        if preset_key not in PROMPT_PRESETS:
            return
        self._cfg.prompt_preset = preset_key
        self.btn_preset.setText(
            tr(self._cfg.effective_language(), "mode_btn", label=self._cfg.preset_label())
        )
        self._cfg_mgr.save(self._cfg)

    def toggle_auto_detect(self) -> None:
        self._cfg.auto_detect = not self._cfg.auto_detect
        lang = self._cfg.effective_language()
        self.btn_auto.setText(
            tr(lang, "auto_btn_on" if self._cfg.auto_detect else "auto_btn_off")
        )
        if self._cfg.auto_detect:
            self._detector.reset_state()
        else:
            self._detector.reset_state()
        self._cfg_mgr.save(self._cfg)
        if not self._ai.is_busy():
            self._sync_status_to_mode()

    def toggle_collapse(self) -> None:
        if not self._is_collapsed:
            self._expanded_height = self.height()
            self._is_collapsed = True
            self.capture_area.hide()
            self.splitter_bar.hide()
            self.answer_panel.hide()
            self._followup_popup.hide()
            self.clearMask()
            self.setMinimumHeight(self.TOP_BAR_HEIGHT)
            self.resize(self.width(), self.TOP_BAR_HEIGHT)
            self.btn_collapse.setText("▼")
        else:
            self._is_collapsed = False
            self.capture_area.show()
            self.splitter_bar.show()
            self.answer_panel.show()
            min_h = self._min_expanded_height()
            self.setMinimumHeight(min_h)
            self.resize(self.width(), max(min_h, self._expanded_height))
            self.btn_collapse.setText("▲")
            self._detector.reset_state()
            QTimer.singleShot(0, self._update_mask)
        self.update()

    def copy_current_answer(self) -> None:
        entry = self._ai.current_entry()
        text = entry.latest_answer_text() if entry else self.answer_browser.toPlainText()
        cb = QApplication.clipboard()
        if cb is not None and text.strip():
            cb.setText(text.strip())
            lang = self._cfg.effective_language()
            self.btn_copy.setText(tr(lang, "btn_copied"))
            QTimer.singleShot(
                1400,
                lambda: self.btn_copy.setText(
                    tr(self._cfg.effective_language(), "btn_copy")
                ),
            )

    def _open_followup_popup(self) -> None:
        if self._ai.current_entry() is None:
            return
        bottom_left = self.mapToGlobal(QPoint(0, self.height()))
        self._followup_popup.open_anchored(bottom_left, self.width())

    def _on_followup_submitted(self, question: str) -> None:
        self._ai.submit_followup(question, self._cfg)

    def _on_history_prev(self) -> None:
        entry = self._ai.go_back()
        if entry is not None:
            self._display_history_entry(entry)

    def _on_history_next(self) -> None:
        entry = self._ai.go_forward()
        if entry is not None:
            self._display_history_entry(entry)

    def _on_history_changed(self, pos: int, count: int) -> None:
        self.history_label.setText(f"{pos}/{count}")
        self.btn_prev.setEnabled(self._ai.can_go_back())
        self.btn_next.setEnabled(self._ai.can_go_forward())
        self.btn_followup.setEnabled(count > 0)

    def _display_history_entry(self, entry: HistoryEntry) -> None:
        mode_tag = "OCR" if entry.input_mode == "ocr-text" else "Vision"
        self.meta_label.setText(f"[{entry.model} · {entry.preset_label} · {mode_tag}]")
        self.set_answer_markdown(entry.render_markdown())

    def set_answer_markdown(self, markdown_text: str, scroll_to_bottom: bool = False) -> None:
        """Bezpiecznie renderuje Markdown bez zmiany rozmiaru capture_area i bez gubienia `<...>`."""
        self._raw_answer_markdown = markdown_text
        sb = self.answer_browser.verticalScrollBar()
        prev_val = sb.value() if sb is not None else 0

        safe_md = escape_markdown_angle_brackets(markdown_text)
        self.answer_browser.setMarkdown(safe_md)

        if sb is not None:
            if scroll_to_bottom:
                sb.setValue(sb.maximum())
            else:
                sb.setValue(min(prev_val, sb.maximum()))

    def open_settings_dialog(self) -> None:
        dlg = SettingsDialog(
            config=self._cfg,
            diagnostics_provider=self.build_diagnostics_summary,
            parent=None,
        )
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self.apply_updated_config(dlg.result_config())

    def update_wayland_restore_token(self, new_token: str) -> None:
        """Zapisuje token sesji Wayland w głównym wątku GUI, chroniąc go przed nadpisaniem przy wyjściu."""
        cleaned = new_token.strip()
        if not cleaned or cleaned == self._cfg.wayland_restore_token:
            return
        self._cfg.wayland_restore_token = cleaned
        self._cfg_mgr.save(self._cfg)
        logger.info("Zapisano wayland_restore_token w konfiguracji aplikacji.")

    def apply_updated_config(self, new_cfg: AppConfig) -> None:
        old_panel_h = self._cfg.answer_panel_height
        if self._cfg.wayland_restore_token and not new_cfg.wayland_restore_token:
            new_cfg.wayland_restore_token = self._cfg.wayland_restore_token
        self._cfg = new_cfg
        self._cfg_mgr.save(self._cfg)

        # Dostosuj wysokość okna o różnicę panelu odpowiedzi, zachowując capture_area
        panel_diff = self._cfg.answer_panel_height - old_panel_h
        self.answer_panel.setFixedHeight(self._cfg.answer_panel_height)
        if not self._is_collapsed and panel_diff != 0:
            self.setMinimumHeight(self._min_expanded_height())
            self.resize(self.width(), max(self._min_expanded_height(), self.height() + panel_diff))
            self._expanded_height = self.height()

        self._apply_answer_font_style()
        self.setWindowOpacity(self._cfg.window_opacity)
        self.setAttribute(
            Qt.WidgetAttribute.WA_QuitOnClose,
            not self._should_hide_to_tray_on_close(),
        )
        self._native_flags_summary = apply_platform_window_flags(
            self, stealth_mode=self._cfg.stealth_mode
        )

        self._detector.settings = self._make_detector_settings()
        self._poll_timer.setInterval(self._cfg.poll_interval_ms)
        self._ai.set_max_history(self._cfg.max_history)
        self.retranslate_ui()

        if self._on_config_changed is not None:
            self._on_config_changed(self._cfg)

    def build_diagnostics_summary(self) -> str:
        lang = self._cfg.effective_language()
        cap_warn = self._capture.status_warning() or tr(lang, "diag_no_warnings")
        log_path = get_log_file_path()
        ocr_status = tr(lang, "diag_ocr_ok" if is_rapidocr_available() else "diag_ocr_missing")
        lines = [
            tr(lang, "diag_line_platform", val=self._platform_info.summary()),
            tr(lang, "diag_line_backend", name=self._capture.name, warn=cap_warn),
            tr(lang, "diag_line_flags", val=self._native_flags_summary),
            tr(lang, "diag_line_hotkeys", val=self._hotkeys.backend_name),
            tr(
                lang,
                "diag_line_model",
                provider=self._cfg.active_provider_label(),
                model=self._cfg.active_model(),
            ),
            tr(
                lang,
                "diag_line_routing",
                routing=self._cfg.vision_routing_label(),
                ocr=ocr_status,
            ),
            tr(
                lang,
                "diag_line_log",
                path=str(log_path) if log_path else tr(lang, "diag_memory_only"),
            ),
        ]
        return "\n".join(lines)

    # --- Pętla przechwytywania i obsługa sygnałów AI (wyłącznie wątek GUI) ---

    def _set_status(self, text: str, state: str) -> None:
        self.status_label.setText(text)
        if state != self._border_state:
            self._border_state = state
            self.update()

    def _sync_status_to_mode(self) -> None:
        lang = self._cfg.effective_language()
        if self._cfg.auto_detect:
            self._set_status(tr(lang, "status_auto_active"), "idle")
        else:
            self._set_status(tr(lang, "status_auto_paused"), "paused")

    def _poll_screen(self) -> None:
        if (
            not self._cfg.auto_detect
            or self._is_collapsed
            or self._drag_mode is not None
            or self._shutting_down
        ):
            return

        inner = self.get_inner_capture_rect()
        img = self._capture.grab_region(self, inner)
        if img is None:
            warn = self._capture.status_warning()
            if warn != self._last_capture_warning:
                self._last_capture_warning = warn
                if warn and warn != PORTAL_PENDING_WARNING and not self._ai.is_busy():
                    self._set_status(tr(self._cfg.effective_language(), "status_capture_error"), "error")
                    if self._ai.current_entry() is None:
                        self._show_welcome_or_key_hint()
            return

        if self._last_capture_warning is not None:
            self._last_capture_warning = None
            if not self._ai.is_busy():
                self._sync_status_to_mode()
                if self._ai.current_entry() is None:
                    self._show_welcome_or_key_hint()

        fp = self._detector.compute_fingerprint(img)
        decision = self._detector.poll(fp)

        if decision == PollDecision.DETECTING:
            # Jeśli w tle trwała analiza poprzedniego pytania, anuluj ją natychmiast,
            # aby nie nadpisała nowego stanu wykrywania.
            if self._ai.is_busy():
                self._ai.cancel_active()
            self._set_status(tr(self._cfg.effective_language(), "status_detecting"), "detecting")
        elif decision == PollDecision.STABILIZED_NO_OP:
            if not self._ai.is_busy():
                self._sync_status_to_mode()
        elif decision == PollDecision.TRIGGER_SOLVE:
            self._ai.submit_image_solve(img, fp, self._cfg)

    def trigger_manual_solve(self) -> None:
        if self._is_collapsed:
            self.toggle_collapse()
            QTimer.singleShot(80, self.trigger_manual_solve)
            return

        inner = self.get_inner_capture_rect()
        img = self._capture.grab_region(self, inner)
        if img is None:
            lang = self._cfg.effective_language()
            warn = self._capture.status_warning()
            self._set_status(tr(lang, "status_capture_error"), "error")
            if warn:
                self.set_answer_markdown(tr(lang, "err_capture_prefix", warn=warn))
            return

        fp = self._detector.compute_fingerprint(img)
        self._detector.mark_manual_trigger(fp)
        self._ai.submit_image_solve(img, fp, self._cfg)

    def _on_ai_started(self, req_id: int, is_followup: bool) -> None:
        if req_id != self._ai.current_request_id:
            return
        self._is_followup_active = is_followup
        lang = self._cfg.effective_language()
        label = tr(lang, "status_followup" if is_followup else "status_analyzing")
        self._set_status(label, "analyzing")
        self.meta_label.setText(
            f"[{self._cfg.active_model()} · {self._cfg.preset_label()}]"
        )

    def _on_ai_mode_resolved(self, req_id: int, input_mode: str) -> None:
        if req_id != self._ai.current_request_id:
            return
        lang = self._cfg.effective_language()
        mode_tag = "OCR" if input_mode == "ocr-text" else "Vision"
        if not self._is_followup_active:
            self._set_status(tr(lang, "status_analyzing_mode", mode=mode_tag), "analyzing")
        self.meta_label.setText(
            f"[{self._cfg.active_model()} · {self._cfg.preset_label()} · {mode_tag}]"
        )

    def _on_ai_stream_updated(self, req_id: int, partial_markdown: str) -> None:
        if req_id != self._ai.current_request_id:
            return
        self.set_answer_markdown(partial_markdown, scroll_to_bottom=True)

    def _on_ai_retry_scheduled(self, req_id: int, attempt: int, remaining_s: int) -> None:
        if req_id != self._ai.current_request_id:
            return
        lang = self._cfg.effective_language()
        self._set_status(
            tr(lang, "status_retry", attempt=attempt, seconds=remaining_s), "detecting"
        )

    def _on_ai_succeeded(self, req_id: int, entry_obj: object) -> None:
        if req_id != self._ai.current_request_id:
            return
        if not isinstance(entry_obj, HistoryEntry):
            return

        self._is_followup_active = False
        is_followup = len(entry_obj.turns) > 1
        if entry_obj.fingerprint is not None:
            self._detector.mark_solved(entry_obj.fingerprint)

        self._ai.record_completed_entry(entry_obj, is_followup=is_followup)
        self._display_history_entry(entry_obj)
        # Stan końcowy obliczany wyłącznie w wątku GUI na podstawie bieżącego auto_detect!
        self._sync_status_to_mode()

    def _on_ai_failed(self, req_id: int, message: str, is_config_error: bool) -> None:
        if req_id != self._ai.current_request_id:
            return
        self._is_followup_active = False
        lang = self._cfg.effective_language()
        self._set_status(
            tr(lang, "status_config_error" if is_config_error else "status_api_error"),
            "error",
        )
        self.set_answer_markdown(tr(lang, "err_prefix", message=message))
