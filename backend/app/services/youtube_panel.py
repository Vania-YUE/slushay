"""Read a public watch page's 'Show transcript' panel in an ephemeral browser."""
from __future__ import annotations

import atexit
import base64
from concurrent.futures import Future
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from app.services.captions import ParsedCue, clean_caption_text
from app.services.study_rows import is_russian_track

_lock = threading.Lock()
_pending: Queue | None = None
_IDLE_SECONDS = 120
_STAMP_STRIP_RE = re.compile(r"[\s\u200b-\u200f\u202a-\u202e\ufeff]+")
_ISO_DUR_RE = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", re.I)
_ES_STOPWORDS = frozenset({
    "que", "de", "la", "el", "en", "los", "las", "por", "para", "con", "una",
    "pero", "como", "más", "mas", "está", "esta", "son", "del", "sus", "muy",
    "también", "tambien", "todo", "todos", "porque", "cuando", "donde", "aquí",
    "estoy", "tiene", "tienen", "hacer", "puede", "pueden", "hola", "gracias",
})
_EN_STOPWORDS = frozenset({
    "the", "and", "that", "with", "this", "for", "are", "was", "were", "you",
    "have", "from", "they", "what", "about", "which", "their", "there", "would",
    "been", "will", "just", "know", "like", "into", "your", "some", "could",
    "really", "because", "think", "going", "right", "well", "very", "people",
})


class PanelInvalid(ValueError):
    """Safe, non-sensitive diagnosis for the local caption trace."""


class PanelNoBrowser(PanelInvalid):
    """No local Chrome, Edge, or Chromium executable was found."""


class PanelProxyError(PanelInvalid):
    """Navigation failed due to a broken or unreachable proxy server."""


class PanelLanguageMismatch(PanelInvalid):
    """Public watch page explicitly showed tracks only in another supported language."""

    def __init__(self, detected_lang: str, message: str = ""):
        self.detected_lang = detected_lang
        super().__init__(message or f"公开页面字幕语种为 {detected_lang}，与当前课程语言不符")


class PanelRestricted(RuntimeError):
    """The public watch page explicitly denied access."""


def _parse_iso_duration_ms(raw: str) -> int:
    m = _ISO_DUR_RE.fullmatch((raw or "").strip())
    if not m:
        return 0
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    s = int(m.group(3) or 0)
    return ((h * 3600) + (mi * 60) + s) * 1000


def _guess_text_language(text: str) -> str:
    """Infer spoken language ('ru', 'es', 'en') from actual text or title."""
    sample = (text or "").strip()
    if not sample:
        return ""
    if is_russian_track(sample):
        return "ru"
    ru_cnt = len(re.findall(r"[А-Яа-яЁё]", sample))
    latin_cnt = len(re.findall(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", sample))
    if ru_cnt >= 6 and ru_cnt > latin_cnt:
        return "ru"
    if latin_cnt < 6 or latin_cnt <= ru_cnt:
        return ""
    es_diacritics = len(re.findall(r"[áéíóúñüÁÉÍÓÚÑÜ¿¡]", sample))
    words = re.findall(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]+", sample.lower())
    es_hits = sum(1 for w in words if w in _ES_STOPWORDS)
    en_hits = sum(1 for w in words if w in _EN_STOPWORDS)
    if es_diacritics >= 2 and es_hits >= en_hits:
        return "es"
    if es_hits >= 3 and es_hits > en_hits * 1.4:
        return "es"
    if en_hits >= 2 and en_hits >= es_hits:
        return "en"
    if es_diacritics >= 1 and es_hits > en_hits:
        return "es"
    return "en"


_RU_HASHTAG_RE = re.compile(r"#(?:russianlanguage|learnrussian|russianpodcast|russian|русскийязык|русский)\b", re.I)
_ES_HASHTAG_RE = re.compile(r"#(?:spanishlanguage|learnspanish|spanishpodcast|spanish|español|espanol)\b", re.I)
_RU_CHANNEL_RE = re.compile(r"\brussian\b|русск", re.I)
_ES_CHANNEL_RE = re.compile(r"\bspanish\b|español|espanol", re.I)
_RU_ZH_TAG_RE = re.compile(r"俄语|俄文|俄罗斯语|俄国")
_ES_ZH_TAG_RE = re.compile(r"西语|西班牙语|西文")
_EN_ZH_TAG_RE = re.compile(r"英语|英文|美语|英音|美音")
_SPOKEN_LEARNING_CTX_RE = re.compile(
    r"\b(?:conversation|conversations|dialogue|dialogues|dialog|podcast|radio|listening|"
    r"story|stories|vlog|interview|speech|learn|learning|comprehensible|easy|slow|real|"
    r"native|everyday|daily|beginner|intermediate|advanced|lesson|lessons|episode|ep\.?|"
    r"a1|a2|b1|b2|c1|c2|with\s+[a-z]{2,})\b",
    re.I,
)


def _infer_spoken_lang_from_meta(
    title: str = "",
    channel: str = "",
    description: str = "",
    available_langs: list[str] | set[str] | None = None,
) -> str:
    """Infer spoken language ('ru', 'es', 'en') from title, channel, and description.
    Handles bilingual titles, Chinese-tagged learning videos, and language-learning
    channels that write English titles for Russian/Spanish spoken videos."""
    avail = set(available_langs) if available_langs else {"ru", "es", "en"}
    title_s = (title or "").strip()
    channel_s = (channel or "").strip()
    desc_s = (description or "").strip()

    # 1. Explicit script / language in title (including bilingual titles containing Cyrillic!)
    if "ru" in avail and title_s:
        ru_title_cnt = len(re.findall(r"[А-Яа-яЁё]", title_s))
        if ru_title_cnt >= 4:
            return "ru"
    title_guess = _guess_text_language(title_s)
    if title_guess in ("ru", "es") and title_guess in avail:
        return title_guess

    # 2. Substantial non-English script / language in video description
    if "ru" in avail and desc_s:
        ru_desc_cnt = len(re.findall(r"[А-Яа-яЁё]", desc_s))
        if ru_desc_cnt >= 15:
            return "ru"
    if "es" in avail and desc_s:
        if _guess_text_language(desc_s) == "es":
            return "es"

    # 3. Explicit spoken-content / Chinese-tag / language-learning metadata cues
    ru_cue = False
    es_cue = False
    meta_blob = f"{title_s}\n{desc_s}"
    if "ru" in avail:
        if (
            _RU_CHANNEL_RE.search(channel_s)
            or _RU_HASHTAG_RE.search(meta_blob)
            or _RU_ZH_TAG_RE.search(title_s)
            or _RU_ZH_TAG_RE.search(channel_s)
            or (re.search(r"\brussian\b", title_s, re.I) and _SPOKEN_LEARNING_CTX_RE.search(title_s))
        ):
            ru_cue = True
    if "es" in avail:
        if (
            _ES_CHANNEL_RE.search(channel_s)
            or _ES_HASHTAG_RE.search(meta_blob)
            or _ES_ZH_TAG_RE.search(title_s)
            or _ES_ZH_TAG_RE.search(channel_s)
            or (re.search(r"\b(?:spanish|español|espanol)\b", title_s, re.I) and _SPOKEN_LEARNING_CTX_RE.search(title_s))
        ):
            es_cue = True

    if ru_cue and not es_cue:
        return "ru"
    if es_cue and not ru_cue:
        return "es"
    if "en" in avail and not ru_cue and not es_cue:
        if _EN_ZH_TAG_RE.search(title_s) or _EN_ZH_TAG_RE.search(channel_s):
            return "en"
    return ""


def _match_panel_track_label(label: str) -> list | None:
    """Parse a transcript language menu label into [lang_code, is_auto, False] or None."""
    clean = (label or "").strip()
    if not clean or re.search(r"перевод|traducido|translated|auto-translate", clean, re.I):
        return None
    auto = bool(re.search(r"автоматическ|auto.generated|automátic|自动生成", clean, re.I))
    patterns = (
        ("ru", r"^(?:русский|russian|俄语|俄文)(?:\b|\s|\(|$)"),
        ("es", r"^(?:español|spanish|испанский|西班牙语)(?:\b|\s|\(|$)"),
        ("en", r"^(?:english|английский|inglés|英语|英文)(?:\b|\s|\(|$)"),
    )
    for code, pat in patterns:
        if re.search(pat, clean, re.I):
            return [code, auto, False]
    return None


def extract_panel_tracks_from_json(payload: dict) -> tuple[list[list], str]:
    """Extract available supported transcript tracks and the active display label
    from YouTube's modern transcriptSettingsViewModel get_panel JSON payload."""
    tracks: list[list] = []
    seen: set[tuple[str, bool]] = set()
    selected_label = ""

    def _walk(obj) -> None:
        nonlocal selected_label
        if isinstance(obj, dict):
            ep = obj.get("transcriptSettingsEntityPayload")
            if isinstance(ep, dict):
                disp = str(ep.get("selectedLanguageDisplayName") or "").strip()
                if disp and not selected_label:
                    selected_label = disp
            tsvm = obj.get("transcriptSettingsViewModel")
            if isinstance(tsvm, dict):
                for s_item in (tsvm.get("settingsItems") or []):
                    if not isinstance(s_item, dict):
                        continue
                    lm = s_item.get("listItemViewModel")
                    if not isinstance(lm, dict):
                        continue
                    sel_txt = str(((lm.get("selectionText") or {}).get("content")) or "").strip()
                    if sel_txt and not selected_label:
                        selected_label = sel_txt
                    nested = (
                        (((lm.get("rendererContext") or {}).get("commandContext") or {}).get("onTap") or {})
                        .get("innertubeCommand", {})
                        .get("showSheetCommand", {})
                        .get("panelLoadingStrategy", {})
                        .get("inlineContent", {})
                        .get("sheetViewModel", {})
                        .get("content", {})
                        .get("listViewModel", {})
                        .get("listItems")
                        or []
                    )
                    for opt in nested:
                        if not isinstance(opt, dict):
                            continue
                        olm = opt.get("listItemViewModel")
                        if not isinstance(olm, dict):
                            continue
                        title = str(((olm.get("title") or {}).get("content")) or "").strip()
                        if not title:
                            continue
                        if olm.get("isSelected"):
                            selected_label = title
                        parsed = _match_panel_track_label(title)
                        if parsed is not None:
                            key = (parsed[0], bool(parsed[1]))
                            if key not in seen:
                                seen.add(key)
                                tracks.append(parsed)
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)

    _walk(payload)
    return tracks, selected_label


def extract_panel_segments_from_json(payload: dict) -> list[tuple[int, int | None, str]]:
    """Extract exact millisecond segments (start_ms, end_ms_or_None, text) from YouTube's
    public get_panel / get_transcript JSON response without making any extra requests."""
    out: list[tuple[int, int | None, str]] = []

    def _walk(obj) -> None:
        if isinstance(obj, dict):
            mm = obj.get("macroMarkersPanelItemViewModel")
            if isinstance(mm, dict):
                ti = (mm.get("item") or {}).get("timelineItemViewModel")
                if isinstance(ti, dict):
                    sec = (
                        (((mm.get("onTap") or {}).get("innertubeCommand") or {}).get("watchEndpoint") or {})
                        .get("startTimeSeconds")
                    )
                    texts: list[str] = []
                    for ci in (ti.get("contentItems") or []):
                        tsvm = ci.get("transcriptSegmentViewModel") if isinstance(ci, dict) else None
                        if isinstance(tsvm, dict):
                            t = tsvm.get("simpleText") or ""
                            if t:
                                texts.append(str(t))
                    if texts and sec is not None:
                        try:
                            start_ms = max(0, round(float(sec) * 1000))
                            out.append((start_ms, None, " ".join(texts)))
                            return
                        except (TypeError, ValueError):
                            pass
            tsr = obj.get("transcriptSegmentRenderer")
            if isinstance(tsr, dict):
                s_ms = tsr.get("startMs")
                e_ms = tsr.get("endMs")
                runs = ((tsr.get("snippet") or {}).get("runs") or [])
                txt = "".join(str(r.get("text", "")) for r in runs if isinstance(r, dict)).strip()
                if s_ms is not None and txt:
                    try:
                        start_i = max(0, int(s_ms))
                        end_i = int(e_ms) if e_ms is not None else None
                        out.append((start_i, end_i, txt))
                        return
                    except (TypeError, ValueError):
                        pass
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)

    _walk(payload)
    return out


