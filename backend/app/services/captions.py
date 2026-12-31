from __future__ import annotations

import difflib
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
import unicodedata

TIMESTAMP_RE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
    r"|(?P<m2>\d{1,2}):(?P<s2>\d{2})[,.](?P<ms2>\d{1,3})"
)
CUE_ARROW_RE = re.compile(
    r"^(?P<start>\d{1,2}:\d{2}(?::\d{2})?[,.]\d{1,3})\s*-->\s*(?P<end>\d{1,2}:\d{2}(?::\d{2})?[,.]\d{1,3})"
)
BRACKET_LINE_RE = re.compile(
    r"^\[?(?P<ts>(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)\]?\s+(?P<text>.+)$"
)
STANDALONE_TS_RE = re.compile(
    r"^\[?(?P<ts>(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)\]?$"
)
INLINE_TS_RE = re.compile(
    r"^\[?(?P<ts>(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)\]?[\s\-–—]+(?P<text>.+)$"
)
HTML_TAG_RE = re.compile(r"<[^>]+>")
VTT_INLINE_TS_RE = re.compile(r"<(?P<ts>(?:\d{1,2}:)?\d{2}:\d{2}\.\d{3})>")
_VOWEL_RE = re.compile(r"[аеёиоуыэюяaeiouyáéíóúü]", re.I)
_DIGIT_RE = re.compile(r"\d")
_ALPHA_RE = re.compile(r"[а-яёa-záéíóúüñ]", re.I)
_WORD_EXTRACT_RE = re.compile(r"[\w\u0301]+", re.UNICODE)


@dataclass
class ParsedCue:
    cue_index: int
    start_ms: int
    end_ms: int
    text: str
    inferred_end: bool = False


@dataclass
class TimedWord:
    text: str
    start_ms: int
    end_ms: int
    timing_source: str = "caption"  # caption | aligned | asr | estimated
    confidence: float = 1.0


@dataclass
class PreparedSentence:
    start_ms: int
    end_ms: int
    text: str
    raw_cue_indices: list[int] = field(default_factory=list)
    words: list[TimedWord] = field(default_factory=list)
    timing_source: str = ""


class CaptionParseError(ValueError):
    pass


def parse_timestamp_ms(raw: str) -> int:
    raw = raw.strip()
    m = TIMESTAMP_RE.fullmatch(raw)
    if m:
        if m.group("h") is not None:
            h = int(m.group("h"))
            mi = int(m.group("m"))
            s = int(m.group("s"))
            ms = int(m.group("ms").ljust(3, "0")[:3])
            if mi >= 60 or s >= 60:
                raise CaptionParseError(f"非法时间戳（分/秒必须小于 60）: {raw}")
        else:
            h = 0
            mi = int(m.group("m2"))
            s = int(m.group("s2"))
            ms = int(m.group("ms2").ljust(3, "0")[:3])
            if mi >= 60 or s >= 60:
                raise CaptionParseError(f"非法时间戳（分/秒必须小于 60）: {raw}")
        return ((h * 3600) + (mi * 60) + s) * 1000 + ms

    # Support MM:SS or HH:MM:SS without ms
    parts = raw.split(":")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        mi, s = int(parts[0]), int(parts[1])
        if s >= 60:
            raise CaptionParseError(f"非法时间戳（秒必须小于 60）: {raw}")
        return (mi * 60 + s) * 1000
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        h, mi, s = int(parts[0]), int(parts[1]), int(parts[2])
        if mi >= 60 or s >= 60:
            raise CaptionParseError(f"非法时间戳（分/秒必须小于 60）: {raw}")
        return (h * 3600 + mi * 60 + s) * 1000
    raise CaptionParseError(f"无法解析时间戳: {raw}")


def _clean_cue_text(lines: list[str]) -> str:
    cleaned = [HTML_TAG_RE.sub("", ln).strip() for ln in lines]
    text = " ".join(ln for ln in cleaned if ln)
    return re.sub(r"\s+", " ", text).strip()


def _looks_like_youtube_transcript(lines: list[str]) -> bool:
    standalone_ts = 0
    inline_ts = 0
    for ln in lines[:40]:
        s = ln.strip()
        if not s:
            continue
        if STANDALONE_TS_RE.match(s):
            standalone_ts += 1
        elif INLINE_TS_RE.match(s):
            inline_ts += 1
    return standalone_ts >= 1 or inline_ts >= 2


def detect_format(content: str) -> str:
    stripped = content.lstrip("\ufeff").strip()
    if not stripped:
        raise CaptionParseError("字幕内容为空")
    if stripped.upper().startswith("WEBVTT"):
        return "vtt"
    if "-->" in stripped:
        return "srt"
    raw_lines = stripped.splitlines()
    non_empty = [ln.strip() for ln in raw_lines if ln.strip()]
    # Separate-line timestamps (YouTube "Show transcript" format: 0:00\nВсем привет!)
    if any(STANDALONE_TS_RE.match(ln) for ln in non_empty[:20]):
        return "youtube_transcript"
    for line in non_empty[:5]:
        if BRACKET_LINE_RE.match(line):
            return "timestamped"
    raise CaptionParseError("未识别到有效的 SRT、WebVTT、YouTube 文字记录或带时间戳字幕格式。如需导入无时间戳纯文本，请将格式显式切换为「纯文本」。")


def parse_vtt_with_words(content: str) -> tuple[list[ParsedCue], list[TimedWord]]:
    """Parse WebVTT cues while preserving YouTube inline word timestamps (<00:00:01.240><c> word</c>)."""
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", normalized.strip())
    raw_cues: list[ParsedCue] = []
    words: list[TimedWord] = []
    has_inline_words = False

    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        head = lines[0].upper()
        if head.startswith("WEBVTT") or head.startswith("NOTE") or head.startswith("STYLE"):
            continue
        arrow_idx = -1
        for i, ln in enumerate(lines[:3]):
            if CUE_ARROW_RE.match(ln):
                arrow_idx = i
                break
        if arrow_idx == -1:
            continue
        match = CUE_ARROW_RE.match(lines[arrow_idx])
        assert match is not None
        start_ms = parse_timestamp_ms(match.group("start"))
        end_ms = parse_timestamp_ms(match.group("end"))
        if end_ms <= start_ms:
            end_ms = start_ms + 500
        body_lines = lines[arrow_idx + 1 :]
        if not body_lines:
            continue

        tagged_lines = [ln for ln in body_lines if VTT_INLINE_TS_RE.search(ln)]
        if tagged_lines:
            has_inline_words = True
            # In YouTube rolling VTT, untagged top line repeats the previous cue; tagged line carries the new words.
            active_lines = tagged_lines
            cue_text = _clean_cue_text(active_lines)
            if not cue_text:
                continue
            raw_cues.append(ParsedCue(cue_index=len(raw_cues), start_ms=start_ms, end_ms=end_ms, text=cue_text))

            # Collect (segment_start_ms, cleaned_text, has_explicit_ts) chunks across tagged lines
            chunks: list[tuple[int, str, bool]] = []
            for ln in active_lines:
                pos = 0
                cur_ts = start_ms
                explicit = True
                for m in VTT_INLINE_TS_RE.finditer(ln):
                    seg_txt = clean_caption_text(ln[pos : m.start()])
                    if seg_txt:
                        chunks.append((cur_ts, seg_txt, explicit))
                    cur_ts = max(start_ms, parse_timestamp_ms(m.group("ts")))
                    explicit = True
                    pos = m.end()
                tail_txt = clean_caption_text(ln[pos:])
                if tail_txt:
                    chunks.append((cur_ts, tail_txt, explicit))

            for ci, (c_ts, c_txt, explicit) in enumerate(chunks):
                parts = c_txt.split()
                if not parts:
                    continue
                next_ts = chunks[ci + 1][0] if ci + 1 < len(chunks) else end_ms
                sub_end = max(c_ts + 80, min(end_ms, next_ts if next_ts > c_ts else end_ms))
                if len(parts) == 1:
                    if not STAGE_NOISE_RE.match(parts[0]):
                        words.append(TimedWord(parts[0], c_ts, sub_end, "caption" if explicit else "estimated", 0.92))
                else:
                    fake_toks = [{"surface": p} for p in parts]
                    sub_words = _interpolate_tokens_in_bounds(
                        fake_toks, c_ts, sub_end, timing_source="estimated",
                        pause_after=[_pause_weight_for_word_tail(p) for p in parts],
                    )
                    for sw in sub_words:
                        if not STAGE_NOISE_RE.match(sw.text):
                            sw.confidence = 0.7
                            words.append(sw)
        else:
            cue_text = _clean_cue_text(body_lines)
            if cue_text:
                raw_cues.append(ParsedCue(cue_index=len(raw_cues), start_ms=start_ms, end_ms=end_ms, text=cue_text))

    if not raw_cues:
        raise CaptionParseError("未在 SRT/VTT 中解析到有效字幕条目，请检查时间戳格式 (HH:MM:SS,mmm --> HH:MM:SS,mmm)")

    if not has_inline_words:
        return sanitize_cues(raw_cues), []

    for i, w in enumerate(words):
        est = max(220, min(950, int(round(_token_speech_weight(w.text) * 115))))
        if i + 1 < len(words):
            nxt = words[i + 1].start_ms
            if nxt > w.start_ms:
                w.end_ms = min(w.end_ms, nxt, w.start_ms + est)
            else:
                w.end_ms = max(w.start_ms + 80, min(w.end_ms, w.start_ms + est))
        else:
            w.end_ms = max(w.start_ms + 80, min(w.end_ms, w.start_ms + est))

    return sanitize_cues(raw_cues), words


