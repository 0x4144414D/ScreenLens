"""Kafelkowy detektor zmian obrazu z tłumieniem migających zegarów/animacji i cooldownem."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import time
from typing import Optional

import numpy as np
from PIL import Image


class PollDecision(Enum):
    NONE = "none"
    DETECTING = "detecting"
    STABILIZED_NO_OP = "stabilized_no_op"
    TRIGGER_SOLVE = "trigger_solve"


@dataclass
class DetectorSettings:
    debounce_seconds: float = 0.7
    cooldown_seconds: float = 2.5
    pixel_diff_threshold: float = 12.0
    tile_changed_ratio_threshold: float = 0.015
    global_changed_ratio_threshold: float = 0.010
    mean_diff_threshold: float = 0.8
    ignore_blinking_tiles: bool = True
    solve_on_startup: bool = False


class ChangeDetector:
    """Wykrywa istotne zmiany treści na siatce 8x6 kafelków (192x108 px)."""

    FP_WIDTH = 192
    FP_HEIGHT = 108
    GRID_COLS = 8
    GRID_ROWS = 6
    BLINK_STREAK_LIMIT = 3

    def __init__(self, settings: Optional[DetectorSettings] = None) -> None:
        self.settings = settings or DetectorSettings()
        self._last_seen_fp: Optional[np.ndarray] = None
        self._last_solved_fp: Optional[np.ndarray] = None
        self._tile_streaks = np.zeros((self.GRID_ROWS, self.GRID_COLS), dtype=np.int32)
        self._pending_change: bool = False
        self._last_change_time: float = 0.0
        self._last_dispatch_time: float = -1e9
        self._armed_after_move: bool = False

    @classmethod
    def compute_fingerprint(cls, img: Image.Image) -> np.ndarray:
        """Tworzy odcisk 192x108 w skali szarości (float32)."""
        small = img.convert("L").resize(
            (cls.FP_WIDTH, cls.FP_HEIGHT), Image.Resampling.BILINEAR
        )
        return np.asarray(small, dtype=np.float32)

    def reset_after_geometry_change(self) -> None:
        """Wywoływane po przesunięciu lub zmianie rozmiaru ramki przez użytkownika."""
        self._last_seen_fp = None
        self._last_solved_fp = None
        self._tile_streaks.fill(0)
        self._pending_change = False
        self._armed_after_move = True

    def reset_state(self) -> None:
        """Resetuje stan bez wymuszania natychmiastowej analizy."""
        self._last_seen_fp = None
        self._tile_streaks.fill(0)
        self._pending_change = False
        self._armed_after_move = False

    def mark_solved(self, fp: np.ndarray) -> None:
        """Oznacza klatkę jako pomyślnie przeanalizowaną przez AI."""
        self._last_solved_fp = fp

    def mark_manual_trigger(self, fp: np.ndarray, now: Optional[float] = None) -> None:
        """Aktualizuje stan przy ręcznym wywołaniu analizy."""
        ts = time.monotonic() if now is None else now
        self._last_seen_fp = fp
        self._pending_change = False
        self._last_dispatch_time = ts

    def _compute_tile_change_matrix(self, fp1: np.ndarray, fp2: np.ndarray) -> np.ndarray:
        """Zwraca macierz bool (GRID_ROWS, GRID_COLS) wskazującą zmienione kafelki."""
        th = self.FP_HEIGHT // self.GRID_ROWS
        tw = self.FP_WIDTH // self.GRID_COLS
        diff = np.abs(fp1 - fp2)

        tiles = diff.reshape(self.GRID_ROWS, th, self.GRID_COLS, tw)
        tile_mean = tiles.mean(axis=(1, 3))
        tile_changed_ratio = (tiles > self.settings.pixel_diff_threshold).mean(axis=(1, 3))

        local_mean_gate = max(0.45, self.settings.mean_diff_threshold * 0.6)
        return (tile_changed_ratio >= self.settings.tile_changed_ratio_threshold) & (
            tile_mean >= local_mean_gate
        )

    def frames_differ(
        self,
        fp1: Optional[np.ndarray],
        fp2: np.ndarray,
        apply_blink_mask: bool = False,
    ) -> bool:
        """Porównuje dwa odciski z uwzględnieniem lokalnych zmian tekstu i maski migania."""
        if fp1 is None or fp1.shape != fp2.shape:
            return True

        tile_changed = self._compute_tile_change_matrix(fp1, fp2)

        if apply_blink_mask and self.settings.ignore_blinking_tiles:
            blinking_mask = self._tile_streaks >= self.BLINK_STREAK_LIMIT
            effective_tile_changed = tile_changed & (~blinking_mask)
        else:
            blinking_mask = np.zeros_like(tile_changed, dtype=bool)
            effective_tile_changed = tile_changed

        # 1. Wykrycie wyraźnej zmiany lokalnej (np. zmiana jednego równania / słowa w kafelku)
        if bool(np.any(effective_tile_changed)):
            return True

        # 2. Wykrycie rozproszonej zmiany globalnej (z wyłączeniem kafelków migających)
        diff = np.abs(fp1 - fp2)
        if np.any(blinking_mask):
            th = self.FP_HEIGHT // self.GRID_ROWS
            tw = self.FP_WIDTH // self.GRID_COLS
            pixel_mask = np.kron(~blinking_mask, np.ones((th, tw), dtype=bool))
            valid_diffs = diff[pixel_mask]
            if valid_diffs.size == 0:
                return False
        else:
            valid_diffs = diff

        mean_diff = float(np.mean(valid_diffs))
        changed_ratio = float(np.mean(valid_diffs > self.settings.pixel_diff_threshold))
        return (
            mean_diff >= self.settings.mean_diff_threshold
            and changed_ratio >= self.settings.global_changed_ratio_threshold
        )

    def _update_blink_streaks(self, prev_fp: np.ndarray, curr_fp: np.ndarray) -> None:
        tile_changed = self._compute_tile_change_matrix(prev_fp, curr_fp)
        # Jeśli zmieniła się ponad połowa ekranu (np. scroll strony), czyścimy maskę migania
        if float(np.mean(tile_changed)) >= 0.5:
            self._tile_streaks.fill(0)
            return

        self._tile_streaks = np.where(tile_changed, self._tile_streaks + 1, 0)

    def poll(self, fp: np.ndarray, now: Optional[float] = None) -> PollDecision:
        """Przetwarza kolejną klatkę i zwraca decyzję automatu stanów."""
        ts = time.monotonic() if now is None else now

        # Pierwsza klatka po starcie lub po przesunięciu ramki
        if self._last_seen_fp is None:
            self._last_seen_fp = fp
            if self.settings.solve_on_startup or self._armed_after_move:
                self._armed_after_move = False
                self._pending_change = True
                self._last_change_time = ts
                return PollDecision.DETECTING
            self._last_solved_fp = fp
            return PollDecision.NONE

        self._update_blink_streaks(self._last_seen_fp, fp)

        if self.frames_differ(self._last_seen_fp, fp, apply_blink_mask=True):
            self._last_seen_fp = fp
            self._pending_change = True
            self._last_change_time = ts
            return PollDecision.DETECTING

        self._last_seen_fp = fp

        if not self._pending_change:
            return PollDecision.NONE

        if (ts - self._last_change_time) < self.settings.debounce_seconds:
            return PollDecision.NONE

        # Sprawdź minimalny odstęp (cooldown) między automatycznymi wywołaniami API
        if (ts - self._last_dispatch_time) < self.settings.cooldown_seconds:
            return PollDecision.NONE

        self._pending_change = False
        if self.frames_differ(self._last_solved_fp, fp, apply_blink_mask=True):
            self._last_dispatch_time = ts
            return PollDecision.TRIGGER_SOLVE

        return PollDecision.STABILIZED_NO_OP
