"""Testy kafelkowego detektora zmian, tłumienia migających zegarów i cooldownu."""

from __future__ import annotations

import unittest

from PIL import Image, ImageDraw

from screenlens.capture.detector import ChangeDetector, DetectorSettings, PollDecision


def _make_canvas(text_main: str = "", timer_text: str = "") -> Image.Image:
    img = Image.new("RGB", (640, 360), color=(250, 250, 252))
    draw = ImageDraw.Draw(img)
    if text_main:
        draw.text((160, 145), text_main, fill=(15, 18, 24), font_size=16)
    if timer_text:
        # Narysuj zegar w prawym górnym narożniku (wyłącznie kafelek [0, 7])
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(timer_text)) % 200
        draw.rectangle([580, 8, 634, 44], fill=(seed, (seed * 3) % 200, 20))
    return img


class TestChangeDetector(unittest.TestCase):
    def test_no_unwanted_solve_on_startup(self) -> None:
        det = ChangeDetector(DetectorSettings(solve_on_startup=False, debounce_seconds=0.5))
        fp = det.compute_fingerprint(_make_canvas("Pytanie 1"))
        self.assertEqual(det.poll(fp, now=10.0), PollDecision.NONE)
        self.assertEqual(det.poll(fp, now=11.0), PollDecision.NONE)

    def test_geometry_change_arms_auto_solve(self) -> None:
        det = ChangeDetector(
            DetectorSettings(solve_on_startup=False, debounce_seconds=0.6, cooldown_seconds=1.0)
        )
        fp = det.compute_fingerprint(_make_canvas("Pytanie A"))
        det.poll(fp, now=0.0)

        det.reset_after_geometry_change()
        self.assertEqual(det.poll(fp, now=2.0), PollDecision.DETECTING)
        self.assertEqual(det.poll(fp, now=2.3), PollDecision.NONE)
        self.assertEqual(det.poll(fp, now=2.7), PollDecision.TRIGGER_SOLVE)

    def test_detects_small_localized_change_on_white_background(self) -> None:
        det = ChangeDetector(DetectorSettings(debounce_seconds=0.5, cooldown_seconds=1.0))
        fp1 = det.compute_fingerprint(_make_canvas("2+2=?"))
        fp2 = det.compute_fingerprint(_make_canvas("9*8=?"))

        det.poll(fp1, now=0.0)
        det.mark_solved(fp1)

        # Mimo że >98% tła pozostaje białe, zmiana w pojedynczym kafelku jest wykrywana
        self.assertEqual(det.poll(fp2, now=5.0), PollDecision.DETECTING)
        self.assertEqual(det.poll(fp2, now=5.6), PollDecision.TRIGGER_SOLVE)

    def test_suppresses_continuously_ticking_timer_tile(self) -> None:
        det = ChangeDetector(
            DetectorSettings(
                debounce_seconds=0.6,
                cooldown_seconds=0.5,
                ignore_blinking_tiles=True,
            )
        )
        t = 0.0
        fp0 = det.compute_fingerprint(_make_canvas("Stałe pytanie", timer_text="00:59"))
        det.poll(fp0, now=t)
        det.mark_solved(fp0)

        # Zegar w rogu zmienia się w każdej kolejnej próbce — po 3 zmianach kafelek zostaje zamaskowany
        decisions = []
        for sec in range(58, 50, -1):
            t += 0.4
            fp_tick = det.compute_fingerprint(
                _make_canvas("Stałe pytanie", timer_text=f"00:{sec:02d}")
            )
            decisions.append(det.poll(fp_tick, now=t))

        # Ostatnie tyknięcia nie mogą wywoływać DETECTING ani nieskończonych TRIGGER_SOLVE
        self.assertEqual(decisions[-1], PollDecision.NONE)
        self.assertEqual(decisions[-2], PollDecision.NONE)

    def test_cooldown_prevents_back_to_back_triggers(self) -> None:
        det = ChangeDetector(DetectorSettings(debounce_seconds=0.4, cooldown_seconds=3.0))
        fp1 = det.compute_fingerprint(_make_canvas("Zadanie 1"))
        fp2 = det.compute_fingerprint(_make_canvas("Zadanie 222"))
        fp3 = det.compute_fingerprint(_make_canvas("Zadanie 33333"))

        det.poll(fp1, now=0.0)
        self.assertEqual(det.poll(fp2, now=4.0), PollDecision.DETECTING)
        self.assertEqual(det.poll(fp2, now=4.5), PollDecision.TRIGGER_SOLVE)
        det.mark_solved(fp2)

        # Nowa zmiana po 0.5s (przed upływem 3.0s cooldownu) musi poczekać
        self.assertEqual(det.poll(fp3, now=5.0), PollDecision.DETECTING)
        self.assertEqual(det.poll(fp3, now=5.6), PollDecision.NONE)  # cooldown aktywny!
        self.assertEqual(det.poll(fp3, now=7.6), PollDecision.TRIGGER_SOLVE)  # po 3.0s od 4.5s


if __name__ == "__main__":
    unittest.main()
