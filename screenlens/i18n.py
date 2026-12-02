"""Internacjonalizacja (PL / EN) dla interfejsu, promptów i komunikatów ScreenLens."""

from __future__ import annotations

import locale
import os
from typing import Dict, Tuple

SUPPORTED_LANGUAGES: Tuple[str, ...] = ("en", "pl")


def detect_system_language() -> str:
    """Wykrywa preferowany język systemu ('pl' lub 'en')."""
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        val = os.environ.get(env_key, "").strip().lower()
        if val:
            if val.startswith("pl"):
                return "pl"
            if val.startswith(("en", "c.", "posix")) or val == "c":
                return "en"
            return "en"

    try:
        from PyQt6.QtCore import QLocale

        qt_name = QLocale.system().name().lower()
        if qt_name.startswith("pl"):
            return "pl"
        if qt_name:
            return "en"
    except Exception:
        pass

    try:
        loc = (locale.getlocale()[0] or "").lower()
        if loc.startswith("pl"):
            return "pl"
    except Exception:
        pass

    return "en"


def resolve_language(language: str) -> str:
    """Zamienia wartość konfiguracji ('auto', 'en', 'pl') na aktywny kod języka ('en' lub 'pl')."""
    norm = (language or "").strip().lower()
    if norm in SUPPORTED_LANGUAGES:
        return norm
    if norm == "auto":
        return detect_system_language()
    return "en"


LANGUAGE_OPTIONS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "en": (
        ("auto", "Auto (System)"),
        ("en", "English"),
        ("pl", "Polski"),
    ),
    "pl": (
        ("auto", "Auto (systemowy)"),
        ("en", "English"),
        ("pl", "Polski"),
    ),
}

PROVIDERS_I18N: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "en": (
        ("gemini", "Google Gemini"),
        ("openai", "OpenAI / Compatible API"),
        ("anthropic", "Anthropic Claude"),
    ),
    "pl": (
        ("gemini", "Google Gemini"),
        ("openai", "OpenAI / Kompatybilne API"),
        ("anthropic", "Anthropic Claude"),
    ),
}

VISION_ROUTING_MODES_I18N: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "en": (
        ("hybrid", "Hybrid (local OCR for text, Vision for images)"),
        ("text_only", "Text only (local RapidOCR — min. tokens)"),
        ("always_vision", "Always image (full Vision AI)"),
    ),
    "pl": (
        ("hybrid", "Hybrydowy (lokalny OCR dla tekstu, Vision dla obrazów)"),
        ("text_only", "Tylko tekst (lokalny RapidOCR — min. tokenów)"),
        ("always_vision", "Zawsze obraz (pełny Vision AI)"),
    ),
}

PROMPT_PRESETS_I18N: Dict[str, Dict[str, Tuple[str, str]]] = {
    "en": {
        "concise": (
            "Concise answer",
            (
                "Read the question or task visible in the image and provide only a "
                "direct, concise answer without unnecessary preamble. "
                "If there is no question or task in the frame, reply briefly: "
                "'No question in frame.'"
            ),
        ),
        "step_by_step": (
            "Step by step",
            (
                "Analyze the question or task visible in the image and explain the solution "
                "step by step in clear bullet points (Markdown). Clearly highlight the "
                "final answer at the end. If there is no task, write: 'No question in frame.'"
            ),
        ),
        "translate": (
            "Translate (EN ↔ PL)",
            (
                "Translate the text visible in the image: if it is in Polish, translate it "
                "naturally into English; if it is in English or another language, translate it "
                "into Polish (or English if specified). Preserve structure and formatting."
            ),
        ),
        "ocr": (
            "OCR (transcribe text)",
            (
                "Accurately transcribe all text, code, and mathematical formulas visible in the image "
                "using Markdown format without adding extra commentary."
            ),
        ),
        "code": (
            "Code / Debugging",
            (
                "Analyze the code, error message, or programming task visible in the image. "
                "Identify the root cause or provide the corrected solution in a code block "
                "with a brief explanation."
            ),
        ),
        "custom": (
            "Custom prompt",
            "",
        ),
    },
    "pl": {
        "concise": (
            "Zwięzła odpowiedź",
            (
                "Przeczytaj pytanie lub zadanie widoczne na obrazie i podaj wyłącznie "
                "konkretną, zwięzłą odpowiedź bez zbędnych wstępów. "
                "Jeśli na obrazie nie ma żadnego pytania ani zadania, odpowiedz krótko: "
                "'Brak pytania w ramce.'"
            ),
        ),
        "step_by_step": (
            "Krok po kroku",
            (
                "Przeanalizuj pytanie lub zadanie widoczne na obrazie i wyjaśnij rozwiązanie "
                "krok po kroku w czytelnych punktach (Markdown). Na końcu wyraźnie wskaż "
                "ostateczną odpowiedź. Jeśli brak zadania, napisz: 'Brak pytania w ramce.'"
            ),
        ),
        "translate": (
            "Przetłumacz (PL ↔ EN)",
            (
                "Przetłumacz tekst widoczny na obrazie: jeśli jest w języku obcym, przetłumacz "
                "go naturalnie na język polski; jeśli jest po polsku, przetłumacz go na angielski. "
                "Zachowaj strukturę i formatowanie."
            ),
        ),
        "ocr": (
            "OCR (przepisz tekst)",
            (
                "Przepisz wiernie cały tekst, kod oraz wzory matematyczne widoczne na obrazie "
                "w formacie Markdown, bez dodawania własnych komentarzy."
            ),
        ),
        "code": (
            "Kod / Debugowanie",
            (
                "Przeanalizuj kod, komunikat błędu lub zadanie programistyczne widoczne na obrazie. "
                "Wskaż przyczynę problemu lub podaj poprawne rozwiązanie w bloku kodu wraz "
                "z krótkim wyjaśnieniem."
            ),
        ),
        "custom": (
            "Własny prompt",
            "",
        ),
    },
}

