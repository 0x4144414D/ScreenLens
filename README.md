# ScreenLens

> 🇬🇧 **English** | 🇵🇱 [Wersja polska](README.pl.md)

![CI](https://github.com/0x4144414D/ScreenLens/actions/workflows/ci.yml/badge.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52?logo=qt&logoColor=white)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux%20(X11%20%26%20Wayland)-informational)
![License](https://img.shields.io/badge/license-MIT-blue)

**ScreenLens** is a cross-platform, always-on-top AI vision overlay frame. Position the transparent, click-through frame over any part of your screen—lecture slides, documentation, code errors, quizzes, or foreign-language text—and get streamed Markdown answers in real time as the underlying content changes.

![ScreenLens Demo](docs/demo.gif)

---

## Highlights

- **Click-Through Transparent Viewport** — Interact normally with windows underneath the capture area (`setMask` + non-activating native window flags so the overlay never steals keyboard focus).
- **Smart Tile-Based Change Detection** — Computes a lightweight `192×108` grayscale fingerprint split into an `8×6` tile grid with debounce, cooldown, and **blinking-tile suppression** (ignores ticking clocks, cursors, and minor UI animations so API tokens aren't wasted).
- **Multi-Provider Streaming Vision AI** — Built-in support for:
  - **Google Gemini** (`google-genai` SDK)
  - **OpenAI & Compatible APIs** (OpenAI, OpenRouter, Groq, local **Ollama `/v1`**, LM Studio — zero extra SDK dependencies via SSE streaming)
  - **Anthropic Claude** (Claude Vision via native HTTP SSE streaming)
- **Follow-Up Chat & Answer History** — Ask contextual follow-up questions about the captured frame and browse previous captures/answers (`◄` / `►`).
- **Bilingual UI (English & Polish)** — Automatic OS language detection with instant switching between English and Polish in **⚙ Settings** (including localized prompt presets).
- **Prompt Presets** — Switch on the fly between *Concise Answer*, *Step-by-Step*, *Translate (EN ↔ PL)*, *OCR (Markdown + Math)*, *Code / Debugging*, or your own *Custom Prompt*.
- **Native Platform Integration & Stealth Mode**:
  - **Windows 10/11:** Win32 `WS_EX_NOACTIVATE`, `RegisterHotKey`, and `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` so the overlay excludes itself from captures.
  - **macOS:** Cocoa `NSPanel` full-screen/all-spaces behavior, Retina HiDPI coordinate scaling, and `NSWindowSharingNone`.
  - **Linux (Wayland & X11):** Native **XDG Desktop Portal `ScreenCast` + PipeWire (`GStreamer`)** capture stream on Wayland (zero screen flicker, persistent `restore_token`), with automatic `mss` fallback on X11.

---

## Architecture

```mermaid
flowchart LR
    subgraph Capture["Capture & Detection"]
        Backend["CaptureBackend\n(Wayland PipeWire / MSS)"]
        Detector["ChangeDetector\n(8x6 Tile Grid + Blink Filter)"]
        Backend --> Detector
    end

    subgraph UI["PyQt6 Overlay (Main Thread)"]
        Overlay["ScreenOverlay\n(Click-Through Viewport + Markdown Panel)"]
        FollowUp["FollowUpPopup & SettingsDialog"]
        Hotkeys["HotkeyManager + System Tray"]
    end

    subgraph AI["Background AI Worker"]
        Controller["AIController\n(Retry, Cancel, History)"]
        Providers["Gemini | OpenAI-Compatible | Anthropic"]
        Controller --> Providers
    end

    Detector -- "PollDecision.TRIGGER_SOLVE" --> Overlay
    Hotkeys --> Overlay
    Overlay -- "VisionRequest" --> Controller
    Controller -- "Streamed Markdown Chunks (Qt Signals)" --> Overlay
    FollowUp <--> Overlay
```

### Project Layout

```text
screenlens/
├── app.py                  # Entry point, CLI args, QApplication, System Tray, SIGINT handling
├── config.py               # Dataclass config, .env parser, QSettings persistence, prompt presets
├── logging_utils.py        # Logging setup & thread-safe ring buffer for Diagnostics panel
├── ai/
│   ├── base.py             # VisionRequest, HistoryEntry, AIProvider interface & error hierarchy
│   ├── controller.py       # Background worker thread, streaming callbacks, retries & cancellation
│   ├── gemini_provider.py  # Google Gemini Vision streaming provider
│   ├── openai_provider.py  # OpenAI / Ollama / OpenRouter Vision SSE provider
│   └── anthropic_provider.py # Anthropic Claude Vision SSE provider
├── capture/
│   ├── base.py             # CaptureBackend ABC & HiDPI logical-to-physical coordinate math
│   ├── detector.py         # 8x6 tile change detector with debounce & blinking-tile suppression
│   ├── mss_backend.py      # Cross-platform MSS capture backend (Windows, macOS, Linux X11)
│   └── wayland_portal.py   # Linux Wayland XDG ScreenCast Portal + PipeWire GStreamer backend
├── platform/
│   ├── environment.py      # OS / Wayland / X11 detection & Qt QPA preparation
│   ├── window_flags.py     # Win32 ctypes, macOS PyObjC NSPanel, and X11 window attributes
│   └── hotkeys.py          # Win32 RegisterHotKey, pynput, and local QShortcut fallbacks
└── ui/
    ├── overlay.py          # Frameless resizable overlay, click-through mask & Markdown viewer
    ├── followup_popup.py   # Multi-turn follow-up question popup
    └── settings_dialog.py  # Tabbed GUI settings & live Diagnostics log viewer
tests/                      # Unit & headless PyQt6 (offscreen) UI test suite
```

---

## Installation

### Option A — Prebuilt Installers & Executables (Windows, macOS & Linux)

Non-technical users can download ready-to-run installers or standalone archives directly from the [**Releases**](../../releases) page (includes pre-bundled local RapidOCR models — works out-of-the-box):
- **Windows:** `ScreenLens-Setup-x64.exe` (installer) or `ScreenLens-Windows-x64.zip` (portable).
- **macOS:** `ScreenLens-macOS.dmg` *(for unsigned builds, right-click → Open or run `xattr -cr /Applications/ScreenLens.app`)*.
- **Linux:** `ScreenLens-Linux-x64.deb` (`sudo apt install ./ScreenLens-Linux-x64.deb`) or `ScreenLens-Linux-x64.tar.gz` (portable).

Launch **ScreenLens**, click **⚙** on the overlay top bar, paste your API key (or point to local Ollama), and click **Save Settings**.

### Option B — From Source (Python 3.10+)

#### Prerequisites
- **Python 3.10+**
- **Linux (Wayland) only:** System packages for PipeWire Portal capture (`PyGObject` + `GStreamer`):
  ```bash
  # Ubuntu / Debian
  sudo apt install python3-gi python3-gi-cairo gir1.2-gst-plugins-base-1.0 \
                   gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good
  ```

### Setup (Virtual Environment)

```bash
git clone https://github.com/0x4144414D/ScreenLens.git
cd ScreenLens

# On Linux Wayland, include --system-site-packages so PyGObject (gi) is visible inside the venv:
python3 -m venv .venv --system-site-packages
# On Windows / macOS:
# python -m venv .venv

source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[ocr,hotkeys,dev]"  # Installs ScreenLens + local RapidOCR + hotkeys + pytest
```

---

## Configuration

ScreenLens never stores API keys in source code. You can configure credentials either via the in-app **⚙ Settings** dialog (persisted in OS `QSettings`) or via a `.env` file:

```bash
cp .env.example .env
```

Edit `.env` and fill in the provider you want to use:

```dotenv
# Google Gemini (default)
GEMINI_API_KEY=your_gemini_key_here
GEMINI_MODEL=gemini-3.8-flash

# OpenAI or any compatible endpoint (OpenRouter, Groq, local Ollama, LM Studio)
OPENAI_API_KEY=your_openai_key_here
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini

# Anthropic Claude
ANTHROPIC_API_KEY=your_anthropic_key_here
ANTHROPIC_MODEL=claude-3-7-sonnet-latest
```

> **Tip — Running 100% locally with Ollama:** Set Provider to *OpenAI / Compatible API*, `OPENAI_BASE_URL=http://localhost:11434/v1`, `OPENAI_API_KEY=ollama`, and `OPENAI_MODEL=llava` (or `qwen2.5vl`).

---

## Usage

```bash
# Run via installed console script:
screenlens

# Or run directly as a Python module:
python -m screenlens

# Override provider/model or enable verbose debug logs for the current session:
screenlens --provider openai --model gpt-4o --debug
```

### CLI Options

| Flag | Description |
| :--- | :--- |
| `--debug` | Enable `DEBUG`-level diagnostic logging |
| `--lang {auto,en,pl}` | Override UI language (`auto`, `en`, `pl`) |
| `--provider {gemini,openai,anthropic}` | Override active AI provider for the current session |
| `--model <MODEL_NAME>` | Override model name for the active provider |
| `--no-tray` | Disable the system tray icon |

### Default Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `F8` | Analyze current frame immediately (*Manual Solve*) |
| `F9` | Toggle automatic change detection (`Auto: ON / OFF`) |
| `F10` | Collapse / expand the overlay into a compact top bar |

*(Shortcuts are customizable in **⚙ Settings**.)*

---

## Running Tests

The test suite runs completely headlessly (no display server or live API keys required):

```bash
# Using standard library unittest (zero extra dependencies):
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v

# Or using pytest:
QT_QPA_PLATFORM=offscreen pytest -v
```

---

## License

Distributed under the **MIT License**. See `LICENSE` for details.
