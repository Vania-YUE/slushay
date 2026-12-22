from __future__ import annotations

import json
from collections import Counter

from fastapi import APIRouter, HTTPException

from app.db import get_conn, utc_now
from app.languages.registry import get_adapter, list_languages
from app.schemas import MorphAnalyzeRequest, StressOverrideRequest
from app.services.dictionaries import build_dictionary_links
from app.services.local_dicts import lookup_local_dictionaries
from app.services.russian_stress import (
    ACUTE,
    RussianStressResolver,
    digest,
    plain,
    positions,
    refresh_tokens,
)

router = APIRouter(prefix="/api", tags=["nlp"])


@router.get("/languages")
def get_languages():
    return list_languages()


@router.post("/nlp/analyze")
def analyze_word_endpoint(payload: MorphAnalyzeRequest):
    adapter = get_adapter(payload.language_code)
    with get_conn() as conn:
        result = adapter.analyze_word(
            payload.word,
            payload.sentence,
            payload.include_paradigm,
            **(
                {"resolver": RussianStressResolver(conn)}
                if payload.language_code == "ru"
                else {}
            ),
        )
    primary = result.get("primary")
    lemma_str = primary["lemma"] if primary else adapter.normalize(payload.word)

    # Instant (<2ms) local offline dictionary pack enrichment
    local_hit = lookup_local_dictionaries(payload.word, adapter.language_code, lemma=lemma_str)
    if local_hit:
        if primary is not None:
            if not primary.get("gloss_zh") and local_hit.get("zh"):
                primary["gloss_zh"] = local_hit["zh"]
            if not primary.get("gloss_en") and local_hit.get("en"):
                primary["gloss_en"] = local_hit["en"]
            if not primary.get("phonetic") and local_hit.get("phonetic"):
                primary["phonetic"] = local_hit["phonetic"]
        if not result.get("phonetic") and local_hit.get("phonetic"):
            result["phonetic"] = local_hit["phonetic"]

    # Enrich with local DB lemma state & saved senses if present
    db_lemma = None
    with get_conn() as conn:
        if lemma_str:
            row = conn.execute(
                "SELECT id, lemma, pos, mastery_status, gloss_zh, gloss_en, notes, language_code FROM lemmas WHERE language_code = ? AND normalized = ? ORDER BY id ASC LIMIT 1",
                (adapter.language_code, adapter.normalize(lemma_str)),
            ).fetchone()
            if row:
                db_lemma = dict(row)

    result["db_lemma"] = db_lemma
    result["language_code"] = adapter.language_code
    result["dictionaries"] = build_dictionary_links(
        payload.word, lemma=lemma_str, language_code=adapter.language_code
    )
    return result


