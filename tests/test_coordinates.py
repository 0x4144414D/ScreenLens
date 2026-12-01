"""Testy przeliczania współrzędnych (macOS Retina, mixed-DPI, clamping), kodowania PNG i skrótów."""

from __future__ import annotations

import io
import unittest

from PIL import Image

from screenlens.capture.base import (
    CaptureRect,
    clamp_rect_to_bounds,
    compute_platform_capture_rect,
    encode_image_to_png_bytes,
)
from screenlens.platform.hotkeys import _parse_win32_hotkey


class TestCoordinatesAndEncoding(unittest.TestCase):
    def test_macos_retina_does_not_double_scale_coordinates(self) -> None:
        bounds = CaptureRect(left=0, top=0, width=1728, height=1117)
        rect = compute_platform_capture_rect(
            platform_name="darwin",
            logical_global_x=300,
            logical_global_y=200,
            logical_width=500,
            logical_height=320,
            dpr=2.0,
            virtual_bounds=bounds,
        )
        self.assertIsNotNone(rect)
        assert rect is not None
        self.assertEqual((rect.left, rect.top, rect.width, rect.height), (300, 200, 500, 320))

    def test_multi_monitor_mixed_dpi_scales_only_local_offset(self) -> None:
        # Monitor 1: 1920x1080 @ 100%, Monitor 2 po prawej: zaczyna się fizycznie na x=1920 @ 150%
        bounds = CaptureRect(left=0, top=0, width=4800, height=2160)
        rect = compute_platform_capture_rect(
            platform_name="win32",
            logical_global_x=1920 + 100,  # 100 logicznych px w głąb drugiego monitora
            logical_global_y=80,
            logical_width=400,
            logical_height=200,
            dpr=1.5,
            screen_logical_origin_x=1920,
            screen_logical_origin_y=0,
            screen_physical_origin_x=1920,
            screen_physical_origin_y=0,
            virtual_bounds=bounds,
        )
        self.assertIsNotNone(rect)
        assert rect is not None
        # Poprawne left = 1920 + 100 * 1.5 = 2070 (a NIE (1920+100)*1.5 = 3030!)
        self.assertEqual(rect.left, 2070)
        self.assertEqual(rect.top, 120)
        self.assertEqual(rect.width, 600)
        self.assertEqual(rect.height, 300)

    def test_clamping_prevents_out_of_bounds_errors(self) -> None:
        bounds = CaptureRect(left=0, top=0, width=1920, height=1080)
        partially_out = CaptureRect(left=-50, top=980, width=300, height=200)
        clamped = clamp_rect_to_bounds(partially_out, bounds, min_size=12)
        self.assertEqual(clamped, CaptureRect(left=0, top=980, width=250, height=100))

        completely_out = CaptureRect(left=1915, top=0, width=100, height=100)
        self.assertIsNone(clamp_rect_to_bounds(completely_out, bounds, min_size=12))

    def test_png_encoding_and_max_dimension_downscale(self) -> None:
        big = Image.new("RGB", (3200, 1600), color=(255, 255, 255))
        png_bytes = encode_image_to_png_bytes(big, max_dim=1600)
        self.assertTrue(png_bytes.startswith(b"\x89PNG"))

        decoded = Image.open(io.BytesIO(png_bytes))
        self.assertEqual(decoded.format, "PNG")
        self.assertEqual(decoded.size, (1600, 800))

    def test_win32_hotkey_parser(self) -> None:
        parsed_f8 = _parse_win32_hotkey("F8")
        self.assertIsNotNone(parsed_f8)
        assert parsed_f8 is not None
        self.assertEqual(parsed_f8[1], 0x77)  # VK_F8

        parsed_combo = _parse_win32_hotkey("Ctrl+Shift+F10")
        self.assertIsNotNone(parsed_combo)
        assert parsed_combo is not None
        self.assertEqual(parsed_combo[1], 0x79)  # VK_F10
        self.assertTrue(parsed_combo[0] & 0x0002)  # MOD_CONTROL
        self.assertTrue(parsed_combo[0] & 0x0004)  # MOD_SHIFT


if __name__ == "__main__":
    unittest.main()
