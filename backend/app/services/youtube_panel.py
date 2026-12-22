"""Read a public watch page's 'Show transcript' panel in an ephemeral browser."""
from __future__ import annotations

from concurrent.futures import Future
import json
from queue import Empty, Queue
import re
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
        "ru": r"^(русский|russian)",
        "es": r"^(español|spanish)",
        "en": r"^(english|английский|inglés)",
    }
    prefix = prefixes.get(lang, r"^(русский|russian)")
    if not re.search(prefix + r"\b", label.strip(), re.I) or re.search(r"перевод|traducido|translated", label, re.I):
        raise PanelInvalid("文字记录当前显示其他语言")
    auto = bool(re.search(r"автоматическ|auto.generated|automátic", label, re.I))
    matched = [t for t in tracks if t[1] == auto]
    if len(matched) == 1:
        return matched
    # English videos frequently publish regional variants (e.g. en-GB + en-US) alongside auto captions.
    if lang == "en" and matched:
        return [matched[0]]
    raise PanelInvalid("无法区分文字记录的人工和自动字幕")


def _select_language(page, menu, segments, tracks, label, lang):
    """Use the public language menu when it opens on the wrong track."""
    try:
        current = identify_panel_track(tracks, label, lang)
    except PanelInvalid:
        current = []
    if not current or (current[0][1] and any(not t[1] for t in tracks)):
        # Prefer the human track over automatic when the menu offers both.
        menu.click()
        choices = page.locator(
            "ytd-menu-service-item-renderer:visible, [role=menuitemradio]:visible, "
            "[role=option]:visible, [role=menuitem]:visible"
        )
        choices.first.wait_for(timeout=2500)
        options = []
        for i, name in enumerate(choices.all_inner_texts()):
            try:
                selected = identify_panel_track(tracks, name, lang)
            except PanelInvalid:
                continue
            options.append((selected[0][1], i, selected))
        if not options:
            if not current:
                raise PanelInvalid("未找到原文文字记录选项")
            page.keyboard.press("Escape")
        else:
            _, choice, target = min(options)
            if current == target:
                page.keyboard.press("Escape")
            else:
                before = segments.all_text_contents()
                choices.nth(choice).click()
                until = time.monotonic() + 5
                while True:
                    page.wait_for_timeout(250)
                    after = segments.all_text_contents()
                    if after and after != before:
                        break
                    if time.monotonic() > until:
                        raise PanelInvalid("等待新的文字记录超时")
                label = menu.inner_text().strip() or menu.get_attribute("aria-label") or ""
                current = identify_panel_track(tracks, label, lang)
                if current != target:
                    raise PanelInvalid("文字记录语言切换未完成")
    return current


def _open_guest():
    from playwright.sync_api import Error, sync_playwright

    pw = sync_playwright().start()
    try:
        for channel in ("chrome", "msedge"):
            try:
                return pw, pw.chromium.launch(channel=channel, headless=True, timeout=6000)
            except Error:
                if channel == "msedge":
                    raise
    except Exception:
        pw.stop()
        raise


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
            video_id, lang, proxy, cancelled, result = job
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
                ctx_key = (lang, proxy or "")
                if ctx_key not in contexts:
                    locale = {"ru": "ru-RU", "es": "es-ES", "en": "en-US", "auto": "en-US"}.get(lang, "en-US")
                    ctx_kwargs: dict = {"locale": locale}
                    pw_proxy = _parse_playwright_proxy(proxy)
                    if pw_proxy:
                        ctx_kwargs["proxy"] = pw_proxy
                    contexts[ctx_key] = browser.new_context(**ctx_kwargs)
                page = contexts[ctx_key].new_page()
                try:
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


def read_panel(video_id: str, lang: str, cancelled, proxy: str = ""):
    global _pending
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or lang not in ("ru", "es", "en", "auto"):
        raise PanelInvalid("视频或语言无效")
    result = Future()
    with _lock:
        if _pending is None:
            _pending = Queue()
            threading.Thread(target=_serve_pages, args=(_pending,), daemon=True, name="public-transcript").start()
        _pending.put_nowait((video_id, lang, (proxy or "").strip(), cancelled, result))
    try:
        return result.result(timeout=95)
    except TimeoutError:
        if result.cancel():
            raise
        # An active request may be displaying an access challenge. Do not race it.
        return result.result()


def _detect_auto_lang(metadata: list, title: str = "", sample_text: str = "") -> str:
    """Detect the video's true spoken language from public caption metadata + title/text cues.
    Handles YouTube auto-dubbed videos that expose multiple ASR tracks (e.g. en + ru)."""
    supported = ("en", "ru", "es")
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
        guessed_title = _guess_text_language(title)
        if guessed_title in manual_codes:
            return guessed_title
        for code in ("en", "ru", "es"):
            if code in manual_codes:
                return code
    guessed = _guess_text_language(sample_text or title)
    if guessed in supported:
        return guessed
    raise PanelInvalid("未能自动识别视频原语言（仅支持英语/俄语/西语）")