def parse_srv3_payload(xml_text: str) -> tuple[list[ParsedCue], list[TimedWord]]:
    """Parse YouTube fmt=srv3 XML (<p t=... d=...><s t=...>word</s></p>) into cues and exact TimedWords."""
    try:
        root = ET.fromstring((xml_text or "").strip())
    except ET.ParseError:
        return [], []

    raw_cues: list[ParsedCue] = []
    words: list[TimedWord] = []
    has_word_offsets = False

    for p in root.iter("p"):
        t_attr = p.attrib.get("t")
        if t_attr is None:
            continue
        try:
            t_start = max(0, int(t_attr))
            d_dur = max(120, int(p.attrib.get("d") or 1200))
        except ValueError:
            continue
        ev_end = t_start + d_dur
        s_nodes = list(p.findall("s"))
        seg_texts: list[str] = []
        ev_tokens: list[tuple[str, int, int, float, str]] = []

        if s_nodes:
            parsed_segs: list[tuple[str, int, bool, float]] = []
            for idx_s, s_el in enumerate(s_nodes):
                raw_txt = "".join(s_el.itertext())
                cleaned = clean_caption_text(raw_txt)
                if not cleaned:
                    continue
                has_t = "t" in s_el.attrib
                offset = max(0, int(s_el.attrib.get("t") or 0)) if has_t else 0
                if has_t:
                    has_word_offsets = True
                ac_raw = s_el.attrib.get("ac")
                conf = round(max(0.1, min(1.0, float(ac_raw) / 255.0)), 3) if ac_raw and ac_raw.isdigit() and int(ac_raw) > 0 else 0.92
                parsed_segs.append((cleaned, offset, has_t or idx_s == 0, conf))
                seg_texts.append(cleaned)

            for si, (cleaned, offset, is_real, conf) in enumerate(parsed_segs):
                seg_start = t_start + offset
                next_off = next((parsed_segs[k][1] for k in range(si + 1, len(parsed_segs)) if parsed_segs[k][1] > offset), None)
                seg_end = min(ev_end, t_start + next_off) if next_off is not None else ev_end
                parts = cleaned.split()
                if len(parts) == 1:
                    ev_tokens.append((parts[0], seg_start, max(seg_start + 80, seg_end), conf, "caption" if is_real else "estimated"))
                elif len(parts) > 1 and is_real:
                    bounded_end = max(seg_start + 120, min(seg_end, seg_start + max(420, len(parts) * 420)))
                    sub_w = _interpolate_tokens_in_bounds(
                        [{"surface": pt} for pt in parts], seg_start, bounded_end, "estimated",
                        pause_after=[_pause_weight_for_word_tail(pt) for pt in parts],
                    )
                    for sw in sub_w:
                        ev_tokens.append((sw.text, sw.start_ms, sw.end_ms, round(conf * 0.75, 3), "estimated"))
        else:
            cleaned = clean_caption_text("".join(p.itertext()))
            if cleaned:
                seg_texts.append(cleaned)

        full_text = re.sub(r"\s+", " ", " ".join(seg_texts)).strip()
        if not full_text:
            continue
        raw_cues.append(ParsedCue(cue_index=len(raw_cues), start_ms=t_start, end_ms=ev_end, text=full_text))
        for w_text, w_start, w_end, conf, source in ev_tokens:
            if STAGE_NOISE_RE.match(w_text):
                continue
            if words and w_start < words[-1].start_ms and source == "estimated":
                w_start = words[-1].start_ms + 30
            words.append(TimedWord(text=w_text, start_ms=w_start, end_ms=max(w_start + 80, w_end), timing_source=source, confidence=conf))

    if not has_word_offsets:
        words = []
    else:
        for i, w in enumerate(words):
            est = max(220, min(950, int(round(_token_speech_weight(w.text) * 115))))
            if i + 1 < len(words):
                nxt = words[i + 1].start_ms
                w.end_ms = min(nxt, w.start_ms + est) if nxt > w.start_ms else max(w.start_ms + 80, min(w.end_ms, w.start_ms + est))
            else:
                w.end_ms = max(w.start_ms + 80, min(w.end_ms, w.start_ms + est))

    return sanitize_cues(raw_cues), words


def parse_srt_or_vtt(content: str) -> list[ParsedCue]:
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n{2,}", normalized.strip())
    cues: list[ParsedCue] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE") or lines[0].upper().startswith("STYLE"):
            continue
        arrow_idx = -1
        for i, ln in enumerate(lines[:3]):
            if CUE_ARROW_RE.match(ln):
                arrow_idx = i
                break
        if arrow_idx == -1:
            continue
        match = CUE_ARROW_RE.match(lines[arrow_idx])
        assert match is not None
        start_ms = parse_timestamp_ms(match.group("start"))
        end_ms = parse_timestamp_ms(match.group("end"))
        if end_ms <= start_ms:
            raise CaptionParseError(
                f"非法字幕时间范围（开始时间 {match.group('start')} 必须小于结束时间 {match.group('end')}）"
            )
        text = _clean_cue_text(lines[arrow_idx + 1 :])
        if not text:
            continue
        cues.append(ParsedCue(cue_index=len(cues), start_ms=start_ms, end_ms=end_ms, text=text))
    if not cues:
        raise CaptionParseError("未在 SRT/VTT 中解析到有效字幕条目，请检查时间戳格式 (HH:MM:SS,mmm --> HH:MM:SS,mmm)")
    return cues


def parse_youtube_transcript(content: str) -> tuple[list[ParsedCue], dict[str, int]]:
    """Parse pasted YouTube 'Show transcript' text (supports separate-line and inline timestamps,
    multi-line cues, blank lines, HH:MM:SS / MM:SS / M:SS, Cyrillic & Spanish).
    Infers missing end times from the next cue's start_ms and marks inferred_end=True.
    """
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.strip() for ln in normalized.split("\n")]

    entries: list[tuple[int, list[str]]] = []
    current_ts: int | None = None
    current_lines: list[str] = []
    orphan_lines = 0

    for ln in lines:
        if not ln:
            continue
        m_only = STANDALONE_TS_RE.match(ln)
        if m_only:
            if current_ts is not None and current_lines:
                entries.append((current_ts, current_lines))
            current_ts = parse_timestamp_ms(m_only.group("ts"))
            current_lines = []
            continue
        m_inline = INLINE_TS_RE.match(ln)
        if m_inline:
            if current_ts is not None and current_lines:
                entries.append((current_ts, current_lines))
            current_ts = parse_timestamp_ms(m_inline.group("ts"))
            txt = clean_caption_text(m_inline.group("text"))
            current_lines = [txt] if txt else []
            continue
        if current_ts is None:
            orphan_lines += 1
            continue
        txt = clean_caption_text(ln)
        if txt:
            current_lines.append(txt)

    if current_ts is not None and current_lines:
        entries.append((current_ts, current_lines))

    if not entries:
        raise CaptionParseError(
            "未解析到 YouTube 文字记录中的时间戳与正文。请确认包含如 0:00 / 01:25 / 1:02:35 的时间标记。"
        )

    out_of_order_count = 0
    duplicate_count = 0
    prev_start = -1
    prev_text_low = ""
    cues: list[ParsedCue] = []

    for i, (start_ms, text_parts) in enumerate(entries):
        text = re.sub(r"\s+", " ", " ".join(text_parts)).strip()
        if not text:
            continue
        if prev_start >= 0 and start_ms < prev_start:
            out_of_order_count += 1
        if prev_text_low and text.lower() == prev_text_low:
            duplicate_count += 1
        prev_start = start_ms
        prev_text_low = text.lower()
        cues.append(ParsedCue(cue_index=len(cues), start_ms=start_ms, end_ms=start_ms + 3000, text=text, inferred_end=True))

    if not cues:
        raise CaptionParseError("时间戳后缺少有效字幕正文")

    # Sort only if needed while reporting out-of-order count; infer end_ms from next cue start_ms
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.cue_index))
    for i, cue in enumerate(ordered):
        cue.cue_index = i
        if i + 1 < len(ordered):
            nxt_start = ordered[i + 1].start_ms
            if nxt_start > cue.start_ms:
                # Cap overly long silence gaps so a single cue does not stay highlighted for minutes
                cue.end_ms = min(nxt_start, cue.start_ms + 15000)
            else:
                cue.end_ms = cue.start_ms + 1200
        else:
            est_dur = max(2500, min(8000, len(cue.text) * 85))
            cue.end_ms = cue.start_ms + est_dur
        cue.inferred_end = True

    stats = {
        "out_of_order_count": out_of_order_count,
        "duplicate_count": duplicate_count,
        "orphan_lines": orphan_lines,
        "inferred_end_count": len(ordered),
    }
    return ordered, stats


def parse_timestamped_text(content: str) -> list[ParsedCue]:
    cues, _ = parse_youtube_transcript(content)
    return cues


def parse_plain_text(content: str) -> list[ParsedCue]:
    lines = [ln.strip() for ln in content.lstrip("\ufeff").splitlines() if ln.strip()]
    if not lines:
        raise CaptionParseError("文本内容为空")
    # Synthetic spacing marked explicitly with inferred_end=True (no exact sync!)
    cues: list[ParsedCue] = []
    cursor = 0
    for i, ln in enumerate(lines):
        cues.append(ParsedCue(cue_index=i, start_ms=cursor, end_ms=cursor + 4000, text=ln, inferred_end=True))
        cursor += 4000
    return cues


def parse_captions(content: str, fmt: str = "auto") -> tuple[str, list[ParsedCue]]:
    resolved = detect_format(content) if fmt == "auto" else fmt
    if resolved in ("srt", "vtt"):
        return resolved, parse_srt_or_vtt(content)
    if resolved == "youtube_transcript":
        cues, _ = parse_youtube_transcript(content)
        return resolved, cues
    if resolved == "timestamped":
        return resolved, parse_timestamped_text(content)
    if resolved == "plain":
        return resolved, parse_plain_text(content)
    raise CaptionParseError(f"不支持的字幕格式: {resolved}")


