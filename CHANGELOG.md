# Changelog

All notable changes to **ScreenLens** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.2] - 2026-12-02

### Added
- Full **English & Polish (`EN` / `PL`)** localization across the overlay, Settings & Diagnostics dialog, Follow-Up popup, tray menu, AI error messages, and localized prompt presets, with automatic OS language detection (`auto`), live language switcher, and `--lang {auto,en,pl}` CLI flag.
- Local **RapidOCR** + hybrid text/vision token-saving router (`hybrid`, `text_only`, `always_vision`) with pre-bundled ONNX models inside standalone executables and installers for out-of-the-box offline OCR.
- Native installers & standalone executables built in CI: Windows Inno Setup (`ScreenLens-Setup-x64.exe` + `.zip`), macOS (`ScreenLens-macOS.dmg`), and Linux (`ScreenLens-Linux-x64.deb` + `.tar.gz`), complete with application icons and `--smoke-test` bundle verification.

### Fixed
- Guarded RapidOCR model directory resolution in read-only frozen installations (`Program Files`, `/opt`, `.app`) with automatic fallback to user-writable cache directories.
- Bundled `certifi` CA certificates and SSL context for `urllib`-based OpenAI/Anthropic providers in frozen PyInstaller builds.
- Guarded `logging.StreamHandler(sys.stderr)` when running `--windowed` GUI executables without a console (`sys.stderr is None`).
- Declared all required Qt/XCB/GL/GStreamer runtime dependencies in the Linux `.deb` package and bundled `PyGObject` (`gi`) for out-of-the-box Wayland `ScreenCast` Portal capture.

## [0.2.0] - 2026-12-01

### Added
- Cross-platform modular package architecture (`screenlens/`) with console entry point (`screenlens` and `python -m screenlens`).
- Multi-provider streaming Vision AI support:
  - **Google Gemini** (`google-genai` SDK)
  - **OpenAI & Compatible APIs** (OpenAI, OpenRouter, Groq, local Ollama `/v1`, LM Studio via zero-dependency SSE parser)
  - **Anthropic Claude** (Claude Vision via native HTTP SSE streaming)
- Native **Linux Wayland** screen capture backend via XDG Desktop Portal (`ScreenCast`) + **PipeWire (`GStreamer`)** with isolated worker `GLib.MainContext`, private DBus connection, and persistent `wayland_restore_token`.
- Tile-based `8×6` change detector (`192×108` grayscale fingerprint) with debounce, cooldown, and **blinking-tile suppression** for clocks/animations.
- Multi-turn follow-up popup (`FollowUpPopup`), answer history navigation (`◀` / `▶`), and built-in prompt presets (*Concise*, *Step-by-Step*, *Translate PL ↔ EN*, *OCR*, *Code / Debugging*, *Custom*).
- Tabbed **Settings & Diagnostics** dialog (`QSettings` + `.env` configuration) with rotating disk logs (`RotatingFileHandler`) and one-click diagnostic report copy.
- Native non-activating window flags & optional stealth capture exclusion on Windows (`WDA_EXCLUDEFROMCAPTURE`) and macOS (`NSWindowSharingNone`).
- System tray controller and global/local hotkeys (`Win32 RegisterHotKey`, `pynput`, `QShortcut`).
- Headless unit & PyQt6 (`offscreen`) integration test suite (`tests/`).

### Fixed
- Prevented `xdg-desktop-portal-gnome` crash (`SIGSEGV`) when closing the overlay while a Wayland portal dialog is still open by cancelling pending `Request` objects prior to `Session.Close`.
- Fixed race condition where `wayland_restore_token` received on the portal worker thread could be overwritten on exit or when saving settings.
- Eliminated zombie background process when closing a `Qt.WindowType.Tool` window and prevented long Markdown responses or `<angle_brackets>` from shrinking the capture area or stripping C++/HTML generics.