def _resolve_panel_auto_lang(
    raw_tracks: list,
    current_lang: str,
    title: str = "",
    sample_text: str = "",
) -> str:
    """Resolve effective language in auto mode without letting an hl=en default panel
    override an unambiguous non-English spoken language from track metadata."""
    supported = ("en", "ru", "es")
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
        # Multi-ASR (auto-dubbed): prefer non-English Cyrillic/Spanish title when present,
        # otherwise accept sample_text only if it belongs to one of the ASR tracks.
        if guessed_title in ("ru", "es") and guessed_title in asr_codes:
            return guessed_title
        if guessed_sample in asr_codes:
            return guessed_sample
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
        if guessed_title in ("ru", "es") and guessed_title in manual_codes:
            return guessed_title
        if current_lang in manual_codes and guessed_title == current_lang:
            return current_lang
        if guessed_sample in manual_codes:
            return guessed_sample
        if current_lang in supported:
            return current_lang
        return _detect_auto_lang(raw_tracks, title=title, sample_text=sample_text)

    if guessed_title in ("ru", "es") and guessed_sample == "en":
        return guessed_title
    if guessed_sample in supported:
        return guessed_sample
    if current_lang in supported:
        return current_lang
    return _detect_auto_lang(raw_tracks, title=title, sample_text=sample_text)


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


