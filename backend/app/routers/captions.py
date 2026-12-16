from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, HTTPException

from app.db import get_conn, utc_now
from app.languages.registry import get_adapter
from app.schemas import (
    CaptionImportRequest,
    SentenceMergeRequest,
    SentenceSplitRequest,
    SentenceUpdate,
)
from app.services.captions import (
    CaptionParseError,
    ParsedCue,
    PreparedSentence,
    TimedWord,
    align_translation_by_interval,
    align_words_to_sentences,
    norm_match_token,
    parse_captions,
    resegment_raw_cues,
)

router = APIRouter(prefix="/api", tags=["captions"])


def _get_video_lang(conn: sqlite3.Connection, video_id: int) -> str:
    row = conn.execute("SELECT language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
    return (row["language_code"] if row and row["language_code"] else "ru")


def _upsert_tokens_for_sentence(
    conn: sqlite3.Connection,
    video_id: int,
    sentence_id: int,
    text: str,
    language_code: str = "ru",
    aligned_words: list[TimedWord] | None = None,
) -> None:
    conn.execute("DELETE FROM token_occurrences WHERE sentence_id = ?", (sentence_id,))
    adapter = get_adapter(language_code)
    tokens = adapter.tokenize(text)
    now = utc_now()

    non_punct_indices = [idx for idx, t in enumerate(tokens) if not t["is_punctuation"]]
    word_map: dict[int, TimedWord] = {}
    if aligned_words:
        if len(aligned_words) == len(non_punct_indices):
            for tok_idx, tw in zip(non_punct_indices, aligned_words):
                word_map[tok_idx] = tw
        else:
            # Best-effort monotonic match when punctuation/hyphens differ slightly
            wi = 0
            for tok_idx in non_punct_indices:
                t_norm = norm_match_token(tokens[tok_idx]["surface"])
                while wi < len(aligned_words) and norm_match_token(aligned_words[wi].text) != t_norm:
                    if wi + 1 < len(aligned_words) and norm_match_token(aligned_words[wi + 1].text) == t_norm:
                        wi += 1
                        break
                    break
                if wi < len(aligned_words):
                    word_map[tok_idx] = aligned_words[wi]
                    wi += 1

    for tok_pos, tok in enumerate(tokens):
        word_form_id = None
        lemma_id = None
        if not tok["is_punctuation"] and adapter.is_target_word(tok["surface"]):
            analysis = adapter.analyze_word(tok["surface"], text, False)
            primary = analysis.get("primary")
            if primary:
                lemma_str = primary["lemma"]
                pos = primary["pos"]
                row = conn.execute(
                    "SELECT id FROM lemmas WHERE language_code = ? AND lemma = ? AND pos = ?",
                    (adapter.language_code, lemma_str, pos),
                ).fetchone()
                if row:
                    lemma_id = row["id"]
                else:
                    # Guard against legacy UNIQUE(lemma, pos) if identical Latin string exists across languages
                    try:
                        cur = conn.execute(
                            """
                            INSERT INTO lemmas (language_code, lemma, normalized, pos, gender, aspect, animacy, stressed_form, gloss_zh, gloss_en, created_at, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                adapter.language_code,
                                lemma_str,
                                adapter.normalize(lemma_str),
                                pos,
                                primary.get("gender", ""),
                                primary.get("aspect", ""),
                                primary.get("animacy", ""),
                                primary.get("stressed_lemma", ""),
                                primary.get("gloss_zh", ""),
                                primary.get("gloss_en", ""),
                                now,
                                now,
                            ),
                        )
                        lemma_id = cur.lastrowid
                    except sqlite3.IntegrityError:
                        fallback = conn.execute(
                            "SELECT id FROM lemmas WHERE lemma = ? AND pos = ?",
                            (lemma_str, pos),
                        ).fetchone()
                        if fallback:
                            lemma_id = fallback["id"]

                if lemma_id is not None:
                    wf_row = conn.execute(
                        """
                        SELECT id FROM word_forms
                        WHERE language_code = ? AND normalized = ? AND lemma_id = ? AND pos = ? AND case_tag = ? AND number_tag = ? AND tense_tag = ? AND person_tag = ?
                        """,
                        (
                            adapter.language_code,
                            tok["normalized"],
                            lemma_id,
                            pos,
                            primary.get("case", ""),
                            primary.get("number", ""),
                            primary.get("tense", ""),
                            primary.get("person", ""),
                        ),
                    ).fetchone()
                    if wf_row:
                        word_form_id = wf_row["id"]
                        if analysis.get("stressed_form"):
                            conn.execute(
                                """
                                UPDATE word_forms
                                SET stressed_form = ?, stress_confidence = ?, is_ambiguous = ?
                                WHERE id = ?
                                """,
                                (
                                    analysis.get("stressed_form", ""),
                                    analysis.get("stress_confidence", "unknown"),
                                    1 if analysis.get("is_ambiguous") else 0,
                                    word_form_id,
                                ),
                            )
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO word_forms (
                                language_code, lemma_id, surface, normalized, stressed_form, stress_confidence,
                                pos, case_tag, number_tag, gender_tag, tense_tag, person_tag,
                                aspect_tag, reflexive, morph_tags_json, candidates_json, is_ambiguous
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                adapter.language_code,
                                lemma_id,
                                tok["surface"],
                                tok["normalized"],
                                analysis.get("stressed_form", ""),
                                analysis.get("stress_confidence", "unknown"),
                                pos,
                                primary.get("case", ""),
                                primary.get("number", ""),
                                primary.get("gender", ""),
                                primary.get("tense", ""),
                                primary.get("person", ""),
                                primary.get("aspect", ""),
                                1 if primary.get("reflexive") else 0,
                                json.dumps(primary, ensure_ascii=False),
                                json.dumps(analysis.get("candidates", []), ensure_ascii=False),
                                1 if analysis.get("is_ambiguous") else 0,
                            ),
                        )
                        word_form_id = cur.lastrowid

        tw = word_map.get(tok_pos) if not tok["is_punctuation"] else None
        conn.execute(
            """
            INSERT INTO token_occurrences (
                sentence_id, video_id, token_index, surface, normalized,
                start_char, end_char, word_form_id, lemma_id, is_punctuation,
                start_ms, end_ms, timing_source, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sentence_id,
                video_id,
                tok["token_index"],
                tok["surface"],
                tok["normalized"],
                tok["start_char"],
                tok["end_char"],
                word_form_id,
                lemma_id,
                1 if tok["is_punctuation"] else 0,
                tw.start_ms if tw else None,
                tw.end_ms if tw else None,
                tw.timing_source if tw else "",
                tw.confidence if tw else 0.0,
            ),
        )


def _snapshot(conn, video_id, pair=()):
    """Read original IDs before foreign keys are nulled by DELETE."""
    extra = " AND s.id IN (?,?)" if pair else ""
    args = (video_id, *pair)
    links = {}
    for entry in conn.execute(
        """SELECT c.id,c.item_type,c.sentence_id,c.note FROM corpus_items c
           JOIN sentences s ON s.id=c.sentence_id WHERE s.video_id=?""" + extra, args
    ):
        links.setdefault(entry["sentence_id"], []).append(entry)
    rows = conn.execute(
        "SELECT s.* FROM sentences s WHERE s.video_id=?" + extra + " ORDER BY start_ms,id", args
    )
    return [(s, links.get(s["id"], [])) for s in rows if
            s["id"] in links or s["note"] or s["bookmarked"] or s["text_zh"] or s["text_en"]]


def _relink(conn, video_id, saved, merged_id=None):
    """Shared cue IDs survive resegmentation. On reimport require clear temporal overlap."""
    if not saved:
        return
    video = conn.execute("SELECT title,language_code FROM videos WHERE id=?", (video_id,)).fetchone()
    lang, now = video["language_code"], utc_now()
    adapter = get_adapter(lang)
    rows = conn.execute("SELECT * FROM sentences WHERE video_id=? ORDER BY start_ms,id", (video_id,)).fetchall()
    by_cue = {}
    for row in rows:
        for cue in json.loads(row["raw_cue_ids_json"]):
            by_cue.setdefault(cue, {})[row["id"]] = row

    grouped = {}
    cursor = 0
    for old, links in saved:
        candidates = {}
        for cue in json.loads(old["raw_cue_ids_json"]):
            candidates.update(by_cue.get(cue, {}))
        start, end = old["start_ms"], old["end_ms"]
        if merged_id:
            target = merged_id
        else:
            # Walk ordered intervals instead of comparing every old and new pair.
            shared = bool(candidates)
            if not shared:
                while cursor < len(rows) and rows[cursor]["end_ms"] <= start:
                    cursor += 1
                for j in range(cursor, len(rows)):
                    r = rows[j]
                    if r["start_ms"] >= end:
                        break
                    candidates[r["id"]] = r
            best, target = -1, None
            for nid, r in candidates.items():
                overlap = min(end,r["end_ms"]) - max(start,r["start_ms"])
                union = max(end,r["end_ms"]) - min(start,r["start_ms"])
                score = max(0, overlap) / max(1, union)
                if not shared and score < 0.5:
                    continue
                if score > best:
                    best, target = score, nid
                elif score == best and not shared:
                    target = None
        if target is not None:
            grouped.setdefault(target, []).append((old,links))
        else:
            # Detached corpus entries retain their original text, timestamp and video.
            has_bookmark = any(item["item_type"] == "sentence" for item in links)
            if old["note"] and not any(item["note"] == old["note"] for item in links) or (
                old["bookmarked"] and not has_bookmark
            ):
                kind = "sentence" if old["bookmarked"] and not has_bookmark else "note"
                conn.execute(
                    """INSERT INTO corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                       video_id,video_title,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,kind,old["text_ru"],adapter.normalize(old["text_ru"]),old["text_ru"],video_id,
                     video["title"],start,old["text_zh"],old["text_en"],old["note"],now,now),
                )

    for row in rows:
        group = grouped.get(row["id"])
        if not group:
            continue
        entries = [e for _,links in group for e in links]
        bookmarks = [e for e in entries if e["item_type"] == "sentence"]
        notes = [s["note"] for s,_ in group] + [e["note"] for e in bookmarks]
        note = "\n".join(dict.fromkeys(n for n in notes if n))
        marked = bool(bookmarks) or any(s["bookmarked"] for s,_ in group)
        text = row["text_ru"]
        # Prefer saved edits for unchanged text, otherwise use the newly aligned track.
        unchanged = " ".join(s["text_ru"] for s,_ in group) == text
        def translation(col):
            previous = " ".join(s[col] for s,_ in group if s[col])
            return (previous if unchanged else "") or row[col] or ""
        zh, en = translation("text_zh"), translation("text_en")
        conn.execute("UPDATE sentences SET note=?,bookmarked=?,text_zh=?,text_en=? WHERE id=?",
                     (note,marked,zh,en,row["id"]))
        for item in entries:
            conn.execute("UPDATE corpus_items SET sentence_id=?,sentence_text=?,timestamp_ms=? WHERE id=?",
                         (row["id"],text,row["start_ms"],item["id"]))
        if marked:
            if bookmarks:
                conn.execute(
                    """UPDATE corpus_items SET text_ru=?,normalized=?,note=?
                       WHERE sentence_id=? AND item_type='sentence'""",
                    (text,adapter.normalize(text),note,row["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                       video_id,video_title,sentence_id,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                       VALUES (?,'sentence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,text,adapter.normalize(text),text,video_id,video["title"],row["id"],
                     row["start_ms"],zh,en,note,now,now),
                )


def ingest_sentences_for_video(
    video_id: int,
    content: str,
    fmt: str = "auto",
    track_lang: str = "ru",
    replace_existing: bool = True,
    verified=None,
    bundle=None,
) -> dict:
    try:
        if bundle is not None:
            cues = bundle.raw_cues
            resolved_fmt = bundle.extractor_level
        elif verified:
            job, yt, cues, kind, reason, duration = verified
            resolved_fmt = "youtube_asr" if kind == "自动" else "youtube_manual"
        else:
            resolved_fmt, cues = parse_captions(content, fmt)
    except CaptionParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = utc_now()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if bundle is not None:
            if not conn.execute(
                "SELECT 1 FROM videos WHERE id=? AND caption_job=? AND youtube_id=? AND language_code=?",
                (video_id, bundle.job_id, bundle.video_id, bundle.course_lang),
            ).fetchone():
                return {}
        elif verified and not conn.execute("SELECT 1 FROM videos WHERE id=? AND caption_job=? AND youtube_id=? AND language_code=?", (video_id,job,yt,track_lang)).fetchone():
            return {}
        vid = conn.execute("SELECT id, title, channel, youtube_id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        video_lang = vid["language_code"] or "ru"
        effective_track = video_lang if track_lang == "source" else track_lang
        is_primary_track = effective_track not in ("zh", "en")

        if replace_existing:
            if is_primary_track:
                conn.execute("DELETE FROM raw_cues WHERE video_id = ? AND track_lang NOT IN ('zh', 'en')", (video_id,))
            else:
                conn.execute("DELETE FROM raw_cues WHERE video_id = ? AND track_lang = ?", (video_id, effective_track))

        cue_ids: list[int] = []
        for cue in cues:
            cur = conn.execute(
                """
                INSERT INTO raw_cues (video_id, track_lang, cue_index, start_ms, end_ms, raw_text, source_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (video_id, effective_track, cue.cue_index, cue.start_ms, cue.end_ms, cue.text, resolved_fmt, now),
            )
            cue_ids.append(cur.lastrowid)

        if bundle is not None:
            for aux_lang, aux_cues in (("zh", bundle.aux_zh_cues), ("en", bundle.aux_en_cues)):
                if aux_cues:
                    conn.execute("DELETE FROM raw_cues WHERE video_id = ? AND track_lang = ?", (video_id, aux_lang))
                    for ac in aux_cues:
                        conn.execute(
                            """
                            INSERT INTO raw_cues (video_id, track_lang, cue_index, start_ms, end_ms, raw_text, source_type, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (video_id, aux_lang, ac.cue_index, ac.start_ms, ac.end_ms, ac.text, "youtube_manual_aux", now),
                        )

        if is_primary_track:
            if replace_existing:
                saved = _snapshot(conn, video_id)
                conn.execute("DELETE FROM sentences WHERE video_id = ?", (video_id,))
            created_sentences = 0
            if bundle is not None:
                for idx, sent in enumerate(bundle.sentences):
                    mapped_cue_ids = [cue_ids[i] for i in sent.raw_cue_indices if 0 <= i < len(cue_ids)]
                    if not mapped_cue_ids and cue_ids:
                        mapped_cue_ids = [cue_ids[min(idx, len(cue_ids) - 1)]]
                    cur = conn.execute(
                        """
                        INSERT INTO sentences (
                            video_id, seq_index, start_ms, end_ms, text_ru, timing_source,
                            raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                        """,
                        (
                            video_id,
                            idx,
                            sent.start_ms,
                            sent.end_ms,
                            sent.text,
                            sent.timing_source or bundle.word_timing_source,
                            json.dumps(mapped_cue_ids),
                            sent.text,
                            sent.start_ms,
                            sent.end_ms,
                        ),
                    )
                    _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, sent.text, video_lang, aligned_words=sent.words)
                    created_sentences += 1
            else:
                for idx, (cue, cid) in enumerate(zip(cues, cue_ids)):
                    cur = conn.execute(
                        """
                        INSERT INTO sentences (
                            video_id, seq_index, start_ms, end_ms, text_ru,
                            raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                        """,
                        (
                            video_id,
                            idx,
                            cue.start_ms,
                            cue.end_ms,
                            cue.text,
                            json.dumps([cid]),
                            cue.text,
                            cue.start_ms,
                            cue.end_ms,
                        ),
                    )
                    _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, cue.text, video_lang)
                    created_sentences += 1

            if replace_existing:
                _realign_secondary_tracks(conn, video_id)
                _relink(conn, video_id, saved)
            max_end = max((c.end_ms for c in cues), default=0)
            if bundle is not None:
                placeholder_prefix = f"({vid['youtube_id']})"
                new_title = bundle.title if (bundle.title and (not vid["title"] or placeholder_prefix in vid["title"])) else vid["title"]
                new_channel = bundle.channel or vid["channel"]
                conn.execute(
                    """
                    UPDATE videos
                    SET title = ?,
                        channel = ?,
                        duration_ms = CASE WHEN ? > 0 THEN MAX(duration_ms, ?) ELSE MAX(duration_ms, ?) END,
                        caption_state = 'ready',
                        caption_message = ?,
                        verification_level = ?,
                        word_timing_source = ?,
                        word_timing_coverage = ?,
                        pipeline_stage = 'translating_zh',
                        pipeline_progress = 74,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_title,
                        new_channel,
                        bundle.duration_ms,
                        bundle.duration_ms,
                        max_end,
                        bundle.verification_summary,
                        bundle.verification_level,
                        bundle.word_timing_source,
                        bundle.word_timing_coverage,
                        now,
                        video_id,
                    ),
                )
            else:
                conn.execute(
                    "UPDATE videos SET duration_ms = MAX(duration_ms, ?), updated_at = ? WHERE id = ?",
                    (max_end, now, video_id),
                )
                if verified:
                    conn.execute(
                        """UPDATE videos SET caption_state='ready',caption_message=?,caption_job='',
                           pipeline_stage='completed', pipeline_progress=100,
                           duration_ms=CASE WHEN ?>0 THEN ? ELSE duration_ms END WHERE id=?""",
                        (reason, duration, duration, video_id),
                    )
                else:
                    conn.execute(
                        "UPDATE videos SET caption_state='manual',caption_message='手动导入',caption_job='',pipeline_stage='completed',pipeline_progress=100 WHERE id=?",
                        (video_id,),
                    )
            return {"format": resolved_fmt, "track_lang": effective_track, "imported_cues": len(cues), "sentences": created_sentences}

        # Secondary track alignment (zh / en) by time interval
        sent_rows = conn.execute(
            "SELECT id, start_ms, end_ms FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
        if not sent_rows:
            raise HTTPException(status_code=400, detail="请先导入原文主字幕，再导入中文或英文辅助字幕轨道")
        aligned = align_translation_by_interval([dict(r) for r in sent_rows], cues)
        col = "text_zh" if effective_track == "zh" else "text_en"
        for sid, text in aligned.items():
            conn.execute(f"UPDATE sentences SET {col} = ? WHERE id = ?", (text, sid))
        conn.execute("UPDATE videos SET updated_at = ? WHERE id = ?", (now, video_id))
        return {"format": resolved_fmt, "track_lang": effective_track, "imported_cues": len(cues), "aligned_sentences": len(aligned)}


@router.post("/videos/{video_id}/captions/import")
def import_captions(video_id: int, payload: CaptionImportRequest):
    return ingest_sentences_for_video(
        video_id,
        payload.content,
        fmt=payload.format,
        track_lang=payload.track_lang,
        replace_existing=payload.replace_existing,
    )


@router.patch("/sentences/{sentence_id}")
def update_sentence(sentence_id: int, payload: SentenceUpdate):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="无更新字段")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        if any(value is None for value in updates.values()):
            raise HTTPException(422, "更新字段不能为空值")
        if updates.get("start_ms", row["start_ms"]) < 0 or updates.get("end_ms", row["end_ms"]) <= updates.get("start_ms", row["start_ms"]):
            raise HTTPException(422, "结束时间应晚于开始时间")
        if "bookmarked" in updates:
            updates["bookmarked"] = 1 if updates["bookmarked"] else 0
        if any(k in updates for k in ("text_ru", "start_ms", "end_ms")):
            updates["is_edited"] = 1
        cols = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE sentences SET {cols} WHERE id = ?", list(updates.values()) + [sentence_id])
        if "text_ru" in updates:
            _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, updates["text_ru"], _get_video_lang(conn, row["video_id"]))
        updated = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        # Bookmark and its corpus entry are one transaction.
        now = utc_now()
        if updates.get("bookmarked") == 0:
            conn.execute("""DELETE FROM learning_records WHERE target_type='corpus' AND target_id IN
                         (SELECT id FROM corpus_items WHERE sentence_id=? AND item_type='sentence')""",(sentence_id,))
            conn.execute("DELETE FROM corpus_items WHERE sentence_id=? AND item_type='sentence'", (sentence_id,))
        elif updated["bookmarked"]:
            vid = conn.execute("SELECT title,language_code FROM videos WHERE id=?", (updated["video_id"],)).fetchone()
            lang = vid["language_code"]
            text = updated["text_ru"]
            norm = get_adapter(lang).normalize(text)
            cur = conn.execute("""UPDATE corpus_items SET text_ru=?,normalized=?,sentence_text=?,timestamp_ms=?,
                note=CASE WHEN ? THEN ? ELSE note END, updated_at=? WHERE item_type='sentence' AND sentence_id=?""",
                (text,norm,text,updated["start_ms"],"note" in updates,updated["note"],now,sentence_id))
            if not cur.rowcount:
                conn.execute("""INSERT INTO corpus_items(language_code,item_type,text_ru,normalized,sentence_text,
                    video_id,video_title,sentence_id,timestamp_ms,meaning_zh,meaning_en,note,created_at,updated_at)
                    VALUES (?,'sentence',?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lang,text,norm,text,updated["video_id"],vid["title"],sentence_id,updated["start_ms"],
                     updated["text_zh"],updated["text_en"],updated["note"],now,now))
    return dict(updated)


@router.post("/sentences/{sentence_id}/restore")
def restore_sentence(sentence_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        conn.execute(
            """
            UPDATE sentences
            SET text_ru = original_text_ru, start_ms = original_start_ms, end_ms = original_end_ms, is_edited = 0
            WHERE id = ?
            """,
            (sentence_id,),
        )
        _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, row["original_text_ru"], _get_video_lang(conn, row["video_id"]))
        updated = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
    return dict(updated)


@router.post("/sentences/{sentence_id}/merge")
def merge_sentences(sentence_id: int, payload: SentenceMergeRequest):
    with get_conn() as conn:
        first = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        second = conn.execute("SELECT * FROM sentences WHERE id = ?", (payload.next_sentence_id,)).fetchone()
        if not first or not second or first["video_id"] != second["video_id"]:
            raise HTTPException(status_code=404, detail="待合并句子不存在或不属于同一视频")

        if second["seq_index"] != first["seq_index"] + 1:
            raise HTTPException(422, "只能合并相邻的下一句")
        saved = _snapshot(conn, first["video_id"], (sentence_id, payload.next_sentence_id))
        merged_ru = f"{first['text_ru']} {second['text_ru']}".strip()
        merged_zh = f"{first['text_zh']} {second['text_zh']}".strip()
        merged_en = f"{first['text_en']} {second['text_en']}".strip()
        cues_a = json.loads(first["raw_cue_ids_json"] or "[]")
        cues_b = json.loads(second["raw_cue_ids_json"] or "[]")
        merged_cues = list(dict.fromkeys(cues_a + cues_b))

        conn.execute(
            """
            UPDATE sentences
            SET text_ru = ?, text_zh = ?, text_en = ?,
                start_ms = MIN(start_ms, ?), end_ms = MAX(end_ms, ?),
                raw_cue_ids_json = ?, is_edited = 1
            WHERE id = ?
            """,
            (merged_ru, merged_zh, merged_en, second["start_ms"], second["end_ms"], json.dumps(merged_cues), sentence_id),
        )
        conn.execute("DELETE FROM sentences WHERE id = ?", (payload.next_sentence_id,))
        _upsert_tokens_for_sentence(conn, first["video_id"], sentence_id, merged_ru, _get_video_lang(conn, first["video_id"]))
        _relink(conn, first["video_id"], saved, sentence_id)
        # Reindex seq_index
        rows = conn.execute("SELECT id FROM sentences WHERE video_id = ? ORDER BY seq_index ASC, id ASC", (first["video_id"],)).fetchall()
        for idx, r in enumerate(rows):
            conn.execute("UPDATE sentences SET seq_index = ? WHERE id = ?", (idx, r["id"]))
    return {"merged_id": sentence_id}


@router.post("/sentences/{sentence_id}/split")
def split_sentence(sentence_id: int, payload: SentenceSplitRequest):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sentences WHERE id = ?", (sentence_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="句子不存在")
        text = row["text_ru"]
        if payload.split_index >= len(text):
            raise HTTPException(status_code=400, detail="拆分位置超出句子长度")
        part1 = text[: payload.split_index].strip()
        part2 = text[payload.split_index :].strip()
        if not part1 or not part2:
            raise HTTPException(status_code=400, detail="拆分后的两段文本均不能为空")

        ratio = len(part1) / max(1, len(part1) + len(part2))
        mid_ms = row["start_ms"] + int((row["end_ms"] - row["start_ms"]) * ratio)

        v_lang = _get_video_lang(conn, row["video_id"])
        conn.execute(
            "UPDATE sentences SET text_ru = ?, end_ms = ?, is_edited = 1 WHERE id = ?",
            (part1, mid_ms, sentence_id),
        )
        _upsert_tokens_for_sentence(conn, row["video_id"], sentence_id, part1, v_lang)

        cur = conn.execute(
            """
            INSERT INTO sentences (
                video_id, seq_index, start_ms, end_ms, text_ru,
                raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                row["video_id"],
                row["seq_index"] + 1,
                mid_ms,
                row["end_ms"],
                part2,
                row["raw_cue_ids_json"],
                part2,
                mid_ms,
                row["end_ms"],
            ),
        )
        new_id = cur.lastrowid
        _upsert_tokens_for_sentence(conn, row["video_id"], new_id, part2, v_lang)

        rows = conn.execute(
            "SELECT id FROM sentences WHERE video_id = ? ORDER BY start_ms ASC, id ASC",
            (row["video_id"],),
        ).fetchall()
        for idx, r in enumerate(rows):
            conn.execute("UPDATE sentences SET seq_index = ? WHERE id = ?", (idx, r["id"]))
    return {"first_id": sentence_id, "second_id": new_id}


def _realign_secondary_tracks(conn: sqlite3.Connection, video_id: int) -> None:
    sent_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, start_ms, end_ms FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
            (video_id,),
        ).fetchall()
    ]
    if not sent_rows:
        return
    for lang, col in (("zh", "text_zh"), ("en", "text_en")):
        raw_rows = conn.execute(
            "SELECT cue_index, start_ms, end_ms, raw_text FROM raw_cues WHERE video_id = ? AND track_lang = ? ORDER BY cue_index ASC",
            (video_id, lang),
        ).fetchall()
        if not raw_rows:
            continue
        cues = [
            ParsedCue(
                cue_index=r["cue_index"],
                start_ms=r["start_ms"],
                end_ms=r["end_ms"],
                text=r["raw_text"],
            )
            for r in raw_rows
        ]
        aligned = align_translation_by_interval(sent_rows, cues)
        for sid, text in aligned.items():
            conn.execute(f"UPDATE sentences SET {col} = ? WHERE id = ?", (text, sid))


