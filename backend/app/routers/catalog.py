from __future__ import annotations

from contextvars import copy_context
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterator, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse, StreamingResponse

from app.db import get_conn, get_db_path, utc_now
from app.routers import auth
from app.schemas import (
    CatalogPublishRequest,
    CatalogShelfToggleRequest,
    CatalogTopicCreate,
    CatalogTopicUpdate,
    CatalogUnpublishRequest,
)
from app.tenancy import fetch_accessible_video, local_mode, user_id
from app.services.media_sources.bilibili_provider import BilibiliProvider, ProgressiveMP4

router = APIRouter(prefix="/api", tags=["catalog"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_BITRATE_RE = re.compile(r"^\d{2,4}k$")
_CACHE_LOCK_GUARD = threading.Lock()
_CACHE_KEY_LOCKS: dict[str, threading.Lock] = {}

_MIME_BY_SUFFIX = {
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

_DOWNLOADABLE_PLATFORMS = {"youtube", "bilibili", "podcast", "generic", "direct"}
_STREAM_CHUNK_BYTES = 64 * 1024


def _get_cache_lock(lock_key: str) -> threading.Lock:
    with _CACHE_LOCK_GUARD:
        lock = _CACHE_KEY_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.Lock()
            _CACHE_KEY_LOCKS[lock_key] = lock
        return lock


def _media_cache_dir() -> Path:
    cache_dir = get_db_path().parent / "media_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir


def _media_cache_max_bytes() -> int:
    raw = os.getenv("SLUSHAY_MEDIA_CACHE_MAX_MB", "512").strip()
    try:
        mb = max(32, int(raw))
    except ValueError:
        mb = 512
    return mb * 1024 * 1024


def _evict_media_cache(cache_dir: Path, keep_path: Path | None = None) -> None:
    max_bytes = _media_cache_max_bytes()
    entries: list[tuple[float, int, Path]] = []
    total = 0
    for item in cache_dir.iterdir():
        if not item.is_file() or item.name.endswith(".part"):
            continue
        try:
            st = item.stat()
        except OSError:
            continue
        entries.append((st.st_mtime, st.st_size, item))
        total += st.st_size
    if total <= max_bytes:
        return
    entries.sort(key=lambda row: row[0])
    keep_resolved = keep_path.resolve() if keep_path else None
    for _, size, item in entries:
        if total <= max_bytes:
            break
        if keep_resolved and item.resolve() == keep_resolved:
            continue
        try:
            item.unlink(missing_ok=True)
            total -= size
        except OSError:
            continue


def _guess_mime(path: Path, mode: str) -> str:
    suffix = path.suffix.lower()
    if suffix in _MIME_BY_SUFFIX:
        return _MIME_BY_SUFFIX[suffix]
    guessed = mimetypes.guess_type(path.name)[0]
    if guessed:
        return guessed
    if mode == "audio":
        return "audio/mp4"
    if mode == "video":
        return "video/mp4"
    if mode == "cover":
        return "image/jpeg"
    return "application/octet-stream"


def _iter_file_range(path: Path, start: int, end: int) -> Iterator[bytes]:
    remaining = max(0, end - start + 1)
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(_STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _serve_range_file(path: Path, request: Request, mode: str, stream: ProgressiveMP4 | None = None) -> Response:
    if not path.is_file():
        raise HTTPException(404, "媒体文件不存在")
    file_size = stream.total if stream else path.stat().st_size
    media_type = "video/mp4" if stream else _guess_mime(path, mode)
    generation = stream.generation if stream else 0

    def chunks(start: int, end: int):
        return stream.read(start, end, generation) if stream else _iter_file_range(path, start, end)

    range_header = (request.headers.get("range") or "").strip()

    if not range_header:
        if file_size == 0:
            return Response(
                content=b"",
                status_code=200,
                media_type=media_type,
                headers={"Accept-Ranges": "bytes", "Content-Length": "0"},
            )
        return StreamingResponse(
            chunks(0, file_size - 1),
            status_code=200,
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
            },
        )

    match = _RANGE_RE.match(range_header)
    if not match:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    start_str, end_str = match.group(1), match.group(2)
    if not start_str and not end_str:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )
    if file_size == 0:
        return Response(
            status_code=416,
            headers={"Content-Range": "bytes */0", "Accept-Ranges": "bytes"},
        )

    if not start_str:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
            )
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_str)
        end = min(int(end_str), file_size - 1) if end_str else file_size - 1

    if start < 0 or start >= file_size or end < start:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    length = end - start + 1
    return StreamingResponse(
        chunks(start, end),
        status_code=206,
        media_type=media_type,
        headers={
            "Accept-Ranges": "bytes",
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(length),
        },
    )


