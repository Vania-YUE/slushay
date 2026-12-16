"""Multi-level YouTube caption & word-timestamp acquisition, 3-stage verification, and trilingual pipeline."""
from __future__ import annotations

import asyncio
import difflib
import os
import re
import statistics
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import httpx
from requests import Session
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
)

from app.db import get_conn, utc_now
from app.services import asr
from app.services.captions import (
    ParsedCue,
    PreparedSentence,
    TimedWord,
    align_words_to_sentences,
    clean_caption_text,
    norm_match_token,
    parse_captions,
    parse_json3_payload,
)
from app.services.segmenter import SemanticSentenceSegmenter

_ACTIVE_JOB_CTX: ContextVar[dict[str, Any] | None] = ContextVar("_ACTIVE_JOB_CTX", default=None)

YT_URL_PATTERNS = [
    re.compile(r"(?:[?&]v=|/v/|/embed/|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})(?:[?&#/]|$)"),
    re.compile(r"youtube\.com/watch\?(?:[^#]*&)?v=([A-Za-z0-9_-]{11})(?:[?&#]|$)"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
]


class InvalidTrack(ValueError):
    pass


class NoSource(ValueError):
    pass


@dataclass
class TrackBundle:
    video_id: str
    course_lang: str
    language_code: str
    is_generated: bool
    extractor_level: str
    title: str = ""
    channel: str = ""
    duration_ms: int = 0
    raw_cues: list[ParsedCue] = field(default_factory=list)
    sentences: list[PreparedSentence] = field(default_factory=list)
    aux_zh_cues: list[ParsedCue] = field(default_factory=list)
    aux_en_cues: list[ParsedCue] = field(default_factory=list)
    verification_level: str = "stage2_structural_semantic"
    verification_summary: str = ""
    word_timing_source: str = ""
    word_timing_coverage: float = 0.0
    job_id: str = ""


def extract_youtube_id(raw_url: str) -> str:
    raw = (raw_url or "").strip()
    if not raw:
        raise ValueError("请输入 YouTube 视频链接或 11 位视频 ID")
    # Support pasted share text that contains a URL among extra words
    url_match = re.search(r"https?://\S+", raw)
    candidate = url_match.group(0).rstrip(".,);]>\"'") if url_match else raw
    lower = candidate.lower()
    if "youtube.com/playlist" in lower and "v=" not in lower:
        raise ValueError("当前提供的是播放列表链接，请粘贴具体单个视频的 YouTube 链接")
    for pat in YT_URL_PATTERNS:
        m = pat.search(candidate)
        if m:
            return m.group(1)
    raise ValueError("无法从链接中识别有效的 YouTube 视频 ID（支持 watch?v=、youtu.be/、shorts/、live/、embed/ 或 11 位 ID）")


class TimedSession(Session):
    duration = 0
    actual_id = None
    title = ""
    channel = ""

    def request(self, *args, **kwargs):
        kwargs["timeout"] = (8, 18)
        result = super().request(*args, **kwargs)
        if "/youtubei/v1/player" in result.url and result.ok:
            try:
                meta = result.json().get("videoDetails", {})
                self.duration = int(meta.get("lengthSeconds") or 0) * 1000
                self.actual_id = meta.get("videoId")
                self.title = str(meta.get("title") or "").strip()
                self.channel = str(meta.get("author") or "").strip()
            except Exception:
                pass
        return result


def base(code: str) -> str:
    return (code or "").lower().replace("_", "-").split("-")[0]


def _lang_rank(code: str, target_lang: str) -> int:
    norm = (code or "").lower().replace("_", "-")
    t = (target_lang or "ru").lower()
    if norm == t:
        return 0
    if norm.startswith(f"{t}-"):
        return 1
    return -1


def choose(tracks, lang):
    """Preserve strict unit-test contract for direct track selection."""
    originals = {base(t.language_code) for t in tracks if t.is_generated}
    if originals and lang not in originals:
        raise NoSource("视频原声轨与课程语言不符，请检查俄语或西语选择")
    options = [t for t in tracks if base(t.language_code) == lang]
    if not options:
        raise NoSource("没有匹配课程语言的原文字幕")
    return sorted(options, key=lambda t: (t.is_generated, t.language_code != lang))


def parse(source):
    return [ParsedCue(i, round(s.start * 1000), round((s.start + s.duration) * 1000), s.text) for i, s in enumerate(source.snippets)]


def verify(source, cues, yt, lang, duration):
    if source.video_id != yt or base(source.language_code) != lang:
        raise InvalidTrack("视频 ID 或语言不匹配")
    if not cues or len(source.snippets) != len(cues):
        raise InvalidTrack("字幕为空或条数不符")
    previous = -1
    for i, (s, c) in enumerate(zip(source.snippets, cues)):
        if not c.text.strip() or c.text != s.text or c.cue_index != i:
            raise InvalidTrack(f"第 {i + 1} 条原文缺失或错位")
        if not (0 <= c.start_ms < c.end_ms and c.start_ms >= previous):
            raise InvalidTrack(f"第 {i + 1} 条时间无效或乱序")
        if abs(s.start * 1000 - c.start_ms) > 0.501 or abs((c.end_ms - c.start_ms) - s.duration * 1000) > 1.001:
            raise InvalidTrack(f"第 {i + 1} 条与原轨时间不符")
        if duration and c.end_ms > duration + 5000:
            raise InvalidTrack("字幕尾部超出视频时长")
        previous = c.start_ms
    text = " ".join(c.text for c in cues)
    ru = len(re.findall("[А-Яа-яЁё]", text))
    latin = len(re.findall("[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if (lang == "ru" and ru <= latin) or (lang == "es" and latin <= ru):
        raise InvalidTrack("字幕文字与课程语言不符")


def fetch_youtube_metadata(yt_id: str) -> dict[str, Any]:
    meta: dict[str, Any] = {"title": "", "channel": "", "duration_ms": 0}
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={yt_id}", "format": "json"},
            timeout=6.0,
        )
        if r.status_code == 200:
            data = r.json()
            meta["title"] = str(data.get("title") or "").strip()
            meta["channel"] = str(data.get("author_name") or "").strip()
    except Exception:
        pass
    return meta


def _json3_url(track_url: str) -> str:
    parts = urlsplit(track_url)
    q = parse_qs(parts.query)
    q["fmt"] = ["json3"]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q, doseq=True), parts.fragment))


