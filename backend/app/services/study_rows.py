"""Non-destructive reading view. Raw captions, edits and word times stay on disk."""
from __future__ import annotations

import re

_RU = re.compile("[А-Яа-яЁё]")
_EN = re.compile("[A-Za-z]")
_ZH = re.compile("[\u3400-\u9fff]")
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


def reading_rows(rows: list[dict], language: str) -> list[dict]:
    """One selectable row per Russian sentence, even on bilingual source tracks."""
    if language != "ru":
        return rows
    texts = [_SOUND.sub("", r["text_ru"]).strip() for r in rows]
    if not any(_RU.search(t) for t in texts):
        return rows  # A wrong-language import must still be recoverable.
    visible: list[dict] = []
    mixed = any(_EN.search(t) and not _RU.search(t) for t in texts)
    attached: set[str] = set()
    for row, text in zip(rows, texts):
        # A named entity alone does not turn an English translation into Russian.
        english_frame = mixed and re.match(r"^(?:I|I'm|I’m|My|We|You|They|And|He|She|It)\s+[a-z]", text, re.I)
        if english_frame and len(_EN.findall(text)) >= len(_RU.findall(text)) and _RU.search(text):
            text = _RU.sub("", text).strip()
        if _RU.search(text) or (text and not any(c.isalpha() for c in text) and any(c.isdigit() for c in text)):
            visible.append(_source(row))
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
    return visible or rows


def reading_counts(conn, video_id: int, result: dict, language: str = "ru") -> list[dict]:
    rows = conn.execute(
        """SELECT id,start_ms,end_ms,text_ru,text_zh,text_en FROM sentences
           WHERE video_id=? ORDER BY seq_index,id""", (video_id,)
    )
    visible = reading_rows([dict(row) for row in rows], language)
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