def _local_media_url(video_id: int, mode: str, *, include_redirect: bool = False) -> tuple[str, int]:
    base = f"/api/videos/{video_id}/media?mode={mode}"
    if include_redirect:
        base += "&resolve=redirect"
    if local_mode():
        return base, 0
    ttl = 7200
    token = auth.issue_media_token(user_id(), video_id, mode, ttl_sec=ttl)
    return f"{base}&mt={token}", ttl


def _resolve_cover_url(video_id: int, cover_key: str, thumbnail_url: str) -> str:
    key = (cover_key or "").strip()
    if key:
        try:
            from app.services.object_storage import get_storage

            storage = get_storage()
            presigned = storage.presign_get(key)
            if presigned:
                return presigned
            if storage.resolve_local_path(key):
                url, _ = _local_media_url(video_id, "cover")
                return url
        except Exception:
            pass
    return thumbnail_url or ""


def _topic_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["is_active"] = bool(d.get("is_active", 1))
    d["lesson_count"] = int(d.get("lesson_count", 0))
    return d


@router.get("/catalog/topics")
def list_catalog_topics(language_code: str = "all", include_inactive: bool = False):
    lang = (language_code or "all").strip().lower()
    if lang not in ("all", "ru", "es", "en"):
        raise HTTPException(400, "不支持的语言筛选")
    active_clause = "" if include_inactive else "AND t.is_active = 1"
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT t.id, t.language_code, t.slug, t.name, t.description, t.icon, t.accent_color,
                   t.sort_order, t.is_active,
                   (SELECT COUNT(*) FROM main.videos v
                    WHERE v.visibility = 'catalog'
                      AND v.language_code = t.language_code
                      AND v.topic_slug = t.slug) AS lesson_count
            FROM main.catalog_topics t
            WHERE (? = 'all' OR t.language_code = ?)
            {active_clause}
            ORDER BY t.language_code ASC, t.sort_order ASC, t.id ASC
            """,
            (lang, lang),
        ).fetchall()
    return [_topic_dict(r) for r in rows]


@router.get("/catalog/lessons")
def list_catalog_lessons(
    language_code: str | None = None,
    topic: str | None = None,
    level: str | None = None,
    q: str | None = None,
    in_shelf: bool | None = None,
):
    uid = user_id()
    clauses = ["v.visibility = 'catalog'"]
    params: list[Any] = [uid]

    lang = (language_code or "").strip().lower()
    if lang and lang != "all":
        clauses.append("v.language_code = ?")
        params.append(lang)
    if topic and topic.strip() and topic.strip().lower() != "all":
        clauses.append("v.topic_slug = ?")
        params.append(topic.strip())
    if level and level.strip() and level.strip().lower() != "all":
        clauses.append("UPPER(v.cefr_level) = ?")
        params.append(level.strip().upper())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(v.title LIKE ? OR v.channel LIKE ? OR v.topic_slug LIKE ?)")
        params.extend([like, like, like])
    if in_shelf is True:
        clauses.append("COALESCE(uls.in_shelf, 0) = 1")
    elif in_shelf is False:
        clauses.append("COALESCE(uls.in_shelf, 0) = 0")

    sql = f"""
        SELECT v.id, v.user_id, v.title, v.channel, v.language_code,
               v.source_platform, v.source_id, v.visibility,
               v.topic_slug, v.cefr_level, v.catalog_order, v.published_at,
               v.duration_ms, v.thumbnail_url, v.cover_key,
               v.media_audio_key, v.media_video_key,
               v.last_position_ms AS owner_last_position_ms,
               v.playback_rate AS owner_playback_rate,
               v.subtitle_offset_ms AS owner_subtitle_offset_ms,
               uls.last_position_ms AS uls_last_position_ms,
               uls.playback_rate AS uls_playback_rate,
               uls.subtitle_offset_ms AS uls_subtitle_offset_ms,
               COALESCE(uls.in_shelf, 0) AS uls_in_shelf,
               (SELECT COUNT(*) FROM main.sentences s WHERE s.video_id = v.id) AS sentence_count,
               (SELECT COUNT(*) FROM main.sentences s WHERE s.video_id = v.id
                AND COALESCE(s.text_zh, '') != ''
                AND (v.language_code = 'en' OR COALESCE(s.text_en, '') != '')) AS translated_count
        FROM main.videos v
        LEFT JOIN main.user_lesson_state uls ON uls.video_id = v.id AND uls.user_id = ?
        WHERE {' AND '.join(clauses)}
        ORDER BY v.catalog_order ASC, v.published_at DESC, v.id DESC
    """

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    lessons: list[dict[str, Any]] = []
    for r in rows:
        is_owner = int(r["user_id"]) == uid
        last_pos = r["uls_last_position_ms"]
        if last_pos is None:
            last_pos = r["owner_last_position_ms"] if is_owner else 0
        rate = r["uls_playback_rate"]
        if rate is None:
            rate = r["owner_playback_rate"] if is_owner else 1.0
        offset = r["uls_subtitle_offset_ms"]
        if offset is None:
            offset = r["owner_subtitle_offset_ms"] if is_owner else 0
        lessons.append(
            {
                "id": r["id"],
                "title": r["title"],
                "channel": r["channel"] or "",
                "language_code": r["language_code"],
                "source_platform": r["source_platform"] or "youtube",
                "source_id": r["source_id"] or "",
                "visibility": r["visibility"],
                "topic_slug": r["topic_slug"] or "",
                "cefr_level": r["cefr_level"] or "",
                "catalog_order": int(r["catalog_order"] or 0),
                "published_at": r["published_at"] or "",
                "duration_ms": int(r["duration_ms"] or 0),
                "thumbnail_url": r["thumbnail_url"] or "",
                "cover_url": _resolve_cover_url(r["id"], r["cover_key"] or "", r["thumbnail_url"] or ""),
                "sentence_count": int(r["sentence_count"] or 0),
                "translated_count": int(r["translated_count"] or 0),
                "media_audio_available": bool((r["media_audio_key"] or "").strip()),
                "media_video_available": bool((r["media_video_key"] or "").strip()),
                "last_position_ms": int(last_pos or 0),
                "playback_rate": float(rate if rate is not None else 1.0),
                "subtitle_offset_ms": int(offset or 0),
                "in_shelf": bool(r["uls_in_shelf"]),
            }
        )
    return lessons


@router.post("/catalog/lessons/{video_id}/shelf")
def toggle_catalog_shelf(video_id: int, payload: CatalogShelfToggleRequest):
    uid = user_id()
    now = utc_now()
    with get_conn() as conn:
        row, _, is_catalog = fetch_accessible_video(conn, video_id)
        if not row or not is_catalog:
            raise HTTPException(404, "精选课程不存在")
        in_shelf_int = 1 if payload.in_shelf else 0
        conn.execute(
            """
            INSERT INTO main.user_lesson_state (user_id, video_id, in_shelf, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, video_id) DO UPDATE SET
                in_shelf = excluded.in_shelf,
                updated_at = excluded.updated_at
            """,
            (uid, video_id, in_shelf_int, now),
        )
    return {"video_id": video_id, "in_shelf": bool(payload.in_shelf)}


def _media_cache_key(video: dict[str, Any]) -> str:
    platform = (video.get("source_platform") or "youtube").strip().lower()
    sid = (video.get("source_id") or video.get("youtube_id") or str(video.get("id") or "")).strip()
    digest = hashlib.sha1(f"{platform}:{sid}".encode("utf-8")).hexdigest()[:16]
    return f"m_{digest}"


def _find_cached_media(cache_dir: Path, video: dict[str, Any], mode: str) -> Path | None:
    prefix = f"{_media_cache_key(video)}_{mode}."
    for item in cache_dir.iterdir():
        if item.is_file() and item.name.startswith(prefix) and not item.name.endswith(".part"):
            return item
    return None


def cleanup_video_media_cache(video: dict[str, Any], *, remove_shared_source: bool = True) -> int:
    """Remove stale media cache files for a deleted lesson (both legacy v{id}_* and source-keyed files)."""
    cache_dir = _media_cache_dir()
    prefixes = [f"v{int(video['id'])}_"]
    if remove_shared_source:
        prefixes.append(f"{_media_cache_key(video)}_")
    removed = 0
    for item in cache_dir.iterdir():
        if not item.is_file():
            continue
        if any(item.name.startswith(p) for p in prefixes):
            try:
                item.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
    return removed


_NON_RETRYABLE_MEDIA_ERROR_MARKERS = (
    "人机验证",
    "not a bot",
    "需要登录",
    "年龄验证",
    "私有视频",
    "地区访问限制",
    "频道会员专享",
    "不可用、已删除或已下架",
    "暂时限流",
    "直播尚未开始",
    "正在直播",
    "直播流",
)


_RAW_MEDIA_CLI_MARKERS = (
    "error:",
    "--list-formats",
    "requested format",
    "yt-dlp",
    "traceback (most recent call last)",
)


def _is_fatal_media_fetch_error(detail: str) -> bool:
    low = (detail or "").lower()
    return any(marker in low for marker in _NON_RETRYABLE_MEDIA_ERROR_MARKERS)


def _friendly_downgrade_reason(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return "当前课程暂无可用视频画面流，已自动切换为省流音频模式"
    low = cleaned.lower()
    if "ffmpeg" not in low and any(marker in low for marker in _RAW_MEDIA_CLI_MARKERS):
        return "当前视频画面流暂不可用，已自动切换为省流音频模式"
    return cleaned


def _ensure_cached_personal_media_result(video: dict[str, Any], mode: str, stream: ProgressiveMP4 | None = None) -> tuple[Path | None, str]:
    if mode not in ("audio", "video"):
        return None, ""
    cache_dir = _media_cache_dir()
    existing = _find_cached_media(cache_dir, video, mode)
    if existing and existing.is_file():
        try:
            existing.touch(exist_ok=True)
        except OSError:
            pass
        return existing, ""

    # Check source_meta_json for a safe local file inside the data directory
    try:
        meta = json.loads(video.get("source_meta_json") or "{}")
    except Exception:
        meta = {}
    if isinstance(meta, dict):
        meta_key = "local_audio_path" if mode == "audio" else "local_video_path"
        raw_local = meta.get(meta_key) or meta.get("local_media_path") or ""
        if raw_local:
            data_root = get_db_path().parent.resolve()
            candidate = Path(raw_local).resolve()
            if candidate.is_relative_to(data_root) and candidate.is_file():
                return candidate, ""

    platform = (video.get("source_platform") or "youtube").strip().lower()
    if platform not in _DOWNLOADABLE_PLATFORMS:
        return None, ""

    url = (video.get("url") or "").strip()
    if not url:
        return None, ""

    cache_key = _media_cache_key(video)
    lock = _get_cache_lock(f"{cache_key}:{mode}")
    with lock:
        existing = _find_cached_media(cache_dir, video, mode)
        if existing and existing.is_file():
            try:
                existing.touch(exist_ok=True)
            except OSError:
                pass
            return existing, ""
        try:
            from app.services.media_sources.base import MediaSourceRef
            from app.services.media_sources.registry import get_provider
        except ImportError:
            return None, ""

        provider = get_provider(platform)
        if stream and isinstance(provider, BilibiliProvider):
            provider.progressive = stream
        ref = MediaSourceRef(
            platform=platform,
            source_id=video.get("source_id") or video.get("youtube_id") or str(video["id"]),
            canonical_url=url,
            title_hint=video.get("title") or "",
            thumbnail_url=video.get("thumbnail_url") or "",
            meta=meta if isinstance(meta, dict) else {},
        )
        proxy = ""
        if platform == "youtube":
            try:
                from app.services.youtube import get_effective_youtube_proxy

                proxy = get_effective_youtube_proxy()
            except Exception:
                proxy = ""
        job_id = f"cache_{video['id']}_{mode}"
        downloaded_meta = None
        try:
            if mode == "audio":
                downloaded, downloaded_meta = provider.download_audio(ref, cache_dir, job_id, proxy=proxy)
            else:
                downloaded, downloaded_meta = provider.download_video(ref, cache_dir, job_id, max_height=720, proxy=proxy)
        except Exception as exc:
            return None, str(exc).strip()
        if not downloaded or not downloaded.is_file():
            return None, ""
        if downloaded_meta is not None:
            meta_title = str(getattr(downloaded_meta, "title", "") or "").strip()
            meta_channel = str(getattr(downloaded_meta, "channel", "") or "").strip()
            meta_thumb = str(getattr(downloaded_meta, "thumbnail_url", "") or "").strip()
            meta_dur = int(getattr(downloaded_meta, "duration_ms", 0) or 0)
            cur_title = str(video.get("title") or "")
            sid = str(video.get("source_id") or video.get("youtube_id") or "")
            is_placeholder_title = not cur_title or (bool(sid) and f"({sid})" in cur_title)
            if (is_placeholder_title and meta_title) or (not video.get("channel") and meta_channel) or (not video.get("thumbnail_url") and meta_thumb) or (int(video.get("duration_ms") or 0) <= 0 and meta_dur > 0):
                try:
                    with get_conn(system=True) as conn:
                        conn.execute(
                            """
                            UPDATE main.videos
                            SET title = CASE WHEN ? THEN ? ELSE title END,
                                channel = COALESCE(NULLIF(channel, ''), ?),
                                thumbnail_url = COALESCE(NULLIF(thumbnail_url, ''), ?),
                                duration_ms = CASE WHEN COALESCE(duration_ms, 0) <= 0 AND ? > 0 THEN ? ELSE duration_ms END,
                                updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                1 if (is_placeholder_title and meta_title) else 0,
                                meta_title[:200],
                                meta_channel[:120],
                                meta_thumb,
                                meta_dur,
                                meta_dur,
                                utc_now(),
                                int(video["id"]),
                            ),
                        )
                except Exception:
                    pass
        suffix = downloaded.suffix.lower() or (".m4a" if mode == "audio" else ".mp4")
        target = cache_dir / f"{cache_key}_{mode}{suffix}"
        if downloaded.resolve() != target.resolve():
            if stream:
                with stream.changed:
                    shutil.move(str(downloaded), str(target))
                    stream.path = target
            else:
                shutil.move(str(downloaded), str(target))
        _evict_media_cache(cache_dir, keep_path=target)
        return target, ""