DEFAULT_CUSTOM_PROMPTS: Dict[str, str] = {
    "en": "Briefly describe the contents of the frame and answer the visible question.",
    "pl": "Opisz zwięźle zawartość ramki i odpowiedz na widoczne pytanie.",
}


_STRINGS: Dict[str, Dict[str, str]] = {
    "en": {
        # Tray & App
        "tray_tooltip": "ScreenLens — smart AI vision overlay",
        "tray_show_hide": "Show / Hide Frame",
        "tray_analyze": "Analyze Now",
        "tray_toggle_auto": "Toggle Auto ON/OFF",
        "tray_settings": "Settings & Diagnostics...",
        "tray_quit": "Quit ScreenLens",

        # Overlay Top Bar & Status
        "status_auto_active": "● Auto: active",
        "status_auto_paused": "⏸ Auto: paused",
        "status_detecting": "● Change detected...",
        "status_analyzing": "● Analyzing...",
        "status_analyzing_mode": "● Analyzing ({mode})...",
        "status_followup": "● Following up...",
        "status_capture_error": "⚠ Capture error",
        "status_config_error": "⚠ Configuration error",
        "status_api_error": "⚠ API error",
        "status_retry": "⏳ Retry ({attempt}) in {seconds}s...",
        "mode_btn": "Mode: {label} ▾",
        "mode_tooltip": "Select analysis mode (prompt preset)",
        "auto_btn_on": "Auto: ON",
        "auto_btn_off": "Auto: OFF",
        "tip_analyze": "Analyze now",
        "tip_toggle_auto": "Toggle auto-detection",
        "tip_collapse": "Collapse / Expand frame",
        "tip_settings": "Settings & Diagnostics",
        "tip_close": "Close application",
        "tip_splitter": "Drag vertically to resize the answer panel",

        # Answer Header
        "tip_prev_history": "Previous answer in history",
        "tip_next_history": "Next answer in history",
        "btn_followup": "✎ Follow up",
        "tip_followup": "Ask a follow-up question about the current capture",
        "btn_copy": "⎘ Copy",
        "btn_copied": "✓ Copied",
        "tip_copy": "Copy answer to clipboard",

        # Welcome & Hints
        "hint_missing_key": (
            "No API key configured. Click **⚙** on the top bar "
            "or create a `.env` file to get started."
        ),
        "hint_system_info": (
            "**System notice:** {warn}\n\n"
            "Position the frame over a question or click **↻** to analyze the area."
        ),
        "hint_ready": "Position and resize the frame over a question — change detection works automatically.",
        "err_capture_prefix": "**Capture error:** {warn}",
        "err_prefix": "**Error:** {message}",

        # Diagnostics
        "diag_no_warnings": "no warnings",
        "diag_ocr_ok": "RapidOCR available",
        "diag_ocr_missing": "RapidOCR missing (Vision only)",
        "diag_memory_only": "in-memory buffer only",
        "diag_line_platform": "Platform: {val}",
        "diag_line_backend": "Capture backend: {name} ({warn})",
        "diag_line_flags": "Native window flags: {val}",
        "diag_line_hotkeys": "Shortcuts: {val}",
        "diag_line_model": "Active AI model: {provider} / {model}",
        "diag_line_routing": "Routing / OCR: {routing} ({ocr})",
        "diag_line_log": "Log file: {path}",
        "diag_waiting_show": "pending showEvent",

        # Follow-up popup
        "followup_placeholder": "Follow up (e.g. 'shorter', 'final answer only') — Enter = send, Esc = close",
        "followup_send": "Send ↵",

        # Settings dialog
        "settings_title": "ScreenLens — Settings & Diagnostics",
        "tab_ai": "AI & Models",
        "tab_detection": "Prompts & Detection",
        "tab_ui": "Appearance & Shortcuts",
        "tab_diagnostics": "Diagnostics",
        "btn_cancel": "Cancel",
        "btn_save": "Save Settings",
        "btn_show": "Show",
        "btn_hide": "Hide",

        "lbl_provider": "Active AI provider:",
        "ph_gemini_key": "Paste GEMINI_API_KEY...",
        "lbl_gemini_key": "Gemini API key:",
        "ph_gemini_model": "e.g. gemini-3.8-flash",
        "lbl_gemini_model": "Gemini model:",
        "ph_openai_key": "Paste OPENAI_API_KEY (optional for localhost)...",
        "lbl_openai_key": "OpenAI API key:",
        "ph_openai_url": "https://api.openai.com/v1 or http://localhost:11434/v1",
        "lbl_openai_url": "OpenAI Base URL:",
        "ph_openai_model": "e.g. gpt-4o-mini",
        "lbl_openai_model": "OpenAI model:",
        "ph_anthropic_key": "Paste ANTHROPIC_API_KEY...",
        "lbl_anthropic_key": "Anthropic API key:",
        "ph_anthropic_model": "e.g. claude-3-7-sonnet-latest",
        "lbl_anthropic_model": "Anthropic model:",
        "chk_streaming": "Enable live response streaming",
        "lbl_timeout": "HTTP request timeout:",
        "lbl_retries": "Retries on 429/503:",
        "lbl_routing": "Token saving (OCR):",
        "lbl_ocr_conf": "Min. local OCR confidence:",
        "ocr_status_ok": "RapidOCR engine: installed (ready)",
        "ocr_status_missing": "RapidOCR engine: package missing (pip install rapidocr onnxruntime) — hybrid mode will use Vision",

        "lbl_preset": "Answer mode (preset):",
        "ph_custom_prompt": "Used when 'Custom prompt' is selected...",
        "lbl_custom_prompt": "Custom prompt:",
        "lbl_poll": "Polling interval:",
        "lbl_debounce": "Image stabilization (debounce):",
        "lbl_cooldown": "Min. cooldown between auto-queries:",
        "lbl_max_dim": "Max PNG image dimension:",
        "chk_ignore_blink": "Automatically mask blinking clocks / cursors",
        "chk_solve_startup": "Analyze automatically right on startup",

        "lbl_language": "Language / Język:",
        "lbl_font": "Answer font size:",
        "lbl_panel_h": "Answer panel height:",
        "lbl_opacity": "Window opacity (0.35–1.0):",
        "chk_stealth": "Hide overlay from screen capture/sharing (Win/macOS)",
        "chk_tray": "Show icon in system tray",
        "chk_min_to_tray": "Close button (×) minimizes to tray instead of quitting",
        "lbl_hk_solve": "Shortcut — Analyze now:",
        "lbl_hk_auto": "Shortcut — Auto ON/OFF:",
        "lbl_hk_collapse": "Shortcut — Collapse/Expand:",

        "btn_diag_refresh": "Refresh Diagnostics",
        "btn_diag_copy": "Copy Report to Clipboard",
        "diag_empty_logs": "(no entries in log buffer)",
        "diag_logs_header": "--- LOGS ---",

        # AI Controller / Providers / Capture
        "ai_no_text_in_frame": "No readable text in frame (Text-only mode — no API request sent).",
        "ai_no_answer": "No answer.",
        "ai_unknown_provider": "Unknown AI provider: {provider}",
        "ai_internal_error": "Internal AI error: {detail}",
        "ai_text_prompt_prefix": "Recognized text from screen:",
        "ai_missing_gemini_key": "Missing GEMINI_API_KEY. Click ⚙ Settings or configure a .env file.",
        "ai_missing_openai_key": "Missing OPENAI_API_KEY. Enter key in ⚙ Settings or .env file.",
        "ai_missing_anthropic_key": "Missing ANTHROPIC_API_KEY. Enter key in ⚙ Settings or .env file.",
        "ai_auth_error": "{provider} authorization error ({code}){detail}. Check API key in ⚙ Settings.",
        "ai_not_found": "{provider} model or endpoint not found (404){detail}.",
        "ai_rate_limit": "{provider} rate limit exceeded (429){detail}.",
        "ai_server_unavailable": "{provider} server temporarily unavailable ({code}){detail}.",
        "ai_http_error": "HTTP {code} error from {provider}{detail}.",
        "ai_network_error": "Network error or timeout waiting for {provider} response.",
        "gemini_auth_error": "Invalid GEMINI_API_KEY or insufficient permissions (check ⚙ Settings).",
        "gemini_not_found": "Selected Gemini model not found (check model name in ⚙ Settings).",
        "gemini_rate_limit": "Gemini API rate limit exceeded (429).",
        "gemini_timeout": "Timeout or Gemini server temporarily overloaded.",
        "gemini_network": "Network connection error with Gemini API.",
        "gemini_generic": "Gemini API error: {detail}",
    },
    "pl": {
        # Tray & App
        "tray_tooltip": "ScreenLens — inteligentna ramka wizyjna AI",
        "tray_show_hide": "Pokaż / Ukryj ramkę",
        "tray_analyze": "Analizuj teraz",
        "tray_toggle_auto": "Przełącz Auto ON/OFF",
        "tray_settings": "Ustawienia i Diagnostyka...",
        "tray_quit": "Zakończ ScreenLens",

        # Overlay Top Bar & Status
        "status_auto_active": "● Auto: aktywne",
        "status_auto_paused": "⏸ Auto: wstrzymane",
        "status_detecting": "● Wykryto zmianę...",
        "status_analyzing": "● Analizuję...",
        "status_analyzing_mode": "● Analizuję ({mode})...",
        "status_followup": "● Doprecyzowuję...",
        "status_capture_error": "⚠ Błąd przechwytywania",
        "status_config_error": "⚠ Błąd konfiguracji",
        "status_api_error": "⚠ Błąd API",
        "status_retry": "⏳ Ponowienie ({attempt}) za {seconds}s...",
        "mode_btn": "Tryb: {label} ▾",
        "mode_tooltip": "Wybierz tryb analizy (preset promptu)",
        "auto_btn_on": "Auto: ON",
        "auto_btn_off": "Auto: OFF",
        "tip_analyze": "Analizuj teraz",
        "tip_toggle_auto": "Przełącz auto-detekcję",
        "tip_collapse": "Zwiń / Rozwiń ramkę",
        "tip_settings": "Ustawienia i Diagnostyka",
        "tip_close": "Zamknij aplikację",
        "tip_splitter": "Przeciągnij w pionie, aby zmienić wysokość panelu odpowiedzi",

        # Answer Header
        "tip_prev_history": "Poprzednia odpowiedź z historii",
        "tip_next_history": "Następna odpowiedź z historii",
        "btn_followup": "✎ Doprecyzuj",
        "tip_followup": "Zadaj pytanie uzupełniające do bieżącego zrzutu",
        "btn_copy": "⎘ Kopiuj",
        "btn_copied": "✓ Skopiowano",
        "tip_copy": "Kopiuj odpowiedź do schowka",

        # Welcome & Hints
        "hint_missing_key": (
            "Brak skonfigurowanego klucza API. Kliknij **⚙** na górnym pasku "
            "lub utwórz plik `.env`, aby rozpocząć."
        ),
        "hint_system_info": (
            "**Informacja systemowa:** {warn}\n\n"
            "Ustaw ramkę nad pytaniem lub kliknij **↻**, aby przeanalizować obszar."
        ),
        "hint_ready": "Ustaw i rozciągnij ramkę nad pytaniem — wykrywanie zmian działa automatycznie.",
        "err_capture_prefix": "**Błąd przechwytywania:** {warn}",
        "err_prefix": "**Błąd:** {message}",

        # Diagnostics
        "diag_no_warnings": "brak ostrzeżeń",
        "diag_ocr_ok": "RapidOCR dostępny",
        "diag_ocr_missing": "brak RapidOCR (tylko Vision)",
        "diag_memory_only": "tylko bufor w pamięci",
        "diag_line_platform": "Platforma: {val}",
        "diag_line_backend": "Backend przechwytywania: {name} ({warn})",
        "diag_line_flags": "Flagi natywne okna: {val}",
        "diag_line_hotkeys": "Skróty klawiszowe: {val}",
        "diag_line_model": "Aktywny model AI: {provider} / {model}",
        "diag_line_routing": "Routing / OCR: {routing} ({ocr})",
        "diag_line_log": "Plik logów: {path}",
        "diag_waiting_show": "oczekuje na showEvent",

        # Follow-up popup
        "followup_placeholder": "Doprecyzuj (np. 'wyjaśnij krócej', 'podaj sam wynik') — Enter = wyślij, Esc = zamknij",
        "followup_send": "Wyślij ↵",

        # Settings dialog
        "settings_title": "ScreenLens — Ustawienia i Diagnostyka",
        "tab_ai": "AI i Modele",
        "tab_detection": "Prompty i Detekcja",
        "tab_ui": "Wygląd i Skróty",
        "tab_diagnostics": "Diagnostyka",
        "btn_cancel": "Anuluj",
        "btn_save": "Zapisz ustawienia",
        "btn_show": "Pokaż",
        "btn_hide": "Ukryj",

        "lbl_provider": "Aktywny dostawca AI:",
        "ph_gemini_key": "Wklej GEMINI_API_KEY...",
        "lbl_gemini_key": "Klucz Gemini API:",
        "ph_gemini_model": "np. gemini-3.8-flash",
        "lbl_gemini_model": "Model Gemini:",
        "ph_openai_key": "Wklej OPENAI_API_KEY (opcjonalny dla localhost)...",
        "lbl_openai_key": "Klucz OpenAI API:",
        "ph_openai_url": "https://api.openai.com/v1 lub http://localhost:11434/v1",
        "lbl_openai_url": "OpenAI Base URL:",
        "ph_openai_model": "np. gpt-4o-mini",
        "lbl_openai_model": "Model OpenAI:",
        "ph_anthropic_key": "Wklej ANTHROPIC_API_KEY...",
        "lbl_anthropic_key": "Klucz Anthropic API:",
        "ph_anthropic_model": "np. claude-3-7-sonnet-latest",
        "lbl_anthropic_model": "Model Anthropic:",
        "chk_streaming": "Włącz streaming odpowiedzi na żywo",
        "lbl_timeout": "Timeout zapytania HTTP:",
        "lbl_retries": "Liczba ponowień przy 429/503:",
        "lbl_routing": "Oszczędzanie tokenów (OCR):",
        "lbl_ocr_conf": "Min. pewność lokalnego OCR:",
        "ocr_status_ok": "Silnik RapidOCR: zainstalowany (gotowy)",
        "ocr_status_missing": "Silnik RapidOCR: brak pakietu (pip install rapidocr onnxruntime) — tryb hybrydowy użyje Vision",

        "lbl_preset": "Tryb odpowiedzi (preset):",
        "ph_custom_prompt": "Treść używana, gdy wybrano 'Własny prompt'...",
        "lbl_custom_prompt": "Własny prompt:",
        "lbl_poll": "Częstotliwość sprawdzania:",
        "lbl_debounce": "Czas stabilizacji obrazu (debounce):",
        "lbl_cooldown": "Minimalny odstęp między auto-zapytaniami:",
        "lbl_max_dim": "Maksymalny wymiar obrazu PNG:",
        "chk_ignore_blink": "Automatycznie maskuj migające zegary / kursory w kadrze",
        "chk_solve_startup": "Analizuj automatycznie od razu po uruchomieniu programu",

        "lbl_language": "Język / Language:",
        "lbl_font": "Rozmiar czcionki odpowiedzi:",
        "lbl_panel_h": "Wysokość panelu odpowiedzi:",
        "lbl_opacity": "Przezroczystość okna (0.35–1.0):",
        "chk_stealth": "Ukryj nakładkę przed nagrywaniem/udostępnianiem ekranu (Win/macOS)",
        "chk_tray": "Pokaż ikonę w zasobniku systemowym (System Tray)",
        "chk_min_to_tray": "Przycisk zamknięcia (×) ukrywa do zasobnika zamiast kończyć program",
        "lbl_hk_solve": "Skrót — Analizuj teraz:",
        "lbl_hk_auto": "Skrót — Auto ON/OFF:",
        "lbl_hk_collapse": "Skrót — Zwiń/Rozwiń ramkę:",

        "btn_diag_refresh": "Odśwież diagnostykę",
        "btn_diag_copy": "Kopiuj raport do schowka",
        "diag_empty_logs": "(brak wpisów w buforze logów)",
        "diag_logs_header": "--- LOGI ---",

        # AI Controller / Providers / Capture
        "ai_no_text_in_frame": "Brak czytelnego tekstu w ramce (tryb Tylko tekst — nie wysłano zapytania do API).",
        "ai_no_answer": "Brak odpowiedzi.",
        "ai_unknown_provider": "Nieznany dostawca AI: {provider}",
        "ai_internal_error": "Błąd wewnętrzny AI: {detail}",
        "ai_text_prompt_prefix": "Rozpoznany tekst z ekranu:",
        "ai_missing_gemini_key": "Brak klucza GEMINI_API_KEY. Kliknij ⚙ Ustawienia lub skonfiguruj plik .env.",
        "ai_missing_openai_key": "Brak klucza OPENAI_API_KEY. Uzupełnij klucz w ⚙ Ustawienia lub pliku .env.",
        "ai_missing_anthropic_key": "Brak klucza ANTHROPIC_API_KEY. Uzupełnij klucz w ⚙ Ustawienia lub pliku .env.",
        "ai_auth_error": "Błąd autoryzacji {provider} ({code}){detail}. Sprawdź klucz API w ⚙ Ustawienia.",
        "ai_not_found": "Nie znaleziono modelu lub endpointu {provider} (404){detail}.",
        "ai_rate_limit": "Limit zapytań {provider} (429){detail}.",
        "ai_server_unavailable": "Serwer {provider} chwilowo niedostępny ({code}){detail}.",
        "ai_http_error": "Błąd HTTP {code} z {provider}{detail}.",
        "ai_network_error": "Błąd sieci lub przekroczony czas oczekiwania na odpowiedź {provider}.",
        "gemini_auth_error": "Nieprawidłowy klucz GEMINI_API_KEY lub brak uprawnień (sprawdź ⚙ Ustawienia).",
        "gemini_not_found": "Nie znaleziono wybranego modelu Gemini (sprawdź nazwę modelu w ⚙ Ustawienia).",
        "gemini_rate_limit": "Przekroczono limit zapytań Gemini API (429).",
        "gemini_timeout": "Przekroczono czas oczekiwania lub serwer Gemini jest chwilowo przeciążony.",
        "gemini_network": "Błąd połączenia sieciowego z Gemini API.",
        "gemini_generic": "Błąd Gemini API: {detail}",
    },
}


def tr(language: str, key: str, **kwargs: object) -> str:
    """Zwraca przetłumaczony komunikat dla wybranego języka ('en' lub 'pl')."""
    lang = resolve_language(language)
    table = _STRINGS.get(lang, _STRINGS["en"])
    template = table.get(key) or _STRINGS["en"].get(key) or key
    if kwargs:
        return template.format(**kwargs)
    return template


def get_language_options(language: str) -> Tuple[Tuple[str, str], ...]:
    return LANGUAGE_OPTIONS.get(resolve_language(language), LANGUAGE_OPTIONS["en"])


def get_providers(language: str) -> Tuple[Tuple[str, str], ...]:
    return PROVIDERS_I18N.get(resolve_language(language), PROVIDERS_I18N["en"])


def get_vision_routing_modes(language: str) -> Tuple[Tuple[str, str], ...]:
    return VISION_ROUTING_MODES_I18N.get(
        resolve_language(language), VISION_ROUTING_MODES_I18N["en"]
    )


def get_prompt_presets(language: str) -> Dict[str, Tuple[str, str]]:
    return PROMPT_PRESETS_I18N.get(resolve_language(language), PROMPT_PRESETS_I18N["en"])
