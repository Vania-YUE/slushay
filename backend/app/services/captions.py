from __future__ import annotations

import difflib
import html
import re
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
HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class ParsedCue:
    cue_index: int
    start_ms: int
    end_ms: int
    text: str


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
        else:
            h = 0
            mi = int(m.group("m2"))
            s = int(m.group("s2"))
            ms = int(m.group("ms2").ljust(3, "0")[:3])
        return ((h * 3600) + (mi * 60) + s) * 1000 + ms

    # Support MM:SS or HH:MM:SS without ms
    parts = raw.split(":")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return (int(parts[0]) * 60 + int(parts[1])) * 1000
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return (int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])) * 1000
    raise CaptionParseError(f"无法解析时间戳: {raw}")


def _clean_cue_text(lines: list[str]) -> str:
    cleaned = [HTML_TAG_RE.sub("", ln).strip() for ln in lines]
    text = " ".join(ln for ln in cleaned if ln)
    return re.sub(r"\s+", " ", text).strip()


def detect_format(content: str) -> str:
    stripped = content.lstrip("\ufeff").strip()
    if not stripped:
        raise CaptionParseError("字幕内容为空")
    if stripped.upper().startswith("WEBVTT"):
        return "vtt"
    if "-->" in stripped:
        return "srt"
    for line in stripped.splitlines()[:5]:
        if BRACKET_LINE_RE.match(line.strip()):
            return "timestamped"
    raise CaptionParseError("未识别到有效的 SRT、WebVTT 或带时间戳字幕格式。如需导入无时间戳纯文本，请将格式显式切换为「纯文本」。")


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
        if end_ms < start_ms:
            end_ms = start_ms + 500
        text = _clean_cue_text(lines[arrow_idx + 1 :])
        if not text:
            continue
        cues.append(ParsedCue(cue_index=len(cues), start_ms=start_ms, end_ms=end_ms, text=text))
    if not cues:
        raise CaptionParseError("未在 SRT/VTT 中解析到有效字幕条目，请检查时间戳格式 (HH:MM:SS,mmm --> HH:MM:SS,mmm)")
    return cues


def parse_timestamped_text(content: str) -> list[ParsedCue]:
    lines = [ln.strip() for ln in content.lstrip("\ufeff").splitlines() if ln.strip()]
    raw_items: list[tuple[int, str]] = []
    for ln in lines:
        m = BRACKET_LINE_RE.match(ln)
        if not m:
            continue
        ts = parse_timestamp_ms(m.group("ts"))
        text = m.group("text").strip()
        if text:
            raw_items.append((ts, text))
    if not raw_items:
        raise CaptionParseError("未解析到带时间戳文本，请使用如 [00:12] 句子内容 的格式")
    cues: list[ParsedCue] = []
    for i, (start_ms, text) in enumerate(raw_items):
        if i + 1 < len(raw_items):
            end_ms = max(start_ms + 500, raw_items[i + 1][0])
        else:
            end_ms = start_ms + 4000
        cues.append(ParsedCue(cue_index=i, start_ms=start_ms, end_ms=end_ms, text=text))
    return cues


def parse_plain_text(content: str) -> list[ParsedCue]:
    lines = [ln.strip() for ln in content.lstrip("\ufeff").splitlines() if ln.strip()]
    if not lines:
        raise CaptionParseError("文本内容为空")
    # Synthetic spacing (0..0 when no real timestamps, or 3s placeholders marked non-exact)
    cues: list[ParsedCue] = []
    cursor = 0
    for i, ln in enumerate(lines):
        cues.append(ParsedCue(cue_index=i, start_ms=cursor, end_ms=cursor + 4000, text=ln))
        cursor += 4000
    return cues


def parse_captions(content: str, fmt: str = "auto") -> tuple[str, list[ParsedCue]]:
    resolved = detect_format(content) if fmt == "auto" else fmt
    if resolved in ("srt", "vtt"):
        return resolved, parse_srt_or_vtt(content)
    if resolved == "timestamped":
        return resolved, parse_timestamped_text(content)
    if resolved == "plain":
        return resolved, parse_plain_text(content)
    raise CaptionParseError(f"不支持的字幕格式: {resolved}")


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


