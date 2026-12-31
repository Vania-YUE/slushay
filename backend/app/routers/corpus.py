from __future__ import annotations

from datetime import date as date_cls, timedelta
import re
from typing import Literal

from fastapi import APIRouter, Body, HTTPException, Query

from app.db import get_conn, local_date_str, record_study_activity, utc_now
from app.languages.registry import get_adapter, list_languages
from app.schemas import (
    CorpusItemCreate,
    CorpusItemUpdate,
    CorpusReviewRateRequest,
    LemmaStatusUpdate,
    parse_review_rating,
)
from app.tenancy import fetch_accessible_sentence, fetch_accessible_video, user_id

router = APIRouter(prefix="/api/corpus", tags=["corpus"])


def _with_text_alias(row) -> dict:
    d = dict(row)
    if "text_ru" in d and "text" not in d:
        d["text"] = d["text_ru"]
    return d


@router.get("/items")
def list_corpus_items(
    item_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    language_code: str | None = None,
):
    clauses = ["1=1"]
    params: list = []
    if language_code and language_code != "all":
        clauses.append("language_code = ?")
        params.append(language_code)
    if item_type:
        clauses.append("item_type = ?")
        params.append(item_type)
    if status:
        clauses.append("mastery_status = ?")
        params.append(status)
    if q:
        adapter = get_adapter(language_code if language_code and language_code != "all" else "ru")
        norm_q = adapter.normalize(q)
        analysis = adapter.analyze_word(q, "", False) if " " not in q.strip() else None
        q_lemma = analysis["primary"]["lemma"] if analysis and analysis.get("primary") else norm_q
        clauses.append("(normalized LIKE ? OR LOWER(lemma_text) = ? OR text_ru LIKE ? OR meaning_zh LIKE ? OR meaning_en LIKE ? OR note LIKE ?)")
        like = f"%{norm_q}%"
        params.extend([like, q_lemma.lower(), f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"])

    sql = f"SELECT * FROM corpus_items WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC LIMIT 300"
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_with_text_alias(r) for r in rows]


@router.post("/items")
def create_corpus_item(payload: CorpusItemCreate):
    now = utc_now()
    adapter = get_adapter(payload.language_code)
    norm = adapter.normalize(payload.text_ru)
    lemma_text = payload.lemma_text.strip()
    lemma_id = None

    if payload.item_type == "word" and not lemma_text:
        analysis = adapter.analyze_word(payload.text_ru, payload.sentence_text, False)
        if analysis.get("primary"):
            lemma_text = analysis["primary"]["lemma"]

    uid = user_id()
    with get_conn() as conn:
        if payload.video_id is not None:
            accessible_video, _, _ = fetch_accessible_video(conn, payload.video_id)
            if not accessible_video:
                raise HTTPException(404, "课程不存在")
        sentence_row = None
        sent_is_owner = False
        sent_is_catalog = False
        if payload.sentence_id is not None:
            sentence_row, sent_is_owner, sent_is_catalog = fetch_accessible_sentence(conn, payload.sentence_id)
            if not sentence_row or (payload.video_id is not None and sentence_row["video_id"] != payload.video_id):
                raise HTTPException(404, "句子不存在")
        if lemma_text:
            row = conn.execute(
                "SELECT id FROM lemmas WHERE language_code = ? AND normalized = ? ORDER BY id ASC LIMIT 1",
                (adapter.language_code, adapter.normalize(lemma_text)),
            ).fetchone()
            if row:
                lemma_id = row["id"]
                conn.execute(
                    """
                    UPDATE main.lemmas
                    SET mastery_status = ?,
                        gloss_zh = CASE WHEN ? != '' THEN ? ELSE gloss_zh END,
                        gloss_en = CASE WHEN ? != '' THEN ? ELSE gloss_en END,
                        updated_at = ?
                    WHERE user_id=current_user_id() AND id = ?
                    """,
                    (
                        payload.mastery_status,
                        payload.meaning_zh,
                        payload.meaning_zh,
                        payload.meaning_en,
                        payload.meaning_en,
                        now,
                        lemma_id,
                    ),
                )

        note = payload.note
        if payload.item_type == "sentence" and payload.sentence_id:
            if not sentence_row or sentence_row["video_language_code"] != adapter.language_code:
                raise HTTPException(404, "原句不存在")
            if sent_is_owner:
                note = sentence_row["note"] or note
                if note and not sentence_row["note"]:
                    conn.execute("UPDATE main.sentences SET note=? WHERE user_id=current_user_id() AND id=?", (note, payload.sentence_id))
            elif sent_is_catalog:
                mark = conn.execute(
                    "SELECT note FROM main.user_sentence_marks WHERE user_id = ? AND sentence_id = ?",
                    (uid, payload.sentence_id),
                ).fetchone()
                existing_note = mark["note"] if mark else ""
                note = existing_note or note
                conn.execute(
                    """
                    INSERT INTO main.user_sentence_marks (user_id, video_id, sentence_id, bookmarked, note, updated_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    ON CONFLICT(user_id, sentence_id) DO UPDATE SET
                        bookmarked = 1,
                        note = CASE WHEN excluded.note != '' THEN excluded.note ELSE main.user_sentence_marks.note END,
                        updated_at = excluded.updated_at
                    """,
                    (uid, sentence_row["video_id"], payload.sentence_id, note, now),
                )

        cur = conn.execute(
            """
            INSERT INTO main.corpus_items (
                language_code, item_type, text_ru, normalized, lemma_id, lemma_text, word_form_text,
                meaning_zh, meaning_en, sentence_id, sentence_text, context_before, context_after,
                video_id, video_title, timestamp_ms, mastery_status, note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                adapter.language_code,
                payload.item_type,
                payload.text_ru.strip(),
                norm,
                lemma_id,
                lemma_text,
                payload.word_form_text or payload.text_ru.strip(),
                payload.meaning_zh,
                payload.meaning_en,
                payload.sentence_id,
                payload.sentence_text,
                payload.context_before,
                payload.context_after,
                payload.video_id,
                payload.video_title,
                payload.timestamp_ms,
                payload.mastery_status,
                note,
                now,
                now,
            ),
        )
        record_study_activity(
            conn,
            activity_type="corpus_add",
            video_id=payload.video_id,
            video_title=payload.video_title,
            language_code=adapter.language_code,
            last_position_ms=payload.timestamp_ms,
        )
        created = conn.execute("SELECT * FROM corpus_items WHERE id = ?", (cur.lastrowid,)).fetchone()
    from app.services.telemetry import record_corpus_save

    record_corpus_save(payload.item_type, adapter.language_code)
    return _with_text_alias(created)


@router.patch("/items/{item_id}")
def update_corpus_item(item_id: int, payload: CorpusItemUpdate):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="无更新字段")
    updates["updated_at"] = utc_now()
    cols = ", ".join(f"{k} = ?" for k in updates)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE main.corpus_items SET {cols} WHERE user_id=current_user_id() AND id = ?", list(updates.values()) + [item_id])
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="语料条目不存在")
        row = conn.execute("SELECT * FROM corpus_items WHERE id = ?", (item_id,)).fetchone()
        if "note" in updates and row["item_type"] == "sentence" and row["sentence_id"]:
            sent_row, sent_is_owner, sent_is_catalog = fetch_accessible_sentence(conn, row["sentence_id"])
            if sent_row and sent_is_owner:
                conn.execute("UPDATE main.sentences SET note=? WHERE user_id=current_user_id() AND id=?", (updates["note"], row["sentence_id"]))
            elif sent_row and sent_is_catalog:
                conn.execute(
                    """
                    INSERT INTO main.user_sentence_marks (user_id, video_id, sentence_id, bookmarked, note, updated_at)
                    VALUES (?, ?, ?, 1, ?, ?)
                    ON CONFLICT(user_id, sentence_id) DO UPDATE SET
                        note = excluded.note,
                        updated_at = excluded.updated_at
                    """,
                    (user_id(), sent_row["video_id"], row["sentence_id"], updates["note"], updates["updated_at"]),
                )
            conn.execute(
                "UPDATE main.corpus_items SET note=? WHERE user_id=current_user_id() AND sentence_id=? AND item_type='sentence'",
                (updates["note"], row["sentence_id"]),
            )
        if row and row["lemma_id"] and "mastery_status" in updates:
            conn.execute(
                "UPDATE main.lemmas SET mastery_status = ?, updated_at = ? WHERE user_id=current_user_id() AND id = ?",
                (updates["mastery_status"], updates["updated_at"], row["lemma_id"]),
            )
    return _with_text_alias(row)


@router.delete("/items/{item_id}")
def delete_corpus_item(item_id: int):
    with get_conn() as conn:
        removed = conn.execute(
            "DELETE FROM main.corpus_items WHERE user_id=current_user_id() AND id=? RETURNING sentence_id,item_type", (item_id,)
        ).fetchone()
        if not removed:
            raise HTTPException(status_code=404, detail="语料条目不存在")
        if removed["item_type"] == "sentence" and removed["sentence_id"]:
            conn.execute(
                """UPDATE main.sentences SET bookmarked=0 WHERE user_id=current_user_id() AND id=?
                   AND NOT EXISTS (SELECT 1 FROM corpus_items WHERE sentence_id=? AND item_type='sentence')""",
                (removed["sentence_id"], removed["sentence_id"]),
            )
            conn.execute(
                """UPDATE main.user_sentence_marks SET bookmarked=0, updated_at=?
                   WHERE user_id=current_user_id() AND sentence_id=?
                   AND NOT EXISTS (SELECT 1 FROM corpus_items WHERE sentence_id=? AND item_type='sentence')""",
                (utc_now(), removed["sentence_id"], removed["sentence_id"]),
            )
        conn.execute("DELETE FROM main.learning_records WHERE user_id=current_user_id() AND target_type='corpus' AND target_id=?", (item_id,))
    return {"deleted": True}


@router.patch("/lemmas/{lemma_id}")
def update_lemma_status(lemma_id: int, payload: LemmaStatusUpdate):
    now = utc_now()
    updates = payload.model_dump(exclude_unset=True)
    updates["updated_at"] = now
    cols = ", ".join(f"{k} = ?" for k in updates)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE main.lemmas SET {cols} WHERE user_id=current_user_id() AND id = ?", list(updates.values()) + [lemma_id])
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="词元不存在")
        conn.execute(
            """
            INSERT INTO main.learning_records (target_type, target_id, status, confidence, exposure_count, last_seen_at, updated_at)
            VALUES ('lemma', ?, ?, 1, 1, ?, ?)
            ON CONFLICT(user_id, target_type, target_id) DO UPDATE SET status = excluded.status, exposure_count = exposure_count + 1, updated_at = excluded.updated_at
            """,
            (lemma_id, payload.mastery_status, now, now),
        )
        row = conn.execute("SELECT * FROM lemmas WHERE id = ?", (lemma_id,)).fetchone()
    return dict(row)


@router.get("/search")
def search_across_videos(q: str = Query(..., min_length=1), language_code: str = "ru"):
    """Cross-video lemma-aware search scoped by learning language:
    - ru: searching 'оказаться' finds 'оказался', 'оказалась', 'оказались', etc.
    - es: searching 'tener' finds 'tengo', 'tuve', 'tendría', 'tuviera', 'tenido', etc.
    """
    if language_code == "all":
        results = [_search_language(q, lang["language_code"]) for lang in list_languages()]
        matches = [row for result in results for row in result["matches"]]
        matches.sort(key=lambda row: (-row["video_id"], row["start_ms"]))
        return {
            "query": q,
            "language_code": "all",
            "resolved_lemmas": sorted({lemma for result in results for lemma in result["resolved_lemmas"]}),
            "matches": matches[:100],
        }
    return _search_language(q, language_code)


def _search_language(q: str, language_code: str):
    adapter = get_adapter(language_code)
    norm_q = adapter.normalize(q)
    target_lemmas = {norm_q}
    if " " not in norm_q:
        analysis = adapter.analyze_word(norm_q, "", False)
        for cand in analysis.get("candidates", []):
            target_lemmas.add(adapter.normalize(cand["lemma"]))

    with get_conn() as conn:
        placeholders = ",".join(["?"] * len(target_lemmas))
        rows = conn.execute(
            f"""
            SELECT DISTINCT
                s.id AS sentence_id,
                s.video_id,
                v.title AS video_title,
                v.youtube_id,
                v.language_code,
                s.start_ms,
                s.end_ms,
                s.text_ru,
                s.text_zh,
                s.text_en,
                t.surface AS matched_form,
                l.lemma AS matched_lemma
            FROM token_occurrences t
            JOIN sentences s ON s.id = t.sentence_id
            JOIN videos v ON v.id = s.video_id
            LEFT JOIN lemmas l ON l.id = t.lemma_id
            WHERE t.is_punctuation = 0
              AND v.language_code = ?
              AND (l.normalized IN ({placeholders}) OR t.normalized LIKE ?)
            ORDER BY s.video_id DESC, s.start_ms ASC
            LIMIT 100
            """,
            [adapter.language_code, *target_lemmas, f"%{norm_q}%"],
        ).fetchall()

    return {"query": q, "language_code": adapter.language_code, "resolved_lemmas": sorted(target_lemmas), "matches": [dict(r) for r in rows]}


@router.get("/stats")
def vocabulary_stats(video_id: int | None = None, language_code: str | None = None):
    """Distinguish total tokens, unique wordforms, unique lemmas, mastery breakdown,
    lemma coverage, and token coverage (excluding punctuation), isolated per language.
    """
    where = "t.is_punctuation = 0"
    params: list = []
    if video_id is not None:
        where += " AND t.video_id = ?"
        params.append(video_id)
    if language_code and language_code != "all":
        where += " AND v.language_code = ?"
        params.append(language_code)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT t.normalized, t.lemma_id, COALESCE(l.mastery_status, 'New') AS status
            FROM token_occurrences t
            JOIN videos v ON v.id = t.video_id
            LEFT JOIN lemmas l ON l.id = t.lemma_id
            WHERE {where} AND t.lemma_id IS NOT NULL
            """,
            params,
        ).fetchall()

    total_tokens = len(rows)
    unique_forms = len({r["normalized"] for r in rows})
    lemma_status: dict[int, str] = {}
    known_tokens = 0
    for r in rows:
        lid = r["lemma_id"]
        st = r["status"]
        lemma_status[lid] = st
        if st in ("Known", "Ignored"):
            known_tokens += 1

    unique_lemmas = len(lemma_status)
    known_lemmas = sum(1 for st in lemma_status.values() if st == "Known")
    learning_lemmas = sum(1 for st in lemma_status.values() if st in ("Learning", "Reviewing"))
    new_lemmas = sum(1 for st in lemma_status.values() if st == "New")
    ignored_lemmas = sum(1 for st in lemma_status.values() if st == "Ignored")

    effective_lemmas = max(1, unique_lemmas - ignored_lemmas)
    return {
        "total_tokens": total_tokens,
        "unique_word_forms": unique_forms,
        "unique_lemmas": unique_lemmas,
        "known_lemmas": known_lemmas,
        "learning_lemmas": learning_lemmas,
        "new_lemmas": new_lemmas,
        "ignored_lemmas": ignored_lemmas,
        "lemma_coverage": round(known_lemmas / effective_lemmas, 4) if unique_lemmas else 0.0,
        "token_coverage": round(known_tokens / total_tokens, 4) if total_tokens else 0.0,
    }

@router.get("/notes")
def sentence_notes(language_code: Literal["ru", "es", "en", "all"] = "all"):
    uid = user_id()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.video_id, s.start_ms, s.text_ru, s.note, v.title AS video_title, v.language_code
            FROM sentences s JOIN videos v ON v.id=s.video_id
            WHERE (?='all' OR v.language_code=?) AND TRIM(s.note) <> ''
            UNION ALL
            SELECT s.id, s.video_id, s.start_ms, s.text_ru, m.note, v.title AS video_title, v.language_code
            FROM main.user_sentence_marks m
            JOIN main.sentences s ON s.id = m.sentence_id
            JOIN main.videos v ON v.id = s.video_id
            WHERE m.user_id = ? AND v.user_id <> ? AND v.visibility = 'catalog'
              AND (?='all' OR v.language_code=?) AND TRIM(m.note) <> ''
            ORDER BY video_id DESC, start_ms
            """,
            (language_code, language_code, uid, uid, language_code, language_code),
        ).fetchall()
    return [_with_text_alias(row) for row in rows]


@router.get("/review")
def due_items(language_code: Literal["ru", "es", "en", "all"] = "all"):
    """Oldest due words first, then new material. Limit a study round to 20."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            WITH last AS (
                SELECT learning_record_id, MAX(id) AS id FROM review_records GROUP BY learning_record_id
            )
            SELECT c.* FROM corpus_items c
            LEFT JOIN learning_records l ON l.target_type='corpus' AND l.target_id=c.id
            LEFT JOIN last ON last.learning_record_id=l.id
            LEFT JOIN review_records r ON r.id=last.id
            WHERE (?='all' OR c.language_code=?) AND c.item_type IN ('word','phrase','expression')
              AND c.mastery_status NOT IN ('Ignored', 'Known')
              AND (r.id IS NULL OR julianday(r.reviewed_at)+r.interval_days <= julianday('now'))
            ORDER BY r.id IS NULL, julianday(r.reviewed_at)+r.interval_days, c.id LIMIT 20
            """, (language_code, language_code),
        ).fetchall()
    return [_with_text_alias(row) for row in rows]


@router.post("/review/{item_id}")
def rate_item(
    item_id: int,
    language_code: Literal["ru", "es", "en"] | None = Query(default=None),
    rating: str | None = Query(default=None),
    payload: CorpusReviewRateRequest | None = Body(default=None),
):
    """Fixed intervals. Supports JSON body or query params (int 1-3 or again/hard/good/easy); defaults language_code to the item's language."""
    if payload is not None:
        eff_rating = int(payload.rating)
    elif rating is not None:
        try:
            eff_rating = parse_review_rating(rating)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        raise HTTPException(422, "请提供复习评分 rating：整数 1-3，或字符串 again/hard (1)、good/medium (2)、easy (3)。")
    eff_lang = language_code or (payload.language_code if payload is not None else None)
    status = "Learning" if eff_rating == 1 else "Reviewing"
    days = (10 / 1440, 1, 7)[eff_rating - 1]
    now = utc_now()
    with get_conn() as conn:
        if eff_lang is not None:
            updated = conn.execute(
                """
                UPDATE main.corpus_items SET mastery_status=?, updated_at=?
                WHERE user_id=current_user_id() AND id=? AND language_code=? AND item_type IN ('word','phrase','expression')
                  AND mastery_status NOT IN ('Ignored', 'Known')
                RETURNING lemma_id, language_code, video_id, video_title, timestamp_ms
                """,
                (status, now, item_id, eff_lang),
            ).fetchone()
        else:
            updated = conn.execute(
                """
                UPDATE main.corpus_items SET mastery_status=?, updated_at=?
                WHERE user_id=current_user_id() AND id=? AND item_type IN ('word','phrase','expression')
                  AND mastery_status NOT IN ('Ignored', 'Known')
                RETURNING lemma_id, language_code, video_id, video_title, timestamp_ms
                """,
                (status, now, item_id),
            ).fetchone()
        if not updated:
            raise HTTPException(404, "条目不在当前语言的复习范围中")
        item_lang = updated["language_code"]
        if updated["lemma_id"]:
            conn.execute("UPDATE main.lemmas SET mastery_status=?, updated_at=? WHERE user_id=current_user_id() AND id=? AND language_code=?",
                         (status, now, updated["lemma_id"], item_lang))
        record = conn.execute(
            """
            INSERT INTO main.learning_records (target_type, target_id, status, confidence, exposure_count, last_seen_at, updated_at)
            VALUES ('corpus', ?, ?, ?, 1, ?, ?)
            ON CONFLICT(user_id, target_type, target_id) DO UPDATE SET
              status=excluded.status, confidence=excluded.confidence, exposure_count=exposure_count+1,
              last_seen_at=excluded.last_seen_at, updated_at=excluded.updated_at
            RETURNING id
            """, (item_id, status, eff_rating, now, now),
        ).fetchone()
        conn.execute(
            "INSERT INTO main.review_records (learning_record_id,rating,interval_days,reviewed_at) VALUES (?,?,?,?)",
            (record["id"], eff_rating, days, now),
        )
        record_study_activity(
            conn,
            activity_type="corpus_review",
            video_id=updated["video_id"],
            video_title=str(updated["video_title"] or ""),
            language_code=item_lang,
            last_position_ms=int(updated["timestamp_ms"] or 0),
        )
    return {"interval_days": days, "language_code": item_lang}