def preview_pasted_captions(content: str, fmt: str = "auto", language_code: str = "ru") -> dict:
    """Validate and preview SRT, VTT, YouTube transcript, timestamped, or plain text before saving."""
    from app.services.segmenter import SemanticSentenceSegmenter

    raw = (content or "").lstrip("\ufeff").strip()
    if not raw:
        raise CaptionParseError("字幕或文字记录内容为空")

    warnings: list[str] = []
    stats = {"out_of_order_count": 0, "duplicate_count": 0, "orphan_lines": 0, "inferred_end_count": 0}

    resolved = fmt
    if fmt == "auto":
        try:
            resolved = detect_format(raw)
        except CaptionParseError:
            resolved = "plain"

    has_timestamps = resolved != "plain"
    if resolved == "youtube_transcript":
        cues, stats = parse_youtube_transcript(raw)
    elif resolved == "timestamped":
        cues, stats = parse_youtube_transcript(raw)
    elif resolved in ("srt", "vtt"):
        cues = parse_srt_or_vtt(raw)
        prev_s = -1
        prev_t = ""
        for c in cues:
            if prev_s >= 0 and c.start_ms < prev_s:
                stats["out_of_order_count"] += 1
            if prev_t and c.text.lower() == prev_t:
                stats["duplicate_count"] += 1
            prev_s = c.start_ms
            prev_t = c.text.lower()
    elif resolved == "plain":
        cues = parse_plain_text(raw)
        has_timestamps = False
        stats["inferred_end_count"] = len(cues)
        warnings.append("未检测到时间戳：导入后可阅读查词与翻译，但无法精确同步视频播放进度（不会编造精确时间轴）。")
    else:
        raise CaptionParseError(f"不支持的字幕格式: {resolved}")

    if stats["inferred_end_count"] > 0 and has_timestamps:
        warnings.append(f"已根据下一条起始时间合理推算 {stats['inferred_end_count']} 条结束时间（已保留推算标记）。")
    if stats["out_of_order_count"] > 0:
        warnings.append(f"检测到 {stats['out_of_order_count']} 处时间戳顺序异常，导入时已自动按起始时间排序。")
    if stats["duplicate_count"] > 0:
        warnings.append(f"检测到 {stats['duplicate_count']} 条连续重复内容，将在语义断句阶段自动去重。")
    if stats["orphan_lines"] > 0:
        warnings.append(f"忽略了开头 {stats['orphan_lines']} 行无时间戳说明文字。")

    cleaned_cues = deduplicate_rolling_cues(sanitize_cues(cues)) if resolved in ("youtube_transcript", "timestamped") else sanitize_cues(cues)
    sentences = SemanticSentenceSegmenter(language_code).segment(cleaned_cues, strict_words=False) if has_timestamps else [
        PreparedSentence(start_ms=c.start_ms, end_ms=c.end_ms, text=c.text, raw_cue_indices=[c.cue_index], timing_source="unaligned")
        for c in cleaned_cues
    ]

    return {
        "detected_format": resolved,
        "has_timestamps": has_timestamps,
        "inferred_end_times": stats["inferred_end_count"] > 0,
        "cue_count": len(cues),
        "sentence_count": len(sentences),
        "out_of_order_count": stats["out_of_order_count"],
        "duplicate_count": stats["duplicate_count"],
        "warnings": warnings,
        "sample_cues": [
            {"cue_index": c.cue_index, "start_ms": c.start_ms, "end_ms": c.end_ms, "text": c.text, "inferred_end": c.inferred_end}
            for c in cues[:8]
        ],
        "sample_sentences": [
            {"seq_index": i, "start_ms": s.start_ms, "end_ms": s.end_ms, "text": s.text}
            for i, s in enumerate(sentences[:8])
        ],
    }


def align_translation_by_interval(
    sentences: list[dict],
    trans_cues: list[ParsedCue],
) -> dict[int, str]:
    """Align secondary language cues (ZH/EN) to RU sentences by maximum time-interval overlap.
    Never assumes equal line counts between tracks.
    """
    aligned: dict[int, list[str]] = {s["id"]: [] for s in sentences}
    if not sentences or not trans_cues:
        return {}

    for cue in trans_cues:
        best_sentence_id: int | None = None
        best_overlap = 0
        cue_mid = (cue.start_ms + cue.end_ms) // 2

        for s in sentences:
            overlap = min(cue.end_ms, s["end_ms"]) - max(cue.start_ms, s["start_ms"])
            if overlap > best_overlap:
                best_overlap = overlap
                best_sentence_id = s["id"]

        if best_sentence_id is None:
            # Fallback to nearest sentence midpoint within 2500ms tolerance
            nearest_id = None
            nearest_dist = 2501
            for s in sentences:
                s_mid = (s["start_ms"] + s["end_ms"]) // 2
                dist = abs(cue_mid - s_mid)
                if dist < nearest_dist:
                    nearest_dist = dist
                    nearest_id = s["id"]
            best_sentence_id = nearest_id

        if best_sentence_id is not None:
            aligned[best_sentence_id].append(cue.text)

    return {sid: " ".join(parts).strip() for sid, parts in aligned.items() if parts}


TERMINAL_PUNCT_RE = re.compile(r'[.!?…»"]\s*$')


def resegment_raw_cues(
    raw_cues: list[dict],
    max_chars: int = 120,
    max_duration_ms: int = 9000,
    max_pause_ms: int = 1200,
) -> list[dict]:
    """Merge fragmented Russian raw cues into complete sentences while preserving raw_cue_ids mapping."""
    if not raw_cues:
        return []

    ordered = sorted(raw_cues, key=lambda c: (c["start_ms"], c["cue_index"]))
    segments: list[dict] = []

    for cue in ordered:
        text = cue["raw_text"].strip()
        if not text:
            continue

        if not segments:
            segments.append(
                {
                    "start_ms": cue["start_ms"],
                    "end_ms": cue["end_ms"],
                    "text_ru": text,
                    "raw_cue_ids": [cue["id"]],
                }
            )
            continue

        prev = segments[-1]
        pause_ms = cue["start_ms"] - prev["end_ms"]
        combined_text = f"{prev['text_ru']} {text}".strip()
        combined_dur = max(prev["end_ms"], cue["end_ms"]) - prev["start_ms"]

        should_merge = (
            not TERMINAL_PUNCT_RE.search(prev["text_ru"])
            and pause_ms <= max_pause_ms
            and len(combined_text) <= max_chars
            and combined_dur <= max_duration_ms
        )

        if should_merge:
            prev["text_ru"] = combined_text
            prev["end_ms"] = max(prev["end_ms"], cue["end_ms"])
            prev["raw_cue_ids"].append(cue["id"])
        else:
            segments.append(
                {
                    "start_ms": cue["start_ms"],
                    "end_ms": cue["end_ms"],
                    "text_ru": text,
                    "raw_cue_ids": [cue["id"]],
                }
            )

    return segments


ABBR_TAIL_RE = re.compile(r"(?:\b(?:т\.е|т\.д|т\.п|т\.к|и т\.д|др|г|ул|рис|стр|sr|sra|srta|dr|dra|etc|p\.ej))\.\s*$", re.IGNORECASE)
CLAUSE_PUNCT_RE = re.compile(r"[,;:—–]\s*$")
STAGE_NOISE_RE = re.compile(r"^\[[^\]]{1,24}\]$|^♪.*♪$")


_INVISIBLE_TEXT_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff\xad]")

# Bracketed non-speech music cues across RU/EN/ES/ZH (plus standalone musical notes).
# Strictly limited to bracketed tags or musical note symbols so spoken words like "музыка"/"music"/"音乐" stay intact.
_MUSIC_CORE = (
    r"(?:(?:[а-яё\u0301]+\s+){0,2}му\u0301?зык[а-яё\u0301]*(?:\s+[а-яё\u0301]+)?"
    r"|(?:[a-z]+\s+){0,2}music(?:\s+[a-z]+)?"
    r"|(?:[a-záéíóúüñ]+\s+){0,2}m[uú]sica(?:\s+[a-záéíóúüñ]+){0,2}"
    r"|(?:[\u4e00-\u9fff]{0,2})音[乐樂](?:[\u4e00-\u9fff]{0,2})"
    r"|[♪♫♬🎵🎶]+)"
)
MUSIC_TAG_RE = re.compile(
    rf"(?:"
    rf"\[\s*[♪♫♬🎵🎶\s]*{_MUSIC_CORE}[♪♫♬🎵🎶\s]*\]"
    rf"|【\s*[♪♫♬🎵🎶\s]*{_MUSIC_CORE}[♪♫♬🎵🎶\s]*】"
    rf"|\(\s*[♪♫♬🎵🎶\s]*{_MUSIC_CORE}[♪♫♬🎵🎶\s]*\)"
    rf"|（\s*[♪♫♬🎵🎶\s]*{_MUSIC_CORE}[♪♫♬🎵🎶\s]*）"
    rf"|[♪♫♬🎵🎶]+"
    rf")",
    re.IGNORECASE,
)