def _is_valid_source_track(track_url: str, yt_id: str, expected_base_lang: str) -> bool:
    if not track_url:
        return True
    args = parse_qs(urlsplit(track_url).query)
    if "tlang" in args:
        return False
    if args.get("v") and args.get("v") != [yt_id]:
        return False
    url_langs = args.get("lang") or []
    if url_langs and base(url_langs[0]) != base(expected_base_lang):
        return False
    return True


def _fetch_yta_track(session: Session, track: Any, yt_id: str) -> tuple[list[ParsedCue], list[TimedWord]]:
    if not _is_valid_source_track(getattr(track, "_url", ""), yt_id, track.language_code):
        raise InvalidTrack("字幕轨来源与视频或语言不符")

    # Prefer fmt=json3 for real word-level tOffsetMs offsets
    url = getattr(track, "_url", "")
    if url:
        try:
            resp = session.get(_json3_url(url), timeout=12)
            if resp.ok and resp.text.strip().startswith("{"):
                cues, words = parse_json3_payload(resp.json())
                if cues:
                    return cues, words
        except Exception:
            pass

    fetched = track.fetch()
    raw_cues = [
        ParsedCue(i, max(0, round(s.start * 1000)), max(round(s.start * 1000) + 120, round((s.start + s.duration) * 1000)), clean_caption_text(s.text))
        for i, s in enumerate(fetched.snippets)
        if clean_caption_text(s.text)
    ]
    return raw_cues, []