@router.post("/videos/{video_id}/reanalyze")
def reanalyze_video_tokens(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        rows = conn.execute("SELECT id, text_ru FROM sentences WHERE video_id = ? ORDER BY seq_index ASC", (video_id,)).fetchall()
        for r in rows:
            _upsert_tokens_for_sentence(conn, video_id, r["id"], r["text_ru"], v_lang)
        conn.execute("UPDATE videos SET updated_at = ? WHERE id = ?", (utc_now(), video_id))
    return {"reanalyzed_sentences": len(rows)}


@router.post("/videos/{video_id}/resegment")
def resegment_video(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        raw_ru = [
            dict(r)
            for r in conn.execute(
                "SELECT id, cue_index, start_ms, end_ms, raw_text FROM raw_cues WHERE video_id = ? AND track_lang NOT IN ('zh', 'en') ORDER BY cue_index ASC",
                (video_id,),
            ).fetchall()
        ]
        if not raw_ru:
            raise HTTPException(status_code=400, detail="没有可用的原始主字幕 (RawCue)")

        segments = resegment_raw_cues(raw_ru)
        saved = _snapshot(conn, video_id)
        conn.execute("DELETE FROM sentences WHERE video_id = ?", (video_id,))
        for idx, seg in enumerate(segments):
            cur = conn.execute(
                """
                INSERT INTO sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru,
                    raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    video_id,
                    idx,
                    seg["start_ms"],
                    seg["end_ms"],
                    seg["text_ru"],
                    json.dumps(seg["raw_cue_ids"]),
                    seg["text_ru"],
                    seg["start_ms"],
                    seg["end_ms"],
                ),
            )
            _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, seg["text_ru"], v_lang)
        _realign_secondary_tracks(conn, video_id)
        _relink(conn, video_id, saved)
        conn.execute("UPDATE videos SET updated_at = ? WHERE id = ?", (utc_now(), video_id))
    return {"raw_cues": len(raw_ru), "sentences": len(segments)}


@router.post("/videos/{video_id}/restore-raw-cues")
def restore_raw_cues(video_id: int):
    with get_conn() as conn:
        vid = conn.execute("SELECT id, language_code FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not vid:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        v_lang = vid["language_code"] or "ru"
        raw_ru = [
            dict(r)
            for r in conn.execute(
                "SELECT id, cue_index, start_ms, end_ms, raw_text FROM raw_cues WHERE video_id = ? AND track_lang NOT IN ('zh', 'en') ORDER BY cue_index ASC",
                (video_id,),
            ).fetchall()
        ]
        if not raw_ru:
            raise HTTPException(status_code=400, detail="没有可用的原始主字幕 (RawCue)")

        saved = _snapshot(conn, video_id)
        conn.execute("DELETE FROM sentences WHERE video_id = ?", (video_id,))
        for idx, cue in enumerate(raw_ru):
            cur = conn.execute(
                """
                INSERT INTO sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru,
                    raw_cue_ids_json, is_edited, original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    video_id,
                    idx,
                    cue["start_ms"],
                    cue["end_ms"],
                    cue["raw_text"],
                    json.dumps([cue["id"]]),
                    cue["raw_text"],
                    cue["start_ms"],
                    cue["end_ms"],
                ),
            )
            _upsert_tokens_for_sentence(conn, video_id, cur.lastrowid, cue["raw_text"], v_lang)
        _realign_secondary_tracks(conn, video_id)
        _relink(conn, video_id, saved)
        conn.execute("UPDATE videos SET updated_at = ? WHERE id = ?", (utc_now(), video_id))
    return {"restored_sentences": len(raw_ru)}
