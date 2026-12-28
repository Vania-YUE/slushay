# Third-Party Licenses & Data Attributions / 第三方开源组件与数据许可声明

Slushay's own source code is licensed under [PolyForm Noncommercial License 1.0.0](./LICENSE).
The third-party linguistic datasets, bundled fonts, and open-source libraries listed below remain under their own respective licenses.

---

## 1. Linguistic & Dictionary Data (CC BY-SA)

When Slushay distributes pre-compiled offline Russian lexicon indexes (`data/ru_stress_lexicon.db`, `data/ru_gloss_lexicon.db`) in release packages or builds them via `backend/scripts/build_ru_stress_lexicon.py`, the derivative lexical data is governed by the respective Creative Commons ShareAlike licenses below (separate from Slushay's application source code):

- **OpenRussian Dictionary Data** (`Badestrand/russian-dictionary`)
  - **Source**: <https://github.com/Badestrand/russian-dictionary> / <https://en.openrussian.org/>
  - **License**: Creative Commons Attribution-ShareAlike 4.0 International (**CC BY-SA 4.0**) — <https://creativecommons.org/licenses/by-sa/4.0/>
  - **Usage**: Compiled into `ru_stress_lexicon.db` (strict surface-form Russian stress resolution) and `ru_gloss_lexicon.db` (offline Russian-English gloss lookup).

- **OpenCorpora Morphological Dictionary** (bundled via `pymorphy3-dicts-ru`)
  - **Source**: <https://opencorpora.org/>
  - **License**: Creative Commons Attribution-ShareAlike 3.0 Unported (**CC BY-SA 3.0**) — <https://creativecommons.org/licenses/by-sa/3.0/>
  - **Usage**: Offline Russian lemmatization and morphological tagging via `pymorphy3`.

---

## 2. Bundled Web Fonts (SIL OFL 1.1)

All bundled fonts are distributed offline under the **SIL Open Font License 1.1 (OFL-1.1)**; full license texts are included in `frontend/public/fonts/`:

- **Nunito** — Google Fonts (`frontend/public/fonts/Nunito-OFL.txt`)
- **Literata** — Google Fonts (`frontend/public/fonts/Literata-OFL.txt`)
- **Marck Script** — Google Fonts (`frontend/public/fonts/MarckScript-OFL.txt`)
- **Great Vibes** (subset as `Signature.woff2`) — Google Fonts (`frontend/public/fonts/Signature-OFL.txt`)
- **霞鹜 975 圆体 (LXGW 975 Yuan)** (subset as `SlushayUI-*.woff2`) — <https://github.com/lxgw/975Yuan> (`frontend/public/fonts/SlushayUI-OFL.txt`)

---

## 3. Core Open-Source Libraries

### Backend (Python)
- **FastAPI** — MIT License
- **Uvicorn** — BSD 3-Clause License
- **Pydantic** — MIT License
- **HTTPX** — BSD 3-Clause License
- **pymorphy3** — MIT License
- **razdel** — MIT License
- **youtube-transcript-api** — MIT License
- **yt-dlp** — The Unlicense
- **faster-whisper** — MIT License
- **[Whisper base](https://huggingface.co/Systran/faster-whisper-base)** (Windows Full) — MIT, © 2022 OpenAI. See `data/whisper-base/WHISPER-LICENSE.txt`.
- **PyAV (`av`)** — BSD 3-Clause License
- **PyJWT** — MIT License
- **pwdlib** — MIT License
- **boto3** — Apache License 2.0

### Frontend (TypeScript / React)
- **React & React DOM** — MIT License
- **Vite** — MIT License
- **Tailwind CSS** — MIT License
- **Lucide React** — ISC License
- **Capacitor** — MIT License
