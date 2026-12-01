"""Bazowe klasy przechwytywania ekranu, przeliczanie współrzędnych DPI oraz kodowanie PNG."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import io
import logging
from typing import Dict, List, Optional, Sequence

from PIL import Image
from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QWidget

logger = logging.getLogger("screenlens.capture")


@dataclass(frozen=True)
class CaptureRect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def to_mss_dict(self) -> Dict[str, int]:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


def clamp_rect_to_bounds(
    rect: CaptureRect,
    bounds: CaptureRect,
    min_size: int = 12,
) -> Optional[CaptureRect]:
    """Przycina prostokąt zrzutu do granic wirtualnego pulpitu (zapobiega X11 BadMatch)."""
    left = max(rect.left, bounds.left)
    top = max(rect.top, bounds.top)
    right = min(rect.right, bounds.right)
    bottom = min(rect.bottom, bounds.bottom)

    width = right - left
    height = bottom - top
    if width < min_size or height < min_size:
        return None
    return CaptureRect(left=left, top=top, width=width, height=height)


def compute_platform_capture_rect(
    platform_name: str,
    logical_global_x: int,
    logical_global_y: int,
    logical_width: int,
    logical_height: int,
    dpr: float,
    screen_logical_origin_x: int = 0,
    screen_logical_origin_y: int = 0,
    screen_physical_origin_x: Optional[int] = None,
    screen_physical_origin_y: Optional[int] = None,
    virtual_bounds: Optional[CaptureRect] = None,
    min_size: int = 12,
) -> Optional[CaptureRect]:
    """Przelicza logiczny prostokąt Qt na współrzędne oczekiwane przez backend systemowy.

    - macOS (`darwin`): CoreGraphics `CGRect` oczekuje punktów logicznych (BEZ mnożenia przez `dpr`).
    - Windows / Linux X11: skalowany jest wyłącznie offset wewnątrz danego ekranu względem jego
      fizycznego początku, co eliminuje przesunięcia na konfiguracjach multi-monitor mixed-DPI.
    """
    safe_dpr = float(dpr) if dpr and dpr > 0 else 1.0

    if platform_name == "darwin":
        raw = CaptureRect(
            left=int(round(logical_global_x)),
            top=int(round(logical_global_y)),
            width=max(1, int(round(logical_width))),
            height=max(1, int(round(logical_height))),
        )
    else:
        phys_origin_x = (
            screen_physical_origin_x
            if screen_physical_origin_x is not None
            else int(round(screen_logical_origin_x))
        )
        phys_origin_y = (
            screen_physical_origin_y
            if screen_physical_origin_y is not None
            else int(round(screen_logical_origin_y))
        )
        local_x = logical_global_x - screen_logical_origin_x
        local_y = logical_global_y - screen_logical_origin_y

        raw = CaptureRect(
            left=int(round(phys_origin_x + local_x * safe_dpr)),
            top=int(round(phys_origin_y + local_y * safe_dpr)),
            width=max(1, int(round(logical_width * safe_dpr))),
            height=max(1, int(round(logical_height * safe_dpr))),
        )

    if virtual_bounds is not None:
        return clamp_rect_to_bounds(raw, virtual_bounds, min_size=min_size)

    if raw.width < min_size or raw.height < min_size:
        return None
    return raw


def match_physical_monitor_origin(
    screen_index: int,
    screen_logical_x: int,
    screen_logical_y: int,
    mss_monitors: Sequence[Dict[str, int]],
) -> tuple[int, int]:
    """Dopasowuje fizyczny początek monitora z listy `mss.monitors[1:]`."""
    physical_list: List[Dict[str, int]] = list(mss_monitors[1:]) if len(mss_monitors) > 1 else []
    if not physical_list:
        return screen_logical_x, screen_logical_y

    # Jeśli indeks ekranu Qt odpowiada indeksowi monitora MSS
    if 0 <= screen_index < len(physical_list):
        mon = physical_list[screen_index]
        return int(mon["left"]), int(mon["top"])

    # Fallback: najbliższy początek monitora
    best = min(
        physical_list,
        key=lambda m: abs(int(m["left"]) - screen_logical_x) + abs(int(m["top"]) - screen_logical_y),
    )
    return int(best["left"]), int(best["top"])


def encode_image_to_png_bytes(img: Image.Image, max_dim: int = 1600) -> bytes:
    """Konwertuje obraz do ostrego, bezstratnego PNG z ograniczeniem maksymalnego wymiaru."""
    if img.mode != "RGB":
        img = img.convert("RGB")

    w, h = img.size
    if max_dim > 0 and max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
        img = img.resize(new_size, Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


class CaptureBackend(ABC):
    """Abstrakcyjny interfejs przechwytywania wycinka ekranu."""

    name: str = "base"

    @abstractmethod
    def grab_region(self, widget: QWidget, inner_rect: QRect) -> Optional[Image.Image]:
        """Przechwytuje wewnętrzny obszar ramki i zwraca obiekt PIL.Image (RGB)."""

    def status_warning(self) -> Optional[str]:
        """Zwraca opcjonalne ostrzeżenie diagnostyczne (np. brak uprawnień na macOS/Wayland)."""
        return None

    def close(self) -> None:
        """Zwalnia zasoby systemowe backendu."""
