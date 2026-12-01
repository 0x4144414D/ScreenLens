"""Konfiguracja aplikacji ScreenLens, presety promptów oraz obsługa .env i QSettings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from PyQt6.QtCore import QSettings

logger = logging.getLogger("screenlens.config")

PROVIDERS: Tuple[Tuple[str, str], ...] = (
    ("gemini", "Google Gemini"),
    ("openai", "OpenAI / Kompatybilne API"),
    ("anthropic", "Anthropic Claude"),
)

VISION_ROUTING_MODES: Tuple[Tuple[str, str], ...] = (
    ("hybrid", "Hybrydowy (lokalny OCR dla tekstu, Vision dla obrazów)"),
    ("text_only", "Tylko tekst (lokalny RapidOCR — min. tokenów)"),
    ("always_vision", "Zawsze obraz (pełny Vision AI)"),
)

PROMPT_PRESETS: Dict[str, Tuple[str, str]] = {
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
}


def parse_dotenv(path: Path) -> Dict[str, str]:
    """Lekki parser pliku .env bez zewnętrznych zależności (nie wykonuje kodu)."""
    result: Dict[str, str] = {}
    if not path.is_file():
        return result

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Nie udało się odczytać pliku .env (%s): %s", path, exc)
        return result

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            quote = val[0]
            val = val[1:-1]
            if quote == '"':
                val = val.replace('\\"', '"').replace("\\n", "\n")
        else:
            # Usuń komentarz inline dla wartości nieujętych w cudzysłów
            hash_idx = val.find(" #")
            if hash_idx != -1:
                val = val[:hash_idx].rstrip()
        result[key] = val
    return result


@dataclass
class AppConfig:
    # Dostawca AI i modele (brak hardkodowanych kluczy API!)
    provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-7-sonnet-latest"

    request_timeout_seconds: float = 30.0
    max_retries: int = 2
    streaming_enabled: bool = True
    vision_routing_mode: str = "hybrid"
    ocr_min_confidence: float = 0.65
    ocr_non_text_area_threshold: float = 0.035

    # Tryby promptów
    prompt_preset: str = "concise"
    custom_prompt: str = "Opisz zwięźle zawartość ramki i odpowiedz na widoczne pytanie."

    # Przechwytywanie i detekcja zmian
    auto_detect: bool = True
    solve_on_startup: bool = False
    poll_interval_ms: int = 400
    debounce_seconds: float = 0.7
    cooldown_seconds: float = 2.5
    pixel_diff_threshold: float = 12.0
    tile_changed_ratio_threshold: float = 0.015
    global_changed_ratio_threshold: float = 0.010
    mean_diff_threshold: float = 0.8
    ignore_blinking_tiles: bool = True
    max_image_dim: int = 1600
    wayland_restore_token: str = ""

    # Wygląd i okno
    window_x: int = 280
    window_y: int = 200
    window_width: int = 640
    window_height: int = 420
    answer_panel_height: int = 120
    font_size_px: int = 13
    window_opacity: float = 0.96
    stealth_mode: bool = True

    # Zasobnik i skróty
    enable_tray: bool = True
    minimize_to_tray_on_close: bool = False
    hotkey_solve: str = "F8"
    hotkey_toggle_auto: str = "F9"
    hotkey_toggle_collapse: str = "F10"
    max_history: int = 30

    def clamp(self) -> None:
        """Pilnuje bezpiecznych zakresów parametrów liczbowych i wyborów."""
        valid_providers = {p[0] for p in PROVIDERS}
        if self.provider not in valid_providers:
            self.provider = "gemini"
        valid_routing = {m[0] for m in VISION_ROUTING_MODES}
        if self.vision_routing_mode not in valid_routing:
            self.vision_routing_mode = "hybrid"
        if self.prompt_preset not in PROMPT_PRESETS:
            self.prompt_preset = "concise"

        self.poll_interval_ms = max(150, min(5000, int(self.poll_interval_ms)))
        self.debounce_seconds = max(0.2, min(10.0, float(self.debounce_seconds)))
        self.cooldown_seconds = max(0.5, min(30.0, float(self.cooldown_seconds)))
        self.pixel_diff_threshold = max(2.0, min(100.0, float(self.pixel_diff_threshold)))
        self.tile_changed_ratio_threshold = max(0.01, min(0.8, float(self.tile_changed_ratio_threshold)))
        self.global_changed_ratio_threshold = max(0.002, min(0.5, float(self.global_changed_ratio_threshold)))
        self.mean_diff_threshold = max(0.2, min(50.0, float(self.mean_diff_threshold)))
        self.max_image_dim = max(480, min(4096, int(self.max_image_dim)))
        self.request_timeout_seconds = max(5.0, min(120.0, float(self.request_timeout_seconds)))
        self.max_retries = max(0, min(5, int(self.max_retries)))
        self.ocr_min_confidence = max(0.30, min(0.95, float(self.ocr_min_confidence)))
        self.ocr_non_text_area_threshold = max(
            0.01, min(0.30, float(self.ocr_non_text_area_threshold))
        )

        self.window_width = max(280, int(self.window_width))
        self.window_height = max(220, int(self.window_height))
        self.answer_panel_height = max(64, min(420, int(self.answer_panel_height)))
        self.font_size_px = max(10, min(26, int(self.font_size_px)))
        self.window_opacity = max(0.35, min(1.0, float(self.window_opacity)))
        self.max_history = max(5, min(100, int(self.max_history)))

    def active_api_key(self) -> str:
        if self.provider == "gemini":
            return self.gemini_api_key.strip()
        if self.provider == "openai":
            return self.openai_api_key.strip()
        if self.provider == "anthropic":
            return self.anthropic_api_key.strip()
        return ""

    def active_model(self) -> str:
        if self.provider == "gemini":
            return self.gemini_model.strip() or "gemini-3.8-flash"
        if self.provider == "openai":
            return self.openai_model.strip() or "gpt-4o-mini"
        if self.provider == "anthropic":
            return self.anthropic_model.strip() or "claude-3-7-sonnet-latest"
        return ""

    def active_provider_label(self) -> str:
        for key, label in PROVIDERS:
            if key == self.provider:
                return label
        return self.provider

    def effective_prompt(self) -> str:
        if self.prompt_preset == "custom":
            return self.custom_prompt.strip() or PROMPT_PRESETS["concise"][1]
        preset = PROMPT_PRESETS.get(self.prompt_preset)
        if preset and preset[1]:
            return preset[1]
        return PROMPT_PRESETS["concise"][1]

    def preset_label(self) -> str:
        preset = PROMPT_PRESETS.get(self.prompt_preset)
        return preset[0] if preset else "Zwięzła odpowiedź"

    def vision_routing_label(self) -> str:
        for key, label in VISION_ROUTING_MODES:
            if key == self.vision_routing_mode:
                return label
        return self.vision_routing_mode


class ConfigManager:
    """Łączy ustawienia z QSettings, pliku .env oraz zmiennych środowiskowych."""

    ENV_MAP = {
        "gemini_api_key": "GEMINI_API_KEY",
        "gemini_model": "GEMINI_MODEL",
        "openai_api_key": "OPENAI_API_KEY",
        "openai_base_url": "OPENAI_BASE_URL",
        "openai_model": "OPENAI_MODEL",
        "anthropic_api_key": "ANTHROPIC_API_KEY",
        "anthropic_model": "ANTHROPIC_MODEL",
    }

    def __init__(
        self,
        settings: Optional[QSettings] = None,
        dotenv_path: Optional[Path] = None,
    ) -> None:
        self._settings = settings or QSettings("ScreenLens", "ScreenLens")
        self._dotenv_path = dotenv_path or (Path.cwd() / ".env")

    def load(self) -> AppConfig:
        cfg = AppConfig()
        dotenv_vals = parse_dotenv(self._dotenv_path)

        for f in fields(AppConfig):
            name = f.name
            default_val = getattr(cfg, name)
            if self._settings.contains(name):
                raw = self._settings.value(name, default_val)
                setattr(cfg, name, self._coerce(raw, default_val))

        # Zmienne środowiskowe / .env uzupełniają puste klucze lub nadpisują zmienne z ENV
        for attr, env_name in self.ENV_MAP.items():
            env_val = os.environ.get(env_name)
            if env_val is not None and env_val.strip():
                setattr(cfg, attr, env_val.strip())
            elif not getattr(cfg, attr) and dotenv_vals.get(env_name, "").strip():
                setattr(cfg, attr, dotenv_vals[env_name].strip())

        cfg.clamp()
        return cfg

    def save(self, cfg: AppConfig) -> None:
        cfg.clamp()
        for key, val in asdict(cfg).items():
            self._settings.setValue(key, val)
        self._settings.sync()

    @staticmethod
    def _coerce(raw: Any, default_val: Any) -> Any:
        if isinstance(default_val, bool):
            if isinstance(raw, bool):
                return raw
            if isinstance(raw, str):
                return raw.strip().lower() in ("1", "true", "yes", "on")
            return bool(raw)
        if isinstance(default_val, int):
            try:
                return int(raw)
            except (TypeError, ValueError):
                return default_val
        if isinstance(default_val, float):
            try:
                return float(raw)
            except (TypeError, ValueError):
                return default_val
        if isinstance(default_val, str):
            return "" if raw is None else str(raw)
        return raw