def _compare_tracks_stage3(manual_sentences: list[PreparedSentence], asr_words: list[TimedWord]) -> tuple[float, int | None]:
    if not manual_sentences or not asr_words:
        return 0.0, None
    cap_words: list[TimedWord] = []
    for s in manual_sentences:
        for w in s.words:
            if w.timing_source in ("caption", "aligned", "asr"):
                cap_words.append(w)
    if not cap_words:
        return 0.0, None

    matched = 0
    drifts: list[int] = []
    total = 0
    for s in manual_sentences:
        toks = [norm_match_token(w.text) for w in s.words if norm_match_token(w.text)]
        total += len(toks)
        win = [w for w in asr_words if s.start_ms - 1800 <= w.start_ms <= s.end_ms + 1800]
        if not win or not toks:
            continue
        sm = difflib.SequenceMatcher(None, toks, [norm_match_token(w.text) for w in win], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                matched += i2 - i1
                for k in range(i2 - i1):
                    if i1 + k < len(s.words) and s.words[i1 + k].timing_source == "caption":
                        drifts.append(abs(s.words[i1 + k].start_ms - win[j1 + k].start_ms))

    ratio = round(matched / max(1, total), 3)
    med = int(statistics.median(drifts)) if drifts else None
    return ratio, med


def _verify_bundle_stage1(bundle: TrackBundle) -> None:
    if not bundle.sentences:
        raise InvalidTrack("未提取到有效字幕句子")
    if bundle.duration_ms and bundle.sentences[-1].end_ms > bundle.duration_ms + 18000:
        raise InvalidTrack("字幕尾部明显超出视频总时长")
    text = " ".join(s.text for s in bundle.sentences)
    ru = len(re.findall(r"[А-Яа-яЁё]", text))
    latin = len(re.findall(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if len(text) >= 24:
        if bundle.course_lang == "ru" and ru <= latin:
            raise InvalidTrack("提取到的字幕文字与俄语课程不符")
        if bundle.course_lang == "es" and latin <= ru:
            raise InvalidTrack("提取到的字幕文字与西班牙语课程不符")


def _build_bundle_from_tracks(
    *,
    yt_id: str,
    course_lang: str,
    track_lang: str,
    is_generated: bool,
    extractor_level: str,
    raw_cues: list[ParsedCue],
    words: list[TimedWord],
    companion_asr_words: list[TimedWord],
    aux_zh: list[ParsedCue],
    aux_en: list[ParsedCue],
    title: str,
    channel: str,
    duration_ms: int,
    job_id: str,
) -> TrackBundle:
    if words:
        sentences = SemanticSentenceSegmenter(course_lang).segment(raw_cues, words)
        word_source = "caption"
        coverage = sum(w.timing_source != "estimated" for w in words) / max(1,sum(len(c.text.split()) for c in raw_cues))
        ver_level = "stage2_structural_semantic"
        ver_msg = f"YouTube 自动字幕 ({track_lang}) · {len(sentences)} 句 · 含精确词级时间戳"
    else:
        sentences = SemanticSentenceSegmenter(course_lang).segment(raw_cues)
        if companion_asr_words:
            coverage = align_words_to_sentences(sentences, companion_asr_words, course_lang, source_tag="caption")
            word_source = "caption" if coverage >= 0.4 else "estimated"
            overlap, med_drift = _compare_tracks_stage3(sentences, companion_asr_words)
            ver_level = "stage3_dual_track"
            drift_s = f"，偏差 {med_drift}ms" if med_drift is not None else ""
            ver_msg = (
                f"YouTube 人工字幕 ({track_lang}) · {len(sentences)} 句 · "
                f"三级双轨交叉复验（对齐 {int(coverage * 100)}%{drift_s}）"
            )
        else:
            coverage = 0.0
            word_source = "estimated"
            ver_level = "stage2_structural_semantic"
            kind = "自动" if is_generated else "人工"
            ver_msg = f"YouTube {kind}字幕 ({track_lang}) · {len(sentences)} 句（句级时间轴）"

    bundle = TrackBundle(
        video_id=yt_id,
        course_lang=course_lang,
        language_code=track_lang,
        is_generated=is_generated,
        extractor_level=extractor_level,
        title=title,
        channel=channel,
        duration_ms=duration_ms,
        raw_cues=raw_cues,
        sentences=sentences,
        aux_zh_cues=aux_zh,
        aux_en_cues=aux_en,
        verification_level=ver_level,
        verification_summary=ver_msg,
        word_timing_source=word_source,
        word_timing_coverage=round(coverage, 3),
        job_id=job_id,
    )
    _verify_bundle_stage1(bundle)
    return bundle


def _retrieve_via_ytdlp(yt_id: str, lang: str, job_id: str, update_cb: Callable[[str, int, str], None] | None) -> TrackBundle | None:
    import yt_dlp

    ydl_opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 18,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
    except Exception as exc:
        raise NoSource(asr.classify_ytdlp_error(str(exc))) from exc

    title = str(info.get("title") or "").strip()
    channel = str(info.get("uploader") or info.get("channel") or "").strip()
    duration_ms = int((info.get("duration") or 0) * 1000)

    def _pick_formats(sub_map: dict | None, expected_base: str) -> tuple[str, list[dict]] | None:
        if not isinstance(sub_map, dict):
            return None
        matched_keys = [k for k in sub_map if _lang_rank(k, expected_base) >= 0]
        matched_keys.sort(key=lambda k: _lang_rank(k, expected_base))
        for k in matched_keys:
            fmts = [
                f for f in (sub_map.get(k) or [])
                if isinstance(f, dict) and f.get("url") and "tlang=" not in str(f.get("url"))
            ]
            if fmts:
                return k, fmts
        return None

    def _download_fmts(fmts: list[dict]) -> tuple[list[ParsedCue], list[TimedWord]]:
        priority = {"json3": 0, "vtt": 1, "srv3": 2, "ttml": 3, "srv1": 4}
        ordered = sorted(fmts, key=lambda f: priority.get(str(f.get("ext", "")).lower(), 99))
        for f in ordered:
            ext = str(f.get("ext", "")).lower()
            try:
                r = httpx.get(str(f["url"]), timeout=14.0, follow_redirects=True)
                if r.status_code != 200 or not r.text.strip():
                    continue
                if ext == "json3" or r.text.lstrip().startswith("{"):
                    cues, words = parse_json3_payload(r.json())
                    if cues:
                        return cues, words
                elif ext in ("vtt", "srt"):
                    _, cues = parse_captions(r.text, "auto")
                    if cues:
                        return cues, []
            except Exception:
                continue
        return [], []

    manual_pick = _pick_formats(info.get("subtitles"), lang)
    auto_pick = _pick_formats(info.get("automatic_captions"), lang)

    aux_zh: list[ParsedCue] = []
    aux_en: list[ParsedCue] = []
    zh_pick = _pick_formats(info.get("subtitles"), "zh")
    en_pick = _pick_formats(info.get("subtitles"), "en")
    if zh_pick:
        aux_zh, _ = _download_fmts(zh_pick[1])
    if en_pick:
        aux_en, _ = _download_fmts(en_pick[1])

    # Fallback secondary translation tracks only from automatic_captions (never used as primary source track)
    auto_map = info.get("automatic_captions") or {}
    if not aux_zh:
        for zkey in ("zh-Hans", "zh-CN", "zh", "zh-Hant"):
            zfmts = [f for f in (auto_map.get(zkey) or []) if isinstance(f, dict) and f.get("url")]
            if zfmts:
                aux_zh, _ = _download_fmts(zfmts)
                if aux_zh:
                    break
    if not aux_en:
        for ekey in ("en", "en-US", "en-GB"):
            efmts = [f for f in (auto_map.get(ekey) or []) if isinstance(f, dict) and f.get("url")]
            if efmts:
                aux_en, _ = _download_fmts(efmts)
                if aux_en:
                    break

    if manual_pick:
        m_cues, m_words = _download_fmts(manual_pick[1])
        if m_cues:
            asr_words: list[TimedWord] = []
            if auto_pick:
                _, asr_words = _download_fmts(auto_pick[1])
            return _build_bundle_from_tracks(
                yt_id=yt_id,
                course_lang=lang,
                track_lang=manual_pick[0],
                is_generated=False,
                extractor_level="L3_ytdlp_manual",
                raw_cues=m_cues,
                words=m_words,
                companion_asr_words=asr_words,
                aux_zh=aux_zh,
                aux_en=aux_en,
                title=title,
                channel=channel,
                duration_ms=duration_ms,
                job_id=job_id,
            )

    if auto_pick:
        a_cues, a_words = _download_fmts(auto_pick[1])
        if a_cues:
            return _build_bundle_from_tracks(
                yt_id=yt_id,
                course_lang=lang,
                track_lang=auto_pick[0],
                is_generated=True,
                extractor_level="L3_ytdlp_auto",
                raw_cues=a_cues,
                words=a_words,
                companion_asr_words=[],
                aux_zh=aux_zh,
                aux_en=aux_en,
                title=title,
                channel=channel,
                duration_ms=duration_ms,
                job_id=job_id,
            )

    # No matching captions via yt-dlp -> update metadata context before falling back to L4 ASR
    if update_cb and title:
        update_cb("transcribing_audio", 20, "该视频暂无原语言字幕，准备下载音轨执行本地语音识别…")
    return TrackBundle(
        video_id=yt_id,
        course_lang=lang,
        language_code=lang,
        is_generated=True,
        extractor_level="NO_CAPTIONS_META",
        title=title,
        channel=channel,
        duration_ms=duration_ms,
        job_id=job_id,
    )


def retrieve_asr_word_stream(yt_id: str, lang: str) -> list[TimedWord]:
    """Best-effort fetch of JSON3 auto-generated word offsets to enrich historical lessons without altering text."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return []  # Offline tests supply word streams by replacing this fetcher.
    try:
        with TimedSession() as session:
            tracks = list(YouTubeTranscriptApi(http_client=session).list(yt_id))
            auto_opts = [t for t in tracks if _lang_rank(t.language_code, lang) >= 0 and t.is_generated]
            auto_opts.sort(key=lambda t: _lang_rank(t.language_code, lang))
            for t in auto_opts:
                _, words = _fetch_yta_track(session, t, yt_id)
                if words:
                    return words
    except Exception:
        pass
    return []


def retrieve(yt: str, lang: str):
    """Unified 4-level YouTube caption & word-timestamp retriever.
    Level 1: YouTubeTranscriptApi manual track (+ companion JSON3 word alignment)
    Level 2: YouTubeTranscriptApi auto-generated JSON3 track with real tOffsetMs word offsets
    Level 3: yt-dlp subtitle extractor fallback (handles RequestBlocked & diverse formats)
    Level 4: faster-whisper CPU INT8 local speech recognition for captionless videos
    """
    ctx = _ACTIVE_JOB_CTX.get() or {}
    job_id = str(ctx.get("job_id") or uuid4().hex)
    update_cb: Callable[[str, int, str], None] | None = ctx.get("update_cb")

    meta = fetch_youtube_metadata(yt)
    title = meta["title"]
    channel = meta["channel"]
    duration_ms = 0

    yta_blocked = False
    try:
        with TimedSession() as session:
            tracks = list(YouTubeTranscriptApi(http_client=session).list(yt))
            if session.actual_id and session.actual_id != yt:
                raise InvalidTrack("视频 ID 不匹配")
            duration_ms = session.duration or 0
            title = session.title or title
            channel = session.channel or channel

            manual_tracks = [t for t in tracks if _lang_rank(t.language_code, lang) >= 0 and not t.is_generated and _is_valid_source_track(getattr(t, "_url", ""), yt, t.language_code)]
            auto_tracks = [t for t in tracks if _lang_rank(t.language_code, lang) >= 0 and t.is_generated and _is_valid_source_track(getattr(t, "_url", ""), yt, t.language_code)]
            manual_tracks.sort(key=lambda t: _lang_rank(t.language_code, lang))
            auto_tracks.sort(key=lambda t: _lang_rank(t.language_code, lang))

            # Optional human aux tracks (strictly manual first, secondary tlang fallback if needed)
            aux_zh: list[ParsedCue] = []
            aux_en: list[ParsedCue] = []
            for aux_lang, dest in (("zh", aux_zh), ("en", aux_en)):
                cand = [t for t in tracks if base(t.language_code) == aux_lang and not t.is_generated and _is_valid_source_track(getattr(t, "_url", ""), yt, t.language_code)]
                if cand:
                    try:
                        ac, _ = _fetch_yta_track(session, cand[0], yt)
                        dest.extend(ac)
                    except Exception:
                        pass

            primary_src_for_aux = (manual_tracks or auto_tracks or [None])[0]
            if primary_src_for_aux is not None and getattr(primary_src_for_aux, "is_translatable", False):
                tl_codes = {tl.language_code for tl in getattr(primary_src_for_aux, "translation_languages", [])}
                if not aux_zh:
                    for zc in ("zh-Hans", "zh-CN", "zh"):
                        if zc in tl_codes:
                            try:
                                tr_sn = primary_src_for_aux.translate(zc).fetch()
                                aux_zh.extend(
                                    ParsedCue(i, max(0, round(s.start * 1000)), max(round(s.start * 1000) + 120, round((s.start + s.duration) * 1000)), clean_caption_text(s.text))
                                    for i, s in enumerate(tr_sn.snippets)
                                    if clean_caption_text(s.text)
                                )
                                break
                            except Exception:
                                pass
                if not aux_en:
                    for ec in ("en", "en-US"):
                        if ec in tl_codes:
                            try:
                                tr_sn = primary_src_for_aux.translate(ec).fetch()
                                aux_en.extend(
                                    ParsedCue(i, max(0, round(s.start * 1000)), max(round(s.start * 1000) + 120, round((s.start + s.duration) * 1000)), clean_caption_text(s.text))
                                    for i, s in enumerate(tr_sn.snippets)
                                    if clean_caption_text(s.text)
                                )
                                break
                            except Exception:
                                pass

            if manual_tracks:
                for m_track in manual_tracks:
                    try:
                        m_cues, m_words = _fetch_yta_track(session, m_track, yt)
                        if not m_cues:
                            continue
                        asr_words: list[TimedWord] = []
                        if auto_tracks:
                            try:
                                _, asr_words = _fetch_yta_track(session, auto_tracks[0], yt)
                            except Exception:
                                asr_words = []
                        return _build_bundle_from_tracks(
                            yt_id=yt,
                            course_lang=lang,
                            track_lang=m_track.language_code,
                            is_generated=False,
                            extractor_level="L1_manual",
                            raw_cues=m_cues,
                            words=m_words,
                            companion_asr_words=asr_words,
                            aux_zh=aux_zh,
                            aux_en=aux_en,
                            title=title,
                            channel=channel,
                            duration_ms=duration_ms,
                            job_id=job_id,
                        )
                    except RequestBlocked:
                        yta_blocked = True
                        break
                    except Exception:
                        continue

            if auto_tracks and not yta_blocked:
                for a_track in auto_tracks:
                    try:
                        a_cues, a_words = _fetch_yta_track(session, a_track, yt)
                        if not a_cues:
                            continue
                        return _build_bundle_from_tracks(
                            yt_id=yt,
                            course_lang=lang,
                            track_lang=a_track.language_code,
                            is_generated=True,
                            extractor_level="L2_auto",
                            raw_cues=a_cues,
                            words=a_words,
                            companion_asr_words=[],
                            aux_zh=aux_zh,
                            aux_en=aux_en,
                            title=title,
                            channel=channel,
                            duration_ms=duration_ms,
                            job_id=job_id,
                        )
                    except RequestBlocked:
                        yta_blocked = True
                        break
                    except Exception:
                        continue
    except (TranscriptsDisabled, NoTranscriptFound):
        pass
    except RequestBlocked:
        yta_blocked = True
    except VideoUnavailable as exc:
        raise NoSource("视频不可访问或已下架") from exc
    except InvalidTrack:
        raise
    except Exception:
        yta_blocked = True

    # Level 3: yt-dlp extractor fallback
    ytdlp_res = _retrieve_via_ytdlp(yt, lang, job_id, update_cb)
    if ytdlp_res and ytdlp_res.extractor_level != "NO_CAPTIONS_META":
        return ytdlp_res
    if ytdlp_res and ytdlp_res.extractor_level == "NO_CAPTIONS_META":
        title = ytdlp_res.title or title
        channel = ytdlp_res.channel or channel
        duration_ms = ytdlp_res.duration_ms or duration_ms

    # Level 4: Local CPU INT8 faster-whisper ASR for captionless videos
    if os.environ.get("SLUSHAY_DISABLE_ASR") == "1" or (
        os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("SLUSHAY_ALLOW_TEST_ASR") != "1"
    ):
        raise NoSource("未提供原语言字幕（本地语音识别已禁用）")

    if update_cb:
        update_cb("transcribing_audio", 22, "视频无现成原语言字幕，正在下载音轨进行本地语音识别…")

    audio_path = None
    try:
        audio_path, dl_meta = asr.download_youtube_audio(yt, job_id)
        title = dl_meta.get("title") or title
        channel = dl_meta.get("channel") or channel
        duration_ms = dl_meta.get("duration_ms") or duration_ms
        if update_cb:
            update_cb("transcribing_audio", 30, "音轨就绪，正在使用 faster-whisper 本地语音识别…")

        def _asr_prog(pct: int, msg: str) -> None:
            if update_cb:
                scaled = 30 + int(pct * 0.38)  # 30..68%
                update_cb("transcribing_audio", scaled, msg)

        raw_cues, words, dur_out, avg_conf = asr.transcribe_audio_with_whisper(
            audio_path,
            lang,
            duration_ms=duration_ms,
            progress_cb=_asr_prog,
        )
        duration_ms = dur_out or duration_ms
        if not raw_cues or not words:
            raise NoSource("本地语音识别未能检测到可辨识的对应语言语音内容")

        sentences = SemanticSentenceSegmenter(lang).segment(raw_cues, words)
        bundle = TrackBundle(
            video_id=yt,
            course_lang=lang,
            language_code=lang,
            is_generated=True,
            extractor_level="L4_local_asr",
            title=title,
            channel=channel,
            duration_ms=duration_ms,
            raw_cues=raw_cues,
            sentences=sentences,
            verification_level="stage3_local_asr",
            verification_summary=f"本地语音识别 (Whisper base INT8 · {len(sentences)} 句 · 置信度 {int(avg_conf * 100)}%)",
            word_timing_source="asr",
            word_timing_coverage=1.0,
            job_id=job_id,
        )
        _verify_bundle_stage1(bundle)
        return bundle
    finally:
        asr.cleanup_audio_file(audio_path)


def enqueue(conn, tasks, video, action: str = "full", force: bool = False):
    if video["caption_state"] in ("fetching", "checking") and action == "full":
        return
    job = uuid4().hex
    stage = "translating_zh" if action == "retranslate" else ("aligning_words" if action == "align_words" else ("verifying_captions" if action == "verify_audio" else "parsing_video"))
    prog = 75 if action == "retranslate" else 5
    msg = {
        "retranslate": "正在生成中文与英文翻译…",
        "align_words": "正在补全单词级时间戳…",
        "verify_audio": "正在执行音频抽样复验…",
    }.get(action, "正在解析视频信息与字幕轨道…")
    conn.execute(
        """
        UPDATE videos
        SET caption_job = ?,
            caption_state = 'fetching',
            pipeline_stage = ?,
            pipeline_progress = ?,
            caption_message = ?
        WHERE id = ?
        """,
        (job, stage, prog, msg, video["id"]),
    )
    tasks.add_task(process, dict(video), job, action, force)


def process(video: dict[str, Any], job: str, action: str = "full", force: bool = False):
    from app.routers.captions import (
        _upsert_tokens_for_sentence,
        ingest_sentences_for_video,
        save_raw_words,
    )
    from app.services.translation import translate_video_sentences

    vid = video["id"]
    yt = video["youtube_id"]
    lang = video.get("language_code") or "ru"

    def mark(
        state: str,
        msg: str = "",
        *,
        stage: str | None = None,
        progress: int | None = None,
        clear_job: bool = False,
    ) -> int:
        with get_conn() as conn:
            sets = ["caption_state = ?", "caption_message = ?", "updated_at = ?"]
            vals: list[Any] = [state, msg, utc_now()]
            if stage is not None:
                sets.append("pipeline_stage = ?")
                vals.append(stage)
            if progress is not None:
                sets.append("pipeline_progress = ?")
                vals.append(max(0, min(100, int(progress))))
            if clear_job:
                sets.append("caption_job = ''")
            vals.extend([vid, job])
            return conn.execute(
                f"UPDATE videos SET {', '.join(sets)} WHERE id = ? AND caption_job = ?",
                vals,
            ).rowcount

    def update_progress(stage: str, pct: int, msg: str) -> None:
        mark("fetching", msg, stage=stage, progress=pct, clear_job=False)

    token = _ACTIVE_JOB_CTX.set({"job_id": job, "update_cb": update_progress})
    try:
        if action in ("auto_repair", "retranslate", "align_words", "verify_audio"):
            with get_conn() as conn:
                vrow = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
                if not vrow:
                    return
                sents = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC", (vid,)).fetchall()
                ]
                tok_stats = conn.execute(
                    """
                    SELECT COUNT(*) AS total_non_punct,
                           SUM(CASE WHEN timing_source IN ('caption', 'aligned', 'asr') THEN 1 ELSE 0 END) AS real_cnt
                    FROM token_occurrences
                    WHERE video_id = ? AND is_punctuation = 0
                    """,
                    (vid,),
                ).fetchone()
                has_real_words = bool(tok_stats and tok_stats["total_non_punct"] and (tok_stats["real_cnt"] or 0) > 0)
                missing_trans = sum(1 for s in sents if not s["text_zh"] or not s["text_en"])

            # Repair missing metadata title if placeholder
            if not vrow["title"] or f"({yt})" in vrow["title"]:
                meta = fetch_youtube_metadata(yt)
                if meta["title"]:
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE videos SET title = ?, channel = COALESCE(NULLIF(channel, ''), ?) WHERE id = ?",
                            (meta["title"], meta["channel"], vid),
                        )

            # If historical lesson has no sentences at all, promote to full fetch
            if not sents and action == "auto_repair":
                action = "full"
            else:
                if action in ("align_words", "auto_repair") and (force or not has_real_words):
                    mark("checking", "正在获取词级时间戳并对齐已有句子…", stage="aligning_words", progress=60)
                    asr_words = retrieve_asr_word_stream(yt, lang)
                    if not asr_words and action == "align_words":
                        audio_p = None
                        try:
                            audio_p, _ = asr.download_youtube_audio(yt, f"align_{job}")
                            _, asr_words, _, _ = asr.transcribe_audio_with_whisper(audio_p, lang, vrow["duration_ms"])
                            word_src = "asr"
                        finally:
                            asr.cleanup_audio_file(audio_p)
                    else:
                        word_src = "caption"

                    if asr_words:
                        prepared = [
                            PreparedSentence(start_ms=s["start_ms"], end_ms=s["end_ms"], text=s["text_ru"])
                            for s in sents
                        ]
                        cov = align_words_to_sentences(prepared, asr_words, lang, source_tag=word_src)
                        if cov > 0:
                            with get_conn() as conn:
                                for s_row, ps in zip(sents, prepared):
                                    conn.execute(
                                        "UPDATE sentences SET timing_source = ? WHERE id = ?",
                                        (ps.timing_source, s_row["id"]),
                                    )
                                    _upsert_tokens_for_sentence(
                                        conn, vid, s_row["id"], s_row["text_ru"], lang, aligned_words=ps.words
                                    )
                                save_raw_words(conn,vid,[w for ps in prepared for w in ps.words])
                                conn.execute(
                                    """
                                    UPDATE videos
                                    SET word_timing_source = ?,
                                        word_timing_coverage = ?,
                                        verification_level = CASE WHEN verification_level='' THEN 'stage3_dual_track' ELSE verification_level END,
                                        updated_at = ?
                                    WHERE id = ?
                                    """,
                                    (word_src, round(cov, 3), utc_now(), vid),
                                )

                if action == "verify_audio":
                    mark("checking", "正在下载音频抽样校验字幕准确率与时间精度…", stage="verifying_captions", progress=70)
                    with get_conn() as conn:
                        rows_s = [dict(r) for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index", (vid,)).fetchall()]
                        toks = conn.execute("SELECT * FROM token_occurrences WHERE video_id = ? ORDER BY sentence_id, token_index", (vid,)).fetchall()
                        tok_map: dict[int, list[dict]] = {}
                        for t in toks:
                            tok_map.setdefault(t["sentence_id"], []).append(dict(t))
                        for r in rows_s:
                            r["tokens"] = tok_map.get(r["id"], [])
                    ver = asr.verify_audio_samples(yt, lang, rows_s, vrow["duration_ms"], job)
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE videos SET verification_level = ?, caption_message = ?, updated_at = ? WHERE id = ?",
                            ("stage3_audio_sample" if ver.get("verified") else vrow["verification_level"], ver["message"], utc_now(), vid),
                        )

                if action in ("retranslate", "auto_repair") and (force or missing_trans > 0):
                    mark("checking", "正在生成中英文翻译…", stage="translating_zh", progress=75)

                    def _tr_prog(stage_name: str, done: int, total: int) -> None:
                        pct = 75 + int((done / max(1, total)) * 24)
                        label = "正在生成中文翻译" if stage_name == "translating_zh" else "正在生成英文翻译"
                        mark("checking", f"{label} ({done}/{total})…", stage=stage_name, progress=pct)

                    try:
                        asyncio.run(
                            translate_video_sentences(
                                video_id=vid,
                                force=(action == "retranslate" and force),
                                progress_cb=_tr_prog,
                            )
                        )
                    except Exception:
                        pass

                with get_conn() as conn:
                    still_missing = conn.execute(
                        "SELECT COUNT(*) FROM sentences WHERE video_id = ? AND (COALESCE(text_zh,'')='' OR COALESCE(text_en,'')='')",
                        (vid,),
                    ).fetchone()[0]
                    v_after = conn.execute("SELECT caption_message, word_timing_coverage, verification_level, word_timing_source FROM videos WHERE id = ?", (vid,)).fetchone()
                    cov_pct = int(round((v_after["word_timing_coverage"] or 0) * 100))
                    prev_msg = v_after["caption_message"] or ""
                    if prev_msg.startswith("正在"):
                        src_label = "词级时间轴" if cov_pct > 0 else "句级时间轴"
                        ver_label = "三级双轨交叉复验" if v_after["verification_level"] == "stage3_dual_track" else "自动补全完成"
                        summary = f"{ver_label} · 词轴 {cov_pct}% · {'三语已就绪' if not still_missing else '部分翻译待补全'}" if cov_pct else f"{src_label} · {'三语已就绪' if not still_missing else '部分翻译待补全'}"
                    else:
                        summary = prev_msg or f"字幕与词轴已更新（词级对齐 {cov_pct}%）"
                    conn.execute(
                        """
                        UPDATE videos
                        SET caption_state = 'ready',
                            caption_job = '',
                            pipeline_stage = ?,
                            pipeline_progress = 100,
                            caption_message = ?,
                            updated_at = ?
                        WHERE id = ? AND caption_job = ?
                        """,
                        ("partial" if still_missing else "completed", summary, utc_now(), vid, job),
                    )
                return

        # Full pipeline: retrieve captions (or L4 local ASR) -> verify -> ingest -> translate zh + en
        mark("fetching", "正在获取原语言字幕轨道…", stage="fetching_captions", progress=15)
        fetched = retrieve(yt, lang)

        # Compatibility branch for unit tests monkeypatching yt.retrieve() -> (source, duration)
        if isinstance(fetched, tuple):
            source, duration = fetched
            if not mark("checking", "正在核对字幕文本与时间…", stage="verifying_captions", progress=70):
                return
            cues = parse(source)
            duration = duration or video.get("duration_ms", 0)
            verify(source, cues, yt, lang, duration)
            kind = "自动" if source.is_generated else "人工"
            reason = f"YouTube {kind} · {source.language_code} · {len(cues)} 条原文与时间已核对"
            if not duration:
                reason += " · 未取得总时长"
            ingest_sentences_for_video(vid, "", track_lang=lang, verified=(job, yt, cues, kind, reason, duration))
            return

        bundle: TrackBundle = fetched
        if not mark("checking", "正在保存字幕与单词级时间轴…", stage="verifying_captions", progress=70):
            return

        ingest_sentences_for_video(vid, "", track_lang=lang, bundle=bundle)

        # Translate any sentences missing text_zh / text_en
        with get_conn() as conn:
            need_tr = conn.execute(
                "SELECT COUNT(*) FROM sentences WHERE video_id = ? AND (COALESCE(text_zh,'')='' OR COALESCE(text_en,'')='')",
                (vid,),
            ).fetchone()[0]

        tr_note = ""
        if need_tr > 0:
            def _tr_prog(stage_name: str, done: int, total: int) -> None:
                pct = 75 + int((done / max(1, total)) * 24)
                label = "正在生成中文翻译" if stage_name == "translating_zh" else "正在生成英文翻译"
                mark("checking", f"{label} ({done}/{total})…", stage=stage_name, progress=pct)

            try:
                res_tr = asyncio.run(translate_video_sentences(video_id=vid, progress_cb=_tr_prog))
                tr_note = f" · 已生成中英翻译 ({res_tr['translated']} 句)"
            except Exception:
                tr_note = " · 部分翻译暂未就绪，可稍后点击补全"

        with get_conn() as conn:
            still_missing = conn.execute(
                "SELECT COUNT(*) FROM sentences WHERE video_id = ? AND (COALESCE(text_zh,'')='' OR COALESCE(text_en,'')='')",
                (vid,),
            ).fetchone()[0]
            final_msg = f"{bundle.verification_summary}{tr_note}"
            conn.execute(
                """
                UPDATE videos
                SET caption_state = 'ready',
                    caption_job = '',
                    pipeline_stage = ?,
                    pipeline_progress = 100,
                    caption_message = ?,
                    updated_at = ?
                WHERE id = ? AND caption_job = ?
                """,
                ("partial" if still_missing else "completed", final_msg, utc_now(), vid, job),
            )
    except InvalidTrack as e:
        mark("failed", "字幕复验失败 · " + str(e), stage="failed", progress=0, clear_job=True)
    except asr.AudioDownloadError as e:
        mark("failed", str(e), stage="failed", progress=0, clear_job=True)
    except NoSource as e:
        mark("failed", str(e), stage="failed", progress=0, clear_job=True)
    except (TranscriptsDisabled, NoTranscriptFound):
        mark("failed", "未提供可用字幕，且语音识别未能完成", stage="failed", progress=0, clear_job=True)
    except RequestBlocked:
        mark("failed", "YouTube 暂时拒绝字幕请求，请稍后重试", stage="failed", progress=0, clear_job=True)
    except VideoUnavailable:
        mark("failed", "视频不可访问或已下架", stage="failed", progress=0, clear_job=True)
    except Exception as e:
        mark("failed", f"字幕获取或处理失败（{type(e).__name__}: {str(e)[:80]}），请检查网络后重试", stage="failed", progress=0, clear_job=True)
    finally:
        _ACTIVE_JOB_CTX.reset(token)
