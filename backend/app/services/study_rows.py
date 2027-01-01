"""Non-destructive reading view. Raw captions, edits and word times stay on disk."""
from __future__ import annotations

import re

from app.services.captions import (
    FILLER_WORD_RE,
    MUSIC_TAG_RE,
    is_filler_word,
    strip_filler_words,
    strip_music_tags,
)

_RU = re.compile("[А-Яа-яЁё]")
_EN = re.compile("[A-Za-z]")
_ZH = re.compile("[\u3400-\u9fff]")
_ZH_LEAKED_FILLER_RE = re.compile(r"(?<![A-Za-z0-9'’\-])(?:um+|uh+m*|erm+)(?![A-Za-z0-9'’\-])")
_SOUND = re.compile(r"\[[^\]]{1,60}\]|【[^】]{1,60}】")


_PREFIX = re.compile(r"^(?:(?i:this is|that is|it is|these are|and this is|here is)\b[A-Za-z ,'-]*|[A-Za-z ,'-]+[.!?]|[\u3400-\u9fff，。！？ ]+[。！？])\s+(?=[А-ЯЁ])")
_SUFFIX = re.compile(r"(?<=[.!?])\s+(?:[A-Za-z][^А-Яа-яЁё]*|[\u3400-\u9fff][^А-Яа-яЁё]*)$")


def is_russian_track(text: str) -> bool:
    """Accept alternating lesson/translation lines on an explicitly Russian track."""
    cyrillic = len(_RU.findall(text))
    latin = len(_EN.findall(text))
    if cyrillic > latin:
        # Several isolated Cyrillic names can outweigh the surrounding English.
        return latin < 12 or bool(re.search(r"[А-Яа-яЁё]\s+[А-Яа-яЁё]", text))
    if cyrillic < 18 or 3 * cyrillic < latin:
        return False
    # Require several distinct Russian phrases, not isolated names in English prose.
    phrases = re.split(r"[A-Za-z\u3400-\u9fff]+", _SOUND.sub("", text))
    distinct = {tuple(re.findall(r"[а-яё]+", p.lower())) for p in phrases}
    return sum(len(words) >= 2 for words in distinct) >= 3


def _source(row: dict) -> dict:
    # Keep real code switching, proper names and every Cyrillic word. Only strip
    # clear translation boundaries in the reading view, never in stored cues.
    raw = row["text_ru"]
    result = dict(row)
    prefix = _PREFIX.match(raw)
    suffix = _SUFFIX.search(raw)
    if prefix or suffix:
        lo = prefix.end() if prefix else 0
        hi = suffix.start() if suffix else len(raw)
        if lo < hi and _RU.search(raw[lo:hi]):
            result["source_line"] = raw
            result["text_ru"] = raw[lo:hi]
            if "tokens" in row:
                result["tokens"] = [t for t in row["tokens"] if lo <= t["start_char"] < hi]
    return result


def _strip_music_from_row(row: dict) -> dict | None:
    """Non-destructively hide [музыка]/[Music]/♪ and hesitation fillers (um/uh/erm) from stored sentences & tokens."""
    fields = ("text_ru", "text_ru_stressed", "text_zh", "text_en")
    has_music = any(MUSIC_TAG_RE.search(str(row.get(k) or "")) for k in fields)
    src_text = str(row.get("text_ru") or "")
    zh_text = str(row.get("text_zh") or "")
    has_filler = bool(FILLER_WORD_RE.search(src_text)) and any(
        not (len(m.group("filler")) >= 2 and m.group("filler").isupper())
        for m in FILLER_WORD_RE.finditer(src_text)
    )
    has_zh_filler = bool(zh_text and _ZH.search(zh_text) and _ZH_LEAKED_FILLER_RE.search(zh_text))
    if not has_music and not has_filler and not has_zh_filler:
        return row
    out = dict(row)
    token_src = str(row.get("source_line") or row.get("text_ru") or "")
    if has_music:
        for k in fields:
            if k in out and out[k]:
                out[k] = strip_music_tags(str(out[k]))
    if has_filler:
        for k in ("text_ru", "text_ru_stressed"):
            if k in out and out[k]:
                out[k] = strip_filler_words(str(out[k]))
    if has_zh_filler and out.get("text_zh"):
        cleaned_zh = _ZH_LEAKED_FILLER_RE.sub("", str(out["text_zh"]))
        out["text_zh"] = re.sub(r"[ \t]{2,}", " ", cleaned_zh).strip()
    if not str(out.get("text_ru") or "").strip():
        return None
    if "tokens" in row and isinstance(row["tokens"], list):
        spans = [(m.start(), m.end()) for m in MUSIC_TAG_RE.finditer(token_src)] if MUSIC_TAG_RE.search(token_src) else []
        kept: list[dict] = []
        skipped_prev = False
        for tok in row["tokens"]:
            sc = tok.get("start_char")
            ec = tok.get("end_char")
            if spans and sc is not None and ec is not None and any(sc < hi and ec > lo for lo, hi in spans):
                skipped_prev = True
                continue
            surf = str(tok.get("surface") or "")
            if has_filler and not tok.get("is_punctuation") and is_filler_word(surf):
                # Do not strip measurements like "5 um"
                prev_surf = str(kept[-1].get("surface") or "") if kept else ""
                if not prev_surf.isdigit():
                    skipped_prev = True
                    continue
            if skipped_prev and tok.get("is_punctuation") and surf in (",", "…"):
                # Drop stray comma directly trailing a removed filler/music tag
                continue
            if skipped_prev and kept and tok.get("is_punctuation") and surf in ".;:!?":
                tok = dict(tok)
                tok["start_char"] = kept[-1]["end_char"]
            skipped_prev = False
            kept.append(tok)
        out["tokens"] = kept
    return out


