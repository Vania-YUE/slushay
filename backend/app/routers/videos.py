from __future__ import annotations

import json
import os
import re
from pathlib import Path

from app.services.captions import fill_estimated_token_timings, rebalance_sentence_dicts
from app.services import asr, youtube as yt_service
from app.services.study_rows import missing_count, reading_counts, reading_rows
from app.services.youtube import (
    cancel_job,
    enqueue,
    enqueue_local_audio,
    extract_youtube_id as parse_youtube_id,
    list_low_precision_videos,
    recover_stale_job,
    word_timing_healer,
)
from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Response, UploadFile
from uuid import uuid4

from app.db import get_conn, record_study_activity, utc_now
from app.languages.registry import get_adapter
from app.schemas import BatchAlignWordsRequest, PipelineRunRequest, VideoCreate, VideoUpdate
from app.routers.captions import ingest_sentences_for_video
from app.tenancy import as_user, fetch_accessible_video, local_mode, user_id

router = APIRouter(prefix="/api/videos", tags=["videos"])

_PLATFORM_LABELS = {
    "youtube": "YouTube",
    "bilibili": "Bilibili",
    "podcast": "播客",
    "direct": "直链媒体",
    "generic": "在线媒体",
    "local": "本地媒体",
}

_USER_STATE_FIELDS = {
    "last_position_ms",
    "playback_rate",
    "subtitle_offset_ms",
    "lead_ms",
    "lag_ms",
    "in_shelf",
}


