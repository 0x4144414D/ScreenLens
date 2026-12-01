# Changelog

All notable changes to **ScreenLens** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