def reading_rows(rows: list[dict], language: str, *, spoken_track: bool = False) -> list[dict]:
    """One selectable row per sentence, stripping non-speech music tags across all languages."""
    if language != "ru" or spoken_track:
        return [item for r in rows if (item := _strip_music_from_row(r)) is not None]
    texts = [_SOUND.sub("", r["text_ru"]).strip() for r in rows]
    if not any(_RU.search(t) for t in texts):
        return [item for r in rows if (item := _strip_music_from_row(r)) is not None]  # A wrong-language import must still be recoverable.
    visible: list[dict] = []
    mixed = any(_EN.search(t) and not _RU.search(t) for t in texts)
    attached: set[str] = set()
    for row, text in zip(rows, texts):
        # A named entity alone does not turn an English translation into Russian.
        english_frame = mixed and re.match(r"^(?:I|I'm|I’m|My|We|You|They|And|He|She|It)\s+[a-z]", text, re.I)
        if english_frame and len(_EN.findall(text)) >= len(_RU.findall(text)) and _RU.search(text):
            text = _RU.sub("", text).strip()
        if _RU.search(text) or (text and not any(c.isalpha() for c in text) and any(c.isdigit() for c in text)):
            cleaned = _strip_music_from_row(_source(row))
            if cleaned is not None:
                visible.append(cleaned)
            attached.clear()
            continue
        if not visible or not text:
            continue
        column = "text_zh" if _ZH.search(text) else "text_en" if _EN.search(text) else None
        if not column or column in attached:
            continue
        main = visible[-1]
        end = main.get("follow_end_ms", main["end_ms"])
        if row["start_ms"] > end + 750 or row["start_ms"] < main["start_ms"]:
            continue
        # Adjacency is sufficient for keeping the highlight, never for guessing
        # a translation. Only directly aligned tracks / translated fields are shown.
        attached.add(column)
        main["follow_end_ms"] = max(end, row["end_ms"])
    return visible or [item for r in rows if (item := _strip_music_from_row(r)) is not None]


def reading_counts(conn, video_id: int, result: dict, language: str = "ru") -> list[dict]:
    rows = conn.execute(
        """SELECT id,start_ms,end_ms,text_ru,text_zh,text_en FROM sentences
           WHERE video_id=? ORDER BY seq_index,id""", (video_id,)
    )
    spoken = language == "ru" and conn.execute(
        "SELECT 1 FROM videos WHERE id=? AND source_platform='bilibili' AND word_timing_source='asr'",
        (video_id,),
    ).fetchone() is not None
    visible = reading_rows([dict(row) for row in rows], language, spoken_track=spoken)
    result["sentence_count"] = len(visible)
    if language == "en":
        result["translated_count"] = sum(bool((s["text_zh"] or "").strip()) for s in visible)
    else:
        result["translated_count"] = sum(
            bool((s["text_zh"] or "").strip() and (s["text_en"] or "").strip()) for s in visible
        )
    return visible


def missing_count(conn, video_id: int, language: str) -> int:
    stats = {}
    reading_counts(conn, video_id, stats, language)
    return stats["sentence_count"] - stats["translated_count"]
