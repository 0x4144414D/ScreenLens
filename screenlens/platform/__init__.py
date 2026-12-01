"""Integracja z systemem operacyjnym: środowisko, flagi okna i skróty klawiszowe."""

from screenlens.platform.environment import (
    PlatformInfo,
    detect_platform_info,
    prepare_qt_environment,
)
from screenlens.platform.hotkeys import HotkeyManager
from screenlens.platform.window_flags import (
    apply_platform_window_flags,
    configure_overlay_widget_attributes,
)

__all__ = [
    "HotkeyManager",
    "PlatformInfo",
    "apply_platform_window_flags",
    "configure_overlay_widget_attributes",
    "detect_platform_info",
    "prepare_qt_environment",
]