def _ensure_cached_personal_media(video: dict[str, Any], mode: str) -> Path | None:
    path, _ = _ensure_cached_personal_media_result(video, mode)
    return path


_IN_FLIGHT: dict[tuple[Path, str], ProgressiveMP4] = {}


def _progressive_video(video: dict[str, Any]) -> ProgressiveMP4:
    key = (_media_cache_dir(), _media_cache_key(video))
    with _CACHE_LOCK_GUARD:
        if key in _IN_FLIGHT:
            return _IN_FLIGHT[key]
        stream = _IN_FLIGHT[key] = ProgressiveMP4()

    def download():
        try:
            stream.finish(*_ensure_cached_personal_media_result(video, "video", stream))
        except Exception:
            stream.finish(None, "视频缓存失败")
        finally:
            with _CACHE_LOCK_GUARD:
                _IN_FLIGHT.pop(key, None)

    threading.Thread(target=copy_context().run, args=(download,), daemon=True, name="bili-cache").start()
    return stream


@router.get("/videos/{video_id}/media")
def get_video_media(
    video_id: int,
    request: Request,
    mode: Literal["audio", "video", "cover"] = "audio",
    resolve: Literal["json", "redirect"] = "redirect",
):
    with get_conn() as conn:
        row, _, _ = fetch_accessible_video(conn, video_id)
        if not row:
            raise HTTPException(404, "课程不存在")
        video = dict(row)

    key_col = {
        "audio": "media_audio_key",
        "video": "media_video_key",
        "cover": "cover_key",
    }[mode]
    storage_key = (video.get(key_col) or "").strip()

    if storage_key:
        from app.services.object_storage import get_presign_ttl_sec, get_storage

        storage = get_storage()
        try:
            presigned = storage.presign_get(storage_key)
        except ValueError as exc:
            raise HTTPException(400, "非法媒体路径") from exc
        if presigned:
            if resolve == "json":
                return {
                    "url": presigned,
                    "expires_in": get_presign_ttl_sec(),
                    "mode": mode,
                    "source": "s3",
                }
            return RedirectResponse(url=presigned, status_code=302)

        try:
            local_path = storage.resolve_local_path(storage_key)
        except ValueError as exc:
            raise HTTPException(400, "非法媒体路径") from exc
        if not local_path or not local_path.is_file():
            raise HTTPException(404, "媒体文件不存在")
        if resolve == "json" and not request.headers.get("range"):
            local_url, ttl = _local_media_url(video_id, mode, include_redirect=True)
            return {
                "url": local_url,
                "expires_in": ttl,
                "mode": mode,
                "source": "local",
            }
        return _serve_range_file(local_path, request, mode)

    if (mode == "video" and video.get("source_platform") == "bilibili"
            and not _find_cached_media(_media_cache_dir(), video, mode)):
        stream = _progressive_video(video)
        with stream.changed:
            if not stream.changed.wait_for(lambda: stream.done or stream.available, timeout=60):
                raise HTTPException(504, "B 站视频连接超时，请稍后重试或切换音频")
            if not stream.done and stream.path:
                if resolve == "json" and not request.headers.get("range"):
                    url, ttl = _local_media_url(video_id, mode, include_redirect=True)
                    return {"url": url, "expires_in": ttl, "mode": mode, "source": "local"}
                return _serve_range_file(stream.path, request, mode, stream)
            cached_path, fetch_err = stream.path, stream.error
    else:
        cached_path, fetch_err = _ensure_cached_personal_media_result(video, mode)
    effective_mode = mode
    downgraded_reason = ""
    if not (cached_path and cached_path.is_file()) and mode == "video" and not _is_fatal_media_fetch_error(fetch_err):
        # If muxed progressive video stream is unavailable (e.g. audio-only source or format gap), fall back to audio cleanly
        video_err = fetch_err
        cached_path, audio_err = _ensure_cached_personal_media_result(video, "audio")
        if cached_path and cached_path.is_file():
            effective_mode = "audio"
            downgraded_reason = _friendly_downgrade_reason(video_err)
        elif audio_err:
            fetch_err = audio_err
    if cached_path and cached_path.is_file():
        if resolve == "json" and not request.headers.get("range"):
            local_url, ttl = _local_media_url(video_id, effective_mode, include_redirect=True)
            payload: dict[str, Any] = {
                "url": local_url,
                "expires_in": ttl,
                "mode": effective_mode,
                "source": "local",
            }
            if effective_mode != mode:
                payload["downgraded_from"] = mode
                if downgraded_reason:
                    payload["downgrade_reason"] = downgraded_reason
            return payload
        return _serve_range_file(cached_path, request, effective_mode)

    if fetch_err:
        raise HTTPException(502, fetch_err)
    raise HTTPException(404, "该课程暂无可播放的托管媒体文件")