# Standalone spoken hesitation fillers (EN/ES/RU) to remove even from official captions.
# Strictly excludes all-caps acronyms (UM, UH, ER), measurements (5 mm / 5 um), hyphenated words (uh-huh, uh-oh),
# and lexical words (eh in "¿eh?", Russian "ум", etc.).
_FILLER_CORE_RE = re.compile(
    r"^(?:u+m+|u+h+m*|e+r+m+|e+h+m+|e+m{2,}|e+h{2,}|h+m{2,}|m{3,}|э-?э+|э+м+|м{3,}|г+м+)$"
)
FILLER_WORD_RE = re.compile(
    r"(?<![A-Za-zА-Яа-яЁё0-9'’\-])"
    r"(?<!\d\s)"
    r"(?P<filler>"
    r"[Uu][uU]*[mM]+|[Uu][uU]*[hH]+[mM]*|[Ee][eE]*[rR]+[mM]+|[Ee][eE]*[hH]+[mM]+"
    r"|[Ee][mM]{2,}|[Ee][hH]{2,}|[Hh][mM]{2,}|[Mm]{3,}"
    r"|[Ээ]-?[Ээ]+|[Ээ]+[Мм]+|[Мм]{3,}|[Гг]+[Мм]+"
    r")"
    r"(?![A-Za-zА-Яа-яЁё0-9'’\-])",
)


def is_filler_word(token: str) -> bool:
    """Return True if a standalone token is a pure hesitation filler (never all-caps acronyms like UM/UH)."""
    raw = (token or "").strip()
    if not raw:
        return False
    # Never strip hyphenated expressions like uh-huh / uh-oh
    stripped = raw.strip(".,;:!?…\"'()[]{}«»—–-¡¿")
    if not stripped or "-" in stripped and not re.fullmatch(r"э-э+", stripped.lower()):
        return False
    # Never strip all-caps abbreviations like UM / UH / ER / HM
    if len(stripped) >= 2 and stripped.isupper():
        return False
    return bool(_FILLER_CORE_RE.fullmatch(stripped.lower()))


def strip_filler_words(raw: str) -> str:
    """Remove standalone spoken hesitation fillers (um, uh, erm, uhm, hmm, эээ, etc.) cleanly without breaking punctuation."""
    if not raw or not FILLER_WORD_RE.search(raw):
        return raw or ""

    out_parts: list[str] = []
    pos = 0
    removed_leading_cap = False
    for m in FILLER_WORD_RE.finditer(raw):
        word = m.group("filler")
        # Protect all-caps acronyms (UM, UH, ER, HM)
        if len(word) >= 2 and word.isupper():
            continue
        start, end = m.start(), m.end()
        # Check if filler sits at the very start of the string (ignoring leading spaces/quotes/dashes)
        before = raw[pos:start]
        if not out_parts and not before.strip(" \t\"'«»—–-"):
            if word[0].isupper():
                removed_leading_cap = True
        out_parts.append(before)
        # Also consume a trailing comma/ellipsis directly attached to the filler (e.g. "Um, " or "um... ")
        tail = raw[end:]
        m_trail = re.match(r"^(?:,\s*|\.{3}\s*|…\s*)", tail)
        if m_trail:
            end += m_trail.end()
        pos = end

    if pos == 0:
        return raw
    out_parts.append(raw[pos:])
    text = "".join(out_parts)
    # Clean up punctuation & spacing artifacts caused by filler removal
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r",\s*,+", ",", text)
    text = re.sub(r"\s+([,.;:!?…，。；：！？])", r"\1", text)
    text = re.sub(r"^(?:[,;:]\s*|\.{3}\s*|…\s*)+", "", text)
    text = re.sub(r"[,;:]+\s*([.!?…])", r"\1", text)
    text = text.strip()
    # If the entire segment was only filler + stray punctuation (e.g. "um," -> ""), drop cleanly
    if not re.search(r"[A-Za-zА-Яа-яЁёÁÉÍÓÚÜÑáéíóúüñ0-9\u4e00-\u9fff]", text):
        return ""
    # Restore sentence-initial capitalization if a capitalized leading filler ("Um, coding") was stripped
    if removed_leading_cap and text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


def strip_music_tags(raw: str) -> str:
    """Remove auto-generated music markers ([музыка], [Music], [Música], [音乐], 【音乐】, ♪) cleanly."""
    if not raw or not MUSIC_TAG_RE.search(raw):
        return raw or ""
    text = MUSIC_TAG_RE.sub("", raw)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?…，。；：！？])", r"\1", text)
    return text.strip()


