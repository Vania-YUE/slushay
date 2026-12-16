from __future__ import annotations

import json
import re
from pathlib import Path

from app.services.captions import fill_estimated_token_timings
from app.services.youtube import cancel_job, enqueue, extract_youtube_id as parse_youtube_id, recover_stale_job
from fastapi import BackgroundTasks, APIRouter, HTTPException

from app.db import ROOT_DIR, get_conn, utc_now
from app.languages.registry import get_adapter
from app.schemas import PipelineRunRequest, VideoCreate, VideoUpdate
from app.routers.captions import ingest_sentences_for_video

router = APIRouter(prefix="/api/videos", tags=["videos"])


def extract_youtube_id(url: str) -> str:
    try:
        return parse_youtube_id(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_videos(language_code: str | None = None):
    where = ""
    params: list = []
    if language_code and language_code != "all":
        where = "WHERE v.language_code = ?"
        params.append(language_code)
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT v.*,
                   (SELECT COUNT(*) FROM sentences s WHERE s.video_id = v.id) AS sentence_count,
                   (SELECT COUNT(*) FROM sentences s WHERE s.video_id = v.id AND COALESCE(s.text_zh, '') != '' AND COALESCE(s.text_en, '') != '') AS translated_count
            FROM videos v
            {where}
            ORDER BY v.updated_at DESC, v.id DESC
            """,
            params,
        ).fetchall()
    return [dict(r) for r in rows]


@router.post("")
def create_video(payload: VideoCreate, tasks: BackgroundTasks):
    yt_id = extract_youtube_id(payload.url)
    now = utc_now()
    adapter = get_adapter(payload.language_code)
    title = payload.title.strip() or f"YouTube {adapter.display_name}学习单元 ({yt_id})"
    thumb = f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg"
    canonical_url = f"https://www.youtube.com/watch?v={yt_id}"

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute("""SELECT * FROM videos WHERE youtube_id=? AND language_code=?
            AND COALESCE(channel,'') != 'Слушай Built-in Fixture' ORDER BY id LIMIT 1""",
            (yt_id,adapter.language_code)).fetchone()
        if old:
            has_sent = conn.execute("SELECT 1 FROM sentences WHERE video_id=? LIMIT 1", (old["id"],)).fetchone()
            if not has_sent:
                enqueue(conn, tasks, old)
            else:
                missing_tr = conn.execute(
                    "SELECT 1 FROM sentences WHERE video_id=? AND (COALESCE(text_zh,'')='' OR COALESCE(text_en,'')='') LIMIT 1",
                    (old["id"],),
                ).fetchone()
                if missing_tr and old["caption_state"] not in ("fetching", "checking"):
                    enqueue(conn, tasks, old, action="auto_repair")
            return dict(old)
        cur = conn.execute(
            """
            INSERT INTO videos (youtube_id, url, title, channel, duration_ms, thumbnail_url, language_code, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (yt_id, canonical_url, title, payload.channel.strip(), payload.duration_ms, thumb, adapter.language_code, now, now),
        )
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (cur.lastrowid,)).fetchone()
        enqueue(conn,tasks,row)
    return dict(row)


@router.get("/{video_id}/captions/status")
def caption_status(video_id: int):
    with get_conn() as conn:
        recover_stale_job(conn, video_id)
        row = conn.execute(
            """
            SELECT caption_state AS state,
                   caption_message AS message,
                   pipeline_stage,
                   pipeline_progress,
                   verification_level,
                   word_timing_source,
                   word_timing_coverage,
                   caption_error_code AS error_code,
                   caption_started_at AS started_at,
                   caption_heartbeat_at AS heartbeat_at,
                   caption_attempt_count AS attempt_count,
                   caption_diagnostics_json,
                   (SELECT COUNT(*) FROM sentences s WHERE s.video_id = videos.id) AS sentence_count,
                   (SELECT COUNT(*) FROM sentences s WHERE s.video_id = videos.id AND COALESCE(s.text_zh,'') != '' AND COALESCE(s.text_en,'') != '') AS translated_count
            FROM videos WHERE id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        d = dict(row)
        try:
            d["diagnostics"] = json.loads(d.pop("caption_diagnostics_json", "{}") or "{}")
        except Exception:
            d["diagnostics"] = {}
        return d


@router.post("/{video_id}/captions/cancel")
def cancel_captions(video_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT id, caption_job FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        cancelled = cancel_job(conn, video_id, row["caption_job"])
    return {"cancelled": cancelled, "state": "cancelled"}


@router.post("/{video_id}/captions/retry")
def retry(video_id: int, tasks: BackgroundTasks):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row or row["channel"] == "Слушай Built-in Fixture":
            raise HTTPException(400, "仅支持真实视频课程")
        enqueue(conn, tasks, row, action="full", force=True)
    return {"state": "fetching", "pipeline_stage": "parsing_video", "pipeline_progress": 5}


@router.post("/{video_id}/pipeline/run")
def run_pipeline(video_id: int, payload: PipelineRunRequest, tasks: BackgroundTasks):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        if row["caption_state"] in ("fetching", "checking"):
            return {
                "state": row["caption_state"],
                "pipeline_stage": row["pipeline_stage"],
                "pipeline_progress": row["pipeline_progress"],
            }
        action = "full" if payload.action == "refetch_captions" else payload.action
        enqueue(conn, tasks, row, action=action, force=payload.force)
        updated = conn.execute(
            "SELECT caption_state AS state, pipeline_stage, pipeline_progress, caption_message AS message FROM videos WHERE id = ?",
            (video_id,),
        ).fetchone()
    return dict(updated)


@router.post("/seed-sample")
def seed_sample_video(language_code: str = "ru"):
    """Create a ready-to-use sample study unit (ru or es) with aligned trilingual subtitles."""
    lang = "es" if language_code == "es" else "ru"
    fixtures_dir = ROOT_DIR / "data" / "fixtures"
    if lang == "es":
        src_path = fixtures_dir / "sample_madrid_conversation.srt"
        zh_path = fixtures_dir / "sample_madrid_conversation_zh.srt"
        en_path = fixtures_dir / "sample_madrid_conversation_en.srt"
        sample_title = "马德里日常对话示例（含虚拟式与附着代词测试）"
    else:
        src_path = fixtures_dir / "sample_moscow_interview.srt"
        zh_path = fixtures_dir / "sample_moscow_interview_zh.srt"
        en_path = fixtures_dir / "sample_moscow_interview_en.srt"
        sample_title = "莫斯科街头采访示例（含三语与同形异音测试）"

    if not src_path.exists():
        raise HTTPException(status_code=500, detail="示例字幕文件缺失")

    now = utc_now()
    yt_id = "M7lc1UVf-VE"
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM videos WHERE title = ? AND language_code = ? LIMIT 1",
            (sample_title, lang),
        ).fetchone()
        if existing:
            return dict(existing)

        cur = conn.execute(
            """
            INSERT INTO videos (youtube_id, url, title, channel, duration_ms, thumbnail_url, language_code, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                yt_id,
                f"https://www.youtube.com/watch?v={yt_id}",
                sample_title,
                "Слушай Built-in Fixture",
                40000,
                f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg",
                lang,
                now,
                now,
            ),
        )
        video_id = cur.lastrowid

    ingest_sentences_for_video(video_id, src_path.read_text(encoding="utf-8"), fmt="srt", track_lang=lang, replace_existing=True)
    if zh_path.exists():
        ingest_sentences_for_video(video_id, zh_path.read_text(encoding="utf-8"), fmt="srt", track_lang="zh", replace_existing=False)
    if en_path.exists():
        ingest_sentences_for_video(video_id, en_path.read_text(encoding="utf-8"), fmt="srt", track_lang="en", replace_existing=False)

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
    return dict(row)