@router.post("/catalog/topics", status_code=201, dependencies=[Depends(auth.admin)])
def create_catalog_topic(payload: CatalogTopicCreate):
    now = utc_now()
    with get_conn() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO main.catalog_topics (
                    language_code, slug, name, description, icon, accent_color,
                    sort_order, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.language_code,
                    payload.slug,
                    payload.name.strip(),
                    payload.description.strip(),
                    payload.icon.strip(),
                    payload.accent_color.strip(),
                    payload.sort_order,
                    1 if payload.is_active else 0,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "该语言下已存在相同 slug 的主题") from exc
        row = conn.execute(
            "SELECT *, 0 AS lesson_count FROM main.catalog_topics WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    return _topic_dict(row)


@router.patch("/catalog/topics/{language_code}/{slug}", dependencies=[Depends(auth.admin)])
def update_catalog_topic(language_code: str, slug: str, payload: CatalogTopicUpdate):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, "无更新字段")
    if "is_active" in updates:
        updates["is_active"] = 1 if updates["is_active"] else 0
    for text_col in ("name", "description", "icon", "accent_color"):
        if text_col in updates and isinstance(updates[text_col], str):
            updates[text_col] = updates[text_col].strip()
    updates["updated_at"] = utc_now()
    cols = ", ".join(f"{k} = ?" for k in updates)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE main.catalog_topics SET {cols} WHERE language_code = ? AND slug = ?",
            [*updates.values(), language_code, slug],
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "主题不存在")
        row = conn.execute(
            """
            SELECT t.*,
                   (SELECT COUNT(*) FROM main.videos v
                    WHERE v.visibility = 'catalog'
                      AND v.language_code = t.language_code
                      AND v.topic_slug = t.slug) AS lesson_count
            FROM main.catalog_topics t
            WHERE t.language_code = ? AND t.slug = ?
            """,
            (language_code, slug),
        ).fetchone()
    return _topic_dict(row)


