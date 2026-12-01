# ScreenLens

> 🇬🇧 [English version](README.md) | 🇵🇱 **Polski**

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52?logo=qt&logoColor=white)
![Platformy](https://img.shields.io/badge/platforma-Windows%20%7C%20macOS%20%7C%20Linux%20(X11%20%26%20Wayland)-informational)
![Licencja](https://img.shields.io/badge/licencja-MIT-blue)

**ScreenLens** to wieloplatformowa, półprzezroczysta ramka wizyjna AI działająca zawsze na wierzchu ekranu (*always-on-top*). Przesuń i rozciągnij ramkę nad dowolny fragment ekranu — slajd z wykładu, dokumentację, komunikat błędu w kodzie, test czy tekst w obcym języku — a aplikacja wykryje zmianę treści i strumieniuje odpowiedź w formacie Markdown w czasie rzeczywistym.

<!-- Wskazówka: Nagraj 10–15s GIF pokazujący przesunięcie ramki i odpowiedź AI, zapisz jako docs/demo.gif i odkomentuj poniżej: -->
<!-- ![ScreenLens Demo](docs/demo.gif) -->

---

## Najważniejsze funkcje

- **Przezroczysty środek typu *Click-Through*** — swobodnie klikaj, zaznaczaj i przewijaj okna znajdujące się pod obszarem przechwytywania (`setMask` + natywne flagi okien bez kradzieży fokusu klawiatury).
- **Inteligentny kafelkowy detektor zmian (`8×6`)** — lekki odcisk obrazu `192×108` w skali szarości z czasem stabilizacji (*debounce*), *cooldownem* oraz **automatycznym tłumieniem migających kafelków** (ignoruje tykające zegary, kursory i drobne animacje UI, nie marnując tokenów API).
- **Wsparcie wielu dostawców Vision AI ze streamingiem**:
  - **Google Gemini** (oficjalne SDK `google-genai`)
  - **OpenAI i kompatybilne API** (OpenAI, OpenRouter, Groq, lokalna **Ollama `/v1`**, LM Studio — lekki parser SSE w czystej bibliotece standardowej)
  - **Anthropic Claude** (Claude Vision ze streamingiem SSE)
- **Dopytywanie (*Follow-Up*) i historia odpowiedzi** — zadawaj pytania uzupełniające do bieżącego zrzutu (**✎ Doprecyzuj**) i przeglądaj wcześniejsze analizy (**◀** / **▶**).
- **Gotowe tryby promptów** — szybkie przełączanie na górnym pasku między trybami: *Zwięzła odpowiedź*, *Krok po kroku*, *Przetłumacz (PL ↔ EN)*, *OCR (przepisz tekst i wzory)*, *Kod / Debugowanie* oraz *Własny prompt*.
- **Natywna integracja z systemem i tryb Stealth**:
  - **Windows 10/11:** Win32 `WS_EX_NOACTIVATE`, globalne `RegisterHotKey` oraz `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` ukrywające ramkę przed zrzutami ekranu.
  - **macOS:** Cocoa `NSPanel` widoczny na wszystkich biurkach (*Spaces*), poprawne skalowanie Retina HiDPI oraz `NSWindowSharingNone`.
  - **Linux (Wayland i X11):** natywne przechwytywanie strumienia **XDG Desktop Portal `ScreenCast` + PipeWire (`GStreamer`)** na Waylandzie (brak migania ekranu, zapamiętywanie zgody `restore_token`) oraz automatyczny fallback `mss` na X11.

---

## Pobieranie (dla użytkowników bez Pythona)

Gotowe paczki dla systemów **Windows (`.zip` z `ScreenLens.exe`)** oraz **macOS (`ScreenLens.app`)** są budowane automatycznie i publikowane w zakładce [**Releases**](../../releases):

1. Pobierz archiwum dla swojego systemu z najnowszego wydania i rozpakuj je.
2. Uruchom `ScreenLens` *(na macOS przy pierwszym uruchomieniu niepodpisanej aplikacji: kliknij prawym przyciskiem → Otwórz lub wykonaj `xattr -cr ScreenLens.app`)*.
3. Kliknij ikonę **⚙** na górnym pasku ramki, wklej klucz API wybranego dostawcy (lub wskaż lokalną Ollamę) i kliknij **Zapisz ustawienia**.

---

## Instalacja ze źródeł (Python 3.10+)

### Wymagania dodatkowe dla Linux Wayland
Na sesjach Wayland do obsługi portalu PipeWire wymagane są systemowe wiązania `PyGObject` oraz wtyczka `GStreamer`:

```bash
# Ubuntu / Debian
sudo apt install python3-gi python3-gi-cairo gir1.2-gst-plugins-base-1.0 \
                 gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good
```

### Konfiguracja środowiska wirtualnego

```bash
git clone https://github.com/<twoj-login>/screenlens.git
cd screenlens

# Na Linux Wayland dodaj --system-site-packages, aby pakiet systemowy `gi` był widoczny w venv:
python3 -m venv .venv --system-site-packages
# Na Windows / macOS:
# python -m venv .venv

source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[hotkeys,dev]"
```

---

## Konfiguracja kluczy API

Klucze API nigdy nie są zapisywane w kodzie źródłowym. Możesz ustawić je wygodnie w oknie **⚙ Ustawienia** (zapisywane w systemowym `QSettings`) albo w pliku `.env`:

```bash
cp .env.example .env
```

> **Praca w 100% lokalnie z Ollamą (bez chmury):** wybierz dostawcę *OpenAI / Kompatybilne API*, ustaw `OpenAI Base URL` na `http://localhost:11434/v1`, wpisz dowolny klucz (np. `ollama`) i podaj model wizyjny, np. `llava` lub `qwen2.5vl`.

---

## Uruchamianie i skróty klawiszowe

```bash
screenlens
# lub:
python -m screenlens --debug
```

| Skrót domyślny | Działanie |
| :--- | :--- |
| `F8` | Natychmiastowa analiza bieżącego kadru |
| `F9` | Włączenie / wstrzymanie auto-detekcji zmian (`Auto: ON / OFF`) |
| `F10` | Zwinięcie / rozwinięcie ramki do wąskiego paska górnego |

---

## Testy i diagnostyka

Zestaw testów jednostkowych i integracyjnych UI działa w trybie bezokienkowym (`offscreen`):

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

Logi diagnostyczne zapisywane są automatycznie z rotacją do pliku:
- **Linux:** `~/.local/state/screenlens/screenlens.log`
- **Windows:** `%LOCALAPPDATA%\ScreenLens\logs\screenlens.log`
- **macOS:** `~/Library/Logs/ScreenLens/screenlens.log`

---

## Licencja

Projekt udostępniany na licencji **MIT** — szczegóły w pliku [LICENSE](LICENSE).