def panel_cues_from_ms(
    segments: list[tuple[int, int | None, str]],
    duration: int,
    lang: str,
) -> list[ParsedCue]:
    """Validate and build ParsedCues from exact millisecond panel segments."""
    if not segments:
        raise PanelInvalid("文字记录缺少时间或正文")
    starts: list[int] = []
    explicit_ends: list[int | None] = []
    texts: list[str] = []
    skipped_empty = 0
    allow_skip_empty = len(segments) >= 10
    for raw_start, raw_end, raw_text in segments:
        cleaned = clean_caption_text(str(raw_text or ""))
        if not cleaned:
            if allow_skip_empty:
                skipped_empty += 1
                continue
            raise PanelInvalid("文字记录缺少时间或正文")
        start = max(0, int(raw_start))
        if (starts and start < starts[-1]) or (duration > 0 and start >= duration):
            raise PanelInvalid("文字记录时间异常")
        starts.append(start)
        explicit_ends.append(int(raw_end) if raw_end is not None and int(raw_end) > start else None)
        texts.append(cleaned)
    if not starts or (allow_skip_empty and skipped_empty > max(5, int(len(segments) * 0.08))):
        raise PanelInvalid("文字记录缺少时间或正文")
    eff_duration = duration
    if eff_duration <= 0:
        if len(starts) < 5:
            raise PanelInvalid("文字记录可能未加载完整")
        eff_duration = starts[-1] + 8000
    else:
        max_tail_gap = max(120000, eff_duration * 0.18) if len(starts) >= 100 else max(45000, eff_duration * 0.1)
        if eff_duration - starts[-1] > max_tail_gap:
            raise PanelInvalid("文字记录可能未加载完整")
    text = " ".join(texts)
    ru = len(re.findall("[А-Яа-яЁё]", text))
    latin = len(re.findall("[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if (
        (lang == "ru" and not is_russian_track(text))
        or (lang == "es" and latin <= ru)
        or (lang == "en" and (latin <= ru or latin < 6))
    ):
        raise PanelInvalid("文字记录与学习语言不符")
    if lang in ("en", "es") and len(text) >= 120:
        guessed = _guess_text_language(text[:4000])
        if guessed in ("en", "es") and guessed != lang:
            raise PanelInvalid("文字记录与学习语言不符")
    out: list[ParsedCue] = []
    for i, (start, next_start) in enumerate(zip(starts, starts[1:] + [eff_duration])):
        exp_end = explicit_ends[i]
        if exp_end is not None:
            end = min(start + 15000, max(start + 250, min(exp_end, next_start if next_start > start else exp_end)))
            inferred = False
        else:
            end = min(start + 15000, max(start + 500, next_start))
            inferred = True
        out.append(ParsedCue(i, start, end, texts[i], inferred_end=inferred))
    return out


def panel_cues(rows: list[list[str]], duration: int, lang: str) -> list[ParsedCue]:
    # The UI only gives whole seconds. Keep repetitions, including identical starts.
    if not rows:
        raise PanelInvalid("文字记录缺少时间或正文")
    starts: list[int] = []
    texts: list[str] = []
    skipped_empty = 0
    allow_skip_empty = len(rows) >= 10
    for raw_stamp, raw_text in rows:
        stamp = _STAMP_STRIP_RE.sub("", str(raw_stamp or ""))
        cleaned = clean_caption_text(str(raw_text or ""))
        if not re.fullmatch(r"(?:\d+:)?\d+:[0-5]\d", stamp):
            raise PanelInvalid("文字记录缺少时间或正文")
        if not cleaned:
            if allow_skip_empty:
                skipped_empty += 1
                continue
            raise PanelInvalid("文字记录缺少时间或正文")
        start = 0
        for part in stamp.split(":"):
            start = 60 * start + int(part)
        start *= 1000
        if (starts and start < starts[-1]) or (duration > 0 and start >= duration):
            raise PanelInvalid("文字记录时间异常")
        starts.append(start)
        texts.append(cleaned)
    if not starts or (allow_skip_empty and skipped_empty > max(5, int(len(rows) * 0.08))):
        raise PanelInvalid("文字记录缺少时间或正文")
    eff_duration = duration
    if eff_duration <= 0:
        if len(starts) < 5:
            raise PanelInvalid("文字记录可能未加载完整")
        eff_duration = starts[-1] + 8000
    else:
        max_tail_gap = max(120000, eff_duration * 0.18) if len(starts) >= 100 else max(45000, eff_duration * 0.1)
        if eff_duration - starts[-1] > max_tail_gap:
            raise PanelInvalid("文字记录可能未加载完整")
    text = " ".join(texts)
    ru = len(re.findall("[А-Яа-яЁё]", text))
    latin = len(re.findall("[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if (
        (lang == "ru" and not is_russian_track(text))
        or (lang == "es" and latin <= ru)
        or (lang == "en" and (latin <= ru or latin < 6))
    ):
        raise PanelInvalid("文字记录与学习语言不符")
    # Distinguish Spanish vs English when long enough to be unambiguous
    if lang in ("en", "es") and len(text) >= 120:
        guessed = _guess_text_language(text[:4000])
        if guessed in ("en", "es") and guessed != lang:
            raise PanelInvalid("文字记录与学习语言不符")
    return [
        ParsedCue(i, start, min(start + 15000, max(start + 500, end)), texts[i], inferred_end=True)
        for i, (start, end) in enumerate(zip(starts, starts[1:] + [eff_duration]))
    ]


def identify_panel_track(tracks: list, label: str, lang: str) -> list:
    """Only report manual/automatic provenance if the active track is unambiguous."""
    prefixes = {
        "ru": r"^(русский|russian|俄语|俄文)",
        "es": r"^(español|spanish|испанский|西班牙语)",
        "en": r"^(english|английский|inglés|英语|英文)",
    }
    prefix = prefixes.get(lang, r"^(русский|russian|俄语|俄文)")
    if not re.search(prefix + r"(?:\b|\s|\(|$)", label.strip(), re.I) or re.search(r"перевод|traducido|translated", label, re.I):
        raise PanelInvalid("文字记录当前显示其他语言")
    auto = bool(re.search(r"автоматическ|auto.generated|automátic|自动生成", label, re.I))
    matched = [t for t in tracks if t[1] == auto]
    if len(matched) == 1:
        return matched
    # English videos frequently publish regional variants (e.g. en-GB + en-US) alongside auto captions.
    if lang == "en" and matched:
        return [matched[0]]
    raise PanelInvalid("无法区分文字记录的人工和自动字幕")


def find_browser_executable() -> str | None:
    """Locate an already-installed Chromium-based browser (Chrome/Edge/Chromium/Brave)
    without requiring Playwright or downloading any browser binaries."""
    env_path = (os.environ.get("SLUSHAY_BROWSER_PATH") or "").strip()
    if env_path and Path(env_path).is_file():
        return env_path

    candidates: list[str] = []
    if sys.platform == "win32":
        pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        candidates.extend([
            str(Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            str(Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe"),
            str(Path(local) / "Google" / "Chrome" / "Application" / "chrome.exe") if local else "",
            str(Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe"),
            str(Path(local) / "Microsoft" / "Edge" / "Application" / "msedge.exe") if local else "",
            str(Path(pf) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"),
            str(Path(local) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe") if local else "",
        ])
        for name in ("chrome", "msedge", "chromium", "brave"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ])
    else:
        for name in (
            "google-chrome",
            "google-chrome-stable",
            "microsoft-edge",
            "microsoft-edge-stable",
            "chromium",
            "chromium-browser",
            "brave-browser",
        ):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def _parse_playwright_proxy(proxy_url: str) -> dict[str, str] | None:
    raw = (proxy_url or "").strip()
    if not raw:
        return None
    parts = urlsplit(raw)
    if not parts.scheme or not parts.hostname:
        return None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    server = f"{parts.scheme}://{host}{f':{parts.port}' if parts.port else ''}"
    cfg: dict[str, str] = {"server": server}
    if parts.username:
        cfg["username"] = parts.username
    if parts.password:
        cfg["password"] = parts.password
    return cfg


def _connect_local_browser(url, **kwargs):
    # websockets 15+ inherits system proxies, even for loopback on some Windows setups.
    from inspect import signature
    from websockets.sync.client import connect

    if "proxy" in signature(connect).parameters:
        kwargs["proxy"] = None
    return connect(url, **kwargs)


class _CdpPage:
    """Minimal synchronous Chrome DevTools Protocol page client (zero Playwright dependency)."""

    def __init__(self, browser: "_CdpBrowser", target_id: str, locale: str, proxy_auth: tuple[str, str] | None):

        self._browser = browser
        self._target_id = target_id
        self._locale = locale
        self._proxy_auth = proxy_auth
        self._seq = 0
        self._ws = _connect_local_browser(
            f"ws://127.0.0.1:{browser.port}/devtools/page/{target_id}",
            open_timeout=10,
            max_size=32 * 1024 * 1024,
        )
        self.main_doc_status: int | None = None
        self._pending_panel_reqs: set[str] = set()
        self._ready_panel_reqs: list[str] = []
        self._pending_auth_reqs: list[str] = []
        self.panel_json_payloads: list[dict] = []

        self.send("Page.enable")
        self.send("Network.enable")
        base_lang = (locale or "en-US").split("-")[0]
        try:
            self.send("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": f"{locale},{base_lang};q=0.9"}})
        except Exception:
            pass
        try:
            self.send("Emulation.setLocaleOverride", {"locale": locale})
        except Exception:
            pass
        if proxy_auth:
            try:
                self.send("Fetch.enable", {"handleAuthRequests": True})
            except Exception:
                pass

    def _on_event(self, msg: dict) -> None:
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "Network.responseReceived":
            resp = params.get("response") or {}
            url = str(resp.get("url") or "")
            status = int(resp.get("status") or 0)
            if params.get("type") == "Document" and "youtube.com/watch" in url and self.main_doc_status is None:
                self.main_doc_status = status
            if ("youtubei/v1/get_panel" in url or "youtubei/v1/get_transcript" in url) and status == 200:
                rid = params.get("requestId")
                if rid:
                    self._pending_panel_reqs.add(str(rid))
        elif method == "Network.loadingFinished":
            rid = str(params.get("requestId") or "")
            if rid and rid in self._pending_panel_reqs:
                self._pending_panel_reqs.discard(rid)
                self._ready_panel_reqs.append(rid)
        elif method == "Fetch.authRequired" and self._proxy_auth:
            rid = str(params.get("requestId") or "")
            if rid:
                self._pending_auth_reqs.append(rid)

    def _send_raw(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        self._seq += 1
        mid = self._seq
        self._ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.monotonic() + timeout
        while True:
            rem = end - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP timeout: {method}")
            raw = self._ws.recv(timeout=rem)
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result") or {}
            self._on_event(msg)

    def _flush_deferred(self) -> None:
        while self._pending_auth_reqs and self._proxy_auth:
            rid = self._pending_auth_reqs.pop(0)
            username, password = self._proxy_auth
            try:
                self._send_raw(
                    "Fetch.continueWithAuth",
                    {
                        "requestId": rid,
                        "authChallengeResponse": {
                            "response": "ProvideCredentials",
                            "username": username,
                            "password": password,
                        },
                    },
                    timeout=5.0,
                )
            except Exception:
                pass
        while self._ready_panel_reqs:
            rid = self._ready_panel_reqs.pop(0)
            try:
                body_res = self._send_raw("Network.getResponseBody", {"requestId": rid}, timeout=8.0)
                txt = str(body_res.get("body") or "")
                if body_res.get("base64Encoded"):
                    txt = base64.b64decode(txt).decode("utf-8", errors="replace")
                if "transcriptSegment" in txt:
                    self.panel_json_payloads.append(json.loads(txt))
            except Exception:
                pass

    def send(self, method: str, params: dict | None = None, timeout: float = 15.0) -> dict:
        res = self._send_raw(method, params, timeout=timeout)
        self._flush_deferred()
        return res

    def drain(self, seconds: float = 0.25) -> None:
        end = time.monotonic() + max(0.02, seconds)
        while True:
            rem = end - time.monotonic()
            if rem <= 0:
                break
            try:
                raw = self._ws.recv(timeout=min(0.2, rem))
                self._on_event(json.loads(raw))
                self._flush_deferred()
            except TimeoutError:
                break

    def eval_js(self, expression: str, timeout: float = 10.0):
        res = self.send(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": False},
            timeout=timeout,
        )
        if "exceptionDetails" in res:
            raise RuntimeError(str(res["exceptionDetails"]))
        return (res.get("result") or {}).get("value")

    def navigate(self, url: str, cancelled, timeout: float = 20.0) -> None:
        self.main_doc_status = None
        nav = self.send("Page.navigate", {"url": url}, timeout=timeout)
        nav_err = str((nav or {}).get("errorText") or "").strip() if isinstance(nav, dict) else ""
        if nav_err:
            upper_err = nav_err.upper()
            if any(tok in upper_err for tok in ("ERR_PROXY", "ERR_TUNNEL", "ERR_SOCKS")):
                raise PanelProxyError(nav_err)
            raise PanelInvalid(f"公开页面加载失败（{nav_err}）")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cancelled():
                raise InterruptedError
            self.drain(0.25)
            try:
                state = self.eval_js("({ready: document.readyState, href: location.href})", timeout=5.0)
            except Exception:
                state = None
            if isinstance(state, dict):
                href = str(state.get("href") or "")
                ready = str(state.get("ready") or "")
                if href.startswith("chrome-error://"):
                    from app.services.youtube import get_effective_youtube_proxy

                    if get_effective_youtube_proxy():
                        raise PanelProxyError("chrome-error")
                    raise PanelInvalid("公开页面加载失败（浏览器错误页）")
                if href and href != "about:blank" and ready in ("interactive", "complete"):
                    return
        raise PanelInvalid("公开页面加载超时")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:
            pass
        try:
            self._browser.close_target(self._target_id)
        except Exception:
            pass


class _CdpContext:
    def __init__(self, browser: "_CdpBrowser", ctx_id: str, locale: str, proxy_auth: tuple[str, str] | None):
        self._browser = browser
        self._ctx_id = ctx_id
        self._locale = locale
        self._proxy_auth = proxy_auth

    def new_page(self) -> _CdpPage:
        res = self._browser.send(
            "Target.createTarget",
            {"url": "about:blank", "browserContextId": self._ctx_id},
        )
        return _CdpPage(self._browser, str(res["targetId"]), self._locale, self._proxy_auth)


class _CdpBrowser:
    """Ephemeral headless Chrome/Edge browser controlled over local CDP."""

    def __init__(self, executable: str):

        self._tmp_dir = Path(tempfile.mkdtemp(prefix="slushay-panel-"))
        self._seq = 0
        self._ws = None
        self._proc = None
        self.port = 0

        cmd = [
            executable,
            "--headless=new",
            "--remote-debugging-port=0",
            f"--user-data-dir={self._tmp_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-default-apps",
            "--disable-extensions",
            "--disable-sync",
            "--disable-translate",
            "--mute-audio",
            "--window-size=1280,900",
            "about:blank",
        ]
        if sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.append("--no-sandbox")

        popen_kwargs: dict = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            self._proc = subprocess.Popen(cmd, **popen_kwargs)
            port_file = self._tmp_dir / "DevToolsActivePort"
            deadline = time.monotonic() + 10.0
            lines: list[str] = []
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    raise RuntimeError(f"浏览器进程提前退出 (rc={self._proc.returncode})")
                if port_file.exists():
                    try:
                        raw = port_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                        if len(raw) >= 2 and raw[0].strip().isdigit():
                            lines = raw
                            break
                    except OSError:
                        pass
                time.sleep(0.08)
            if not lines:
                raise TimeoutError("等待本机浏览器调试端口超时")
            self.port = int(lines[0].strip())
            ws_path = lines[1].strip()
            self._ws = _connect_local_browser(
                f"ws://127.0.0.1:{self.port}{ws_path}",
                open_timeout=8,
                max_size=32 * 1024 * 1024,
            )
        except Exception:
            self.close()
            raise

    def is_connected(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._ws is not None

    def send(self, method: str, params: dict | None = None, timeout: float = 10.0) -> dict:
        if not self._ws:
            raise RuntimeError("CDP browser not connected")
        self._seq += 1
        mid = self._seq
        self._ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.monotonic() + timeout
        while True:
            rem = end - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP browser timeout: {method}")
            msg = json.loads(self._ws.recv(timeout=rem))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result") or {}

    def new_context(self, *, locale: str = "en-US", proxy: dict[str, str] | None = None) -> _CdpContext:
        params: dict = {"disposeOnDetach": True}
        proxy_auth: tuple[str, str] | None = None
        if proxy and proxy.get("server"):
            params["proxyServer"] = proxy["server"]
            if proxy.get("username") or proxy.get("password"):
                proxy_auth = (proxy.get("username") or "", proxy.get("password") or "")
        res = self.send("Target.createBrowserContext", params)
        return _CdpContext(self, str(res["browserContextId"]), locale, proxy_auth)

    def close_target(self, target_id: str) -> None:
        if self.is_connected():
            self.send("Target.closeTarget", {"targetId": target_id}, timeout=5.0)

    def close(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
                if sys.platform == "win32" and proc.poll() is None:
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        check=False,
                    )
        for _ in range(3):
            if not self._tmp_dir.exists():
                break
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
            if self._tmp_dir.exists():
                time.sleep(0.15)


class _CdpController:
    def stop(self) -> None:
        pass


def _open_guest():
    exe = find_browser_executable()
    if not exe:
        raise PanelNoBrowser("未检测到本机 Chrome/Edge 浏览器，跳过公开页面文字记录读取")
    browser = _CdpBrowser(exe)
    return _CdpController(), browser


def _serve_pages(queue: Queue):
    # Playwright's synchronous objects belong to one thread. No profile, cookies
    # or browser state are imported from, or exported to, the user's browser.
    global _pending
    pw = browser = None
    contexts = {}
    try:
        while True:
            try:
                job = queue.get(timeout=_IDLE_SECONDS)
            except Empty:
                with _lock:
                    if not queue.empty():
                        continue
                    if _pending is queue:
                        _pending = None
                    return
            if job is None:
                return
            video_id, lang, proxy, cancelled, result, preferred_lang = job
            if not result.set_running_or_notify_cancel():
                continue
            try:
                if cancelled():
                    raise InterruptedError
                if browser is None or not browser.is_connected():
                    if pw:
                        pw.stop()
                    contexts.clear()
                    pw, browser = _open_guest()
                eff_locale_lang = preferred_lang if (lang == "auto" and preferred_lang in ("ru", "es", "en")) else lang
                ctx_key = (eff_locale_lang, proxy or "")
                if ctx_key not in contexts:
                    locale = {"ru": "ru-RU", "es": "es-ES", "en": "en-US", "auto": "en-US"}.get(eff_locale_lang, "en-US")
                    ctx_kwargs: dict = {"locale": locale}
                    pw_proxy = _parse_playwright_proxy(proxy)
                    if pw_proxy:
                        ctx_kwargs["proxy"] = pw_proxy
                    contexts[ctx_key] = browser.new_context(**ctx_kwargs)
                page = contexts[ctx_key].new_page()
                try:
                    if preferred_lang and lang == "auto":
                        data = _read_page(page, video_id, lang, cancelled, preferred_lang=preferred_lang)
                    else:
                        data = _read_page(page, video_id, lang, cancelled)
                finally:
                    page.close()
                result.set_result(data)
            except Exception as exc:
                result.set_exception(exc)
    finally:
        if pw:
            try:
                browser.close()
            finally:
                pw.stop()


def close_guest():
    global _pending
    with _lock:
        if _pending is not None:
            _pending.put_nowait(None)
            _pending = None


atexit.register(close_guest)


def read_panel(video_id: str, lang: str, cancelled, proxy: str = "", preferred_lang: str = ""):
    global _pending
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or lang not in ("ru", "es", "en", "auto"):
        raise PanelInvalid("视频或语言无效")
    pref = preferred_lang if preferred_lang in ("ru", "es", "en") else ""
    result = Future()
    with _lock:
        if _pending is None:
            _pending = Queue()
            threading.Thread(target=_serve_pages, args=(_pending,), daemon=True, name="public-transcript").start()
        _pending.put_nowait((video_id, lang, (proxy or "").strip(), cancelled, result, pref))
    try:
        return result.result(timeout=95)
    except TimeoutError:
        if result.cancel():
            raise
        # An active request may be displaying an access challenge. Do not race it.
        return result.result()


def _detect_auto_lang(
    metadata: list,
    title: str = "",
    sample_text: str = "",
    channel: str = "",
    description: str = "",
    audio_lang: str = "",
    preferred_lang: str = "",
) -> str:
    """Detect the video's true spoken language from public caption metadata + title/channel/description cues.
    Handles YouTube auto-dubbed videos that expose multiple ASR tracks (e.g. en + ru)
    and language-learning channels with English titles and multi-language manual subtitles."""
    supported = ("en", "ru", "es")
    pref = preferred_lang if preferred_lang in supported else ""
    audio_base = (audio_lang or "").lower().replace("_", "-").split("-")[0]
    all_codes: list[str] = []
    for t in metadata:
        if not t[2]:
            code = t[0].lower().replace("_", "-").split("-")[0]
            if code in supported and code not in all_codes:
                all_codes.append(code)
    if audio_base in supported and (not all_codes or audio_base in all_codes):
        return audio_base
    asr_codes: list[str] = []
    for t in metadata:
        if t[1] and not t[2]:
            code = t[0].lower().replace("_", "-").split("-")[0]
            if code in supported and code not in asr_codes:
                asr_codes.append(code)
    if sample_text:
        guessed_sample = _guess_text_language(sample_text)
        if guessed_sample in supported and (not asr_codes or guessed_sample in asr_codes):
            return guessed_sample
    if len(asr_codes) == 1:
        return asr_codes[0]
    if len(asr_codes) > 1:
        meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description, available_langs=asr_codes)
        if meta_guess in asr_codes:
            return meta_guess
        if pref and pref in asr_codes:
            return pref
        guessed_title = _guess_text_language(title)
        if guessed_title in asr_codes:
            return guessed_title
        return asr_codes[0]
    manual_codes: list[str] = []
    for t in metadata:
        if not t[1] and not t[2]:
            code = t[0].lower().replace("_", "-").split("-")[0]
            if code in supported and code not in manual_codes:
                manual_codes.append(code)
    if len(manual_codes) == 1:
        return manual_codes[0]
    if manual_codes:
        meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description, available_langs=manual_codes)
        if meta_guess in manual_codes:
            return meta_guess
        if pref and pref in manual_codes:
            return pref
        guessed_title = _guess_text_language(title)
        if guessed_title in manual_codes:
            return guessed_title
        for code in ("en", "ru", "es"):
            if code in manual_codes:
                return code
    meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description)
    if meta_guess in supported:
        return meta_guess
    guessed = _guess_text_language(sample_text or title)
    if guessed in supported:
        return guessed
    if pref:
        return pref
    raise PanelInvalid("未能自动识别视频原语言（仅支持英语/俄语/西语）")


def _resolve_panel_auto_lang(
    raw_tracks: list,
    current_lang: str,
    title: str = "",
    sample_text: str = "",
    channel: str = "",
    description: str = "",
    audio_lang: str = "",
    preferred_lang: str = "",
) -> str:
    """Resolve effective language in auto mode without letting an hl=en default panel
    override an unambiguous non-English spoken language from track or video metadata."""
    supported = ("en", "ru", "es")
    pref = preferred_lang if preferred_lang in supported else ""
    audio_base = (audio_lang or "").lower().replace("_", "-").split("-")[0]
    all_codes: list[str] = []
    for t in raw_tracks:
        if not t[2]:
            code = t[0].lower().replace("_", "-").split("-")[0]
            if code in supported and code not in all_codes:
                all_codes.append(code)
    if audio_base in supported and (not all_codes or audio_base in all_codes):
        return audio_base

    asr_codes: list[str] = []
    for t in raw_tracks:
        if t[1] and not t[2]:
            code = t[0].lower().replace("_", "-").split("-")[0]
            if code in supported and code not in asr_codes:
                asr_codes.append(code)
    # Single ASR track is YouTube's ground-truth spoken language (never override with an hl=en translated manual track).
    if len(asr_codes) == 1:
        return asr_codes[0]

    guessed_sample = _guess_text_language(sample_text) if sample_text else ""
    guessed_title = _guess_text_language(title) if title else ""

    if len(asr_codes) > 1:
        # Multi-ASR (auto-dubbed): prefer non-English metadata signal (Cyrillic/Spanish title,
        # description, or language-learning channel cues) before hl=en default sample_text.
        meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description, available_langs=asr_codes)
        if meta_guess in ("ru", "es") and meta_guess in asr_codes:
            return meta_guess
        if guessed_title in ("ru", "es") and guessed_title in asr_codes:
            return guessed_title
        if pref in ("ru", "es") and pref in asr_codes and meta_guess != "en":
            return pref
        if guessed_sample in asr_codes:
            return guessed_sample
        if pref and pref in asr_codes:
            return pref
        if guessed_title in asr_codes:
            return guessed_title
        return asr_codes[0]

    if raw_tracks:
        manual_codes: list[str] = []
        for t in raw_tracks:
            if not t[1] and not t[2]:
                code = t[0].lower().replace("_", "-").split("-")[0]
                if code in supported and code not in manual_codes:
                    manual_codes.append(code)
        meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description, available_langs=manual_codes)
        if meta_guess in ("ru", "es") and meta_guess in manual_codes:
            return meta_guess
        if guessed_title in ("ru", "es") and guessed_title in manual_codes:
            return guessed_title
        if guessed_sample == "ru" and "ru" in manual_codes:
            return "ru"
        if pref in ("ru", "es") and pref in manual_codes and not guessed_title:
            return pref
        if current_lang in manual_codes and guessed_title == current_lang:
            return current_lang
        if guessed_sample in manual_codes:
            return guessed_sample
        if pref and pref in manual_codes:
            return pref
        if current_lang in supported:
            return current_lang
        return _detect_auto_lang(
            raw_tracks,
            title=title,
            sample_text=sample_text,
            channel=channel,
            description=description,
            audio_lang=audio_lang,
            preferred_lang=pref,
        )

    # With no selectable tracks, the title may just be localized to the UI locale.
    if guessed_sample in supported:
        return guessed_sample
    meta_guess = _infer_spoken_lang_from_meta(title, channel=channel, description=description)
    if meta_guess in ("ru", "es"):
        return meta_guess
    if current_lang in supported:
        return current_lang
    return _detect_auto_lang(
        raw_tracks,
        title=title,
        sample_text=sample_text,
        channel=channel,
        description=description,
        audio_lang=audio_lang,
        preferred_lang=pref,
    )


def _unlabelled_track(metadata, lang):
    # Without a visible footer selector, native manual and ASR tracks may be indistinguishable.
    # Never invent provenance or accept translated tracks; block close-script siblings when unlabelled.
    if any(t[2] for t in metadata):
        raise PanelInvalid("文字记录的当前轨道不明")
    codes = {t[0].lower().replace("_", "-").split("-")[0] for t in metadata}
    if lang == "ru":
        if "ru" not in codes or not codes <= {"ru", "en", "zh", "es", "fr", "pt", "de", "it"}:
            raise PanelInvalid("文字记录的当前轨道不明")
        return ["ru", None, False]
    if lang == "en":
        if "en" not in codes:
            raise PanelInvalid("文字记录的当前轨道不明")
        return ["en", None, False]
    if lang == "es":
        if "es" not in codes or bool(codes & {"pt", "it", "ca", "gl"}):
            raise PanelInvalid("文字记录的当前轨道不明")
        return ["es", None, False]
    raise PanelInvalid("文字记录的当前轨道不明")


_CONSENT_HOSTS = frozenset({"consent.youtube.com", "consent.google.com"})

_JS_VIS_HELPER = """
const isVis = (el) => {
  if (!el) return false;
  const r = el.getBoundingClientRect();
  const st = getComputedStyle(el);
  return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none';
};
"""


def _handle_eu_consent(page: _CdpPage, cancelled) -> None:
    """Dismiss YouTube's standard EU/EEA GDPR cookie consent screen (reject non-essential
    cookies) when a European proxy node lands on consent.youtube.com."""
    href = str(page.eval_js("location.href") or "")
    host = (urlsplit(href).hostname or "").lower()
    if host not in _CONSENT_HOSTS:
        return
    clicked = page.eval_js(
        f"""(() => {{
            {_JS_VIS_HELPER}
            const btns = Array.from(document.querySelectorAll('form[action*="save"] button, button'));
            const reject = btns.find(b => {{
                if (!isVis(b)) return false;
                const t = ((b.innerText || '') + ' ' + (b.getAttribute('aria-label') || '')).trim();
                return /reject\\s*all|отклонить\\s*все|rechazar\\s*todo|alle\\s*ablehnen|tout\\s*refuser|全部拒绝|全部拒絕/i.test(t);
            }});
            if (reject) {{ reject.click(); return 'reject'; }}
            const forms = Array.from(document.querySelectorAll('form[action*="save"]'));
            if (forms.length) {{
                const b = forms[0].querySelector('button[type="submit"], button');
                if (b) {{ b.click(); return 'form'; }}
            }}
            return '';
        }})()"""
    )
    if not clicked:
        return
    until = time.monotonic() + 8.0
    while time.monotonic() < until:
        if cancelled():
            raise InterruptedError
        page.drain(0.3)
        try:
            cur_href = str(page.eval_js("location.href", timeout=4.0) or "")
            cur_ready = str(page.eval_js("document.readyState", timeout=4.0) or "")
        except Exception:
            continue
        if (urlsplit(cur_href).hostname or "").lower() == "www.youtube.com" and cur_ready in ("interactive", "complete"):
            return


def _select_language_cdp(page: _CdpPage, tracks: list, label: str, lang: str, cancelled) -> list:
    """Use the public transcript footer language menu when it opens on the wrong track."""
    try:
        current = identify_panel_track(tracks, label, lang)
    except PanelInvalid:
        current = []
    if not current or (current[0][1] and any(not t[1] for t in tracks)):
        opened = page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                const menu = Array.from(document.querySelectorAll(
                    'ytd-transcript-footer-renderer button, ytd-transcript-renderer #footer [role=button], transcript-footer-view-model button'
                )).find(isVis);
                if (!menu) return false;
                menu.click();
                return true;
            }})()"""
        )
        if not opened:
            if not current:
                raise PanelInvalid("未找到原文文字记录选项")
            return current

        menu_items: list[str] = []
        until = time.monotonic() + 3.0
        while time.monotonic() < until:
            if cancelled():
                raise InterruptedError
            page.drain(0.2)
            menu_items = page.eval_js(
                f"""(() => {{
                    {_JS_VIS_HELPER}
                    const els = Array.from(document.querySelectorAll(
                        'ytd-menu-service-item-renderer, [role=menuitemradio], [role=option], [role=menuitem]'
                    )).filter(isVis);
                    return els.map(el => (el.innerText || el.textContent || '').trim());
                }})()"""
            ) or []
            if menu_items:
                break

        options = []
        for i, name in enumerate(menu_items):
            try:
                selected = identify_panel_track(tracks, str(name), lang)
            except PanelInvalid:
                continue
            options.append((selected[0][1], i, selected))

        def _close_menu() -> None:
            try:
                page.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
                page.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
            except Exception:
                pass

        if not options:
            if not current:
                raise PanelInvalid("未找到原文文字记录选项")
            _close_menu()
        else:
            _, choice, target = min(options)
            if current == target:
                _close_menu()
            else:
                before_texts = page.eval_js(
                    f"""(() => {{
                        {_JS_VIS_HELPER}
                        return Array.from(document.querySelectorAll(
                            'transcript-segment-view-model, ytd-transcript-segment-renderer'
                        )).filter(isVis).map(el => el.textContent || '');
                    }})()"""
                ) or []
                prev_payloads = len(page.panel_json_payloads)
                page.eval_js(
                    f"""(() => {{
                        {_JS_VIS_HELPER}
                        const els = Array.from(document.querySelectorAll(
                            'ytd-menu-service-item-renderer, [role=menuitemradio], [role=option], [role=menuitem]'
                        )).filter(isVis);
                        const el = els[{choice}];
                        if (el) el.click();
                        return !!el;
                    }})()"""
                )
                until_sw = time.monotonic() + 6.0
                switched = False
                while time.monotonic() < until_sw:
                    if cancelled():
                        raise InterruptedError
                    page.drain(0.25)
                    after_texts = page.eval_js(
                        f"""(() => {{
                            {_JS_VIS_HELPER}
                            return Array.from(document.querySelectorAll(
                                'transcript-segment-view-model, ytd-transcript-segment-renderer'
                            )).filter(isVis).map(el => el.textContent || '');
                        }})()"""
                    ) or []
                    if len(page.panel_json_payloads) > prev_payloads or (after_texts and after_texts != before_texts):
                        switched = True
                        break
                if not switched:
                    raise PanelInvalid("等待新的文字记录超时")
                new_label = str(
                    page.eval_js(
                        f"""(() => {{
                            {_JS_VIS_HELPER}
                            const menu = Array.from(document.querySelectorAll(
                                'ytd-transcript-footer-renderer button, ytd-transcript-renderer #footer [role=button], transcript-footer-view-model button'
                            )).find(isVis);
                            return menu ? ((menu.innerText || '').trim() || menu.getAttribute('aria-label') || '') : '';
                        }})()"""
                    )
                    or ""
                )
                current = identify_panel_track(tracks, new_label, lang)
                if current != target:
                    raise PanelInvalid("文字记录语言切换未完成")
    return current


def _select_language_modern_cdp(
    page: _CdpPage,
    tracks: list,
    current_label: str,
    lang: str,
    cancelled,
) -> list:
    """Switch transcript language via YouTube's modern Transcript settings -> Language sheet."""
    try:
        current = identify_panel_track(tracks, current_label, lang) if current_label else []
    except PanelInvalid:
        current = []
    if current and not (current[0][1] and any(not t[1] for t in tracks)):
        return current

    def _close_sheet() -> None:
        try:
            page.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
            page.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        except Exception:
            pass

    opened_settings = page.eval_js(
        f"""(() => {{
            {_JS_VIS_HELPER}
            const btn = Array.from(document.querySelectorAll(
                'ytd-engagement-panel-section-list-renderer button, button'
            )).find(b => {{
                if (!isVis(b)) return false;
                const aria = (b.getAttribute('aria-label') || '').trim();
                return /^(Transcript settings|Настройки текста видео|Configuración de la transcripción|字幕设置|文字记录设置)$/i.test(aria);
            }});
            if (!btn) return false;
            btn.click();
            return true;
        }})()"""
    )
    if not opened_settings:
        if current:
            return current
        raise PanelInvalid("未找到原文文字记录选项")

    # Wait for settings sheet and click the Language row
    lang_row_clicked = False
    until = time.monotonic() + 3.5
    while time.monotonic() < until:
        if cancelled():
            raise InterruptedError
        page.drain(0.2)
        lang_row_clicked = bool(
            page.eval_js(
                f"""(() => {{
                    {_JS_VIS_HELPER}
                    const items = Array.from(document.querySelectorAll(
                        'yt-list-item-view-model, [role=menuitem], [role=button]'
                    )).filter(isVis);
                    const row = items.find(el => /^(Language|Язык|Idioma|语言)(\\s|\\n|$)/i.test((el.innerText || '').trim()));
                    if (!row) return false;
                    row.click();
                    return true;
                }})()"""
            )
        )
        if lang_row_clicked:
            break
    if not lang_row_clicked:
        _close_sheet()
        if current:
            return current
        raise PanelInvalid("未找到文字记录语言设置项")

    # Wait for language list items to appear
    menu_items: list[str] = []
    until = time.monotonic() + 3.5
    while time.monotonic() < until:
        if cancelled():
            raise InterruptedError
        page.drain(0.2)
        menu_items = page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                const els = Array.from(document.querySelectorAll(
                    'yt-list-item-view-model, [role=menuitemradio], [role=option], [role=menuitem]'
                )).filter(isVis);
                return els.map(el => (el.innerText || el.textContent || '').trim().split(/\\n+/)[0].trim());
            }})()"""
        ) or []
        if menu_items and not all(re.match(r"^(Date|Views|Likes|Language|Show insights|Язык|Idioma|语言)$", m, re.I) for m in menu_items):
            break

    options = []
    for i, name in enumerate(menu_items):
        try:
            selected = identify_panel_track(tracks, str(name), lang)
        except PanelInvalid:
            continue
        options.append((bool(selected[0][1]), i, selected))

    if not options:
        _close_sheet()
        if current:
            return current
        raise PanelInvalid("未找到原文文字记录选项")

    _, choice, target = min(options)
    if current == target:
        _close_sheet()
        return current

    before_texts = page.eval_js(
        f"""(() => {{
            {_JS_VIS_HELPER}
            return Array.from(document.querySelectorAll(
                'transcript-segment-view-model, ytd-transcript-segment-renderer'
            )).filter(isVis).map(el => el.textContent || '');
        }})()"""
    ) or []
    prev_payloads = len(page.panel_json_payloads)
    page.eval_js(
        f"""(() => {{
            {_JS_VIS_HELPER}
            const els = Array.from(document.querySelectorAll(
                'yt-list-item-view-model, [role=menuitemradio], [role=option], [role=menuitem]'
            )).filter(isVis);
            const el = els[{choice}];
            if (el) el.click();
            return !!el;
        }})()"""
    )
    until_sw = time.monotonic() + 7.0
    switched = False
    while time.monotonic() < until_sw:
        if cancelled():
            raise InterruptedError
        page.drain(0.25)
        after_texts = page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                return Array.from(document.querySelectorAll(
                    'transcript-segment-view-model, ytd-transcript-segment-renderer'
                )).filter(isVis).map(el => el.textContent || '');
            }})()"""
        ) or []
        if len(page.panel_json_payloads) > prev_payloads or (after_texts and after_texts != before_texts):
            switched = True
            break
    if not switched:
        raise PanelInvalid("等待新的文字记录超时")
    return target


