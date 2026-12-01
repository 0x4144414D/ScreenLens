"""Okno ustawień oraz diagnostyki systemowej ScreenLens."""

from __future__ import annotations

import copy
from typing import Callable, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from screenlens.ai.local_ocr import is_rapidocr_available
from screenlens.config import PROMPT_PRESETS, PROVIDERS, VISION_ROUTING_MODES, AppConfig
from screenlens.logging_utils import get_recent_logs


class SettingsDialog(QDialog):
    """Wielozakładkowe okno konfiguracji AI, detektora zmian, wyglądu oraz diagnostyki."""

    def __init__(
        self,
        config: AppConfig,
        diagnostics_provider: Callable[[], str],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ScreenLens — Ustawienia i Diagnostyka")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.resize(580, 520)

        self._cfg = copy.deepcopy(config)
        self._diagnostics_provider = diagnostics_provider

        self._build_ui()
        self._load_values()

    def result_config(self) -> AppConfig:
        return copy.deepcopy(self._cfg)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, stretch=1)

        self.tabs.addTab(self._build_ai_tab(), "AI i Modele")
        self.tabs.addTab(self._build_detection_tab(), "Prompty i Detekcja")
        self.tabs.addTab(self._build_ui_tab(), "Wygląd i Skróty")
        self.tabs.addTab(self._build_diagnostics_tab(), "Diagnostyka")

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton("Anuluj")
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_save = QPushButton("Zapisz ustawienia")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_save)

        root.addLayout(btn_row)

    def _make_secret_row(self, placeholder: str) -> tuple[QLineEdit, QWidget]:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText(placeholder)
        layout.addWidget(edit, stretch=1)

        toggle = QPushButton("Pokaż")
        toggle.setCheckable(True)
        toggle.setFixedWidth(64)

        def on_toggled(checked: bool) -> None:
            edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
            toggle.setText("Ukryj" if checked else "Pokaż")

        toggle.toggled.connect(on_toggled)
        layout.addWidget(toggle)
        return edit, container

    def _build_ai_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)

        self.combo_provider = QComboBox()
        for key, label in PROVIDERS:
            self.combo_provider.addItem(label, userData=key)
        form.addRow("Aktywny dostawca AI:", self.combo_provider)

        self.edit_gemini_key, gemini_key_w = self._make_secret_row("Wklej GEMINI_API_KEY...")
        form.addRow("Klucz Gemini API:", gemini_key_w)

        self.edit_gemini_model = QLineEdit()
        self.edit_gemini_model.setPlaceholderText("np. gemini-3.8-flash")
        form.addRow("Model Gemini:", self.edit_gemini_model)

        self.edit_openai_key, openai_key_w = self._make_secret_row("Wklej OPENAI_API_KEY (opcjonalny dla localhost)...")
        form.addRow("Klucz OpenAI API:", openai_key_w)

        self.edit_openai_url = QLineEdit()
        self.edit_openai_url.setPlaceholderText("https://api.openai.com/v1 lub http://localhost:11434/v1")
        form.addRow("OpenAI Base URL:", self.edit_openai_url)

        self.edit_openai_model = QLineEdit()
        self.edit_openai_model.setPlaceholderText("np. gpt-4o-mini")
        form.addRow("Model OpenAI:", self.edit_openai_model)

        self.edit_anthropic_key, anthropic_key_w = self._make_secret_row("Wklej ANTHROPIC_API_KEY...")
        form.addRow("Klucz Anthropic API:", anthropic_key_w)

        self.edit_anthropic_model = QLineEdit()
        self.edit_anthropic_model.setPlaceholderText("np. claude-3-7-sonnet-latest")
        form.addRow("Model Anthropic:", self.edit_anthropic_model)

        self.chk_streaming = QCheckBox("Włącz streaming odpowiedzi na żywo")
        form.addRow("", self.chk_streaming)

        self.spin_timeout = QDoubleSpinBox()
        self.spin_timeout.setRange(5.0, 120.0)
        self.spin_timeout.setSuffix(" s")
        form.addRow("Timeout zapytania HTTP:", self.spin_timeout)

        self.spin_retries = QSpinBox()
        self.spin_retries.setRange(0, 5)
        form.addRow("Liczba ponowień przy 429/503:", self.spin_retries)

        self.combo_routing = QComboBox()
        for key, label in VISION_ROUTING_MODES:
            self.combo_routing.addItem(label, userData=key)
        form.addRow("Oszczędzanie tokenów (OCR):", self.combo_routing)

        self.spin_ocr_conf = QDoubleSpinBox()
        self.spin_ocr_conf.setRange(0.30, 0.95)
        self.spin_ocr_conf.setSingleStep(0.05)
        self.spin_ocr_conf.setDecimals(2)
        form.addRow("Min. pewność lokalnego OCR:", self.spin_ocr_conf)

        ocr_ok = is_rapidocr_available()
        self.lbl_ocr_status = QLabel(
            "Silnik RapidOCR: zainstalowany (gotowy)"
            if ocr_ok
            else "Silnik RapidOCR: brak pakietu (pip install rapidocr onnxruntime) — tryb hybrydowy użyje Vision"
        )
        self.lbl_ocr_status.setWordWrap(True)
        self.lbl_ocr_status.setStyleSheet(
            "color: #2EA043;" if ocr_ok else "color: #D29922;"
        )
        form.addRow("", self.lbl_ocr_status)

        return page

    def _build_detection_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)

        self.combo_preset = QComboBox()
        for key, (label, _) in PROMPT_PRESETS.items():
            self.combo_preset.addItem(label, userData=key)
        form.addRow("Tryb odpowiedzi (preset):", self.combo_preset)

        self.edit_custom_prompt = QPlainTextEdit()
        self.edit_custom_prompt.setFixedHeight(80)
        self.edit_custom_prompt.setPlaceholderText("Treść używana, gdy wybrano 'Własny prompt'...")
        form.addRow("Własny prompt:", self.edit_custom_prompt)

        self.spin_poll = QSpinBox()
        self.spin_poll.setRange(150, 5000)
        self.spin_poll.setSingleStep(50)
        self.spin_poll.setSuffix(" ms")
        form.addRow("Częstotliwość sprawdzania:", self.spin_poll)

        self.spin_debounce = QDoubleSpinBox()
        self.spin_debounce.setRange(0.2, 10.0)
        self.spin_debounce.setSingleStep(0.1)
        self.spin_debounce.setSuffix(" s")
        form.addRow("Czas stabilizacji obrazu (debounce):", self.spin_debounce)

        self.spin_cooldown = QDoubleSpinBox()
        self.spin_cooldown.setRange(0.5, 30.0)
        self.spin_cooldown.setSingleStep(0.5)
        self.spin_cooldown.setSuffix(" s")
        form.addRow("Minimalny odstęp między auto-zapytaniami:", self.spin_cooldown)

        self.spin_max_dim = QSpinBox()
        self.spin_max_dim.setRange(480, 4096)
        self.spin_max_dim.setSingleStep(160)
        self.spin_max_dim.setSuffix(" px")
        form.addRow("Maksymalny wymiar obrazu PNG:", self.spin_max_dim)

        self.chk_ignore_blink = QCheckBox(
            "Automatycznie maskuj migające zegary / kursory w kadrze"
        )
        form.addRow("", self.chk_ignore_blink)

        self.chk_solve_startup = QCheckBox(
            "Analizuj automatycznie od razu po uruchomieniu programu"
        )
        form.addRow("", self.chk_solve_startup)

        return page

    def _build_ui_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)

        self.spin_font = QSpinBox()
        self.spin_font.setRange(10, 26)
        self.spin_font.setSuffix(" px")
        form.addRow("Rozmiar czcionki odpowiedzi:", self.spin_font)

        self.spin_panel_h = QSpinBox()
        self.spin_panel_h.setRange(64, 420)
        self.spin_panel_h.setSingleStep(10)
        self.spin_panel_h.setSuffix(" px")
        form.addRow("Wysokość panelu odpowiedzi:", self.spin_panel_h)

        self.spin_opacity = QDoubleSpinBox()
        self.spin_opacity.setRange(0.35, 1.0)
        self.spin_opacity.setSingleStep(0.05)
        form.addRow("Przezroczystość okna (0.35–1.0):", self.spin_opacity)

        self.chk_stealth = QCheckBox(
            "Ukryj nakładkę przed nagrywaniem/udostępnianiem ekranu (Win/macOS)"
        )
        form.addRow("", self.chk_stealth)

        self.chk_tray = QCheckBox("Pokaż ikonę w zasobniku systemowym (System Tray)")
        form.addRow("", self.chk_tray)

        self.chk_min_to_tray = QCheckBox(
            "Przycisk zamknięcia (×) ukrywa do zasobnika zamiast kończyć program"
        )
        form.addRow("", self.chk_min_to_tray)

        self.edit_hk_solve = QLineEdit()
        form.addRow("Skrót — Analizuj teraz:", self.edit_hk_solve)

        self.edit_hk_auto = QLineEdit()
        form.addRow("Skrót — Auto ON/OFF:", self.edit_hk_auto)

        self.edit_hk_collapse = QLineEdit()
        form.addRow("Skrót — Zwiń/Rozwiń ramkę:", self.edit_hk_collapse)

        return page

    def _build_diagnostics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        self.diag_summary = QLabel()
        self.diag_summary.setWordWrap(True)
        self.diag_summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.diag_summary)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family: monospace; font-size: 11px;")
        layout.addWidget(self.log_view, stretch=1)

        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("Odśwież diagnostykę")
        btn_refresh.clicked.connect(self._refresh_diagnostics)
        btn_row.addWidget(btn_refresh)

        btn_copy = QPushButton("Kopiuj raport do schowka")
        btn_copy.clicked.connect(self._copy_diagnostics)
        btn_row.addWidget(btn_copy)
        btn_row.addStretch(1)

        layout.addLayout(btn_row)
        return page

    def _refresh_diagnostics(self) -> None:
        info = self._diagnostics_provider()
        self.diag_summary.setText(info)
        logs = "\n".join(get_recent_logs()) or "(brak wpisów w buforze logów)"
        self.log_view.setPlainText(logs)
        sb = self.log_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def _copy_diagnostics(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            report = f"{self.diag_summary.text()}\n\n--- LOGI ---\n{self.log_view.toPlainText()}"
            cb.setText(report)

    def _load_values(self) -> None:
        idx = self.combo_provider.findData(self._cfg.provider)
        if idx >= 0:
            self.combo_provider.setCurrentIndex(idx)

        self.edit_gemini_key.setText(self._cfg.gemini_api_key)
        self.edit_gemini_model.setText(self._cfg.gemini_model)
        self.edit_openai_key.setText(self._cfg.openai_api_key)
        self.edit_openai_url.setText(self._cfg.openai_base_url)
        self.edit_openai_model.setText(self._cfg.openai_model)
        self.edit_anthropic_key.setText(self._cfg.anthropic_api_key)
        self.edit_anthropic_model.setText(self._cfg.anthropic_model)

        self.chk_streaming.setChecked(self._cfg.streaming_enabled)
        self.spin_timeout.setValue(self._cfg.request_timeout_seconds)
        self.spin_retries.setValue(self._cfg.max_retries)

        r_idx = self.combo_routing.findData(self._cfg.vision_routing_mode)
        if r_idx >= 0:
            self.combo_routing.setCurrentIndex(r_idx)
        self.spin_ocr_conf.setValue(self._cfg.ocr_min_confidence)

        p_idx = self.combo_preset.findData(self._cfg.prompt_preset)
        if p_idx >= 0:
            self.combo_preset.setCurrentIndex(p_idx)
        self.edit_custom_prompt.setPlainText(self._cfg.custom_prompt)

        self.spin_poll.setValue(self._cfg.poll_interval_ms)
        self.spin_debounce.setValue(self._cfg.debounce_seconds)
        self.spin_cooldown.setValue(self._cfg.cooldown_seconds)
        self.spin_max_dim.setValue(self._cfg.max_image_dim)
        self.chk_ignore_blink.setChecked(self._cfg.ignore_blinking_tiles)
        self.chk_solve_startup.setChecked(self._cfg.solve_on_startup)

        self.spin_font.setValue(self._cfg.font_size_px)
        self.spin_panel_h.setValue(self._cfg.answer_panel_height)
        self.spin_opacity.setValue(self._cfg.window_opacity)
        self.chk_stealth.setChecked(self._cfg.stealth_mode)
        self.chk_tray.setChecked(self._cfg.enable_tray)
        self.chk_min_to_tray.setChecked(self._cfg.minimize_to_tray_on_close)

        self.edit_hk_solve.setText(self._cfg.hotkey_solve)
        self.edit_hk_auto.setText(self._cfg.hotkey_toggle_auto)
        self.edit_hk_collapse.setText(self._cfg.hotkey_toggle_collapse)

        self._refresh_diagnostics()

    def _on_save(self) -> None:
        self._cfg.provider = str(self.combo_provider.currentData() or "gemini")
        self._cfg.gemini_api_key = self.edit_gemini_key.text().strip()
        self._cfg.gemini_model = self.edit_gemini_model.text().strip() or "gemini-3.8-flash"
        self._cfg.openai_api_key = self.edit_openai_key.text().strip()
        self._cfg.openai_base_url = self.edit_openai_url.text().strip() or "https://api.openai.com/v1"
        self._cfg.openai_model = self.edit_openai_model.text().strip() or "gpt-4o-mini"
        self._cfg.anthropic_api_key = self.edit_anthropic_key.text().strip()
        self._cfg.anthropic_model = self.edit_anthropic_model.text().strip() or "claude-3-7-sonnet-latest"

        self._cfg.streaming_enabled = self.chk_streaming.isChecked()
        self._cfg.request_timeout_seconds = float(self.spin_timeout.value())
        self._cfg.max_retries = int(self.spin_retries.value())
        self._cfg.vision_routing_mode = str(self.combo_routing.currentData() or "hybrid")
        self._cfg.ocr_min_confidence = float(self.spin_ocr_conf.value())

        self._cfg.prompt_preset = str(self.combo_preset.currentData() or "concise")
        self._cfg.custom_prompt = self.edit_custom_prompt.toPlainText().strip()

        self._cfg.poll_interval_ms = int(self.spin_poll.value())
        self._cfg.debounce_seconds = float(self.spin_debounce.value())
        self._cfg.cooldown_seconds = float(self.spin_cooldown.value())
        self._cfg.max_image_dim = int(self.spin_max_dim.value())
        self._cfg.ignore_blinking_tiles = self.chk_ignore_blink.isChecked()
        self._cfg.solve_on_startup = self.chk_solve_startup.isChecked()

        self._cfg.font_size_px = int(self.spin_font.value())
        self._cfg.answer_panel_height = int(self.spin_panel_h.value())
        self._cfg.window_opacity = float(self.spin_opacity.value())
        self._cfg.stealth_mode = self.chk_stealth.isChecked()
        self._cfg.enable_tray = self.chk_tray.isChecked()
        self._cfg.minimize_to_tray_on_close = self.chk_min_to_tray.isChecked()

        self._cfg.hotkey_solve = self.edit_hk_solve.text().strip()
        self._cfg.hotkey_toggle_auto = self.edit_hk_auto.text().strip()
        self._cfg.hotkey_toggle_collapse = self.edit_hk_collapse.text().strip()

        self._cfg.clamp()
        self.accept()