_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@router.get("/activity")
def get_study_activity(
    days: int = Query(default=84, ge=7, le=365),
    language_code: Literal["ru", "es", "en", "all"] = "all",
    date: str | None = Query(default=None),
):
    """Real-world YYYY-MM-DD study calendar linking video watch history with corpus & mistake-book reviews."""
    today = local_date_str()
    today_d = date_cls.fromisoformat(today)
    start_d = today_d - timedelta(days=days - 1)
    start_ymd = start_d.isoformat()
    selected = date.strip() if (date and _YMD_RE.match(date.strip())) else today

    uid = user_id()
    watch_map: dict[tuple[str, int], dict] = {}
    corpus_by_day: dict[str, list[dict]] = {}
    corpus_seen: set[tuple[str, int, str]] = set()
    day_stats: dict[str, dict[str, int]] = {}

    def _bucket(d: str) -> dict[str, int]:
        if d not in day_stats:
            day_stats[d] = {"videos_count": 0, "corpus_count": 0, "reviews_count": 0, "mistakes_count": 0}
        return day_stats[d]

    def _lang_ok(lang: str | None) -> bool:
        return language_code == "all" or (lang or "ru") == language_code

    with get_conn() as conn:
        act_rows = conn.execute(
            """
            SELECT a.study_date, a.video_id, a.video_title, a.language_code,
                   a.last_position_ms, a.hit_count, a.last_at,
                   v.title AS live_title, v.duration_ms, v.source_platform, v.language_code AS live_lang
            FROM study_activity_days a
            LEFT JOIN main.videos v ON v.id = a.video_id
            WHERE a.activity_type = 'video_watch' AND a.video_id > 0
            ORDER BY a.study_date DESC, a.last_at DESC
            """
        ).fetchall()
        for r in act_rows:
            lang = r["live_lang"] or r["language_code"] or "ru"
            if not _lang_ok(lang):
                continue
            d = local_date_str(r["study_date"], fallback_today=False)
            if not d:
                continue
            vid = int(r["video_id"])
            title = str(r["live_title"] or r["video_title"] or f"课程 #{vid}")
            watch_map[(d, vid)] = {
                "video_id": vid,
                "title": title,
                "language_code": lang,
                "source_platform": str(r["source_platform"] or "youtube"),
                "last_position_ms": int(r["last_position_ms"] or 0),
                "duration_ms": int(r["duration_ms"] or 0),
                "study_date": d,
                "hit_count": int(r["hit_count"] or 1),
                "last_at": str(r["last_at"] or ""),
            }

        owned_vids = conn.execute(
            """
            SELECT id, title, language_code, source_platform, last_position_ms, duration_ms, created_at, updated_at
            FROM videos
            WHERE last_position_ms > 0 OR caption_state = 'ready'
            ORDER BY updated_at DESC
            LIMIT 200
            """
        ).fetchall()
        for v in owned_vids:
            lang = str(v["language_code"] or "ru")
            if not _lang_ok(lang):
                continue
            d = local_date_str(v["updated_at"] or v["created_at"], fallback_today=False)
            vid = int(v["id"])
            if d and (d, vid) not in watch_map:
                watch_map[(d, vid)] = {
                    "video_id": vid,
                    "title": str(v["title"] or f"课程 #{vid}"),
                    "language_code": lang,
                    "source_platform": str(v["source_platform"] or "youtube"),
                    "last_position_ms": int(v["last_position_ms"] or 0),
                    "duration_ms": int(v["duration_ms"] or 0),
                    "study_date": d,
                    "hit_count": 1,
                    "last_at": str(v["updated_at"] or v["created_at"] or ""),
                }

        uls_rows = conn.execute(
            """
            SELECT u.video_id, u.last_position_ms, u.last_opened_at, u.updated_at,
                   v.title, v.language_code, v.source_platform, v.duration_ms
            FROM main.user_lesson_state u
            JOIN main.videos v ON v.id = u.video_id
            WHERE u.user_id = ? AND (u.last_opened_at <> '' OR u.last_position_ms > 0)
            ORDER BY u.updated_at DESC
            LIMIT 200
            """,
            (uid,),
        ).fetchall()
        for u in uls_rows:
            lang = str(u["language_code"] or "ru")
            if not _lang_ok(lang):
                continue
            d = local_date_str(u["last_opened_at"] or u["updated_at"], fallback_today=False)
            vid = int(u["video_id"])
            if d and (d, vid) not in watch_map:
                watch_map[(d, vid)] = {
                    "video_id": vid,
                    "title": str(u["title"] or f"课程 #{vid}"),
                    "language_code": lang,
                    "source_platform": str(u["source_platform"] or "youtube"),
                    "last_position_ms": int(u["last_position_ms"] or 0),
                    "duration_ms": int(u["duration_ms"] or 0),
                    "study_date": d,
                    "hit_count": 1,
                    "last_at": str(u["last_opened_at"] or u["updated_at"] or ""),
                }

        c_rows = conn.execute(
            """
            SELECT id, text_ru, meaning_zh, item_type, mastery_status, language_code,
                   video_id, video_title, timestamp_ms, created_at
            FROM corpus_items
            ORDER BY created_at DESC
            LIMIT 500
            """
        ).fetchall()
        for c in c_rows:
            lang = str(c["language_code"] or "ru")
            if not _lang_ok(lang):
                continue
            d = local_date_str(c["created_at"], fallback_today=False)
            if not d:
                continue
            _bucket(d)["corpus_count"] += 1
            key = (d, int(c["id"]), "saved")
            if key not in corpus_seen:
                corpus_seen.add(key)
                corpus_by_day.setdefault(d, []).append(
                    {
                        "id": int(c["id"]),
                        "text_ru": str(c["text_ru"] or ""),
                        "meaning_zh": str(c["meaning_zh"] or ""),
                        "item_type": str(c["item_type"] or "word"),
                        "mastery_status": str(c["mastery_status"] or "New"),
                        "language_code": lang,
                        "video_id": int(c["video_id"]) if c["video_id"] else None,
                        "video_title": str(c["video_title"] or ""),
                        "timestamp_ms": int(c["timestamp_ms"] or 0),
                        "is_mistake": False,
                        "action": "saved",
                        "study_date": d,
                    }
                )

        rev_rows = conn.execute(
            """
            SELECT r.rating, r.reviewed_at,
                   c.id, c.text_ru, c.meaning_zh, c.item_type, c.mastery_status, c.language_code,
                   c.video_id, c.video_title, c.timestamp_ms
            FROM review_records r
            JOIN learning_records l ON l.id = r.learning_record_id AND l.target_type = 'corpus'
            JOIN corpus_items c ON c.id = l.target_id
            ORDER BY r.reviewed_at DESC
            LIMIT 500
            """
        ).fetchall()
        for rr in rev_rows:
            lang = str(rr["language_code"] or "ru")
            if not _lang_ok(lang):
                continue
            d = local_date_str(rr["reviewed_at"], fallback_today=False)
            if not d:
                continue
            is_mistake = int(rr["rating"] or 0) == 1
            b = _bucket(d)
            b["reviews_count"] += 1
            if is_mistake:
                b["mistakes_count"] += 1
            act = "mistake" if is_mistake else "review"
            key = (d, int(rr["id"]), act)
            if key not in corpus_seen:
                corpus_seen.add(key)
                corpus_by_day.setdefault(d, []).append(
                    {
                        "id": int(rr["id"]),
                        "text_ru": str(rr["text_ru"] or ""),
                        "meaning_zh": str(rr["meaning_zh"] or ""),
                        "item_type": str(rr["item_type"] or "word"),
                        "mastery_status": str(rr["mastery_status"] or "Learning"),
                        "language_code": lang,
                        "video_id": int(rr["video_id"]) if rr["video_id"] else None,
                        "video_title": str(rr["video_title"] or ""),
                        "timestamp_ms": int(rr["timestamp_ms"] or 0),
                        "is_mistake": is_mistake,
                        "action": act,
                        "study_date": d,
                    }
                )

    for (d, _vid) in watch_map:
        _bucket(d)["videos_count"] += 1

    calendar_days: list[dict] = []
    active_dates: set[str] = set()
    for offset in range(days):
        cur_d = (start_d + timedelta(days=offset)).isoformat()
        st = day_stats.get(cur_d) or {"videos_count": 0, "corpus_count": 0, "reviews_count": 0, "mistakes_count": 0}
        total = st["videos_count"] + st["corpus_count"] + st["reviews_count"]
        if total > 0:
            active_dates.add(cur_d)
        calendar_days.append(
            {
                "date": cur_d,
                "videos_count": st["videos_count"],
                "corpus_count": st["corpus_count"],
                "reviews_count": st["reviews_count"],
                "mistakes_count": st["mistakes_count"],
                "total_actions": total,
            }
        )

    all_active = {d for d, st in day_stats.items() if (st["videos_count"] + st["corpus_count"] + st["reviews_count"]) > 0}
    streak = 0
    cursor = today_d if today in all_active else (today_d - timedelta(days=1))
    while cursor.isoformat() in all_active:
        streak += 1
        cursor -= timedelta(days=1)

    all_watches = sorted(watch_map.values(), key=lambda x: (x["study_date"], x.get("last_at", "")), reverse=True)
    selected_videos = [
        {k: v for k, v in w.items() if k != "last_at"}
        for w in all_watches
        if w["study_date"] == selected
    ]
    recent_videos = [
        {k: v for k, v in w.items() if k != "last_at"}
        for w in all_watches[:40]
    ]
    order_rank = {"mistake": 0, "review": 1, "saved": 2}
    selected_corpus = sorted(corpus_by_day.get(selected, []), key=lambda x: (order_rank.get(x["action"], 9), -x["id"]))

    return {
        "today": today,
        "start_date": start_ymd,
        "streak_days": streak,
        "total_active_days": len(active_dates),
        "days": calendar_days,
        "selected_date": selected,
        "selected_videos": selected_videos,
        "selected_corpus": selected_corpus,
        "recent_videos": recent_videos,
    }
