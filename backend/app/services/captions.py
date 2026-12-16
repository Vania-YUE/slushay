from __future__ import annotations

import re
from dataclasses import dataclass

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