@router.get("/{video_id}")
def get_video(video_id: int):
    with get_conn() as conn:
        video = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not video:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        sentences = conn.execute(
            "SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC, id ASC",
            (video_id,),
        ).fetchall()
        token_rows = conn.execute(
            """
            SELECT t.id, t.sentence_id, t.token_index, t.surface, t.normalized,
                   t.start_char, t.end_char, t.is_punctuation, t.lemma_id,
                   t.start_ms, t.end_ms, t.timing_source, t.confidence,
                   l.lemma, l.mastery_status, l.gloss_zh, l.gloss_en,
                   COALESCE(NULLIF(t.stressed_surface, ''), wf.stressed_form, '') AS stressed_form,
                   COALESCE(NULLIF(t.stress_confidence, ''), wf.stress_confidence, 'unknown') AS stress_confidence,
                   COALESCE(NULLIF(t.stress_source, ''), wf.stress_source, '') AS stress_source,
                   COALESCE(NULLIF(t.stress_source_ref, ''), wf.stress_source_ref, '') AS stress_source_ref,
                   COALESCE(NULLIF(t.stress_positions_json, '[]'), wf.stress_positions_json, '[]') AS stress_positions_json,
                   COALESCE(NULLIF(t.stress_alternatives_json, '[]'), wf.stress_alternatives_json, '[]') AS stress_alternatives_json,
                   COALESCE(NULLIF(t.stress_conflict, ''), wf.stress_conflict, '') AS stress_conflict,
                   wf.is_ambiguous
            FROM token_occurrences t
            LEFT JOIN lemmas l ON l.id = t.lemma_id
            LEFT JOIN word_forms wf ON wf.id = t.word_form_id
            WHERE t.video_id = ?
            ORDER BY t.sentence_id ASC, t.token_index ASC
            """,
            (video_id,),
        ).fetchall()

    tokens_by_sentence: dict[int, list[dict]] = {}
    for tr in token_rows:
        d = dict(tr)
        d["stress_positions"] = json.loads(d.pop("stress_positions_json", "[]") or "[]")
        d["stress_alternatives"] = json.loads(d.pop("stress_alternatives_json", "[]") or "[]")
        conf = (d.get("stress_confidence") or "unknown").lower()
        d["stress_confidence"] = conf
        if conf == "ambiguous":
            d["is_ambiguous"] = 1
        tokens_by_sentence.setdefault(d["sentence_id"], []).append(d)

    sentence_list = []
    for s in sentences:
        sd = dict(s)
        sd["raw_cue_ids"] = json.loads(sd.pop("raw_cue_ids_json", "[]") or "[]")
        toks = tokens_by_sentence.get(sd["id"], [])
        sd["tokens"] = fill_estimated_token_timings(sd["start_ms"], sd["end_ms"], toks)
        sentence_list.append(sd)

    vid_dict = dict(video)
    try:
        vid_dict["caption_diagnostics"] = json.loads(vid_dict.pop("caption_diagnostics_json", "{}") or "{}")
    except Exception:
        vid_dict["caption_diagnostics"] = {}
    return {"video": vid_dict, "sentences": sentence_list}


@router.patch("/{video_id}")
def update_video(video_id: int, payload: VideoUpdate):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return get_video(video_id)["video"]
    updates["updated_at"] = utc_now()
    cols = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [video_id]
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE videos SET {cols} WHERE id = ?", vals)
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
    return dict(row)


@router.delete("/{video_id}")
def delete_video(video_id: int):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
    return {"deleted": True, "video_id": video_id}