def _read_page(page: _CdpPage, video_id: str, lang: str, cancelled, preferred_lang: str = ""):
    # A single ordinary watch page is enough. Do not play the video just to read text.
    pref = preferred_lang if preferred_lang in ("ru", "es", "en") else ""
    hl = (pref or "en") if lang == "auto" else lang
    page.navigate(f"https://www.youtube.com/watch?v={video_id}&hl={hl}", cancelled, timeout=20.0)
    if page.main_doc_status in (401, 403, 429):
        raise PanelRestricted(f"HTTP {page.main_doc_status}")

    _handle_eu_consent(page, cancelled)

    cur_url = str(page.eval_js("location.href") or "")
    if (urlsplit(cur_url).hostname or "").lower() != "www.youtube.com":
        raise PanelRestricted("YouTube 要求验证")

    # Wait briefly for ytInitialPlayerResponse to hydrate on the watch page.
    meta_until = time.monotonic() + 7.0
    while time.monotonic() < meta_until:
        if cancelled():
            raise InterruptedError
        if page.eval_js("Boolean(window.ytInitialPlayerResponse?.playabilityStatus?.status)"):
            break
        page.drain(0.25)

    # Read only the public video and caption metadata. No signed URLs are retained.
    meta = page.eval_js("""(() => {
        const p = window.ytInitialPlayerResponse, v = p?.videoDetails;
        const domTitle = (
            document.querySelector('h1.ytd-watch-metadata yt-formatted-string, h1.title yt-formatted-string')?.textContent ||
            document.querySelector('meta[name="title"]')?.getAttribute('content') ||
            document.title || ''
        ).replace(/\\s*-\\s*YouTube\\s*$/, '').trim();
        const domChannel = (
            document.querySelector('#owner #channel-name a, ytd-channel-name a')?.textContent || ''
        ).trim();
        const isoDur = document.querySelector('meta[itemprop="duration"]')?.getAttribute('content') || '';
        const micro = p?.microformat?.playerMicroformatRenderer;
        const fmts = p?.streamingData?.adaptiveFormats || [];
        const origAudio = fmts.find(f => f?.audioTrack?.audioIsDefault && !f?.audioTrack?.isAutoDubbed)
          || fmts.find(f => f?.audioTrack && !f?.audioTrack?.isAutoDubbed);
        const audioTrackId = String(origAudio?.audioTrack?.id || '').split('.')[0] || '';
        const audioLang = (micro?.defaultAudioLanguage || v?.defaultAudioLanguage || audioTrackId || '').trim();
        return {
          id: v?.videoId || null,
          title: (v?.title || domTitle || '').trim(),
          channel: (v?.author || domChannel || '').trim(),
          description: (v?.shortDescription || '').slice(0, 1200).trim(),
          audioLang,
          seconds: v?.lengthSeconds || null,
          isoDur,
          status: p?.playabilityStatus?.status || '',
          tracks: (p?.captions?.playerCaptionsTracklistRenderer?.captionTracks || []).map(t =>
            [t.languageCode, t.kind === 'asr', new URL(t.baseUrl).searchParams.has('tlang')])
        };
    })()""") or {}
    status = meta.get("status") or ""
    if status in ("AGE_CHECK_REQUIRED", "CONTENT_CHECK_REQUIRED"):
        raise PanelRestricted(status)
    player_login_gate = status == "LOGIN_REQUIRED"
    cur_url = str(page.eval_js("location.href") or "")
    if parse_qs(urlsplit(cur_url).query).get("v") != [video_id]:
        raise PanelInvalid("页面视频不匹配")
    if meta.get("id") and meta.get("id") != video_id:
        raise PanelInvalid("页面视频不匹配")

    raw_tracks = meta.get("tracks") or []
    effective_lang = ""
    tracks: list = []
    if raw_tracks:
        effective_lang = (
            _detect_auto_lang(
                raw_tracks,
                title=meta.get("title") or "",
                channel=meta.get("channel") or "",
                description=meta.get("description") or "",
                audio_lang=meta.get("audioLang") or "",
                preferred_lang=pref,
            )
            if lang == "auto"
            else lang
        )
        tracks = [t for t in raw_tracks if not t[2] and t[0].lower().replace("_", "-").split("-")[0] == effective_lang]
        if not tracks and not player_login_gate:
            if lang != "auto":
                try:
                    actual_lang = _detect_auto_lang(
                        raw_tracks,
                        title=meta.get("title") or "",
                        channel=meta.get("channel") or "",
                        description=meta.get("description") or "",
                        audio_lang=meta.get("audioLang") or "",
                    )
                except PanelInvalid:
                    actual_lang = ""
                if actual_lang in ("ru", "en", "es") and actual_lang != lang:
                    raise PanelLanguageMismatch(actual_lang)
            raise PanelInvalid("无法确认文字记录语言")
    elif not player_login_gate:
        raise PanelInvalid("未在公开页面发现可用字幕轨")
    else:
        effective_lang = "" if lang == "auto" else lang

    if cancelled():
        raise InterruptedError
    page.eval_js("document.querySelector('video')?.pause()")

    # Expand description if needed and click the public "Show transcript" button.
    btn_clicked = False
    exp_clicked = False
    btn_until = time.monotonic() + 14.0
    while time.monotonic() < btn_until:
        if cancelled():
            raise InterruptedError
        page.drain(0.3)
        action = page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                const btn = Array.from(document.querySelectorAll(
                    'ytd-video-description-transcript-section-renderer button, button'
                )).find(b => {{
                    if (!isVis(b)) return false;
                    if (b.closest('ytd-video-description-transcript-section-renderer')) return true;
                    const label = ((b.innerText || '').trim() || (b.getAttribute('aria-label') || '').trim());
                    return /^(Показать текст видео|Mostrar transcripción|Show transcript|内容转文字|显示文字记录|顯示文字記錄)$/i.test(label);
                }});
                if (btn) {{
                    btn.scrollIntoView({{block: 'center'}});
                    btn.click();
                    return 'clicked_btn';
                }}
                if (!{json.dumps(exp_clicked)}) {{
                    const exp = document.querySelector('#description-inline-expander #expand, #description #expand');
                    if (isVis(exp)) {{
                        exp.scrollIntoView({{block: 'center'}});
                        exp.click();
                        return 'clicked_exp';
                    }}
                }}
                return 'waiting';
            }})()"""
        )
        if action == "clicked_btn":
            btn_clicked = True
            break
        if action == "clicked_exp":
            exp_clicked = True
    if not btn_clicked:
        if player_login_gate:
            raise PanelRestricted("LOGIN_REQUIRED")
        raise PanelInvalid("公开页面未找到文字记录入口")

    if cancelled():
        raise InterruptedError

    # Wait for transcript segments to render (or exact-ms JSON payload to arrive).
    seg_until = time.monotonic() + 12.0
    has_segments = False
    while time.monotonic() < seg_until:
        if cancelled():
            raise InterruptedError
        page.drain(0.3)
        seg_count = int(
            page.eval_js(
                f"""(() => {{
                    {_JS_VIS_HELPER}
                    return Array.from(document.querySelectorAll(
                        'transcript-segment-view-model, ytd-transcript-segment-renderer'
                    )).filter(isVis).length;
                }})()"""
            )
            or 0
        )
        if seg_count > 0:
            has_segments = True
            break
    if not has_segments:
        if player_login_gate:
            raise PanelRestricted("LOGIN_REQUIRED")
        raise PanelInvalid("文字记录面板未加载出内容")

    # Refresh DOM title/channel/description if initial meta lacked them (e.g. LOGIN_REQUIRED watch page)
    if not meta.get("title") or not meta.get("channel") or not meta.get("description"):
        extra = page.eval_js("""(() => ({
            title: (document.querySelector('h1.ytd-watch-metadata yt-formatted-string, h1.title yt-formatted-string, h1.ytd-watch-metadata')?.textContent || document.title || '').replace(/\\s*-\\s*YouTube\\s*$/, '').trim(),
            channel: (document.querySelector('#owner #channel-name a, ytd-channel-name a, #channel-name #text')?.textContent || '').trim(),
            description: (document.querySelector('#description-inline-expander, ytd-text-inline-expander')?.innerText || '').slice(0, 1200).trim(),
            isoDur: document.querySelector('meta[itemprop="duration"]')?.getAttribute('content') || '',
        }))()""") or {}
        meta["title"] = meta.get("title") or extra.get("title") or ""
        meta["channel"] = meta.get("channel") or extra.get("channel") or ""
        meta["description"] = meta.get("description") or extra.get("description") or ""
        meta["isoDur"] = meta.get("isoDur") or extra.get("isoDur") or ""

    def _extract_rows() -> list[list[str]]:
        return page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                const els = Array.from(document.querySelectorAll(
                    'transcript-segment-view-model, ytd-transcript-segment-renderer'
                )).filter(isVis);
                return els.map(el => {{
                    const tsEl = el.querySelector('.ytwTranscriptSegmentViewModelTimestamp, .segment-timestamp, [class*="Timestamp"]:not([class*="A11y"])');
                    const txtEl = el.querySelector('span[role=text], yt-formatted-string.segment-text, .segment-text, .yt-core-attributed-string');
                    let ts = tsEl?.textContent?.trim() || '';
                    let txt = txtEl?.textContent?.trim() || '';
                    if (!ts || !txt) {{
                        const lines = (el.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean);
                        if (!ts && lines.length && /^(?:\\d+:)?\\d+:[0-5]\\d$/.test(lines[0])) {{
                            ts = lines[0];
                        }}
                        if (!txt && lines.length >= 2) {{
                            const tail = lines.filter(l => l !== ts && !/^\\d+\\s*(seconds?|minutes?|hours?|секунд|минут|час)/i.test(l));
                            txt = tail.join(' ').trim();
                        }}
                    }}
                    return [ts, txt];
                }});
            }})()"""
        ) or []

    # Hydrate available tracks and active track label from modern transcriptSettingsViewModel JSON
    # (critical when ytInitialPlayerResponse was LOGIN_REQUIRED and raw_tracks is empty).
    page.drain(0.25)
    panel_tracks: list[list] = []
    panel_selected_label = ""
    for payload in reversed(page.panel_json_payloads):
        p_tracks, p_sel = extract_panel_tracks_from_json(payload)
        if p_tracks or p_sel:
            panel_tracks = p_tracks
            panel_selected_label = p_sel
            break
    if not raw_tracks and panel_tracks:
        raw_tracks = panel_tracks

    # For lang='auto', disambiguate multi-ASR/auto-dubbed or multi-language manual pages
    # without letting an hl=en default translated subtitle override a known spoken language.
    if lang == "auto":
        sample_rows = _extract_rows()[:30]
        sample_text = " ".join(r[1] for r in sample_rows if r and len(r) > 1 and r[1])
        if not sample_text:
            for payload in reversed(page.panel_json_payloads):
                segments = extract_panel_segments_from_json(payload)
                if segments:
                    sample_text = " ".join(row[2] for row in segments[:30])
                    break
        effective_lang = _resolve_panel_auto_lang(
            raw_tracks,
            effective_lang,
            title=meta.get("title") or "",
            sample_text=sample_text,
            channel=meta.get("channel") or "",
            description=meta.get("description") or "",
            audio_lang=meta.get("audioLang") or "",
            preferred_lang=pref,
        )
        if raw_tracks:
            matched = [
                t for t in raw_tracks
                if not t[2] and t[0].lower().replace("_", "-").split("-")[0] == effective_lang
            ]
            if matched:
                tracks = matched
    elif raw_tracks and not tracks:
        matched = [
            t for t in raw_tracks
            if not t[2] and t[0].lower().replace("_", "-").split("-")[0] == effective_lang
        ]
        if matched:
            tracks = matched
        else:
            try:
                actual_lang = _detect_auto_lang(
                    raw_tracks,
                    title=meta.get("title") or "",
                    channel=meta.get("channel") or "",
                    description=meta.get("description") or "",
                    audio_lang=meta.get("audioLang") or "",
                )
            except PanelInvalid:
                actual_lang = ""
            if actual_lang in ("ru", "en", "es") and actual_lang != effective_lang:
                raise PanelLanguageMismatch(actual_lang)

    if len(raw_tracks) > 1 or (not raw_tracks and effective_lang):
        menu_label = page.eval_js(
            f"""(() => {{
                {_JS_VIS_HELPER}
                const menu = Array.from(document.querySelectorAll(
                    'ytd-transcript-footer-renderer button, ytd-transcript-renderer #footer [role=button], transcript-footer-view-model button'
                )).find(isVis);
                if (!menu) return null;
                return (menu.innerText || '').trim() || menu.getAttribute('aria-label') || '';
            }})()"""
        )
        menu_tracks = tracks or [[effective_lang, False, False], [effective_lang, True, False]]
        if menu_label is not None:
            tracks = _select_language_cdp(page, menu_tracks, str(menu_label), effective_lang, cancelled)
        elif panel_selected_label or panel_tracks:
            tracks = _select_language_modern_cdp(page, menu_tracks, panel_selected_label, effective_lang, cancelled)
        elif len(raw_tracks) > 1 and (len(tracks) != 1 or effective_lang == "es"):
            tracks = [_unlabelled_track(raw_tracks, effective_lang)]

    if not tracks:
        tracks = [[effective_lang, None, False]]

    duration = int(meta["seconds"]) * 1000 if meta.get("seconds") else _parse_iso_duration_ms(meta.get("isoDur") or "")

    # Drain briefly in case the final get_panel/get_transcript body just finished loading.
    page.drain(0.25)

    # Prefer exact millisecond timestamps already delivered in the public get_panel / get_transcript JSON
    # (eliminates the -500ms..-960ms floor-second truncation present in rendered DOM labels).
    cues = None
    for payload in reversed(page.panel_json_payloads):
        ms_segs = extract_panel_segments_from_json(payload)
        if not ms_segs:
            continue
        try:
            cues = panel_cues_from_ms(ms_segs, duration, effective_lang)
            break
        except ValueError:
            continue

    if cues is None:
        # Fallback to DOM extraction with late-batch wait when JSON payload isn't captured
        wait_budget = 14 if (duration >= 3600000 or duration == 0) else 8
        until = time.monotonic() + wait_budget
        last_count = 0
        while True:
            if cancelled():
                raise InterruptedError
            rows = _extract_rows()
            try:
                cues = panel_cues(rows, duration, effective_lang)
            except ValueError:
                if time.monotonic() >= until:
                    raise
                page.drain(0.4)
                continue
            page.drain(0.3)
            cur_count = len(_extract_rows())
            if len(rows) == cur_count:
                break
            if cur_count == last_count and time.monotonic() >= until - 1:
                break
            last_count = cur_count
            if time.monotonic() >= until:
                break
    if duration <= 0 and cues:
        duration = cues[-1].end_ms
    return cues, meta.get("title") or "", meta.get("channel") or "", duration, tracks[0]