@router.get("/videos/{video_id}/difficulty")
def get_video_difficulty(video_id: int):
    with get_conn() as conn:
        video = conn.execute("SELECT id, title, duration_ms FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not video:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        sentences = conn.execute(
            "SELECT id, start_ms, end_ms FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
        token_rows = conn.execute(
            """
            SELECT t.normalized, t.lemma_id,
                   l.lemma, l.pos, l.mastery_status, l.gloss_zh, l.gloss_en
            FROM token_occurrences t
            LEFT JOIN lemmas l ON l.id = t.lemma_id
            WHERE t.video_id = ? AND t.is_punctuation = 0 AND t.lemma_id IS NOT NULL
            """,
            (video_id,),
        ).fetchall()

    total_tokens = len(token_rows)
    unique_word_forms = len({r["normalized"] for r in token_rows})
    sentence_count = len(sentences)
    avg_words_per_sentence = round(total_tokens / sentence_count, 1) if sentence_count else 0.0

    # Active speech span in minutes (sum of sentence durations, fallback to video duration)
    active_ms = sum(max(0, s["end_ms"] - s["start_ms"]) for s in sentences)
    span_ms = active_ms if active_ms > 0 else int(video["duration_ms"] or 0)
    speech_rate_wpm = round((total_tokens / (span_ms / 60000.0)), 1) if span_ms > 0 and total_tokens > 0 else 0.0

    lemma_meta: dict[int, dict] = {}
    unknown_counts: Counter[int] = Counter()
    for r in token_rows:
        lid = r["lemma_id"]
        st = r["mastery_status"] or "New"
        if lid not in lemma_meta:
            lemma_meta[lid] = {
                "lemma_id": lid,
                "lemma": r["lemma"],
                "pos": r["pos"] or "",
                "status": st,
                "gloss_zh": r["gloss_zh"] or "",
                "gloss_en": r["gloss_en"] or "",
            }
        if st == "New":
            unknown_counts[lid] += 1

    unique_lemmas = len(lemma_meta)
    known_count = sum(1 for m in lemma_meta.values() if m["status"] == "Known")
    learning_count = sum(1 for m in lemma_meta.values() if m["status"] in ("Learning", "Reviewing"))
    new_count = sum(1 for m in lemma_meta.values() if m["status"] == "New")

    lexical_diversity = round(unique_lemmas / total_tokens, 3) if total_tokens else 0.0
    known_ratio = round(known_count / unique_lemmas, 3) if unique_lemmas else 0.0
    learning_ratio = round(learning_count / unique_lemmas, 3) if unique_lemmas else 0.0
    new_ratio = round(new_count / unique_lemmas, 3) if unique_lemmas else 0.0

    # Heuristic CEFR / ТРКИ estimate based on WPM, avg sentence length, and new lemma ratio
    score = 0.0
    if speech_rate_wpm >= 135:
        score += 2.0
    elif speech_rate_wpm >= 100:
        score += 1.2
    elif speech_rate_wpm >= 70:
        score += 0.6

    if avg_words_per_sentence >= 12:
        score += 1.5
    elif avg_words_per_sentence >= 8:
        score += 0.8

    if new_ratio >= 0.7:
        score += 1.0
    elif new_ratio >= 0.4:
        score += 0.5

    if total_tokens == 0:
        estimated_level = "未知（暂无字幕）"
    elif score >= 3.5:
        estimated_level = "B2–C1 (中高级母语语速)"
    elif score >= 2.2:
        estimated_level = "B1–B2 (中级真实口语)"
    elif score >= 1.1:
        estimated_level = "A2–B1 (初中级日常)"
    else:
        estimated_level = "A1–A2 (基础入门)"

    top_unknown = [
        {
            "lemma_id": lid,
            "lemma": lemma_meta[lid]["lemma"],
            "pos": lemma_meta[lid]["pos"],
            "count": cnt,
            "gloss_zh": lemma_meta[lid]["gloss_zh"],
            "gloss_en": lemma_meta[lid]["gloss_en"],
        }
        for lid, cnt in unknown_counts.most_common(10)
    ]

    return {
        "video_id": video_id,
        "total_tokens": total_tokens,
        "unique_word_forms": unique_word_forms,
        "unique_lemmas": unique_lemmas,
        "sentence_count": sentence_count,
        "avg_words_per_sentence": avg_words_per_sentence,
        "speech_rate_wpm": speech_rate_wpm,
        "lexical_diversity": lexical_diversity,
        "known_ratio": known_ratio,
        "learning_ratio": learning_ratio,
        "new_ratio": new_ratio,
        "estimated_level": estimated_level,
        "top_unknown_lemmas": top_unknown,
    }


@router.post("/videos/{video_id}/expressions")
def extract_video_expressions(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        sentences = conn.execute(
            "SELECT id, start_ms, text_ru FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()

    adapter = get_adapter(v_lang)
    items: list[dict] = []
    seen_pairs: set[tuple[int, str]] = set()
    for s in sentences:
        matches = adapter.detect_expressions(s["text_ru"])
        for m in matches:
            key = (s["id"], m["expression"])
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            items.append(
                {
                    "sentence_id": s["id"],
                    "start_ms": s["start_ms"],
                    "sentence_text": s["text_ru"],
                    "expression": m["expression"],
                    "matched_text": m["matched_text"],
                    "category": m["category"],
                    "register": m["register"],
                    "meaning_zh": m["meaning_zh"],
                    "meaning_en": m["meaning_en"],
                    "note": m["note"],
                    "source": f"local_{v_lang}_lexicon",
                }
            )

    return {"video_id": video_id, "language_code": v_lang, "count": len(items), "expressions": items}


@router.post("/nlp/stress/override")
def stress_override(payload: StressOverrideRequest):
    word = plain(payload.surface)
    lemma = plain(payload.lemma)
    ctx = digest(payload.sentence)
    if not word:
        raise HTTPException(422, "请输入词形")
    with get_conn() as conn:
        if payload.action == "override":
            form = payload.stressed_form.lower()
            if (
                plain(form).replace("ё", "е") != word.replace("ё", "е")
                or len(positions(form)) != 1
                or form.count(ACUTE) + form.count("ё") != 1
            ):
                raise HTTPException(422, "请保留原词并标注一个重读元音")
            now = utc_now()
            conn.execute(
                """INSERT INTO main.stress_overrides
                (normalized_surface,lemma,context_hash,stressed_form,stress_positions_json,note,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id, normalized_surface,lemma,context_hash)
                DO UPDATE SET stressed_form=excluded.stressed_form, stress_positions_json=excluded.stress_positions_json,
                note=excluded.note,updated_at=excluded.updated_at""",
                (
                    word,
                    lemma,
                    ctx,
                    form,
                    json.dumps(positions(form)),
                    payload.note,
                    now,
                    now,
                ),
            )
        elif payload.action == "clear":
            conn.execute(
                "DELETE FROM main.stress_overrides WHERE user_id=current_user_id() AND normalized_surface=? AND lemma=? AND context_hash=?",
                (word, lemma, ctx),
            )
        conn.execute("DELETE FROM main.stress_cache WHERE user_id=current_user_id() AND surface=?", (word,))
        refresh_tokens(conn, word=word)
        return RussianStressResolver(conn).resolve_word(
            payload.surface, payload.sentence, lemma
        )