def clean_caption_text(raw: str) -> str:
    text = raw or ""
    # Unescape HTML entities up to 2 passes to fix double-escaped captions (e.g. &amp;#39; -> ')
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = HTML_TAG_RE.sub("", text)
    text = _INVISIBLE_TEXT_RE.sub("", text).replace("\xa0", " ")
    text = strip_music_tags(text)
    text = strip_filler_words(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def sanitize_cues(cues: list[ParsedCue]) -> list[ParsedCue]:
    """Filter empty/invalid cues cleanly instead of crashing the whole track."""
    cleaned: list[ParsedCue] = []
    for cue in sorted(cues, key=lambda c: (max(0, int(c.start_ms or 0)), c.cue_index)):
        text = clean_caption_text(cue.text)
        if not text:
            continue
        start_ms = max(0, int(cue.start_ms or 0))
        raw_end = int(cue.end_ms or 0)
        end_ms = max(start_ms + 120, raw_end)
        cleaned.append(
            ParsedCue(
                cue_index=len(cleaned),
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                inferred_end=bool(getattr(cue, "inferred_end", False)),
            )
        )
    return cleaned


def deduplicate_rolling_cues(cues: list[ParsedCue]) -> list[ParsedCue]:
    """Strip YouTube rolling auto-caption suffix->prefix overlaps while keeping real speech intact."""
    if len(cues) <= 1:
        return cues
    out: list[ParsedCue] = []
    for cue in cues:
        if not out:
            out.append(cue)
            continue
        prev = out[-1]
        cur_text = cue.text
        if cur_text.lower() == prev.text.lower() and cue.start_ms - prev.start_ms <= 2200:
            prev.end_ms = max(prev.end_ms, cue.end_ms)
            continue
        if cue.start_ms - prev.end_ms <= 1600:
            prev_words = prev.text.split()
            cur_words = cur_text.split()
            max_k = min(len(prev_words), len(cur_words))
            overlap_k = 0
            # Require >= 2 shared words (or >= 12 chars for single long phrase) to avoid deleting natural 1-word echoes
            for k in range(max_k, 0, -1):
                tail = " ".join(prev_words[-k:]).lower().strip(".,!?")
                head = " ".join(cur_words[:k]).lower().strip(".,!?")
                if tail == head and (k >= 2 or len(head) >= 10):
                    overlap_k = k
                    break
            if overlap_k:
                cur_text = " ".join(cur_words[overlap_k:]).strip()
        if not cur_text:
            prev.end_ms = max(prev.end_ms, cue.end_ms)
            continue
        out.append(ParsedCue(cue_index=len(out), start_ms=cue.start_ms, end_ms=cue.end_ms, text=cur_text))
    return out


def parse_json3_payload(data: dict) -> tuple[list[ParsedCue], list[TimedWord]]:
    """Parse YouTube fmt=json3 events into RawCues and exact TimedWord stream (tStartMs + tOffsetMs)."""
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        return [], []

    raw_cues: list[ParsedCue] = []
    words: list[TimedWord] = []
    has_word_offsets = False

    for ev in events:
        if not isinstance(ev, dict):
            continue
        segs = ev.get("segs")
        if not isinstance(segs, list) or not segs:
            continue
        t_start = max(0, int(ev.get("tStartMs") or 0))
        d_dur = max(120, int(ev.get("dDurationMs") or 1200))
        ev_end = t_start + d_dur

        seg_texts: list[str] = []
        ev_tokens: list[tuple[str, int, float, str]] = []
        for sg_idx, sg in enumerate(segs):
            if not isinstance(sg, dict):
                continue
            raw_u8 = str(sg.get("utf8") or "")
            if not raw_u8.strip():
                continue
            cleaned_seg = clean_caption_text(raw_u8)
            if not cleaned_seg:
                continue
            seg_texts.append(cleaned_seg)
            if "tOffsetMs" in sg or (len(segs) > 1 and not ev.get("aAppend")):
                has_word_offsets = has_word_offsets or ("tOffsetMs" in sg)
                offset = max(0, int(sg.get("tOffsetMs") or 0))
                conf_raw = sg.get("acAsrConf")
                conf = round(max(0.1, min(1.0, float(conf_raw) / 255.0)), 3) if isinstance(conf_raw, (int, float)) and conf_raw > 0 else 0.92
                parts = cleaned_seg.split()
                if len(parts) == 1:
                    ev_tokens.append((parts[0], t_start + offset, conf, "caption" if "tOffsetMs" in sg or len(seg_texts)==1 else "estimated"))
                elif len(parts) > 1 and "tOffsetMs" in sg:
                    # Multiword offsets cannot establish individual word boundaries;
                    # bound strictly by the next segment's tOffsetMs / event end and weight by syllables & punctuation.
                    next_off = None
                    for later in segs[sg_idx + 1 :]:
                        if isinstance(later, dict) and "tOffsetMs" in later:
                            lo_off = max(0, int(later.get("tOffsetMs") or 0))
                            if lo_off > offset:
                                next_off = lo_off
                                break
                    seg_start = t_start + offset
                    seg_limit = (t_start + next_off) if next_off is not None else ev_end
                    seg_end = max(seg_start + 120, min(seg_limit, seg_start + max(420, len(parts) * 420)))
                    sub_w = _interpolate_tokens_in_bounds(
                        [{"surface": p} for p in parts],
                        seg_start,
                        seg_end,
                        timing_source="estimated",
                        pause_after=[_pause_weight_for_word_tail(p) for p in parts],
                    )
                    for sw in sub_w:
                        ev_tokens.append((sw.text, sw.start_ms, round(conf * 0.75, 3), "estimated"))

        full_text = re.sub(r"\s+", " ", " ".join(seg_texts)).strip()
        if not full_text:
            continue

        # Merge near-duplicate line-feed append artifacts onto previous cue if needed
        cue = ParsedCue(cue_index=len(raw_cues), start_ms=t_start, end_ms=ev_end, text=full_text)
        raw_cues.append(cue)

        for w_text, w_start, conf, source in ev_tokens:
            if STAGE_NOISE_RE.match(w_text):
                continue
            if words:
                prev_w = words[-1]
                if w_start < prev_w.start_ms and source == "estimated":
                    w_start = prev_w.start_ms + 30
            words.append(TimedWord(text=w_text, start_ms=w_start, end_ms=w_start + 300, timing_source=source, confidence=conf))

    if not has_word_offsets:
        words = []
    else:
        for i, w in enumerate(words):
            if i + 1 < len(words):
                nxt = words[i + 1].start_ms
                est = max(240, min(950, len(w.text) * 85))
                if nxt > w.start_ms:
                    w.end_ms = min(nxt, w.start_ms + est)
                else:
                    w.end_ms = w.start_ms + max(80, est)
            else:
                w.end_ms = w.start_ms + max(260, min(950, len(w.text) * 85))

    return sanitize_cues(raw_cues), words


def segment_words_into_sentences(
    words: list[TimedWord],
    raw_cues: list[ParsedCue],
    *,
    max_chars: int = 125,
    max_duration_ms: int = 9500,
    pause_gap_ms: int = 850,
) -> list[PreparedSentence]:
    """Group a TimedWord stream into natural semantic sentences while keeping exact word timestamps."""
    if not words:
        return []

    sentences: list[PreparedSentence] = []
    buf: list[TimedWord] = []

    def _flush() -> None:
        nonlocal buf
        if not buf:
            return
        text = " ".join(w.text for w in buf).strip()
        start_ms = buf[0].start_ms
        end_ms = max(start_ms + 200, buf[-1].end_ms)
        cue_idxs = [
            c.cue_index
            for c in raw_cues
            if min(c.end_ms, end_ms) - max(c.start_ms, start_ms) > 0
        ]
        if not cue_idxs and raw_cues:
            mid = (start_ms + end_ms) // 2
            nearest = min(raw_cues, key=lambda c: abs(((c.start_ms + c.end_ms) // 2) - mid))
            cue_idxs = [nearest.cue_index]
        sentences.append(
            PreparedSentence(
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                raw_cue_indices=cue_idxs,
                words=list(buf),
                timing_source=buf[0].timing_source,
            )
        )
        buf = []

    for i, w in enumerate(words):
        buf.append(w)
        cur_text = " ".join(x.text for x in buf)
        cur_dur = buf[-1].end_ms - buf[0].start_ms
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt.start_ms - w.end_ms) if nxt else 0

        hard_punct = bool(TERMINAL_PUNCT_RE.search(w.text)) and not bool(ABBR_TAIL_RE.search(cur_text))
        soft_punct = bool(CLAUSE_PUNCT_RE.search(w.text)) and (len(cur_text) >= 68 or cur_dur >= 5800)
        long_pause = nxt is not None and gap >= pause_gap_ms and len(cur_text) >= 16
        cap_hit = len(cur_text) >= max_chars or cur_dur >= max_duration_ms

        if hard_punct or soft_punct or long_pause or cap_hit:
            _flush()

    _flush()
    return sentences


def clean_and_segment_cues(cues: list[ParsedCue], *, is_auto: bool = False) -> list[PreparedSentence]:
    cleaned = sanitize_cues(cues)
    if is_auto:
        cleaned = deduplicate_rolling_cues(cleaned)
    raw_dicts = [
        {"id": c.cue_index, "cue_index": c.cue_index, "start_ms": c.start_ms, "end_ms": c.end_ms, "raw_text": c.text}
        for c in cleaned
    ]
    segs = resegment_raw_cues(raw_dicts)
    return [
        PreparedSentence(
            start_ms=s["start_ms"],
            end_ms=s["end_ms"],
            text=s["text_ru"],
            raw_cue_indices=list(s["raw_cue_ids"]),
            words=[],
            timing_source="",
        )
        for s in segs
    ]


def norm_match_token(raw: str) -> str:
    txt = unicodedata.normalize("NFC", (raw or "").strip().lower()).replace("ё", "е").replace("\u0301", "")
    # Strip Spanish accents solely during cross-track token matching (stored forms remain untouched)
    nfd = unicodedata.normalize("NFD", txt)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^\w]", "", stripped)


def align_words_to_sentences(
    sentences: list[PreparedSentence],
    ref_words: list[TimedWord],
    lang: str = "ru",
    source_tag: str = "caption",
) -> float:
    """Align a monotonic TimedWord stream (e.g. ASR JSON3 or Whisper) onto clean sentences.
    Matched words keep exact ref timestamps; unmatched gaps are interpolated strictly between anchored neighbors.
    """
    from app.languages.registry import get_adapter

    if not sentences:
        return 0.0
    adapter = get_adapter(lang)
    total_words = 0
    anchored_words = 0
    last_end = 0

    for sent in sentences:
        tokens = [t for t in adapter.tokenize(sent.text) if not t["is_punctuation"]]
        if not tokens:
            sent.words = []
            continue
        total_words += len(tokens)
        win_margin = 3200 if (sent.end_ms - sent.start_ms) >= 4000 else 2400
        win_start = sent.start_ms - win_margin
        win_end = sent.end_ms + win_margin
        candidates = [w for w in ref_words if w.timing_source != "estimated" and w.start_ms >= last_end and w.end_ms >= win_start and w.start_ms <= win_end]
        if not candidates:
            sent.words = _interpolate_tokens_in_bounds(tokens, sent.start_ms, sent.end_ms, "estimated")
            sent.timing_source = "estimated"
            continue

        tok_norms = [norm_match_token(t["surface"]) for t in tokens]
        cand_norms = [norm_match_token(w.text) for w in candidates]
        sm = difflib.SequenceMatcher(None, tok_norms, cand_norms, autojunk=False)
        matched: dict[int, TimedWord] = {}

        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    rw = candidates[j1 + k]
                    matched[i1 + k] = TimedWord(
                        text=tokens[i1 + k]["surface"],
                        start_ms=rw.start_ms,
                        end_ms=rw.end_ms,
                        timing_source=source_tag,
                        confidence=rw.confidence,
                    )
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    a, b = tok_norms[i1 + k], cand_norms[j1 + k]
                    if a and b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.72:
                        rw = candidates[j1 + k]
                        matched[i1 + k] = TimedWord(
                            text=tokens[i1 + k]["surface"],
                            start_ms=rw.start_ms,
                            end_ms=rw.end_ms,
                            timing_source=source_tag,
                            confidence=round(rw.confidence * 0.85, 3),
                        )

        if matched:
            last_end = max(w.start_ms for w in matched.values())+1
        anchored_words += len(matched)
        # Fill unmatched slots between nearest anchored neighbors inside sentence window
        out_words: list[TimedWord | None] = [matched.get(i) for i in range(len(tokens))]
        first_real_ms = min((w.start_ms for w in matched.values()), default=sent.start_ms)
        last_real_ms = max((w.end_ms for w in matched.values()), default=sent.end_ms)
        eff_sent_start = min(sent.start_ms, first_real_ms)
        eff_sent_end = max(sent.end_ms, last_real_ms)

        i = 0
        while i < len(out_words):
            if out_words[i] is not None:
                i += 1
                continue
            j = i
            while j < len(out_words) and out_words[j] is None:
                j += 1
            left_ms = out_words[i - 1].end_ms if i > 0 and out_words[i - 1] is not None else eff_sent_start
            has_right_anchor = j < len(out_words) and out_words[j] is not None
            if has_right_anchor:
                anchor_start = out_words[j].start_ms  # type: ignore[union-attr]
                if anchor_start <= left_ms:
                    left_ms = max(0, anchor_start - max(1, j - i))
                right_ms = max(left_ms + 1, anchor_start)
            else:
                right_ms = max(left_ms + (j - i) * 120, eff_sent_end)
            est = _interpolate_tokens_in_bounds(tokens[i:j], left_ms, right_ms, "estimated")
            for k, tw in enumerate(est):
                out_words[i + k] = tw
            i = j

        final_words = [w for w in out_words if w is not None]
        # Guarantee monotonic non-overlapping timestamps without mutating real caption anchors
        for k in range(1, len(final_words)):
            prev_w = final_words[k - 1]
            cur_w = final_words[k]
            if cur_w.timing_source == "estimated":
                next_real_start = next(
                    (fw.start_ms for fw in final_words[k + 1 :] if fw.timing_source != "estimated"),
                    None,
                )
                if cur_w.start_ms < prev_w.end_ms:
                    cur_w.start_ms = min(prev_w.end_ms, next_real_start) if next_real_start is not None else prev_w.end_ms
                if cur_w.end_ms <= cur_w.start_ms:
                    cur_w.end_ms = cur_w.start_ms + 40
                if next_real_start is not None and cur_w.end_ms > next_real_start:
                    cur_w.end_ms = max(cur_w.start_ms, next_real_start)
            elif prev_w.timing_source == "estimated" and prev_w.end_ms > cur_w.start_ms:
                prev_w.end_ms = cur_w.start_ms
                if prev_w.start_ms > cur_w.start_ms:
                    prev_w.start_ms = cur_w.start_ms

        sent.words = final_words
        real_cnt = len(matched)
        if real_cnt > 0:
            sent.timing_source = source_tag
            # Refine coarse/estimated sentence bounds to match the real aligned word span
            w_start = final_words[0].start_ms
            w_end = final_words[-1].end_ms
            if out_words[0] is not None and out_words[0].timing_source == source_tag:
                sent.start_ms = w_start
            else:
                sent.start_ms = min(sent.start_ms, w_start)
            if out_words[-1] is not None and out_words[-1].timing_source == source_tag:
                sent.end_ms = max(sent.start_ms + 100, w_end)
            else:
                sent.end_ms = max(sent.start_ms + 100, sent.end_ms, w_end)
        else:
            sent.timing_source = "estimated"

    # Reconcile cross-sentence monotonicity after real-word boundary refinement
    for idx in range(1, len(sentences)):
        prev_s = sentences[idx - 1]
        cur_s = sentences[idx]
        if cur_s.start_ms < prev_s.start_ms:
            cur_s.start_ms = prev_s.start_ms
        if prev_s.end_ms > cur_s.start_ms:
            prev_last_real = max(
                (w.end_ms for w in prev_s.words if w.timing_source == source_tag),
                default=prev_s.start_ms + 100,
            )
            if (
                prev_last_real <= cur_s.start_ms
                and cur_s.start_ms >= prev_s.start_ms + 100
                and (idx < 2 or cur_s.start_ms >= sentences[idx - 2].end_ms)
            ):
                prev_s.end_ms = cur_s.start_ms
                prev_tok_end = prev_s.start_ms
                for w in prev_s.words:
                    if w.timing_source == "estimated":
                        w.start_ms = max(prev_tok_end, min(w.start_ms, prev_s.end_ms))
                        w.end_ms = max(w.start_ms, min(w.end_ms, prev_s.end_ms))
                    prev_tok_end = max(prev_tok_end, w.end_ms)
            elif prev_s.end_ms > cur_s.start_ms + 200:
                cur_s.start_ms = max(prev_s.start_ms, prev_s.end_ms - 150)
        if cur_s.end_ms < prev_s.end_ms:
            cur_s.end_ms = max(prev_s.end_ms, cur_s.start_ms + 100)
        if cur_s.end_ms - cur_s.start_ms > 24900:
            cur_s.end_ms = max(prev_s.end_ms, cur_s.start_ms + 24900)
        # Keep estimated words inside refined sentence bounds without moving real anchors
        prev_end = cur_s.start_ms
        for w in cur_s.words:
            if w.timing_source == "estimated":
                w.start_ms = max(prev_end, cur_s.start_ms, min(w.start_ms, cur_s.end_ms))
                w.end_ms = max(w.start_ms, min(w.end_ms, cur_s.end_ms))
            prev_end = max(prev_end, w.end_ms)

    rebalance_prepared_sentence_boundaries(sentences)
    return (anchored_words / total_words) if total_words else 0.0


def _rebalance_boundary_pair(
    tail_surfaces: list[str],
    head_surfaces: list[str],
    span_start: int,
    span_end: int,
    prev_start_ms: int,
    prev_end_ms: int,
    cur_start_ms: int,
    cur_end_ms: int,
) -> tuple[list[TimedWord], list[TimedWord], int, int] | None:
    """Redistribute adjacent unanchored boundary words using syllable + sentence-end pause weights.

    Fixes coarse integer-second cue cuts (e.g. a 5-syllable final word crammed into 120–215ms while
    the next sentence's 1–2 syllable opening word steals 700–980ms before the next real anchor).
    """
    if not tail_surfaces or span_end <= span_start + 80:
        return None

    # Case A: Unanchored words on BOTH sides of a coarse/adjacent sentence boundary
    if head_surfaces and abs(cur_start_ms - prev_end_ms) <= 450:
        if span_end - span_start < 160:
            return None
        combined = [{"surface": s} for s in tail_surfaces] + [{"surface": s} for s in head_surfaces]
        pauses = [0.0] * len(combined)
        pauses[len(tail_surfaces) - 1] = 2.4  # natural sentence-final pause after prev_s's last word
        est = _interpolate_tokens_in_bounds(combined, span_start, span_end, "estimated", pause_after=pauses)
        tail_est = est[: len(tail_surfaces)]
        head_est = est[len(tail_surfaces) :]
        new_prev_end = tail_est[-1].end_ms
        new_cur_start = head_est[0].start_ms
        # Give prev_s half of any inter-sentence pause release so final consonants never clip
        if new_cur_start > new_prev_end:
            release = min(140, (new_cur_start - new_prev_end) // 2)
            new_prev_end = min(new_cur_start, new_prev_end + release)
            tail_est[-1].end_ms = new_prev_end
        if new_prev_end - prev_start_ms > 24900 or cur_end_ms - new_cur_start < 100 or new_prev_end < prev_start_ms + 100:
            return None
        return tail_est, head_est, new_prev_end, new_cur_start

    # Case B: Unanchored trailing word(s) crammed short before an unused gap into cur_s's real anchor
    if not head_surfaces and cur_start_ms > prev_end_ms + 40:
        expected_ms = sum(max(180, int(round(_token_speech_weight(s) * 95))) for s in tail_surfaces)
        cur_span = prev_end_ms - span_start
        if cur_span < expected_ms:
            new_prev_end = min(cur_start_ms, span_start + expected_ms, prev_start_ms + 24900)
            if new_prev_end > prev_end_ms + 30:
                tail_toks = [{"surface": s} for s in tail_surfaces]
                tail_est = _interpolate_tokens_in_bounds(tail_toks, span_start, new_prev_end, "estimated")
                return tail_est, [], new_prev_end, cur_start_ms

    return None


def _trim_flush_trailing_silence(
    word_surfaces: list[str],
    word_spans: list[tuple[int, int]],
    prev_end_ms: int,
    cur_start_ms: int,
) -> int | None:
    """Trim absorbed inter-sentence silence from a flush sentence-final word using this sentence's speaking pace.

    YouTube word streams only carry word start offsets (tOffsetMs); the last word of a sentence
    often absorbs the entire inter-sentence pause right up to next_sentence.start_ms (e.g. 921ms
    for a 4-syllable word when earlier words ran at ~55ms/weight), causing single-sentence loop
    to bleed into the next sentence's first 1–2 words.
    """
    if len(word_surfaces) < 3 or cur_start_ms - prev_end_ms > 60:
        return None
    last_start, last_end = word_spans[-1]
    last_dur = last_end - last_start
    if last_dur < 680:
        return None
    earlier_start = word_spans[0][0]
    earlier_end = word_spans[-2][1]
    earlier_span = earlier_end - earlier_start
    if earlier_span < 350:
        return None
    earlier_weight = sum(_token_speech_weight(s) for s in word_surfaces[:-1])
    if earlier_weight <= 0:
        return None
    ms_per_weight = earlier_span / earlier_weight
    last_weight = _token_speech_weight(word_surfaces[-1])
    # Generous 1.45x sentence-final lengthening margin so the final syllable is never clipped.
    generous_dur = int(round(max(420.0, min(780.0, last_weight * ms_per_weight * 1.45))))
    if last_dur - generous_dur < 140:
        return None
    trimmed_end = last_start + generous_dur
    if trimmed_end >= prev_end_ms - 80:
        return None
    return trimmed_end


def rebalance_prepared_sentence_boundaries(sentences: list[PreparedSentence]) -> None:
    """Apply cross-sentence boundary rebalancing to PreparedSentence objects after alignment."""
    for idx in range(1, len(sentences)):
        prev_s = sentences[idx - 1]
        cur_s = sentences[idx]
        if not prev_s.words or not cur_s.words:
            continue

        tail_idx = len(prev_s.words)
        while tail_idx > 0 and prev_s.words[tail_idx - 1].timing_source == "estimated":
            tail_idx -= 1
        if tail_idx == len(prev_s.words):
            trimmed = _trim_flush_trailing_silence(
                [w.text for w in prev_s.words],
                [(w.start_ms, w.end_ms) for w in prev_s.words],
                prev_s.end_ms,
                cur_s.start_ms,
            )
            if (
                trimmed is not None
                and trimmed >= prev_s.start_ms + 100
                and (idx < 2 or trimmed >= sentences[idx - 2].end_ms)
            ):
                prev_s.words[-1].end_ms = trimmed
                prev_s.end_ms = trimmed
            continue

        head_idx = 0
        while head_idx < len(cur_s.words) and cur_s.words[head_idx].timing_source == "estimated":
            head_idx += 1

        span_start = prev_s.words[tail_idx - 1].end_ms if tail_idx > 0 else prev_s.start_ms
        span_end = cur_s.words[head_idx].start_ms if head_idx < len(cur_s.words) else cur_s.end_ms
        # Only rebalance when at least one side has a real anchor grounding the span
        if tail_idx == 0 and head_idx == len(cur_s.words):
            continue

        res = _rebalance_boundary_pair(
            [w.text for w in prev_s.words[tail_idx:]],
            [w.text for w in cur_s.words[:head_idx]],
            span_start,
            span_end,
            prev_s.start_ms,
            prev_s.end_ms,
            cur_s.start_ms,
            cur_s.end_ms,
        )
        if not res:
            continue
        tail_est, head_est, new_prev_end, new_cur_start = res
        min_prev_end = sentences[idx - 2].end_ms if idx >= 2 else 0
        if (
            new_prev_end < min_prev_end
            or new_prev_end > cur_s.end_ms
            or new_cur_start < prev_s.start_ms
            or new_cur_start < new_prev_end - 200
            or (idx + 1 < len(sentences) and new_cur_start > sentences[idx + 1].start_ms)
        ):
            continue
        for w, tw in zip(prev_s.words[tail_idx:], tail_est):
            w.start_ms, w.end_ms = tw.start_ms, tw.end_ms
        for w, tw in zip(cur_s.words[:head_idx], head_est):
            w.start_ms, w.end_ms = tw.start_ms, tw.end_ms
        prev_s.end_ms = new_prev_end
        cur_s.start_ms = new_cur_start


def rebalance_sentence_dicts(sentences: list[dict]) -> None:
    """Non-destructively rebalance coarse unanchored boundaries on serialized DB sentences (existing videos)."""
    for idx in range(1, len(sentences)):
        prev_s = sentences[idx - 1]
        cur_s = sentences[idx]
        if prev_s.get("is_edited") or cur_s.get("is_edited"):
            continue
        prev_words = [t for t in (prev_s.get("tokens") or []) if not t.get("is_punctuation")]
        cur_words = [t for t in (cur_s.get("tokens") or []) if not t.get("is_punctuation")]
        if not prev_words or not cur_words:
            continue

        tail_idx = len(prev_words)
        while tail_idx > 0 and (prev_words[tail_idx - 1].get("timing_source") or "estimated") == "estimated":
            tail_idx -= 1
        if tail_idx == len(prev_words):
            prev_start_ms = int(prev_s.get("start_ms") or 0)
            prev_end_ms = int(prev_s.get("end_ms") or 0)
            cur_start_ms = int(cur_s.get("start_ms") or 0)
            trimmed = _trim_flush_trailing_silence(
                [str(t.get("surface") or "") for t in prev_words],
                [(int(t.get("start_ms") or prev_start_ms), int(t.get("end_ms") or prev_end_ms)) for t in prev_words],
                prev_end_ms,
                cur_start_ms,
            )
            if trimmed is not None and trimmed >= prev_start_ms + 100:
                prev_words[-1]["end_ms"] = trimmed
                prev_s["end_ms"] = trimmed
            continue

        head_idx = 0
        while head_idx < len(cur_words) and (cur_words[head_idx].get("timing_source") or "estimated") == "estimated":
            head_idx += 1

        if tail_idx == 0 and head_idx == len(cur_words):
            continue

        prev_start_ms = int(prev_s.get("start_ms") or 0)
        prev_end_ms = int(prev_s.get("end_ms") or 0)
        cur_start_ms = int(cur_s.get("start_ms") or 0)
        cur_end_ms = int(cur_s.get("end_ms") or 0)

        span_start = int(prev_words[tail_idx - 1].get("end_ms") or prev_start_ms) if tail_idx > 0 else prev_start_ms
        span_end = int(cur_words[head_idx].get("start_ms") or cur_end_ms) if head_idx < len(cur_words) else cur_end_ms

        res = _rebalance_boundary_pair(
            [str(t.get("surface") or "") for t in prev_words[tail_idx:]],
            [str(t.get("surface") or "") for t in cur_words[:head_idx]],
            span_start,
            span_end,
            prev_start_ms,
            prev_end_ms,
            cur_start_ms,
            cur_end_ms,
        )
        if not res:
            continue
        tail_est, head_est, new_prev_end, new_cur_start = res
        for tok, tw in zip(prev_words[tail_idx:], tail_est):
            tok["start_ms"] = tw.start_ms
            tok["end_ms"] = tw.end_ms
        for tok, tw in zip(cur_words[:head_idx], head_est):
            tok["start_ms"] = tw.start_ms
            tok["end_ms"] = tw.end_ms
        prev_s["end_ms"] = new_prev_end
        cur_s["start_ms"] = new_cur_start


_CYRILLIC_RE = re.compile(r"[а-яё]", re.I)
_SILENT_QU_GU_RE = re.compile(r"([qg])u(?=[eiéí])")
_FINAL_VOWEL_Y_RE = re.compile(r"([aeiouáéíóú])y$")
_LATIN_SYLLABLE_RE = re.compile(r"[iu]?[aeoáéó][iu]?|[iu]{1,2}|[íú]|y")
_WEIGHT_EDGE_PUNCT_RE = re.compile(r"^[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…]+|[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…]+$")
_UNSTRESSED_CLITICS = frozenset({
    # Spanish short unstressed function words / clitics (frequently reduced or merged via sinalefa)
    "a", "y", "o", "e", "u", "de", "en", "el", "la", "lo", "le", "se", "me", "te", "su",
    "un", "no", "si", "es", "al", "que", "del", "por", "con", "los", "las", "nos", "sus",
    "mi", "tu", "ya", "ni",
    # English short unstressed function words
    "an", "the", "to", "of", "in", "on", "at", "is", "it", "or", "as", "by", "be", "we",
    "he", "my", "so", "if", "do", "up",
    # Russian short unstressed prepositions / conjunctions / particles
    "и", "в", "к", "с", "у", "о", "а", "не", "на", "по", "за", "но", "да", "же", "ли",
    "бы", "от", "до", "из", "со", "ко", "во", "ни",
})


def _count_phonetic_syllables(word: str) -> int:
    """Estimate spoken syllable count: exact vowel count for Cyrillic, diphthong/silent-u aware for Spanish/Latin."""
    if _CYRILLIC_RE.search(word):
        return max(1, len(_VOWEL_RE.findall(word)))
    low = word.lower()
    low = _SILENT_QU_GU_RE.sub(r"\1", low)
    low = _FINAL_VOWEL_Y_RE.sub(r"\1i", low)
    nuclei = _LATIN_SYLLABLE_RE.findall(low)
    return max(1, len(nuclei)) if nuclei else max(1, len(_VOWEL_RE.findall(low)))


def _token_speech_weight(surface: str) -> float:
    """Acoustic duration weight using phonetic syllable count, consonant clusters, digits, and stage tags."""
    s = (surface or "").strip()
    if not s:
        return 1.0
    # Non-speech stage tags (e.g. [music], [applause], [laughter], [risas], [музыка]) span real interludes (~1.5–2.5s),
    # not a 300ms short word. Giving them realistic weight prevents surrounding speech from rushing across breaks.
    if STAGE_NOISE_RE.match(s) or (len(s) >= 3 and ((s[0] == "[" and s[-1] == "]") or (s[0] == "【" and s[-1] == "】"))):
        return 11.0
    core = _WEIGHT_EDGE_PUNCT_RE.sub("", s) or s
    digits = len(_DIGIT_RE.findall(core))
    letters = len(_ALPHA_RE.findall(core))
    if digits > 0 and letters == 0:
        return 1.2 + 1.5 * digits
    syllables = _count_phonetic_syllables(core)
    vowels = len(_VOWEL_RE.findall(core))
    consonants = max(0, letters - vowels)
    if digits == 0 and core.lower() in _UNSTRESSED_CLITICS:
        return 0.55 + 0.55 * syllables + 0.14 * consonants
    return 1.0 + 1.25 * syllables + 0.22 * consonants + 0.9 * digits


def _pause_weight_for_word_tail(surface: str) -> float:
    s = (surface or "").rstrip(" \"'»”)]")
    if not s:
        return 0.0
    if s[-1] in ".!?…":
        return 2.4
    if s[-1] in ",;:—–":
        return 1.15
    return 0.0


def _pause_weight_after(punct_surfaces: list[str]) -> float:
    if not punct_surfaces:
        return 0.0
    joined = "".join(punct_surfaces)
    if any(ch in joined for ch in ".!?…"):
        return 2.4
    if any(ch in joined for ch in ",;:—–"):
        return 1.15
    return 0.0


def _interpolate_tokens_in_bounds(
    tokens: list[dict],
    start_ms: int,
    end_ms: int,
    timing_source: str = "estimated",
    pause_after: list[float] | None = None,
    weight_overrides: list[float | None] | None = None,
) -> list[TimedWord]:
    """Syllable- and pause-weighted interpolation strictly clamped inside [start_ms, end_ms]."""
    if not tokens:
        return []
    lo = max(0, int(start_ms))
    hi = max(lo + 1, int(end_ms))
    span = hi - lo

    weights = [
        (
            float(weight_overrides[i])
            if weight_overrides and i < len(weight_overrides) and weight_overrides[i] is not None
            else _token_speech_weight(str(t.get("surface", "")))
        )
        for i, t in enumerate(tokens)
    ]
    pauses = [
        (max(0.0, float(pause_after[i])) if pause_after and i < len(pause_after) and i < len(tokens) - 1 else 0.0)
        for i in range(len(tokens))
    ]
    total_w = max(1e-6, sum(w + p for w, p in zip(weights, pauses)))

    cursor = float(lo)
    prev_end = lo
    out: list[TimedWord] = []
    last_idx = len(tokens) - 1
    for i, (t, w, p) in enumerate(zip(tokens, weights, pauses)):
        w_dur = (span * w) / total_w
        p_dur = (span * p) / total_w
        remaining_after = last_idx - i
        max_start = max(prev_end, hi - remaining_after - 1)
        s_ms = min(max_start, max(prev_end, int(round(cursor))))
        if i == last_idx:
            e_ms = max(s_ms + 1, hi) if s_ms < hi else hi
        else:
            max_end = max(s_ms + 1, hi - remaining_after)
            raw_end = int(round(cursor + w_dur))
            e_ms = min(max_end, max(s_ms + 1, raw_end))
        out.append(
            TimedWord(
                text=str(t.get("surface", "")),
                start_ms=s_ms,
                end_ms=e_ms,
                timing_source=timing_source,
                confidence=0.0,
            )
        )
        prev_end = e_ms
        cursor += w_dur + p_dur
    return out


def _partition_tokens_by_sub_cues(
    non_punct: list[dict],
    sub_cues: list[dict],
) -> list[tuple[int, int, int, int]]:
    """Monotonically align non-punctuation tokens onto their originating raw sub-cues.

    Uses global sequence matching over concatenated sub-cue words so a sentence starting
    mid-cue is not fooled by repeated short function words (e.g. a/y/de/que) earlier in the cue.
    """
    tok_norms = [norm_match_token(str(t.get("surface", ""))) for t in non_punct]
    if not tok_norms or not sub_cues:
        return []

    flat_words: list[str] = []
    flat_cue_idx: list[int] = []
    for ci, sc in enumerate(sub_cues):
        c_text = str(sc.get("raw_text") or sc.get("text") or "")
        for m in _WORD_EXTRACT_RE.findall(c_text):
            nw = norm_match_token(m)
            if nw:
                flat_words.append(nw)
                flat_cue_idx.append(ci)
    if not flat_words:
        return []

    sm = difflib.SequenceMatcher(None, tok_norms, flat_words, autojunk=False)
    cue_bounds: dict[int, list[int]] = {}
    for block in sm.get_matching_blocks():
        if block.size <= 0:
            continue
        for off in range(block.size):
            t_idx = block.a + off
            c_idx = flat_cue_idx[block.b + off]
            b = cue_bounds.get(c_idx)
            if b is None:
                cue_bounds[c_idx] = [t_idx, t_idx]
            else:
                if t_idx < b[0]:
                    b[0] = t_idx
                if t_idx > b[1]:
                    b[1] = t_idx

    cue_spans: list[tuple[int, int, int, int]] = []
    prev_end = 0
    for ci in sorted(cue_bounds):
        first_hit, last_hit = cue_bounds[ci]
        if last_hit < prev_end:
            continue
        lo_hit = max(prev_end, first_hit)
        sc = sub_cues[ci]
        cue_spans.append((lo_hit, last_hit + 1, int(sc["start_ms"]), int(sc["end_ms"])))
        prev_end = last_hit + 1
    return cue_spans


def _bracketed_stage_weight_overrides(tokens: list[dict], non_punct_indices: list[int]) -> list[float | None]:
    """Detect tokens inside bracketed stage-noise tags (e.g. [risas], [música], [applause])
    whose surrounding brackets were split into punctuation tokens by the tokenizer."""
    overrides: list[float | None] = [None] * len(non_punct_indices)
    idx_to_k = {tok_idx: k for k, tok_idx in enumerate(non_punct_indices)}
    open_close = {"[": "]", "【": "】"}
    i = 0
    n = len(tokens)
    while i < n:
        surf = str(tokens[i].get("surface") or "").strip()
        close_ch = open_close.get(surf)
        if close_ch and tokens[i].get("is_punctuation"):
            # Look ahead up to 5 tokens for the matching closing bracket
            close_pos = -1
            for j in range(i + 1, min(n, i + 6)):
                if tokens[j].get("is_punctuation") and str(tokens[j].get("surface") or "").strip() == close_ch:
                    close_pos = j
                    break
            if close_pos > i + 1:
                inner_ks = [idx_to_k[p] for p in range(i + 1, close_pos) if p in idx_to_k]
                if inner_ks:
                    per_tok = 11.0 / len(inner_ks)
                    for k in inner_ks:
                        overrides[k] = per_tok
                i = close_pos + 1
                continue
        i += 1
    return overrides


def fill_estimated_token_timings(
    sent_start_ms: int,
    sent_end_ms: int,
    tokens: list[dict],
    sub_cues: list[dict] | None = None,
) -> list[dict]:
    """Fill missing word timings strictly within [sent_start_ms, sent_end_ms].
    - Preserves all existing real/anchored word timings and interpolates only missing gaps.
    - When a merged sentence has >=2 originating raw_cues and no real word anchors, anchors
      each sub-cue's words to its own raw cue time window to prevent mid-sentence rushing.
    - Applies syllable weights and intra-sentence punctuation pause weights.
    """
    non_punct_indices = [idx for idx, t in enumerate(tokens) if not t.get("is_punctuation")]
    if not non_punct_indices:
        return tokens
    non_punct = [tokens[idx] for idx in non_punct_indices]

    lo_bound = max(0, int(sent_start_ms))
    hi_bound = max(lo_bound + 1, int(sent_end_ms))

    # 0) Sanitize pre-existing timings so out-of-sentence or reversed anchors never leak
    #    out-of-bounds or cause cross-sentence jumps while preserving valid in-bounds anchors.
    for idx_np, t in enumerate(non_punct):
        raw_s = t.get("start_ms")
        raw_e = t.get("end_ms")
        if raw_s is None or raw_e is None:
            continue
        s_i = int(raw_s)
        e_i = int(raw_e)
        if e_i < s_i or e_i <= lo_bound or s_i >= hi_bound:
            t["start_ms"] = None
            t["end_ms"] = None
            continue
        clamped_s = max(lo_bound, min(hi_bound, s_i))
        clamped_e = max(clamped_s, min(hi_bound, e_i))
        if clamped_s != s_i or clamped_e != e_i:
            if s_i < lo_bound and any(non_punct[p].get("start_ms") is None for p in range(idx_np)):
                t["start_ms"] = None
                t["end_ms"] = None
            else:
                t["start_ms"] = clamped_s
                t["end_ms"] = clamped_e

    prev_anchor_start = lo_bound
    for t in non_punct:
        if t.get("start_ms") is None or t.get("end_ms") is None:
            continue
        s_i = int(t["start_ms"])
        e_i = int(t["end_ms"])
        if s_i < prev_anchor_start or e_i < prev_anchor_start:
            t["start_ms"] = None
            t["end_ms"] = None
            continue
        prev_anchor_start = s_i

    if all(t.get("start_ms") is not None and t.get("end_ms") is not None for t in non_punct):
        return tokens

    # Compute pause weight after each non-punctuation token from intervening punctuation tokens
    pauses: list[float] = []
    for k, tok_idx in enumerate(non_punct_indices):
        if k + 1 < len(non_punct_indices):
            next_idx = non_punct_indices[k + 1]
            inter_punct = [
                str(tokens[p].get("surface", ""))
                for p in range(tok_idx + 1, next_idx)
                if tokens[p].get("is_punctuation")
            ]
            pauses.append(_pause_weight_after(inter_punct))
        else:
            pauses.append(0.0)

    weight_overrides = _bracketed_stage_weight_overrides(tokens, non_punct_indices)

    def _apply_slice(lo_k: int, hi_k: int, win_start: int, win_end: int) -> None:
        if lo_k >= hi_k:
            return
        est_words = _interpolate_tokens_in_bounds(
            non_punct[lo_k:hi_k],
            win_start,
            win_end,
            "estimated",
            pause_after=pauses[lo_k:hi_k],
            weight_overrides=weight_overrides[lo_k:hi_k],
        )
        for offset, ew in enumerate(est_words):
            t = non_punct[lo_k + offset]
            t["start_ms"] = ew.start_ms
            t["end_ms"] = ew.end_ms
            t["timing_source"] = "estimated"

    lo_bound = max(0, int(sent_start_ms))
    hi_bound = max(lo_bound + 1, int(sent_end_ms))

    # 1) Partial anchors exist: preserve anchored tokens and fill only missing gaps strictly between neighbors
    has_any_anchor = any(t.get("start_ms") is not None and t.get("end_ms") is not None for t in non_punct)
    if has_any_anchor:
        k = 0
        n = len(non_punct)
        while k < n:
            if non_punct[k].get("start_ms") is not None and non_punct[k].get("end_ms") is not None:
                k += 1
                continue
            j = k
            while j < n and (non_punct[j].get("start_ms") is None or non_punct[j].get("end_ms") is None):
                j += 1
            left_ms = int(non_punct[k - 1]["end_ms"]) if k > 0 else lo_bound
            raw_right = int(non_punct[j]["start_ms"]) if j < n else hi_bound
            left_ms = max(lo_bound, min(hi_bound, left_ms))
            clamped_right = max(lo_bound, min(hi_bound, raw_right))
            if clamped_right <= left_ms:
                anchor_ms = min(left_ms, clamped_right)
                if k > 0:
                    prev_start = max(lo_bound, min(hi_bound, int(non_punct[k - 1]["start_ms"])))
                    anchor_ms = max(prev_start, anchor_ms)
                if j < n:
                    anchor_ms = max(0, min(anchor_ms, raw_right))
                for idx_m in range(k, j):
                    non_punct[idx_m]["start_ms"] = anchor_ms
                    non_punct[idx_m]["end_ms"] = anchor_ms
                    non_punct[idx_m]["timing_source"] = "estimated"
            else:
                _apply_slice(k, j, left_ms, clamped_right)
            k = j
        return tokens

    # 2) Multi-cue merged sentence with no real word anchors: anchor each interior sub-cue boundary
    if sub_cues and len(sub_cues) >= 2:
        ordered_cues = sorted(sub_cues, key=lambda c: (int(c.get("start_ms", 0)), int(c.get("end_ms", 0))))
        spans = _partition_tokens_by_sub_cues(non_punct, ordered_cues)
        # Keep only strictly interior cue start boundaries with realistic speaking time per word
        anchors: list[tuple[int, int]] = [(0, lo_bound)]
        for t_lo, _, c_start, _ in spans:
            if t_lo <= anchors[-1][0] or t_lo >= len(non_punct):
                continue
            if not (lo_bound + 80 <= c_start <= hi_bound - 80):
                continue
            prev_tok, prev_t = anchors[-1]
            if c_start - prev_t < max(80, 45 * (t_lo - prev_tok)):
                continue
            if hi_bound - c_start < max(80, 45 * (len(non_punct) - t_lo)):
                continue
            anchors.append((t_lo, c_start))
        if len(anchors) >= 2:
            anchors.append((len(non_punct), hi_bound))
            for idx_a in range(len(anchors) - 1):
                t_lo, win_start = anchors[idx_a]
                t_hi, win_end = anchors[idx_a + 1]
                _apply_slice(t_lo, t_hi, win_start, win_end)
            return tokens

    # 3) Single-cue fallback: syllable + punctuation-pause weighted interpolation inside [sent_start_ms, sent_end_ms]
    _apply_slice(0, len(non_punct), lo_bound, hi_bound)
    return tokens