def _safe_bitrate(raw: str, default: str) -> str:
    val = (raw or "").strip().lower()
    return val if _BITRATE_RE.match(val) else default


def _run_ffmpeg(args: list[str], timeout_sec: int = 600) -> bool:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False
    proc = subprocess.run(
        [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout_sec,
        check=False,
    )
    return proc.returncode == 0


def _resolve_publish_source(video: dict[str, Any], work_dir: Path, payload: CatalogPublishRequest) -> tuple[Path | None, list[str]]:
    warnings: list[str] = []
    # 1. Explicit safe local media path inside data/ directory
    try:
        meta = json.loads(video.get("source_meta_json") or "{}")
    except Exception:
        meta = {}
    if isinstance(meta, dict):
        for key in ("local_media_path", "local_video_path", "local_audio_path"):
            raw_path = (meta.get(key) or "").strip()
            if raw_path:
                data_root = get_db_path().parent.resolve()
                candidate = Path(raw_path).resolve()
                if candidate.is_relative_to(data_root) and candidate.is_file():
                    return candidate, warnings

    # 2. Existing cached media file
    cache_dir = _media_cache_dir()
    for candidate_mode in (("video", "audio") if payload.include_video else ("audio", "video")):
        cached = _find_cached_media(cache_dir, video, candidate_mode)
        if cached and cached.is_file():
            return cached, warnings

    # 3. Skip remote fetch for built-in fixtures or empty/non-http URLs
    if (video.get("channel") or "") == "Слушай Built-in Fixture":
        warnings.append("built-in fixture skipped remote media download")
        return None, warnings

    url = (video.get("url") or "").strip()
    if urlsplit(url).scheme not in ("http", "https"):
        return None, warnings

    platform = (video.get("source_platform") or "youtube").strip().lower()
    try:
        from app.services.media_sources.base import MediaSourceRef
        from app.services.media_sources.registry import get_provider
    except ImportError:
        warnings.append("media_sources unavailable; published metadata only")
        return None, warnings

    try:
        provider = get_provider(platform)
        if stream and isinstance(provider, BilibiliProvider):
            provider.progressive = stream
        ref = MediaSourceRef(
            platform=platform,
            source_id=video.get("source_id") or video.get("youtube_id") or str(video["id"]),
            canonical_url=url,
            title_hint=video.get("title") or "",
            thumbnail_url=video.get("thumbnail_url") or "",
            meta=meta if isinstance(meta, dict) else {},
        )
        job_id = f"publish_{video['id']}"
        if payload.include_video:
            path, _ = provider.download_video(ref, work_dir, job_id, max_height=payload.max_video_height)
        else:
            path, _ = provider.download_audio(ref, work_dir, job_id)
        if path and path.is_file():
            return path, warnings
    except Exception as exc:
        warnings.append(f"source download skipped: {exc}")
    return None, warnings


def _publish_lesson_worker(video_id: int, payload: CatalogPublishRequest) -> dict[str, Any]:
    with get_conn(system=True) as conn:
        row = conn.execute("SELECT * FROM main.videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        video = dict(row)

    lang = video.get("language_code") or "ru"
    audio_key = (video.get("media_audio_key") or "").strip()
    video_key = (video.get("media_video_key") or "").strip()
    cover_key = (video.get("cover_key") or "").strip()
    warnings: list[str] = []

    storage = None
    try:
        from app.services.object_storage import get_storage

        storage = get_storage()
    except Exception as exc:
        warnings.append(f"object_storage unavailable: {exc}")

    if storage is not None:
        with tempfile.TemporaryDirectory(prefix=f"slushay_pub_{video_id}_") as tmp:
            work_dir = Path(tmp)
            src_path, src_warnings = _resolve_publish_source(video, work_dir, payload)
            warnings.extend(src_warnings)
            if src_path and src_path.is_file():
                audio_br = _safe_bitrate(payload.audio_bitrate, "96k")
                video_br = _safe_bitrate(payload.video_bitrate, "800k")
                ffmpeg_available = shutil.which("ffmpeg") is not None

                # Audio track (.m4a)
                out_audio = work_dir / "audio.m4a"
                if ffmpeg_available and _run_ffmpeg(
                    ["-i", str(src_path), "-vn", "-c:a", "aac", "-b:a", audio_br, "-movflags", "+faststart", str(out_audio)]
                ):
                    target_audio_key = f"catalog/{lang}/{video_id}/audio.m4a"
                    storage.put_file(target_audio_key, out_audio, content_type="audio/mp4")
                    audio_key = target_audio_key
                elif src_path.suffix.lower() in (".m4a", ".mp3", ".ogg", ".wav", ".flac", ".aac", ".opus"):
                    ext = src_path.suffix.lower()
                    target_audio_key = f"catalog/{lang}/{video_id}/audio{ext}"
                    storage.put_file(target_audio_key, src_path, content_type=_guess_mime(src_path, "audio"))
                    audio_key = target_audio_key
                else:
                    warnings.append("ffmpeg unavailable or audio transcode failed")

                # Video track (faststart H.264 MP4)
                if payload.include_video:
                    out_video = work_dir / "video.mp4"
                    vf_filter = f"scale=-2:min({int(payload.max_video_height)}\\,ih)"
                    if ffmpeg_available and _run_ffmpeg(
                        [
                            "-i", str(src_path),
                            "-vf", vf_filter,
                            "-c:v", "libx264", "-preset", "fast", "-b:v", video_br,
                            "-c:a", "aac", "-b:a", audio_br,
                            "-movflags", "+faststart",
                            str(out_video),
                        ]
                    ):
                        target_video_key = f"catalog/{lang}/{video_id}/video.mp4"
                        storage.put_file(target_video_key, out_video, content_type="video/mp4")
                        video_key = target_video_key
                    elif src_path.suffix.lower() in (".mp4", ".webm"):
                        ext = src_path.suffix.lower()
                        target_video_key = f"catalog/{lang}/{video_id}/video{ext}"
                        storage.put_file(target_video_key, src_path, content_type=_guess_mime(src_path, "video"))
                        video_key = target_video_key

                # Cover frame (.jpg)
                out_cover = work_dir / "cover.jpg"
                if ffmpeg_available and _run_ffmpeg(
                    ["-i", str(src_path), "-ss", "00:00:01", "-vframes", "1", "-q:v", "3", str(out_cover)]
                ) and out_cover.is_file() and out_cover.stat().st_size > 0:
                    target_cover_key = f"catalog/{lang}/{video_id}/cover.jpg"
                    storage.put_file(target_cover_key, out_cover, content_type="image/jpeg")
                    cover_key = target_cover_key

    now = utc_now()
    with get_conn(system=True) as conn:
        conn.execute(
            """
            UPDATE main.videos
            SET visibility = 'catalog',
                topic_slug = ?,
                cefr_level = ?,
                catalog_order = ?,
                published_at = CASE WHEN COALESCE(published_at, '') = '' THEN ? ELSE published_at END,
                media_audio_key = ?,
                media_video_key = ?,
                cover_key = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.topic_slug,
                payload.cefr_level,
                payload.catalog_order,
                now,
                audio_key,
                video_key,
                cover_key,
                now,
                video_id,
            ),
        )
        updated = conn.execute("SELECT * FROM main.videos WHERE id = ?", (video_id,)).fetchone()

    return {
        "status": "published",
        "video_id": video_id,
        "visibility": updated["visibility"],
        "topic_slug": updated["topic_slug"],
        "cefr_level": updated["cefr_level"],
        "catalog_order": int(updated["catalog_order"]),
        "published_at": updated["published_at"],
        "media_audio_key": updated["media_audio_key"],
        "media_video_key": updated["media_video_key"],
        "cover_key": updated["cover_key"],
        "media_warnings": warnings,
    }


@router.post("/catalog/lessons/{video_id}/publish", dependencies=[Depends(auth.admin)])
def publish_catalog_lesson(video_id: int, payload: CatalogPublishRequest, tasks: BackgroundTasks):
    with get_conn(system=True) as conn:
        video = conn.execute("SELECT id, language_code FROM main.videos WHERE id = ?", (video_id,)).fetchone()
        if not video:
            raise HTTPException(404, "课程不存在")
        lang = video["language_code"] or "ru"
        topic = conn.execute(
            "SELECT 1 FROM main.catalog_topics WHERE language_code = ? AND slug = ?",
            (lang, payload.topic_slug),
        ).fetchone()
        if not topic:
            raise HTTPException(400, f"主题不存在：{payload.topic_slug}")

    if payload.sync:
        return _publish_lesson_worker(video_id, payload)

    now = utc_now()
    with get_conn(system=True) as conn:
        conn.execute(
            """
            UPDATE main.videos
            SET visibility = 'catalog',
                topic_slug = ?,
                cefr_level = ?,
                catalog_order = ?,
                published_at = CASE WHEN COALESCE(published_at, '') = '' THEN ? ELSE published_at END,
                updated_at = ?
            WHERE id = ?
            """,
            (payload.topic_slug, payload.cefr_level, payload.catalog_order, now, now, video_id),
        )
    tasks.add_task(_publish_lesson_worker, video_id, payload)
    return {
        "status": "queued",
        "video_id": video_id,
        "visibility": "catalog",
        "topic_slug": payload.topic_slug,
        "cefr_level": payload.cefr_level,
        "catalog_order": payload.catalog_order,
    }


@router.post("/catalog/lessons/{video_id}/unpublish", dependencies=[Depends(auth.admin)])
def unpublish_catalog_lesson(video_id: int, payload: CatalogUnpublishRequest | None = None):
    body = payload or CatalogUnpublishRequest()
    with get_conn(system=True) as conn:
        row = conn.execute(
            "SELECT id, media_audio_key, media_video_key, cover_key FROM main.videos WHERE id = ?",
            (video_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "课程不存在")
        keys = [k for k in (row["media_audio_key"], row["media_video_key"], row["cover_key"]) if (k or "").strip()]

    deleted_media: list[str] = []
    if body.delete_media and keys:
        try:
            from app.services.object_storage import get_storage

            storage = get_storage()
            for k in keys:
                if storage.delete_object(k):
                    deleted_media.append(k)
        except Exception:
            pass

    now = utc_now()
    with get_conn(system=True) as conn:
        if body.delete_media:
            conn.execute(
                """
                UPDATE main.videos
                SET visibility = 'private',
                    published_at = '',
                    media_audio_key = '',
                    media_video_key = '',
                    cover_key = '',
                    updated_at = ?
                WHERE id = ?
                """,
                (now, video_id),
            )
        else:
            conn.execute(
                """
                UPDATE main.videos
                SET visibility = 'private',
                    published_at = '',
                    updated_at = ?
                WHERE id = ?
                """,
                (now, video_id),
            )

    return {
        "status": "unpublished",
        "video_id": video_id,
        "visibility": "private",
        "deleted_media": deleted_media,
    }