def _read_page(page, video_id: str, lang: str, cancelled):
    page.set_default_timeout(10000)
    # A single ordinary watch page is enough. Do not play the video just to read text.
    hl = "en" if lang == "auto" else lang
    response = page.goto(f"https://www.youtube.com/watch?v={video_id}&hl={hl}",
                         wait_until="domcontentloaded", timeout=20000)
    if response and response.status in (401, 403, 429):
        raise PanelRestricted(f"HTTP {response.status}")
    if urlsplit(page.url).hostname != "www.youtube.com":
        raise PanelRestricted("YouTube 要求验证")
    # Some watch pages populate player metadata after DOMContentLoaded.
    try:
        page.wait_for_function("() => window.ytInitialPlayerResponse?.playabilityStatus?.status", timeout=6500)
    except Exception:
        pass
    # Read only the public video and caption metadata. No signed URLs are retained.
    meta = page.evaluate("""() => {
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
        return {
          id: v?.videoId || null,
          title: (v?.title || domTitle || '').trim(),
          channel: (v?.author || domChannel || '').trim(),
          seconds: v?.lengthSeconds || null,
          isoDur,
          status: p?.playabilityStatus?.status || '',
          tracks: (p?.captions?.playerCaptionsTracklistRenderer?.captionTracks || []).map(t =>
            [t.languageCode, t.kind === 'asr', new URL(t.baseUrl).searchParams.has('tlang')])
        };
    }""")
    status = meta.get("status") or ""
    if status in ("AGE_CHECK_REQUIRED", "CONTENT_CHECK_REQUIRED"):
        raise PanelRestricted(status)
    player_login_gate = status == "LOGIN_REQUIRED"
    if parse_qs(urlsplit(page.url).query).get("v") != [video_id]:
        raise PanelInvalid("页面视频不匹配")
    if meta.get("id") and meta.get("id") != video_id:
        raise PanelInvalid("页面视频不匹配")

    raw_tracks = meta.get("tracks") or []
    effective_lang = ""
    tracks: list = []
    if raw_tracks:
        effective_lang = _detect_auto_lang(raw_tracks, title=meta.get("title") or "") if lang == "auto" else lang
        tracks = [t for t in raw_tracks if not t[2] and t[0].lower().replace("_", "-").split("-")[0] == effective_lang]
        if not tracks and not player_login_gate:
            if lang != "auto":
                try:
                    actual_lang = _detect_auto_lang(raw_tracks, title=meta.get("title") or "")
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
    page.evaluate("() => document.querySelector('video')?.pause()")
    button = page.locator("ytd-video-description-transcript-section-renderer button:visible").or_(
        page.get_by_role("button", name=re.compile(
            r"^(Показать текст видео|Mostrar transcripción|Show transcript|内容转文字|显示文字记录|顯示文字記錄)$", re.I))
    ).first
    expand = page.locator("#description-inline-expander #expand:visible, #description #expand:visible").first
    try:
        button.or_(expand).first.wait_for(timeout=12000)
        if not button.is_visible():
            expand.click()
            button.wait_for(state="visible", timeout=6000)
    except Exception as exc:
        if player_login_gate:
            raise PanelRestricted("LOGIN_REQUIRED") from exc
        raise PanelInvalid("公开页面未找到文字记录入口") from exc

    if cancelled():
        raise InterruptedError
    panel_json_payloads: list[dict] = []

    def _on_panel_response(resp) -> None:
        try:
            url = resp.url
            if ("youtubei/v1/get_panel" in url or "youtubei/v1/get_transcript" in url) and resp.status == 200:
                body = resp.text()
                if "transcriptSegment" in body:
                    panel_json_payloads.append(json.loads(body))
        except Exception:
            pass

    page.on("response", _on_panel_response)
    try:
        button.click()
        segments = page.locator("transcript-segment-view-model:visible, ytd-transcript-segment-renderer:visible")
        try:
            segments.first.wait_for(timeout=12000)
        except Exception as exc:
            if player_login_gate:
                raise PanelRestricted("LOGIN_REQUIRED") from exc
            raise PanelInvalid("文字记录面板未加载出内容") from exc

        # Refresh DOM title/channel if initial meta lacked them (e.g. LOGIN_REQUIRED watch page)
        if not meta.get("title") or not meta.get("channel"):
            extra = page.evaluate("""() => ({
                title: (document.querySelector('h1.ytd-watch-metadata yt-formatted-string, h1.title yt-formatted-string')?.textContent || document.title || '').replace(/\\s*-\\s*YouTube\\s*$/, '').trim(),
                channel: (document.querySelector('#owner #channel-name a, ytd-channel-name a')?.textContent || '').trim(),
                isoDur: document.querySelector('meta[itemprop="duration"]')?.getAttribute('content') || '',
            })""")
            meta["title"] = meta.get("title") or extra.get("title") or ""
            meta["channel"] = meta.get("channel") or extra.get("channel") or ""
            meta["isoDur"] = meta.get("isoDur") or extra.get("isoDur") or ""

        def _extract_rows():
            return segments.evaluate_all("""els => els.map(el => {
                const tsEl = el.querySelector('.ytwTranscriptSegmentViewModelTimestamp, .segment-timestamp, [class*="Timestamp"]:not([class*="A11y"])');
                const txtEl = el.querySelector('span[role=text], yt-formatted-string.segment-text, .segment-text, .yt-core-attributed-string');
                let ts = tsEl?.textContent?.trim() || '';
                let txt = txtEl?.textContent?.trim() || '';
                if (!ts || !txt) {
                    const lines = (el.innerText || '').split(/\\n+/).map(s => s.trim()).filter(Boolean);
                    if (!ts && lines.length && /^(?:\\d+:)?\\d+:[0-5]\\d$/.test(lines[0])) {
                        ts = lines[0];
                    }
                    if (!txt && lines.length >= 2) {
                        const tail = lines.filter(l => l !== ts && !/^\\d+\\s*(seconds?|minutes?|hours?|секунд|минут|час)/i.test(l));
                        txt = tail.join(' ').trim();
                    }
                }
                return [ts, txt];
            })""")

        # For lang='auto', disambiguate multi-ASR/auto-dubbed or empty-metadata pages
        # without letting an hl=en default translated subtitle override a known spoken language.
        if lang == "auto":
            sample_rows = _extract_rows()[:30]
            sample_text = " ".join(r[1] for r in sample_rows if r and len(r) > 1 and r[1])
            effective_lang = _resolve_panel_auto_lang(
                raw_tracks,
                effective_lang,
                title=meta.get("title") or "",
                sample_text=sample_text,
            )
            if raw_tracks:
                matched = [
                    t for t in raw_tracks
                    if not t[2] and t[0].lower().replace("_", "-").split("-")[0] == effective_lang
                ]
                if matched:
                    tracks = matched

        if len(raw_tracks) > 1 or (not raw_tracks and effective_lang):
            # Confirm the visible menu choice when footer selector is shown.
            menu = page.locator(
                "ytd-transcript-footer-renderer button:visible, "
                "ytd-transcript-renderer #footer [role=button]:visible, "
                "transcript-footer-view-model button:visible"
            ).first
            if menu.is_visible():
                label = menu.inner_text().strip() or menu.get_attribute("aria-label") or ""
                menu_tracks = tracks or [[effective_lang, False, False], [effective_lang, True, False]]
                tracks = _select_language(page, menu, segments, menu_tracks, label, effective_lang)
            elif len(raw_tracks) > 1 and (len(tracks) != 1 or effective_lang == "es"):
                tracks = [_unlabelled_track(raw_tracks, effective_lang)]

        if not tracks:
            tracks = [[effective_lang, None, False]]

        duration = int(meta["seconds"]) * 1000 if meta.get("seconds") else _parse_iso_duration_ms(meta.get("isoDur") or "")

        # Prefer exact millisecond timestamps already delivered in the public get_panel / get_transcript JSON
        # (eliminates the -500ms..-960ms floor-second truncation present in rendered DOM labels).
        cues = None
        for payload in reversed(panel_json_payloads):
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
                    page.wait_for_timeout(400)
                    continue
                page.wait_for_timeout(300)
                cur_count = segments.count()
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
    finally:
        try:
            page.remove_listener("response", _on_panel_response)
        except Exception:
            pass