def clean_caption_text(raw: str) -> str:
    text = html.unescape(raw or "")
    text = HTML_TAG_RE.sub("", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def sanitize_cues(cues: list[ParsedCue]) -> list[ParsedCue]:
    """Filter empty/invalid cues cleanly instead of crashing the whole track."""
    cleaned: list[ParsedCue] = []
    for cue in sorted(cues, key=lambda c: (max(0, c.start_ms), c.cue_index)):
        text = clean_caption_text(cue.text)
        if not text:
            continue
        start_ms = max(0, int(cue.start_ms))
        end_ms = max(start_ms + 120, int(cue.end_ms))
        cleaned.append(ParsedCue(cue_index=len(cleaned), start_ms=start_ms, end_ms=end_ms, text=text))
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
        for sg in segs:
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
                    # Multiword offsets cannot establish individual word boundaries.
                    span = max(250, min(1800, len(parts) * 260))
                    step = span / len(parts)
                    for pi, p in enumerate(parts):
                        ev_tokens.append((p, t_start + offset + int(pi * step), conf * 0.75, "estimated"))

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
                w.end_ms = max(w.start_ms + 80, min(nxt, w.start_ms + est))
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
        win_start = sent.start_ms - 2200
        win_end = sent.end_ms + 2200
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
        i = 0
        while i < len(out_words):
            if out_words[i] is not None:
                i += 1
                continue
            j = i
            while j < len(out_words) and out_words[j] is None:
                j += 1
            left_ms = out_words[i - 1].end_ms if i > 0 and out_words[i - 1] is not None else sent.start_ms
            right_ms = out_words[j].start_ms if j < len(out_words) and out_words[j] is not None else sent.end_ms
            right_ms = max(left_ms + (j - i) * 120, right_ms)
            est = _interpolate_tokens_in_bounds(tokens[i:j], left_ms, right_ms, "estimated")
            for k, tw in enumerate(est):
                out_words[i + k] = tw
            i = j

        final_words = [w for w in out_words if w is not None]
        # Guarantee monotonic timestamps within the sentence
        for k in range(1, len(final_words)):
            if final_words[k].timing_source != "estimated":
                continue
            if final_words[k].start_ms < final_words[k - 1].start_ms:
                final_words[k].start_ms = final_words[k - 1].start_ms + 40
            if final_words[k].end_ms <= final_words[k].start_ms:
                final_words[k].end_ms = final_words[k].start_ms + 120

        sent.words = final_words
        real_cnt = len(matched)
        if real_cnt == len(tokens):
            sent.timing_source = source_tag
        elif real_cnt > 0:
            sent.timing_source = source_tag
        else:
            sent.timing_source = "estimated"

    return (anchored_words / total_words) if total_words else 0.0


def _interpolate_tokens_in_bounds(
    tokens: list[dict],
    start_ms: int,
    end_ms: int,
    timing_source: str = "estimated",
) -> list[TimedWord]:
    if not tokens:
        return []
    span = max(120 * len(tokens), end_ms - start_ms)
    weights = [max(2, len(t.get("surface", ""))) for t in tokens]
    total_w = max(1, sum(weights))
    cursor = float(start_ms)
    out: list[TimedWord] = []
    for t, w in zip(tokens, weights):
        dur = (span * w) / total_w
        s_ms = int(round(cursor))
        e_ms = max(s_ms + 80, int(round(cursor + dur)))
        out.append(TimedWord(text=t["surface"], start_ms=s_ms, end_ms=e_ms, timing_source=timing_source, confidence=0.0))
        cursor += dur
    if out:
        out[-1].end_ms = max(out[-1].start_ms + 80, end_ms)
    return out


def fill_estimated_token_timings(sent_start_ms: int, sent_end_ms: int, tokens: list[dict]) -> list[dict]:
    """For read-time historical sentences whose DB tokens lack word timestamps, fill bounded estimated timings."""
    non_punct = [t for t in tokens if not t.get("is_punctuation")]
    if not non_punct:
        return tokens
    if all(t.get("start_ms") is not None and t.get("end_ms") is not None for t in non_punct):
        return tokens

    # Check if partial anchors exist; fill missing spans only
    est_words = _interpolate_tokens_in_bounds(non_punct, sent_start_ms, sent_end_ms, "estimated")
    idx = 0
    for t in tokens:
        if t.get("is_punctuation"):
            continue
        ew = est_words[idx]
        idx += 1
        if t.get("start_ms") is None or t.get("end_ms") is None:
            t["start_ms"] = ew.start_ms
            t["end_ms"] = ew.end_ms
            t["timing_source"] = "estimated"
    return tokens
