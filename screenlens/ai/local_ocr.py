"""Lokalny silnik OCR (RapidOCR) oraz bezsiatkowy klasyfikator 'sam tekst vs obrazek'."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import importlib.util
import logging
import os
from pathlib import Path
import sys
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

logger = logging.getLogger("screenlens.ai.local_ocr")


class ContentRouteDecision(Enum):
    TEXT_ONLY = "text_only"
    HAS_IMAGE = "has_image"
    NO_TEXT = "no_text"


@dataclass(frozen=True)
class OcrLine:
    box: np.ndarray  # kształt (4, 2)
    text: str
    confidence: float


@dataclass(frozen=True)
class LocalAnalysisResult:
    decision: ContentRouteDecision
    extracted_text: str
    mean_confidence: float
    non_text_ratio: float
    max_cluster_blocks: int
    reason: str


def is_rapidocr_available() -> bool:
    """Sprawdza bez ładowania wag, czy pakiet `rapidocr` lub `rapidocr_onnxruntime` jest dostępny."""
    return (
        importlib.util.find_spec("rapidocr") is not None
        or importlib.util.find_spec("rapidocr_onnxruntime") is not None
    )


def _user_ocr_cache_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "ScreenLens" / "rapidocr_models"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ScreenLens" / "rapidocr_models"
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    cache_base = Path(xdg_cache) if xdg_cache else (Path.home() / ".cache")
    return cache_base / "screenlens" / "rapidocr_models"


def _resolve_model_root_dir() -> Optional[Path]:
    """Chroni zamrożone paczki (read-only) przed próbą zapisu wag do Program Files / /opt."""
    try:
        import rapidocr  # type: ignore

        pkg_models = Path(rapidocr.__file__).resolve().parent / "models"
        if pkg_models.is_dir() and any(pkg_models.glob("*.onnx")):
            return None
        if getattr(sys, "frozen", False) or not os.access(pkg_models.parent, os.W_OK):
            cache_dir = _user_ocr_cache_dir()
            cache_dir.mkdir(parents=True, exist_ok=True)
            return cache_dir
    except Exception:
        pass
    return None


def _order_ocr_lines(lines: Sequence[OcrLine]) -> str:
    """Układa rozpoznane fragmenty tekstu od góry do dołu i od lewej do prawej."""
    if not lines:
        return ""

    entries: List[Tuple[float, float, float, str]] = []
    for line in lines:
        txt = line.text.strip()
        if not txt:
            continue
        pts = np.asarray(line.box, dtype=np.float32).reshape(-1, 2)
        y_min = float(pts[:, 1].min())
        y_max = float(pts[:, 1].max())
        x_min = float(pts[:, 0].min())
        y_center = 0.5 * (y_min + y_max)
        height = max(8.0, y_max - y_min)
        entries.append((y_center, x_min, height, txt))

    if not entries:
        return ""

    entries.sort(key=lambda item: (item[0], item[1]))

    rows: List[List[Tuple[float, float, float, str]]] = []
    for item in entries:
        if not rows:
            rows.append([item])
            continue
        anchor_y = sum(x[0] for x in rows[-1]) / len(rows[-1])
        anchor_h = sum(x[2] for x in rows[-1]) / len(rows[-1])
        if abs(item[0] - anchor_y) <= anchor_h * 0.55:
            rows[-1].append(item)
        else:
            rows.append([item])

    output_lines: List[str] = []
    for row in rows:
        row.sort(key=lambda item: item[1])
        output_lines.append(" ".join(item[3] for item in row))
    return "\n".join(output_lines)


def _estimate_background_color(img_rgb: np.ndarray, text_mask: np.ndarray) -> np.ndarray:
    """Wyznacza dominujący kolor tła poza wykrytymi ramkami tekstu (kwantyzacja 12-bit)."""
    outside = img_rgb[~text_mask]
    if outside.shape[0] < 16:
        outside = img_rgb.reshape(-1, 3)

    q = (outside >> 4).astype(np.int32)
    keys = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    dom_key = int(np.bincount(keys).argmax())
    dom_pixels = outside[keys == dom_key]
    return np.median(dom_pixels, axis=0)


def inspect_non_text_regions(
    img: Image.Image,
    boxes: Sequence[np.ndarray],
    non_text_area_threshold: float = 0.035,
) -> Tuple[bool, float, int]:
    """Sprawdza w `numpy`, czy poza ramkami tekstu pozostały istotne elementy graficzne.

    Zwraca krotkę `(has_graphic, active_block_ratio, max_3x3_cluster_blocks)`.
    """
    rgb_img = img.convert("RGB")
    arr = np.asarray(rgb_img, dtype=np.uint8)
    h, w = arr.shape[:2]
    if h < 16 or w < 16:
        return False, 0.0, 0

    text_mask = np.zeros((h, w), dtype=bool)
    pad = max(4, int(round(min(h, w) * 0.008)))
    for box in boxes:
        pts = np.asarray(box, dtype=np.float32).reshape(-1, 2)
        if pts.size == 0:
            continue
        x1 = max(0, int(np.floor(pts[:, 0].min())) - pad)
        y1 = max(0, int(np.floor(pts[:, 1].min())) - pad)
        x2 = min(w, int(np.ceil(pts[:, 0].max())) + pad)
        y2 = min(h, int(np.ceil(pts[:, 1].max())) + pad)
        if x2 > x1 and y2 > y1:
            text_mask[y1:y2, x1:x2] = True

    bg_color = _estimate_background_color(arr, text_mask)
    diff = np.max(np.abs(arr.astype(np.int16) - bg_color.astype(np.int16)), axis=2)
    non_bg = (diff > 28) & (~text_mask)

    block = 16
    bh = h // block
    bw = w // block
    if bh == 0 or bw == 0:
        ratio = float(non_bg.mean())
        return ratio >= non_text_area_threshold, ratio, 0

    cropped = non_bg[: bh * block, : bw * block]
    block_density = cropped.reshape(bh, block, bw, block).mean(axis=(1, 3))
    # Cienkie linie/ramki UI (1-2 px) mają gęstość <= 0.125, więc próg 0.25 je odfiltrowuje
    active_blocks = (block_density > 0.25).astype(np.int32)
    active_ratio = float(active_blocks.mean())

    max_cluster = int(active_blocks.sum()) if (bh < 3 or bw < 3) else 0
    if bh >= 3 and bw >= 3:
        win_sum = (
            active_blocks[0 : bh - 2, 0 : bw - 2]
            + active_blocks[0 : bh - 2, 1 : bw - 1]
            + active_blocks[0 : bh - 2, 2:bw]
            + active_blocks[1 : bh - 1, 0 : bw - 2]
            + active_blocks[1 : bh - 1, 1 : bw - 1]
            + active_blocks[1 : bh - 1, 2:bw]
            + active_blocks[2:bh, 0 : bw - 2]
            + active_blocks[2:bh, 1 : bw - 1]
            + active_blocks[2:bh, 2:bw]
        )
        max_cluster = int(win_sum.max())

    # Spójny klaster >= 5 bloków w oknie 3x3 (~48x48 px) lub duży udział aktywnych bloków
    has_graphic = (max_cluster >= 5) or (active_ratio >= non_text_area_threshold)
    return has_graphic, active_ratio, max_cluster


class LocalOcrEngine:
    """Leniwie inicjalizowany, wielowątkowo bezpieczny wrapper na RapidOCR."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine: Any = None
        self._candidate_configs: List[Tuple[str, Any]] = []
        self._candidate_index: int = 0
        self._init_error: Optional[str] = None
        self._backend_label: str = "niezainicjalizowany"

    def _build_candidates(self) -> List[Tuple[str, Any]]:
        candidates: List[Tuple[str, Any]] = []
        try:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR  # type: ignore

            model_root = _resolve_model_root_dir()
            base_params: Dict[str, Any] = (
                {"Global.model_root_dir": str(model_root)} if model_root is not None else {}
            )

            # 1. PP-OCRv6 z dedykowanym językiem polskim (świetne ą, ć, ę, ł, ń, ó, ś, ź, ż + EN)
            pl_params = {**base_params, "Rec.lang_type": "pl"}
            candidates.append(("rapidocr (pl)", lambda p=pl_params: RapidOCR(params=p)))
            # 2. Fallback dla starszych wersji rapidocr (PP-OCRv5 mobile latin)
            latin_params = {
                **base_params,
                "Rec.lang_type": LangRec.LATIN,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
            candidates.append(
                (
                    "rapidocr (latin v5)",
                    lambda p=latin_params: RapidOCR(params=p),
                )
            )
            # 3. Domyślna konfiguracja rapidocr
            candidates.append(
                (
                    "rapidocr (default)",
                    (lambda p=base_params: RapidOCR(params=p)) if base_params else (lambda: RapidOCR()),
                )
            )
            return candidates
        except ImportError:
            pass

        try:
            from rapidocr_onnxruntime import RapidOCR as RapidOcrOnnx  # type: ignore

            candidates.append(("rapidocr_onnxruntime", lambda: RapidOcrOnnx()))
            return candidates
        except ImportError as exc:
            raise RuntimeError(
                "Brak zainstalowanego pakietu RapidOCR (zainstaluj: pip install rapidocr onnxruntime)."
            ) from exc

    def _ensure_engine(self) -> Any:
        with self._lock:
            if self._engine is not None:
                return self._engine
            if self._init_error is not None:
                raise RuntimeError(self._init_error)

            if not self._candidate_configs:
                try:
                    self._candidate_configs = self._build_candidates()
                except Exception as exc:
                    self._init_error = str(exc)
                    raise RuntimeError(self._init_error) from exc

            last_exc: Optional[Exception] = None
            while self._candidate_index < len(self._candidate_configs):
                label, factory = self._candidate_configs[self._candidate_index]
                try:
                    self._engine = factory()
                    self._backend_label = label
                    return self._engine
                except Exception as exc:
                    logger.debug("Konfiguracja OCR '%s' nie powiodła się przy starcie: %s", label, exc)
                    last_exc = exc
                    self._candidate_index += 1

            self._init_error = f"Błąd inicjalizacji RapidOCR: {last_exc}"
            raise RuntimeError(self._init_error) from last_exc

    def _advance_candidate_engine(self, failed_exc: Exception) -> bool:
        """Przełącza na kolejną konfigurację RapidOCR po leniwym błędzie wywołania (np. zły lang_type)."""
        with self._lock:
            logger.debug(
                "Leniwe wywołanie OCR '%s' nie powiodło się (%s) — próbuję kolejnej konfiguracji.",
                self._backend_label,
                failed_exc,
            )
            self._engine = None
            self._candidate_index += 1
            return self._candidate_index < len(self._candidate_configs)

    @staticmethod
    def _parse_raw_output(raw_out: Any) -> List[OcrLine]:
        lines: List[OcrLine] = []
        if raw_out is None:
            return lines

        # Format `rapidocr` >= 2.x/3.x (obiekt z .boxes, .txts, .scores)
        if hasattr(raw_out, "boxes") and hasattr(raw_out, "txts"):
            boxes = getattr(raw_out, "boxes", None)
            txts = getattr(raw_out, "txts", None)
            scores = getattr(raw_out, "scores", None)
            if boxes is None or txts is None:
                return lines
            score_seq = scores if scores is not None else [1.0] * len(txts)
            for box, txt, sc in zip(boxes, txts, score_seq):
                if txt and str(txt).strip():
                    lines.append(
                        OcrLine(
                            box=np.asarray(box, dtype=np.float32),
                            text=str(txt),
                            confidence=float(sc),
                        )
                    )
            return lines

        # Format `rapidocr_onnxruntime` -> (lista_elementów, elapse) lub sama lista
        items = raw_out[0] if isinstance(raw_out, tuple) and len(raw_out) >= 1 else raw_out
        if not items:
            return lines
        for item in items:
            if not isinstance(item, (list, tuple)) or len(item) < 3:
                continue
            box, txt, sc = item[0], item[1], item[2]
            if txt and str(txt).strip():
                lines.append(
                    OcrLine(
                        box=np.asarray(box, dtype=np.float32),
                        text=str(txt),
                        confidence=float(sc),
                    )
                )
        return lines

    def recognize(self, img: Image.Image) -> List[OcrLine]:
        arr_rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
        # Konwersja RGB -> BGR dla wewnętrznego potoku OpenCV w RapidOCR
        arr_bgr = arr_rgb[:, :, ::-1]

        while True:
            engine = self._ensure_engine()
            try:
                raw_out = engine(arr_bgr)
                return self._parse_raw_output(raw_out)
            except Exception as exc:
                if self._advance_candidate_engine(exc):
                    continue
                raise

    def analyze_image(
        self,
        img: Image.Image,
        *,
        min_confidence: float = 0.65,
        non_text_area_threshold: float = 0.035,
        min_text_chars: int = 3,
    ) -> LocalAnalysisResult:
        """Rozpoznaje tekst i klasyfikuje, czy kadr zawiera wyłącznie tekst, czy także grafikę."""
        lines = self.recognize(img)
        extracted = _order_ocr_lines(lines)

        if not lines or len(extracted.strip()) < min_text_chars:
            return LocalAnalysisResult(
                decision=ContentRouteDecision.NO_TEXT,
                extracted_text="",
                mean_confidence=0.0,
                non_text_ratio=0.0,
                max_cluster_blocks=0,
                reason="Brak czytelnego tekstu w ramce",
            )

        mean_conf = sum(l.confidence for l in lines) / len(lines)
        boxes = [l.box for l in lines]
        has_graphic, ratio, cluster = inspect_non_text_regions(
            img,
            boxes,
            non_text_area_threshold=non_text_area_threshold,
        )

        if mean_conf < min_confidence:
            return LocalAnalysisResult(
                decision=ContentRouteDecision.HAS_IMAGE,
                extracted_text=extracted,
                mean_confidence=mean_conf,
                non_text_ratio=ratio,
                max_cluster_blocks=cluster,
                reason=f"Niska pewność OCR ({mean_conf:.2f} < {min_confidence:.2f})",
            )

        if has_graphic:
            return LocalAnalysisResult(
                decision=ContentRouteDecision.HAS_IMAGE,
                extracted_text=extracted,
                mean_confidence=mean_conf,
                non_text_ratio=ratio,
                max_cluster_blocks=cluster,
                reason=f"Wykryto elementy graficzne poza tekstem (ratio={ratio:.3f}, cluster={cluster})",
            )

        return LocalAnalysisResult(
            decision=ContentRouteDecision.TEXT_ONLY,
            extracted_text=extracted,
            mean_confidence=mean_conf,
            non_text_ratio=ratio,
            max_cluster_blocks=cluster,
            reason=f"Czysty tekst (conf={mean_conf:.2f}, non_text={ratio:.3f})",
        )
