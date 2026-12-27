<div align="center">

# Слушай (Slushay)

**Local-first, word-level intensive listening workbench for Russian & Spanish learners**

**English** | **[简体中文](./README.zh-CN.md)**

[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm_Noncommercial_1.0.0-blue.svg)](./LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Docker-informational)](#quick-start)
[![Privacy](https://img.shields.io/badge/Privacy-100%25%20Local--First%20%7C%20Zero%20Telemetry-brightgreen)](#privacy--data)

</div>

<!-- Once public on GitHub, drag & drop your promo video (MP4) or UI screenshots directly into the GitHub README editor to embed them cleanly without bloating the Git repository. -->

---

## Why Slushay?

Slushay (`Слушай`, Russian for *"Listen"*) turns real-world YouTube videos and local audio/video files into an interactive, word-accurate intensive listening studio — running 100% locally on your own machine with zero telemetry.

### Core Features

- **Dual Target Languages (`ru` / `es`)**: Shared workbench built specifically for **Russian** and **Spanish**, with **Simplified Chinese** and **English** study translations.
- **Word-Level Click-to-Seek**: Click any word in the transcript to jump directly to its exact moment in the audio (with customizable pre-roll lead-in), loop a single word or sentence, adjust speed (`0.5x` / `0.75x` / `1.0x` / `1.25x`), and review with drift-free real-time word highlighting.
- **Verified Offline Russian Stress Marks**: Dictionary-verified stress resolution (`U+0301`) compiled from OpenRussian (CC BY-SA 4.0) + `pymorphy3` (OpenCorpora). Strictly distinguishes verified forms from homographs/ambiguous words — never hallucinates stress marks, and keeps copied plain text clean by default.
- **4-Stage Caption & Alignment Pipeline**: Paste any YouTube link (`watch?v=`, `youtu.be/`, `shorts/`, `live/`) to automatically extract human subtitles → auto-caption word timings (`json3`/`srv3`) → `yt-dlp` fallback → local `faster-whisper` CPU INT8 speech recognition, followed by semantic sentence segmentation and word-level timestamp alignment. Also supports importing local `.srt` / `.vtt` subtitles and local media files.
- **Context Dictionary, Phrase Selection & Personal Corpus**: Drag across phrases for contextual translation, save words/phrases with notes, and review them in your local spaced-repetition corpus (`10 min` / `1 day` / `7 days`).
- **5 Study Display Modes**: Original + Chinese + English, Original + Chinese, Original + English, Original only, or Blind Listening (hidden text with per-sentence reveal).
- **100% Local-First & Private**: Your database (`slushay.db`), bookmarks, notes, and optional AI API keys stay strictly on your own device.

---

## Quick Start

### Option 1: Windows Installer (Recommended for Most Users)

Download the installer directly from the [GitHub Releases](https://github.com/Vania-YUE/slushay/releases) page — **no Python or Node.js installation required**:

| Package | Approx. Size | Best For |
| :--- | :--- | :--- |
| **`Slushay-Setup-Full.exe`** | ~150–200 MB | **Recommended for Russian learners.** Includes pre-compiled offline Russian stress & gloss dictionaries plus local Whisper speech recognition dependencies. |
| **`Slushay-Setup-Lite.exe`** | ~50–70 MB | Smaller download. Best for Spanish learners or users who prefer cloud ASR / don't need bundled offline Russian dictionaries. |

1. Download either `Full` or `Lite` from Releases (verify against `SHA256SUMS.txt` if desired).
2. Double-click to install. Your study data is stored safely in `%LOCALAPPDATA%\Slushay`, so future upgrades preserve all your lessons, notes, and settings.
3. Launch **Слушай** from your Desktop or Start Menu — it starts the local server on `http://127.0.0.1:8765` and opens in your browser.

> **About Windows SmartScreen Warning**: Because the community release installer is currently unsigned, Windows Defender SmartScreen may display *"Windows protected your PC"* on first run. Click **"More info" → "Run anyway"** to proceed. Every official installer is built transparently via GitHub Actions from this repository's public source code.

---

### Option 2: Docker (macOS / Linux / Windows / NAS)

Run locally with one command (no reverse proxy or domain required):

```bash
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
docker compose -f docker-compose.local.yml up -d --build
```

Then open **http://127.0.0.1:8765** in your browser. Data persists in `./data/`.

> Want to enable offline Russian stress marks inside Docker? Run once after startup:
> ```bash
> docker compose -f docker-compose.local.yml exec app python scripts/build_ru_stress_lexicon.py
> ```

---

### Option 3: Run from Source (macOS / Linux / Windows Developers)

**Prerequisites**: Python 3.11+ (3.12 recommended), Node.js 20+, and [`uv`](https://docs.astral.sh/uv/).

#### macOS / Linux

```bash
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
chmod +x start.sh
./start.sh
```

#### Windows (PowerShell)

```powershell
git clone https://github.com/Vania-YUE/slushay.git
cd slushay
.\start.ps1 -Open
```

#### Build Offline Russian Stress & Gloss Dictionaries (Optional, for Russian)

```bash
cd backend
uv run python scripts/build_ru_stress_lexicon.py
```

---

## FAQ

<details>
<summary><strong>1. Do I need an AI API key to use Slushay?</strong></summary>

No. Playback, subtitle alignment, word click-to-seek, offline Russian stress marks, local dictionary glosses, and your personal corpus all work without any API key. Configuring an OpenAI-compatible API key in **Settings** enables on-demand sentence translations, contextual word/phrase lookup, and course insights. Your key is stored only in your local SQLite database.

</details>

<details>
<summary><strong>2. Does Slushay collect any user data or analytics?</strong></summary>

No. Slushay has **zero telemetry** and never phones home. All study data stays in your local `slushay.db`. Network requests are only made to external services you explicitly use (e.g., YouTube for video/captions, OpenRussian when compiling the offline dictionary, or your own configured AI translation endpoint).

</details>

<details>
<summary><strong>3. How do I back up or migrate my learning history?</strong></summary>

Click the **`...`** menu in the top-right corner of the app to export a JSON backup, and import it on your new machine (or back up `slushay.db` directly).

</details>

<details>
<summary><strong>4. YouTube captions fail or local ASR is slow?</strong></summary>

- Make sure your network can reach YouTube cleanly (configure a local proxy if needed).
- You can always import `.srt` / `.vtt` subtitles manually or load a local audio/video file directly inside any lesson.
- On the `Full` package, the first local Whisper transcription downloads the model weights (~145 MB for `base`) once and caches them locally.

</details>

---

## Privacy & Data

- **Zero Telemetry**: No analytics SDKs, no crash reporting servers, no account required for local use.
- **Data Ownership**: Everything lives in a standard SQLite file (`slushay.db`) with one-click JSON export/restore.

---

## License & Commercial Use

- **Source Code**: Licensed under the [**PolyForm Noncommercial License 1.0.0**](./LICENSE). Free for personal study, research, hobby use, and non-commercial organizations.
- **Commercial Use**: Any commercial use (selling packaged builds, paid/ad-supported SaaS hosting, commercial training institutions, or commercial product integration) **requires a separate written commercial license**. See [COMMERCIAL_LICENSE.md](./COMMERCIAL_LICENSE.md) or contact **`18311594013@163.com`**.
- **Third-Party Data & Libraries**: Russian dictionary datasets (OpenRussian CC BY-SA 4.0, OpenCorpora CC BY-SA 3.0), bundled SIL OFL 1.1 fonts, and open-source libraries are attributed in [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md).