def extract_youtube_id(url: str) -> str:
    try:
        return parse_youtube_id(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_videos(language_code: str | None = None, study: bool = False):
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
                   (SELECT COUNT(*) FROM sentences s WHERE s.video_id = v.id
                    AND COALESCE(s.text_zh, '') != ''
                    AND (v.language_code = 'en' OR COALESCE(s.text_en, '') != '')) AS translated_count
            FROM videos v
            {where}
            ORDER BY v.updated_at DESC, v.id DESC
            """,
            params,
        ).fetchall()
        lessons = [dict(r) for r in rows]
        if study:
            for lesson in lessons:
                if lesson["language_code"] == "ru" and lesson["sentence_count"]:
                    reading_counts(conn, lesson["id"], lesson)
        return lessons


def _fetch_yt_meta_safe(yt_id: str) -> dict:
    """Lightweight YouTube oEmbed metadata lookup; skips real outbound network during pytest unless monkeypatched."""
    fn = yt_service.fetch_youtube_metadata
    if os.environ.get("PYTEST_CURRENT_TEST") and getattr(fn, "__module__", "") == "app.services.youtube":
        return {}
    try:
        return fn(yt_id) or {}
    except Exception:
        return {}


def _fetch_bilibili_meta_safe(source_ref) -> dict:
    """Lightweight Bilibili view metadata lookup; skips real outbound network during pytest unless monkeypatched."""
    try:
        from app.services.media_sources.bilibili_provider import BilibiliPartError, BilibiliProvider
    except ImportError:
        return {}
    fn = BilibiliProvider.fetch_metadata
    if os.environ.get("PYTEST_CURRENT_TEST") and getattr(fn, "__module__", "") == "app.services.media_sources.bilibili_provider":
        return {}
    try:
        meta = BilibiliProvider().fetch_metadata(source_ref)
        return {
            "title": str(getattr(meta, "title", "") or "").strip(),
            "channel": str(getattr(meta, "channel", "") or "").strip(),
            "duration_ms": int(getattr(meta, "duration_ms", 0) or 0),
            "thumbnail_url": str(getattr(meta, "thumbnail_url", "") or "").strip(),
            **{key: str(meta.meta.get(key) or "") for key in ("aid", "bvid")},
        }
    except BilibiliPartError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        return {}


@router.get("/resolve-meta")
def resolve_video_meta(url: str):
    try:
        from app.services.media_sources.registry import detect_media_source
    except ImportError:
        detect_media_source = None

    if detect_media_source is not None:
        try:
            ref = detect_media_source(url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        platform = ref.platform or "youtube"
        source_id = ref.source_id
        canonical_url = ref.canonical_url
        title = (ref.title_hint or "").strip()
        channel = ""
        duration_ms = 0
        thumbnail_url = ref.thumbnail_url or (
            f"https://i.ytimg.com/vi/{source_id}/hqdefault.jpg" if platform == "youtube" else ""
        )
    else:
        source_id = extract_youtube_id(url)
        platform = "youtube"
        canonical_url = f"https://www.youtube.com/watch?v={source_id}"
        title = ""
        channel = ""
        duration_ms = 0
        thumbnail_url = f"https://i.ytimg.com/vi/{source_id}/hqdefault.jpg"

    if platform == "youtube":
        meta = _fetch_yt_meta_safe(source_id)
        title = str(meta.get("title") or "").strip() or title
        channel = str(meta.get("channel") or "").strip() or channel
        duration_ms = int(meta.get("duration_ms") or 0) or duration_ms
        thumb_from_meta = str(meta.get("thumbnail_url") or "").strip()
        if thumb_from_meta:
            thumbnail_url = thumb_from_meta
    elif platform == "bilibili" and detect_media_source is not None:
        meta = _fetch_bilibili_meta_safe(ref)
        title = str(meta.get("title") or "").strip() or title
        channel = str(meta.get("channel") or "").strip() or channel
        duration_ms = int(meta.get("duration_ms") or 0) or duration_ms
        thumb_from_meta = str(meta.get("thumbnail_url") or "").strip()
        if thumb_from_meta:
            thumbnail_url = thumb_from_meta

    return {
        "platform": platform,
        "source_id": source_id,
        "canonical_url": canonical_url,
        "title": title,
        "channel": channel,
        "duration_ms": duration_ms,
        "thumbnail_url": thumbnail_url,
    }


@router.post("")
def create_video(payload: VideoCreate, tasks: BackgroundTasks):
    try:
        from app.services.media_sources.registry import detect_media_source
    except ImportError:
        detect_media_source = None

    if detect_media_source is not None:
        try:
            source_ref = detect_media_source(payload.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        platform = source_ref.platform or "youtube"
        source_id = source_ref.source_id
        yt_id = source_id
        canonical_url = source_ref.canonical_url
        thumb = source_ref.thumbnail_url or (
            f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg" if platform == "youtube" else ""
        )
        title_hint = (source_ref.title_hint or "").strip()
        source_meta = dict(source_ref.meta or {})
    else:
        yt_id = extract_youtube_id(payload.url)
        platform = "youtube"
        source_id = yt_id
        canonical_url = f"https://www.youtube.com/watch?v={yt_id}"
        thumb = f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg"
        title_hint = ""
        source_meta = {}
    start_ms = source_meta.pop("start_ms", 0) if platform == "youtube" else 0
    if payload.preferred_language in ("ru", "en", "es"):
        source_meta["preferred_language"] = payload.preferred_language
    source_meta_json = json.dumps(source_meta, ensure_ascii=False)

    channel_hint = payload.channel.strip()
    duration_hint = int(payload.duration_ms or 0)
    if platform == "youtube" and (not payload.title.strip() or not channel_hint):
        yt_meta = _fetch_yt_meta_safe(yt_id)
        if not title_hint and yt_meta.get("title"):
            title_hint = str(yt_meta["title"]).strip()
        if not channel_hint and yt_meta.get("channel"):
            channel_hint = str(yt_meta["channel"]).strip()
        if yt_meta.get("thumbnail_url"):
            thumb = str(yt_meta["thumbnail_url"]).strip() or thumb
        if duration_hint <= 0 and int(yt_meta.get("duration_ms") or 0) > 0:
            duration_hint = int(yt_meta["duration_ms"])
    elif platform == "bilibili" and detect_media_source is not None:
        # Verify the part and both identifiers even when the client supplies a title.
        bili_meta = _fetch_bilibili_meta_safe(source_ref)
        bvid, aid = bili_meta.get("bvid", ""), bili_meta.get("aid", "")
        part = source_meta.get("p", 1)
        suffix = f":p{part}" if part > 1 else ""
        if re.fullmatch(r"BV[0-9A-Za-z]{10}", bvid):
            source_id = yt_id = bvid + suffix
            canonical_url = f"https://www.bilibili.com/video/{bvid}" + (f"?p={part}" if suffix else "")
        av_alias = "av" + aid + suffix if aid.isdigit() else source_ref.source_id
        if not title_hint and bili_meta.get("title"):
            title_hint = str(bili_meta["title"]).strip()
        if not channel_hint and bili_meta.get("channel"):
            channel_hint = str(bili_meta["channel"]).strip()
        if bili_meta.get("thumbnail_url"):
            thumb = str(bili_meta["thumbnail_url"]).strip() or thumb
        if duration_hint <= 0 and int(bili_meta.get("duration_ms") or 0) > 0:
            duration_hint = int(bili_meta["duration_ms"])

    now = utc_now()
    is_auto = payload.language_code == "auto"
    label = _PLATFORM_LABELS.get(platform, "在线媒体")
    if is_auto:
        req_lang = "auto"
        title = (payload.title.strip() or title_hint or f"{label} 学习单元 ({source_id})")[:200]
    else:
        adapter = get_adapter(payload.language_code)
        req_lang = adapter.language_code
        title = (payload.title.strip() or title_hint or f"{label} {adapter.display_name}学习单元 ({source_id})")[:200]

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if platform == "bilibili":
            old = conn.execute(
                """SELECT * FROM videos WHERE source_platform='bilibili'
                AND source_id IN (?, ?) AND (? OR language_code=?)
                AND COALESCE(channel,'') != 'Слушай Built-in Fixture'
                ORDER BY (source_id = ?) DESC, id LIMIT 1""",
                (source_id, av_alias, is_auto, req_lang, source_ref.source_id),
            ).fetchone()
        elif is_auto:
            old = conn.execute(
                """SELECT * FROM videos
                WHERE ((source_platform = ? AND source_id = ?) OR youtube_id = ?)
                AND COALESCE(channel,'') != 'Слушай Built-in Fixture' ORDER BY id LIMIT 1""",
                (platform, source_id, yt_id),
            ).fetchone()
        else:
            old = conn.execute(
                """SELECT * FROM videos
                WHERE ((source_platform = ? AND source_id = ?) OR youtube_id = ?) AND language_code=?
                AND COALESCE(channel,'') != 'Слушай Built-in Fixture' ORDER BY id LIMIT 1""",
                (platform, source_id, yt_id, req_lang),
            ).fetchone()
        if old:
            # Backfill placeholder title/channel/cover/duration if newly resolved via oEmbed
            if title_hint and (not old["title"] or f"({yt_id})" in old["title"]):
                conn.execute(
                    """UPDATE main.videos
                       SET title = ?,
                           channel = COALESCE(NULLIF(channel, ''), ?),
                           thumbnail_url = COALESCE(NULLIF(thumbnail_url, ''), ?),
                           duration_ms = CASE WHEN COALESCE(duration_ms, 0) <= 0 AND ? > 0 THEN ? ELSE duration_ms END,
                           updated_at = ?
                       WHERE user_id=current_user_id() AND id = ?""",
                    (title, channel_hint, thumb, duration_hint, duration_hint, now, old["id"]),
                )
                old = conn.execute("SELECT * FROM videos WHERE id = ?", (old["id"],)).fetchone()
            has_sent = conn.execute("SELECT 1 FROM sentences WHERE video_id=? LIMIT 1", (old["id"],)).fetchone()
            if not has_sent:
                if is_auto and old["language_code"] != "auto" and old["caption_state"] not in ("fetching", "checking"):
                    new_title = old["title"]
                    if f"({yt_id})" in (new_title or ""):
                        new_title = title
                    conn.execute(
                        "UPDATE main.videos SET language_code = 'auto', title = ?, caption_error_code = '', updated_at = ? WHERE user_id=current_user_id() AND id = ?",
                        (new_title, now, old["id"]),
                    )
                    old = conn.execute("SELECT * FROM videos WHERE id = ?", (old["id"],)).fetchone()
                enqueue(conn, tasks, old)
            else:
                missing_tr = missing_count(conn, old["id"], old["language_code"])
                if missing_tr and old["caption_state"] not in ("fetching", "checking"):
                    enqueue(conn, tasks, old, action="retranslate")
            return dict(old)
        cur = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, thumbnail_url,
                language_code, source_platform, source_id, source_meta_json,
                last_position_ms, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                yt_id,
                canonical_url,
                title,
                channel_hint,
                duration_hint,
                thumb,
                req_lang,
                platform,
                source_id,
                source_meta_json,
                start_ms if not duration_hint or start_ms < duration_hint else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (cur.lastrowid,)).fetchone()
        enqueue(conn, tasks, row)
    from app.services.telemetry import record_video_import

    record_video_import(platform)
    return dict(row)


@router.get("/{video_id}/captions/status")
def caption_status(video_id: int, study: bool = False):
    with get_conn() as conn:
        accessible, is_owner, _ = fetch_accessible_video(conn, video_id)
        if not accessible:
            raise HTTPException(404, "课程不存在")
        if is_owner:
            recover_stale_job(conn, video_id)
        row = conn.execute(
            """
            SELECT language_code, caption_job, caption_state AS state,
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
                   (SELECT COUNT(*) FROM main.sentences s WHERE s.video_id = v.id) AS sentence_count,
                   (SELECT COUNT(*) FROM main.sentences s WHERE s.video_id = v.id
                    AND COALESCE(s.text_zh,'') != ''
                    AND (v.language_code = 'en' OR COALESCE(s.text_en,'') != '')) AS translated_count
            FROM main.videos v WHERE v.id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        d = dict(row)
        job = d.pop("caption_job")
        if job and is_owner and d["state"] == "fetching":
            preview = yt_service.asr_preview(job)
            if preview:
                d["asr_preview"] = preview
        try:
            d["diagnostics"] = json.loads(d.pop("caption_diagnostics_json", "{}") or "{}")
        except Exception:
            d["diagnostics"] = {}
        language = d.get("language_code") or "ru"
        if study and d["sentence_count"] and is_owner:
            visible = reading_counts(conn, video_id, d, language)
            if d["pipeline_stage"] == "TRANSLATING":
                d["translations"] = [{k: s[k] for k in ("id", "text_zh", "text_en")}
                                     for s in visible if s["text_zh"] or s["text_en"]]
        elif d["pipeline_stage"] == "TRANSLATING":
            # Lightweight rows only. Avoid repeatedly serializing all tokens, notes and timings.
            d["translations"] = [dict(r) for r in conn.execute(
                """SELECT id, text_zh, text_en FROM main.sentences WHERE video_id = ?
                   AND (COALESCE(text_zh, '') != '' OR COALESCE(text_en, '') != '')""",
                (video_id,),
            )]
        return d


@router.post("/{video_id}/captions/cancel")
def cancel_captions(video_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT id, caption_job FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        cancelled = cancel_job(conn, video_id, row["caption_job"])
    return {"cancelled": cancelled, "state": "cancelled"}


@router.post("/align-words/batch")
def batch_align_words(payload: BatchAlignWordsRequest):
    with get_conn() as conn:
        pending = list_low_precision_videos(conn, video_ids=payload.video_ids or None)
    ids = [int(r["id"]) for r in pending]
    if ids:
        word_timing_healer.start()
        word_timing_healer.wake(force=True, video_ids=ids)
    return {
        "queued": len(ids),
        "video_ids": ids,
        "healer": word_timing_healer.get_status(),
    }


@router.post("/{video_id}/captions/align-local-audio")
async def align_local_media(video_id: int, tasks: BackgroundTasks, file: UploadFile = File(...)):
    caps = asr.get_asr_capabilities()
    if not caps["installed"]:
        raise HTTPException(
            status_code=503,
            detail="本地语音对齐模块（faster-whisper / PyAV）尚未安装，无法执行本地离线对齐。",
        )
    suffix = Path(file.filename or "audio.mp3").suffix.lower()
    if suffix not in (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus", ".mp4", ".webm", ".mkv", ".mov"):
        raise HTTPException(status_code=400, detail=f"不支持的本地音视频格式：{suffix or '未知'}")

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="课程不存在")
        if row["caption_state"] in ("fetching", "checking") or row["pipeline_stage"] in ("ALIGNING", "TRANSCRIBING"):
            raise HTTPException(status_code=409, detail="当前课程已有字幕任务正在运行，请先取消或等待完成。")
        has_sents = conn.execute("SELECT 1 FROM sentences WHERE video_id = ? LIMIT 1", (video_id,)).fetchone()
        if not has_sents:
            raise HTTPException(status_code=400, detail="当前课程尚无字幕可对齐，请先导入字幕或使用「本地音视频转写」。")

    tmp_dir = asr.get_tmp_audio_dir()
    dest = tmp_dir / f"align_{video_id}_{uuid4().hex[:10]}{suffix}"
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的音视频文件为空")
    dest.write_bytes(data)

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        job = enqueue_local_audio(conn, tasks, row, dest, mode="align")
    return {"state": "ready", "pipeline_stage": "ALIGNING", "job_id": job, "device": caps["device"]}


@router.post("/{video_id}/captions/transcribe-local")
async def transcribe_local_media(video_id: int, tasks: BackgroundTasks, file: UploadFile = File(...)):
    caps = asr.get_asr_capabilities()
    if not caps["installed"]:
        raise HTTPException(
            status_code=503,
            detail="本地语音转写模块（faster-whisper / PyAV）尚未安装，无法执行本地转写。",
        )
    suffix = Path(file.filename or "audio.mp3").suffix.lower()
    if suffix not in (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus", ".mp4", ".webm", ".mkv", ".mov"):
        raise HTTPException(status_code=400, detail=f"不支持的本地音视频格式：{suffix or '未知'}")

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="课程不存在")
        if row["caption_state"] in ("fetching", "checking"):
            raise HTTPException(status_code=409, detail="当前课程已有字幕任务正在运行，请先取消或等待完成。")

    tmp_dir = asr.get_tmp_audio_dir()
    dest = tmp_dir / f"upload_{video_id}_{uuid4().hex[:10]}{suffix}"
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传的音视频文件为空")
    dest.write_bytes(data)

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        job = enqueue_local_audio(conn, tasks, row, dest)
    from app.services.telemetry import record_video_import

    record_video_import("local")
    return {"state": "fetching", "pipeline_stage": "TRANSCRIBING", "job_id": job, "device": caps["device"]}


@router.post("/{video_id}/captions/retry")
def retry(video_id: int, tasks: BackgroundTasks):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        if row["channel"] == "Слушай Built-in Fixture":
            raise HTTPException(400, "仅支持真实视频课程")
        enqueue(conn, tasks, row, action="full", force=True)
        return dict(conn.execute(
            "SELECT caption_state AS state, pipeline_stage, pipeline_progress, caption_message AS message FROM videos WHERE id=?",
            (video_id,),
        ).fetchone())


@router.post("/{video_id}/pipeline/run")
def run_pipeline(video_id: int, payload: PipelineRunRequest, tasks: BackgroundTasks):
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        preempting = payload.action == "retranscribe" or (payload.force and payload.asr_model is not None)
        if row["caption_state"] in ("fetching", "checking") and not preempting:
            return {
                "state": row["caption_state"],
                "pipeline_stage": row["pipeline_stage"],
                "pipeline_progress": row["pipeline_progress"],
            }
        if payload.action == "retranscribe" and payload.asr_model is not None and payload.asr_model != "base":
            from app.services import asr as asr_svc

            if not asr_svc._cloud_provider() and not asr_svc._is_model_cached(payload.asr_model):
                with asr_svc._MODEL_DOWNLOAD_LOCK:
                    dl_state = (asr_svc._MODEL_DOWNLOAD_STATES.get(payload.asr_model) or {}).get("state")
                if dl_state == "downloading":
                    raise HTTPException(400, f"语音模型 {payload.asr_model} 正在后台下载中，请等待下载完成后再切换。")
                raise HTTPException(400, f"语音模型 {payload.asr_model} 尚未下载，请先在「设置 → 字幕」中下载。")
        action = "full" if payload.action == "refetch_captions" else payload.action
        if payload.asr_model is not None:
            enqueue(conn, tasks, row, action=action, force=payload.force, asr_model=payload.asr_model)
        else:
            enqueue(conn, tasks, row, action=action, force=payload.force)
        updated = conn.execute(
            "SELECT caption_state AS state, pipeline_stage, pipeline_progress, caption_message AS message FROM videos WHERE id = ?",
            (video_id,),
        ).fetchone()
    return dict(updated)


@router.post("/seed-sample")
def seed_sample_video(language_code: str = "ru"):
    """Create a ready-to-use sample study unit (ru, en, or es) with aligned subtitles."""
    lang = language_code if language_code in ("ru", "en", "es") else "ru"
    fixtures_dir = Path(__file__).resolve().parents[1] / "fixtures"
    en_path = None
    if lang == "es":
        src_path = fixtures_dir / "sample_madrid_conversation.srt"
        zh_path = fixtures_dir / "sample_madrid_conversation_zh.srt"
        en_path = fixtures_dir / "sample_madrid_conversation_en.srt"
        sample_title = "马德里日常对话示例（含虚拟式与附着代词测试）"
    elif lang == "en":
        src_path = fixtures_dir / "sample_london_podcast.srt"
        zh_path = fixtures_dir / "sample_london_podcast_zh.srt"
        sample_title = "伦敦播客访谈示例（含英式口语、缩写与连字符分词测试）"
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
            INSERT INTO main.videos (youtube_id, url, title, channel, duration_ms, thumbnail_url, language_code, created_at, updated_at)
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
    if en_path and en_path.exists():
        ingest_sentences_for_video(video_id, en_path.read_text(encoding="utf-8"), fmt="srt", track_lang="en", replace_existing=False)

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
    return dict(row)


def _record_video_watch_bg(
    uid: int,
    video_id: int,
    video_title: str,
    language_code: str,
    last_position_ms: int,
) -> None:
    """Record study footprint outside the read transaction so opening a lesson never contends on SQLite write locks."""
    try:
        with as_user(uid):
            with get_conn() as conn:
                record_study_activity(
                    conn,
                    activity_type="video_watch",
                    video_id=video_id,
                    video_title=video_title,
                    language_code=language_code,
                    last_position_ms=last_position_ms,
                )
    except Exception:
        pass


def _parse_json_list_fast(raw: str | None) -> list:
    if not raw or raw == "[]":
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _load_video_payload(video_id: int, study: bool = False) -> dict:
    uid = user_id()
    with get_conn() as conn:
        video, is_owner, is_catalog = fetch_accessible_video(conn, video_id)
        if not video:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        sentences = conn.execute(
            "SELECT * FROM main.sentences WHERE video_id = ? ORDER BY seq_index ASC, id ASC",
            (video_id,),
        ).fetchall()

        if is_owner:
            # Owner path: skip redundant self-join on main.lemmas ul (cl already belongs to owner)
            token_rows = conn.execute(
                """
                SELECT t.id, t.sentence_id, t.token_index, t.surface, t.normalized,
                       t.start_char, t.end_char, t.is_punctuation,
                       t.lemma_id,
                       t.start_ms, t.end_ms, t.timing_source, t.confidence,
                       cl.lemma,
                       COALESCE(cl.mastery_status, 'New') AS mastery_status,
                       COALESCE(cl.gloss_zh, '') AS gloss_zh,
                       COALESCE(cl.gloss_en, '') AS gloss_en,
                       COALESCE(NULLIF(t.stressed_surface, ''), wf.stressed_form, '') AS stressed_form,
                       COALESCE(NULLIF(t.stress_confidence, ''), wf.stress_confidence, 'unknown') AS stress_confidence,
                       COALESCE(NULLIF(t.stress_source, ''), wf.stress_source, '') AS stress_source,
                       COALESCE(NULLIF(t.stress_source_ref, ''), wf.stress_source_ref, '') AS stress_source_ref,
                       COALESCE(NULLIF(t.stress_positions_json, '[]'), wf.stress_positions_json, '[]') AS stress_positions_json,
                       COALESCE(NULLIF(t.stress_alternatives_json, '[]'), wf.stress_alternatives_json, '[]') AS stress_alternatives_json,
                       COALESCE(NULLIF(t.stress_conflict, ''), wf.stress_conflict, '') AS stress_conflict,
                       wf.is_ambiguous
                FROM main.token_occurrences t
                LEFT JOIN main.lemmas cl ON cl.id = t.lemma_id
                LEFT JOIN main.word_forms wf ON wf.id = t.word_form_id
                WHERE t.video_id = ?
                ORDER BY t.sentence_id ASC, t.token_index ASC
                """,
                (video_id,),
            ).fetchall()
        else:
            token_rows = conn.execute(
                """
                SELECT t.id, t.sentence_id, t.token_index, t.surface, t.normalized,
                       t.start_char, t.end_char, t.is_punctuation,
                       ul.id AS lemma_id,
                       t.start_ms, t.end_ms, t.timing_source, t.confidence,
                       cl.lemma,
                       COALESCE(ul.mastery_status, 'New') AS mastery_status,
                       COALESCE(NULLIF(ul.gloss_zh, ''), cl.gloss_zh, '') AS gloss_zh,
                       COALESCE(NULLIF(ul.gloss_en, ''), cl.gloss_en, '') AS gloss_en,
                       COALESCE(NULLIF(t.stressed_surface, ''), wf.stressed_form, '') AS stressed_form,
                       COALESCE(NULLIF(t.stress_confidence, ''), wf.stress_confidence, 'unknown') AS stress_confidence,
                       COALESCE(NULLIF(t.stress_source, ''), wf.stress_source, '') AS stress_source,
                       COALESCE(NULLIF(t.stress_source_ref, ''), wf.stress_source_ref, '') AS stress_source_ref,
                       COALESCE(NULLIF(t.stress_positions_json, '[]'), wf.stress_positions_json, '[]') AS stress_positions_json,
                       COALESCE(NULLIF(t.stress_alternatives_json, '[]'), wf.stress_alternatives_json, '[]') AS stress_alternatives_json,
                       COALESCE(NULLIF(t.stress_conflict, ''), wf.stress_conflict, '') AS stress_conflict,
                       wf.is_ambiguous
                FROM main.token_occurrences t
                LEFT JOIN main.lemmas cl ON cl.id = t.lemma_id
                LEFT JOIN main.lemmas ul
                       ON ul.user_id = ?
                      AND ul.language_code = cl.language_code
                      AND ul.lemma = cl.lemma
                      AND ul.pos = cl.pos
                LEFT JOIN main.word_forms wf ON wf.id = t.word_form_id
                WHERE t.video_id = ?
                ORDER BY t.sentence_id ASC, t.token_index ASC
                """,
                (uid, video_id),
            ).fetchall()

        raw_filter = "track_lang != 'zh'" if (video["language_code"] or "ru") == "en" else "track_lang NOT IN ('zh', 'en')"
        raw_cue_rows = conn.execute(
            f"""
            SELECT id, start_ms, end_ms, raw_text
            FROM main.raw_cues
            WHERE video_id = ? AND {raw_filter}
            ORDER BY cue_index ASC, id ASC
            """,
            (video_id,),
        ).fetchall()

        uls = conn.execute(
            "SELECT * FROM main.user_lesson_state WHERE user_id = ? AND video_id = ?",
            (uid, video_id),
        ).fetchone()
        mark_rows = conn.execute(
            "SELECT sentence_id, bookmarked, note FROM main.user_sentence_marks WHERE user_id = ? AND video_id = ?",
            (uid, video_id),
        ).fetchall()

    marks_by_sid = {r["sentence_id"]: r for r in mark_rows}
    raw_cues_by_id = {r["id"]: dict(r) for r in raw_cue_rows}
    tokens_by_sentence: dict[int, list[dict]] = {}
    for tr in token_rows:
        sid = tr[1]
        conf = (tr[18] or "unknown").lower()
        tok = {
            "id": tr[0],
            "sentence_id": sid,
            "token_index": tr[2],
            "surface": tr[3],
            "normalized": tr[4],
            "start_char": tr[5],
            "end_char": tr[6],
            "is_punctuation": tr[7],
            "lemma_id": tr[8],
            "start_ms": tr[9],
            "end_ms": tr[10],
            "timing_source": tr[11],
            "confidence": tr[12],
            "lemma": tr[13],
            "mastery_status": tr[14],
            "gloss_zh": tr[15],
            "gloss_en": tr[16],
            "stressed_form": tr[17],
            "stress_confidence": conf,
            "stress_source": tr[19],
            "stress_source_ref": tr[20],
            "stress_positions": _parse_json_list_fast(tr[21]),
            "stress_alternatives": _parse_json_list_fast(tr[22]),
            "stress_conflict": tr[23],
            "is_ambiguous": 1 if conf == "ambiguous" else tr[24],
        }
        bucket = tokens_by_sentence.get(sid)
        if bucket is None:
            tokens_by_sentence[sid] = [tok]
        else:
            bucket.append(tok)

    read_only_content = bool((not is_owner) and is_catalog)
    sentence_list = []
    for s in sentences:
        sd = dict(s)
        sd["text"] = sd.get("text_ru", "")
        sd["raw_cue_ids"] = _parse_json_list_fast(sd.pop("raw_cue_ids_json", "[]"))
        if read_only_content:
            mark = marks_by_sid.get(sd["id"])
            sd["bookmarked"] = int(mark["bookmarked"]) if mark else 0
            sd["note"] = mark["note"] if mark else ""
        toks = tokens_by_sentence.get(sd["id"], [])
        sub_cues = [raw_cues_by_id[cid] for cid in sd["raw_cue_ids"] if cid in raw_cues_by_id]
        sd["tokens"] = fill_estimated_token_timings(sd["start_ms"], sd["end_ms"], toks, sub_cues=sub_cues)
        sentence_list.append(sd)

    rebalance_sentence_dicts(sentence_list)

    vid_dict = dict(video)
    if read_only_content:
        vid_dict["last_position_ms"] = int(uls["last_position_ms"]) if uls else 0
        vid_dict["playback_rate"] = float(uls["playback_rate"]) if uls else 1.0
        vid_dict["subtitle_offset_ms"] = int(uls["subtitle_offset_ms"]) if uls else 0
        vid_dict["lead_ms"] = int(uls["lead_ms"]) if uls else 0
        vid_dict["lag_ms"] = int(uls["lag_ms"]) if uls else 0
    vid_dict["in_shelf"] = bool(uls["in_shelf"]) if uls else False
    vid_dict["read_only_content"] = read_only_content
    try:
        vid_dict["caption_diagnostics"] = json.loads(vid_dict.pop("caption_diagnostics_json", "{}") or "{}")
    except Exception:
        vid_dict["caption_diagnostics"] = {}
    if study:
        # A spoken explanation in a different language is not a parallel translation row.
        sentence_list = reading_rows(sentence_list, vid_dict["language_code"], spoken_track=(
            vid_dict.get("source_platform") == "bilibili" and vid_dict.get("word_timing_source") == "asr"
        ))
    return {"video": vid_dict, "sentences": sentence_list}


@router.get("/{video_id}")
def get_video(video_id: int, tasks: BackgroundTasks, study: bool = False):
    uid = user_id()
    payload = _load_video_payload(video_id, study=study)
    if study:
        vid = payload["video"]
        tasks.add_task(
            _record_video_watch_bg,
            uid,
            video_id,
            str(vid.get("title") or ""),
            str(vid.get("language_code") or "ru"),
            int(vid.get("last_position_ms") or 0),
        )
    # Bypass FastAPI's recursive jsonable_encoder() which burns 1-4s CPU on long lessons with 20k+ tokens.
    return Response(
        content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        media_type="application/json",
    )


@router.patch("/{video_id}")
def update_video(video_id: int, payload: VideoUpdate):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _load_video_payload(video_id)["video"]
    uid = user_id()
    now = utc_now()
    with get_conn() as conn:
        existing_video, is_owner, is_catalog = fetch_accessible_video(conn, video_id)
        if not existing_video:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")

        if (not is_owner) and is_catalog:
            forbidden = set(updates.keys()) - _USER_STATE_FIELDS
            if forbidden:
                raise HTTPException(status_code=403, detail="精选课程内容仅管理员可编辑")
            existing_state = conn.execute(
                "SELECT * FROM main.user_lesson_state WHERE user_id = ? AND video_id = ?",
                (uid, video_id),
            ).fetchone()
            state = {
                "last_position_ms": int(existing_state["last_position_ms"]) if existing_state else 0,
                "playback_rate": float(existing_state["playback_rate"]) if existing_state else 1.0,
                "subtitle_offset_ms": int(existing_state["subtitle_offset_ms"]) if existing_state else 0,
                "lead_ms": int(existing_state["lead_ms"]) if existing_state else 0,
                "lag_ms": int(existing_state["lag_ms"]) if existing_state else 0,
                "in_shelf": int(existing_state["in_shelf"]) if existing_state else 0,
            }
            for k, v in updates.items():
                if k == "in_shelf":
                    state[k] = 1 if v else 0
                elif v is not None:
                    state[k] = v
            conn.execute(
                """
                INSERT INTO main.user_lesson_state (
                    user_id, video_id, last_position_ms, playback_rate, subtitle_offset_ms,
                    lead_ms, lag_ms, in_shelf, last_opened_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, video_id) DO UPDATE SET
                    last_position_ms = excluded.last_position_ms,
                    playback_rate = excluded.playback_rate,
                    subtitle_offset_ms = excluded.subtitle_offset_ms,
                    lead_ms = excluded.lead_ms,
                    lag_ms = excluded.lag_ms,
                    in_shelf = excluded.in_shelf,
                    last_opened_at = excluded.last_opened_at,
                    updated_at = excluded.updated_at
                """,
                (
                    uid,
                    video_id,
                    state["last_position_ms"],
                    state["playback_rate"],
                    state["subtitle_offset_ms"],
                    state["lead_ms"],
                    state["lag_ms"],
                    state["in_shelf"],
                    now,
                    now,
                ),
            )
            if "last_position_ms" in updates:
                record_study_activity(
                    conn,
                    activity_type="video_watch",
                    video_id=video_id,
                    video_title=str(existing_video["title"] or ""),
                    language_code=str(existing_video["language_code"] or "ru"),
                    last_position_ms=int(state["last_position_ms"] or 0),
                )
            result = dict(existing_video)
            result.update(
                {
                    "last_position_ms": state["last_position_ms"],
                    "playback_rate": state["playback_rate"],
                    "subtitle_offset_ms": state["subtitle_offset_ms"],
                    "lead_ms": state["lead_ms"],
                    "lag_ms": state["lag_ms"],
                    "in_shelf": bool(state["in_shelf"]),
                    "read_only_content": True,
                }
            )
            return result

        in_shelf_val = updates.pop("in_shelf", None)
        if in_shelf_val is not None:
            conn.execute(
                """
                INSERT INTO main.user_lesson_state (user_id, video_id, in_shelf, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, video_id) DO UPDATE SET
                    in_shelf = excluded.in_shelf,
                    updated_at = excluded.updated_at
                """,
                (uid, video_id, 1 if in_shelf_val else 0, now),
            )

        if updates:
            updates["updated_at"] = now
            if "language_code" in updates and "title" not in updates:
                prev = conn.execute(
                    "SELECT title, youtube_id, (SELECT COUNT(*) FROM sentences WHERE video_id = videos.id) AS sc FROM videos WHERE id = ?",
                    (video_id,),
                ).fetchone()
                if prev and prev["sc"] == 0 and f"({prev['youtube_id']})" in (prev["title"] or ""):
                    adapter = get_adapter(updates["language_code"])
                    updates["title"] = f"YouTube {adapter.display_name}学习单元 ({prev['youtube_id']})"
            cols = ", ".join(f"{k} = ?" for k in updates)
            vals = list(updates.values()) + [video_id]
            cur = conn.execute(f"UPDATE main.videos SET {cols} WHERE user_id=current_user_id() AND id = ?", vals)
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="视频学习单元不存在")
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if "last_position_ms" in updates and row:
            record_study_activity(
                conn,
                activity_type="video_watch",
                video_id=video_id,
                video_title=str(row["title"] or ""),
                language_code=str(row["language_code"] or "ru"),
                last_position_ms=int(row["last_position_ms"] or 0),
            )
        uls = conn.execute(
            "SELECT in_shelf FROM main.user_lesson_state WHERE user_id = ? AND video_id = ?",
            (uid, video_id),
        ).fetchone()
    res = dict(row)
    res["in_shelf"] = bool(uls["in_shelf"]) if uls else False
    res["read_only_content"] = False
    return res


@router.delete("/{video_id}")
def delete_video(video_id: int):
    deleted_video: dict | None = None
    remaining_same_source = 0
    with get_conn() as conn:
        row, is_owner, is_catalog = fetch_accessible_video(conn, video_id)
        if not row:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        if (not is_owner) and is_catalog:
            raise HTTPException(status_code=403, detail="精选课程不可删除")
        deleted_video = dict(row)
        if row["caption_job"]:
            cancel_job(conn, video_id, row["caption_job"])
        cur = conn.execute("DELETE FROM main.videos WHERE user_id=current_user_id() AND id = ?", (video_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
    if deleted_video is not None:
        try:
            with get_conn(system=True) as sys_conn:
                platform = (deleted_video.get("source_platform") or "youtube").strip().lower()
                sid = (deleted_video.get("source_id") or deleted_video.get("youtube_id") or "").strip()
                if sid:
                    cnt_row = sys_conn.execute(
                        "SELECT COUNT(*) AS cnt FROM main.videos WHERE LOWER(COALESCE(source_platform, 'youtube')) = ? AND COALESCE(NULLIF(source_id, ''), youtube_id) = ?",
                        (platform, sid),
                    ).fetchone()
                    remaining_same_source = int(cnt_row["cnt"]) if cnt_row else 0
            from app.routers.catalog import cleanup_video_media_cache

            cleanup_video_media_cache(deleted_video, remove_shared_source=(remaining_same_source == 0))
            local_keys = [
                (deleted_video.get(col) or "").strip()
                for col in ("media_video_key", "media_audio_key")
                if (deleted_video.get(col) or "").strip().startswith(f"local/{video_id}/")
            ]
            if local_keys:
                from app.services.object_storage import get_storage
                storage = get_storage()
                for k in local_keys:
                    storage.delete_object(k)
        except Exception:
            pass
    return {"deleted": True, "video_id": video_id}


_LOCAL_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
_LOCAL_AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus"}


@router.post("/{video_id}/local-media")
def save_local_media(video_id: int, file: UploadFile = File(...)):
    if not local_mode():
        raise HTTPException(status_code=403, detail="仅本地单机模式支持持久化本地音视频")
    suffix = Path(file.filename or "media.mp4").suffix.lower()
    if suffix in _LOCAL_VIDEO_EXTS:
        kind = "video"
    elif suffix in _LOCAL_AUDIO_EXTS:
        kind = "audio"
    else:
        raise HTTPException(status_code=400, detail=f"不支持的本地音视频格式：{suffix or '未知'}")

    with get_conn() as conn:
        row, is_owner, _ = fetch_accessible_video(conn, video_id)
        if not row:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        if not is_owner:
            raise HTTPException(status_code=403, detail="仅课程所有者可绑定本地音视频")
        old_video_key = (row["media_video_key"] or "").strip()
        old_audio_key = (row["media_audio_key"] or "").strip()

    from tempfile import NamedTemporaryFile
    from app.services.object_storage import get_storage

    storage = get_storage()
    target_key = f"local/{video_id}/{kind}{suffix}"
    content_type = file.content_type or ("video/mp4" if kind == "video" else "audio/mpeg")
    written = 0
    tmp_path: Path | None = None
    try:
        with NamedTemporaryFile(delete=False) as tmp:
            tmp_path = Path(tmp.name)
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)
                written += len(chunk)
        if written == 0:
            raise HTTPException(status_code=400, detail="上传的音视频文件为空")
        info = storage.put_file(target_key, tmp_path, content_type=content_type)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    new_video_key = target_key if kind == "video" else ("" if old_video_key.startswith(f"local/{video_id}/") else old_video_key)
    new_audio_key = target_key if kind == "audio" else ("" if old_audio_key.startswith(f"local/{video_id}/") else old_audio_key)
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """UPDATE main.videos
               SET media_video_key = ?, media_audio_key = ?, updated_at = ?
               WHERE user_id = current_user_id() AND id = ?""",
            (new_video_key, new_audio_key, now, video_id),
        )
    for stale_key in (old_video_key, old_audio_key):
        if stale_key and stale_key != target_key and stale_key.startswith(f"local/{video_id}/"):
            try:
                storage.delete_object(stale_key)
            except Exception:
                pass
    from app.services.telemetry import record_video_import

    record_video_import("local")
    return {
        "saved": True,
        "mode": kind,
        "media_video_key": new_video_key,
        "media_audio_key": new_audio_key,
        "size_bytes": info["size"],
    }


@router.delete("/{video_id}/local-media")
def clear_local_media(video_id: int):
    if not local_mode():
        raise HTTPException(status_code=403, detail="仅本地单机模式支持管理本地音视频")
    with get_conn() as conn:
        row, is_owner, _ = fetch_accessible_video(conn, video_id)
        if not row:
            raise HTTPException(status_code=404, detail="视频学习单元不存在")
        if not is_owner:
            raise HTTPException(status_code=403, detail="仅课程所有者可移除本地音视频")
        old_video_key = (row["media_video_key"] or "").strip()
        old_audio_key = (row["media_audio_key"] or "").strip()
        next_video_key = "" if old_video_key.startswith(f"local/{video_id}/") else old_video_key
        next_audio_key = "" if old_audio_key.startswith(f"local/{video_id}/") else old_audio_key
        conn.execute(
            """UPDATE main.videos
               SET media_video_key = ?, media_audio_key = ?, updated_at = ?
               WHERE user_id = current_user_id() AND id = ?""",
            (next_video_key, next_audio_key, utc_now(), video_id),
        )
    from app.services.object_storage import get_storage
    storage = get_storage()
    for stale_key in (old_video_key, old_audio_key):
        if stale_key and stale_key.startswith(f"local/{video_id}/"):
            try:
                storage.delete_object(stale_key)
            except Exception:
                pass
    return {
        "cleared": True,
        "media_video_key": next_video_key,
        "media_audio_key": next_audio_key,
    }

@router.post("/{video_id}/captions/transcribe-cloud")
def transcribe_cloud(video_id: int, file: UploadFile = File(...), provider_id: int | None = None):
    from app.services.cloud_asr import MAX_BYTES, transcribe

    if file.size and file.size > MAX_BYTES:
        raise HTTPException(413, "请上传 24 MB 以内的媒体")
    job = uuid4().hex
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        if row["caption_job"] or row["caption_state"] in ("fetching", "checking"):
            raise HTTPException(409, "当前课程已有字幕任务")
        conn.execute("""UPDATE main.videos SET caption_job=?,caption_state='fetching',pipeline_stage='TRANSCRIBING',
                     caption_heartbeat_at=? WHERE user_id=current_user_id() AND id=?""", (job, utc_now(), video_id))
    finished = False
    try:
        bundle = transcribe({**dict(row), "caption_job": job}, file.file, provider_id)
        result = ingest_sentences_for_video(video_id, "", track_lang=bundle.course_lang, bundle=bundle)
        if not result:
            raise HTTPException(409, "课程已更改或转写已取消")
        finished = True
        return result
    finally:
        with get_conn() as conn:
            conn.execute("""UPDATE main.videos SET caption_job='',caption_state=?,pipeline_stage=?,
                         pipeline_progress=?,caption_heartbeat_at=? WHERE user_id=current_user_id() AND id=? AND caption_job=?""",
                         ("ready" if finished else row["caption_state"], "completed" if finished else row["pipeline_stage"],
                          100 if finished else row["pipeline_progress"], row["caption_heartbeat_at"], video_id, job))
