"""Okno ustawień oraz diagnostyki systemowej ScreenLens."""

from __future__ import annotations

import copy
from typing import Callable, List, Optional, Tuple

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
from screenlens.config import AppConfig
from screenlens.i18n import (
    get_language_options,
    get_prompt_presets,
    get_providers,
    get_vision_routing_modes,
    tr,
)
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
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.resize(580, 540)

        self._cfg = copy.deepcopy(config)
        self._lang = self._cfg.language
        self._diagnostics_provider = diagnostics_provider
        self._secret_toggles: List[Tuple[QLineEdit, QPushButton]] = []
        self._form_rows: List[Tuple[QFormLayout, QWidget, str]] = []

        self._build_ui()
        self._load_values()
        self._retranslate_ui(self._lang)

    def result_config(self) -> AppConfig:
        return copy.deepcopy(self._cfg)

    def _add_labeled_row(self, form: QFormLayout, key: str, field: QWidget) -> None:
        form.addRow("", field)
        self._form_rows.append((form, field, key))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, stretch=1)

        self.tabs.addTab(self._build_ai_tab(), "")
        self.tabs.addTab(self._build_detection_tab(), "")
        self.tabs.addTab(self._build_ui_tab(), "")
        self.tabs.addTab(self._build_diagnostics_tab(), "")

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel = QPushButton()
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel)

        self.btn_save = QPushButton()
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_save)

        root.addLayout(btn_row)

    def _make_secret_row(self) -> tuple[QLineEdit, QWidget]:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(edit, stretch=1)

        toggle = QPushButton()
        toggle.setCheckable(True)
        toggle.setFixedWidth(64)

        def on_toggled(checked: bool) -> None:
            edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
            toggle.setText(tr(self._lang, "btn_hide" if checked else "btn_show"))

        toggle.toggled.connect(on_toggled)
        self._secret_toggles.append((edit, toggle))
        layout.addWidget(toggle)
        return edit, container

    def _build_ai_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)

        self.combo_provider = QComboBox()
        self._add_labeled_row(form, "lbl_provider", self.combo_provider)

        self.edit_gemini_key, gemini_key_w = self._make_secret_row()
        self._add_labeled_row(form, "lbl_gemini_key", gemini_key_w)

        self.edit_gemini_model = QLineEdit()
        self._add_labeled_row(form, "lbl_gemini_model", self.edit_gemini_model)

        self.edit_openai_key, openai_key_w = self._make_secret_row()
        self._add_labeled_row(form, "lbl_openai_key", openai_key_w)

        self.edit_openai_url = QLineEdit()
        self._add_labeled_row(form, "lbl_openai_url", self.edit_openai_url)

        self.edit_openai_model = QLineEdit()
        self._add_labeled_row(form, "lbl_openai_model", self.edit_openai_model)

        self.edit_anthropic_key, anthropic_key_w = self._make_secret_row()
        self._add_labeled_row(form, "lbl_anthropic_key", anthropic_key_w)

        self.edit_anthropic_model = QLineEdit()
        self._add_labeled_row(form, "lbl_anthropic_model", self.edit_anthropic_model)

        self.chk_streaming = QCheckBox()
        form.addRow("", self.chk_streaming)

        self.spin_timeout = QDoubleSpinBox()
        self.spin_timeout.setRange(5.0, 120.0)
        self.spin_timeout.setSuffix(" s")
        self._add_labeled_row(form, "lbl_timeout", self.spin_timeout)

        self.spin_retries = QSpinBox()
        self.spin_retries.setRange(0, 5)
        self._add_labeled_row(form, "lbl_retries", self.spin_retries)

        self.combo_routing = QComboBox()
        self._add_labeled_row(form, "lbl_routing", self.combo_routing)

        self.spin_ocr_conf = QDoubleSpinBox()
        self.spin_ocr_conf.setRange(0.30, 0.95)
        self.spin_ocr_conf.setSingleStep(0.05)
        self.spin_ocr_conf.setDecimals(2)
        self._add_labeled_row(form, "lbl_ocr_conf", self.spin_ocr_conf)

        ocr_ok = is_rapidocr_available()
        self.lbl_ocr_status = QLabel()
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
        self._add_labeled_row(form, "lbl_preset", self.combo_preset)

        self.edit_custom_prompt = QPlainTextEdit()
        self.edit_custom_prompt.setFixedHeight(80)
        self._add_labeled_row(form, "lbl_custom_prompt", self.edit_custom_prompt)

        self.spin_poll = QSpinBox()
        self.spin_poll.setRange(150, 5000)
        self.spin_poll.setSingleStep(50)
        self.spin_poll.setSuffix(" ms")
        self._add_labeled_row(form, "lbl_poll", self.spin_poll)

        self.spin_debounce = QDoubleSpinBox()
        self.spin_debounce.setRange(0.2, 10.0)
        self.spin_debounce.setSingleStep(0.1)
        self.spin_debounce.setSuffix(" s")
        self._add_labeled_row(form, "lbl_debounce", self.spin_debounce)

        self.spin_cooldown = QDoubleSpinBox()
        self.spin_cooldown.setRange(0.5, 30.0)
        self.spin_cooldown.setSingleStep(0.5)
        self.spin_cooldown.setSuffix(" s")
        self._add_labeled_row(form, "lbl_cooldown", self.spin_cooldown)

        self.spin_max_dim = QSpinBox()
        self.spin_max_dim.setRange(480, 4096)
        self.spin_max_dim.setSingleStep(160)
        self.spin_max_dim.setSuffix(" px")
        self._add_labeled_row(form, "lbl_max_dim", self.spin_max_dim)

        self.chk_ignore_blink = QCheckBox()
        form.addRow("", self.chk_ignore_blink)

        self.chk_solve_startup = QCheckBox()
        form.addRow("", self.chk_solve_startup)

        return page

    def _build_ui_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setSpacing(10)

        self.combo_language = QComboBox()
        self.combo_language.currentIndexChanged.connect(self._on_language_changed)
        self._add_labeled_row(form, "lbl_language", self.combo_language)

        self.spin_font = QSpinBox()
        self.spin_font.setRange(10, 26)
        self.spin_font.setSuffix(" px")
        self._add_labeled_row(form, "lbl_font", self.spin_font)

        self.spin_panel_h = QSpinBox()
        self.spin_panel_h.setRange(64, 420)
        self.spin_panel_h.setSingleStep(10)
        self.spin_panel_h.setSuffix(" px")
        self._add_labeled_row(form, "lbl_panel_h", self.spin_panel_h)

        self.spin_opacity = QDoubleSpinBox()
        self.spin_opacity.setRange(0.35, 1.0)
        self.spin_opacity.setSingleStep(0.05)
        self._add_labeled_row(form, "lbl_opacity", self.spin_opacity)

        self.chk_stealth = QCheckBox()
        form.addRow("", self.chk_stealth)

        self.chk_tray = QCheckBox()
        form.addRow("", self.chk_tray)

        self.chk_min_to_tray = QCheckBox()
        form.addRow("", self.chk_min_to_tray)

        self.edit_hk_solve = QLineEdit()
        self._add_labeled_row(form, "lbl_hk_solve", self.edit_hk_solve)

        self.edit_hk_auto = QLineEdit()
        self._add_labeled_row(form, "lbl_hk_auto", self.edit_hk_auto)

        self.edit_hk_collapse = QLineEdit()
        self._add_labeled_row(form, "lbl_hk_collapse", self.edit_hk_collapse)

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
        self.btn_diag_refresh = QPushButton()
        self.btn_diag_refresh.clicked.connect(self._refresh_diagnostics)
        btn_row.addWidget(self.btn_diag_refresh)

        self.btn_diag_copy = QPushButton()
        self.btn_diag_copy.clicked.connect(self._copy_diagnostics)
        btn_row.addWidget(self.btn_diag_copy)
        btn_row.addStretch(1)

        layout.addLayout(btn_row)
        return page

    @staticmethod
    def _repopulate_combo(combo: QComboBox, items: Tuple[Tuple[str, str], ...], selected_key: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        for key, label in items:
            combo.addItem(label, userData=key)
        idx = combo.findData(selected_key)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _on_language_changed(self) -> None:
        selected = str(self.combo_language.currentData() or "auto")
        self._retranslate_ui(selected)

    def _retranslate_ui(self, language: str) -> None:
        self._lang = language
        self.setWindowTitle(tr(language, "settings_title"))

        self.tabs.setTabText(0, tr(language, "tab_ai"))
        self.tabs.setTabText(1, tr(language, "tab_detection"))
        self.tabs.setTabText(2, tr(language, "tab_ui"))
        self.tabs.setTabText(3, tr(language, "tab_diagnostics"))

        self.btn_cancel.setText(tr(language, "btn_cancel"))
        self.btn_save.setText(tr(language, "btn_save"))

        for form, field, key in self._form_rows:
            lbl = form.labelForField(field)
            if isinstance(lbl, QLabel):
                lbl.setText(tr(language, key))

        for _edit, toggle in self._secret_toggles:
            toggle.setText(tr(language, "btn_hide" if toggle.isChecked() else "btn_show"))

        cur_prov = str(self.combo_provider.currentData() or self._cfg.provider)
        self._repopulate_combo(self.combo_provider, get_providers(language), cur_prov)

        cur_route = str(self.combo_routing.currentData() or self._cfg.vision_routing_mode)
        self._repopulate_combo(self.combo_routing, get_vision_routing_modes(language), cur_route)

        cur_preset = str(self.combo_preset.currentData() or self._cfg.prompt_preset)
        preset_items = tuple((k, lbl) for k, (lbl, _) in get_prompt_presets(language).items())
        self._repopulate_combo(self.combo_preset, preset_items, cur_preset)

        cur_lang = str(self.combo_language.currentData() or self._cfg.language)
        self._repopulate_combo(self.combo_language, get_language_options(language), cur_lang)

        self.edit_gemini_key.setPlaceholderText(tr(language, "ph_gemini_key"))
        self.edit_gemini_model.setPlaceholderText(tr(language, "ph_gemini_model"))
        self.edit_openai_key.setPlaceholderText(tr(language, "ph_openai_key"))
        self.edit_openai_url.setPlaceholderText(tr(language, "ph_openai_url"))
        self.edit_openai_model.setPlaceholderText(tr(language, "ph_openai_model"))
        self.edit_anthropic_key.setPlaceholderText(tr(language, "ph_anthropic_key"))
        self.edit_anthropic_model.setPlaceholderText(tr(language, "ph_anthropic_model"))

        self.chk_streaming.setText(tr(language, "chk_streaming"))
        ocr_ok = is_rapidocr_available()
        self.lbl_ocr_status.setText(
            tr(language, "ocr_status_ok" if ocr_ok else "ocr_status_missing")
        )

        self.edit_custom_prompt.setPlaceholderText(tr(language, "ph_custom_prompt"))
        self.chk_ignore_blink.setText(tr(language, "chk_ignore_blink"))
        self.chk_solve_startup.setText(tr(language, "chk_solve_startup"))

        self.chk_stealth.setText(tr(language, "chk_stealth"))
        self.chk_tray.setText(tr(language, "chk_tray"))
        self.chk_min_to_tray.setText(tr(language, "chk_min_to_tray"))

        self.btn_diag_refresh.setText(tr(language, "btn_diag_refresh"))
        self.btn_diag_copy.setText(tr(language, "btn_diag_copy"))
        self._refresh_diagnostics()

    def _refresh_diagnostics(self) -> None:
        info = self._diagnostics_provider()
        self.diag_summary.setText(info)
        logs = "\n".join(get_recent_logs()) or tr(self._lang, "diag_empty_logs")
        self.log_view.setPlainText(logs)
        sb = self.log_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def _copy_diagnostics(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            header = tr(self._lang, "diag_logs_header")
            report = f"{self.diag_summary.text()}\n\n{header}\n{self.log_view.toPlainText()}"
            cb.setText(report)

    def _load_values(self) -> None:
        self._repopulate_combo(self.combo_provider, get_providers(self._lang), self._cfg.provider)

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

        self._repopulate_combo(
            self.combo_routing, get_vision_routing_modes(self._lang), self._cfg.vision_routing_mode
        )
        self.spin_ocr_conf.setValue(self._cfg.ocr_min_confidence)

        preset_items = tuple((k, lbl) for k, (lbl, _) in get_prompt_presets(self._lang).items())
        self._repopulate_combo(self.combo_preset, preset_items, self._cfg.prompt_preset)
        self.edit_custom_prompt.setPlainText(self._cfg.custom_prompt)

        self.spin_poll.setValue(self._cfg.poll_interval_ms)
        self.spin_debounce.setValue(self._cfg.debounce_seconds)
        self.spin_cooldown.setValue(self._cfg.cooldown_seconds)
        self.spin_max_dim.setValue(self._cfg.max_image_dim)
        self.chk_ignore_blink.setChecked(self._cfg.ignore_blinking_tiles)
        self.chk_solve_startup.setChecked(self._cfg.solve_on_startup)

        self._repopulate_combo(
            self.combo_language, get_language_options(self._lang), self._cfg.language
        )
        self.spin_font.setValue(self._cfg.font_size_px)
        self.spin_panel_h.setValue(self._cfg.answer_panel_height)
        self.spin_opacity.setValue(self._cfg.window_opacity)
        self.chk_stealth.setChecked(self._cfg.stealth_mode)
        self.chk_tray.setChecked(self._cfg.enable_tray)
        self.chk_min_to_tray.setChecked(self._cfg.minimize_to_tray_on_close)

        self.edit_hk_solve.setText(self._cfg.hotkey_solve)
        self.edit_hk_auto.setText(self._cfg.hotkey_toggle_auto)
        self.edit_hk_collapse.setText(self._cfg.hotkey_toggle_collapse)

    def _on_save(self) -> None:
        self._cfg.language = str(self.combo_language.currentData() or "auto")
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
