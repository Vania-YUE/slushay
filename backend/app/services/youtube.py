"""Multi-level YouTube caption & word-timestamp acquisition, 3-stage verification, and trilingual pipeline."""
from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import sqlite3
import statistics
import threading
import time
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import httpx
from requests import Session
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    IpBlocked,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
)

from app.tenancy import as_user, run_owned, user_id, ADMIN_ID
from app.db import get_conn, utc_now
from app.services.study_rows import is_russian_track, missing_count
from app.services import asr, youtube_panel
from app.services.captions import (
    CaptionParseError,
    ParsedCue,
    PreparedSentence,
    TimedWord,
    align_words_to_sentences,
    clean_caption_text,
    deduplicate_rolling_cues,
    is_filler_word,
    norm_match_token,
    parse_captions,
    parse_json3_payload,
    parse_srv3_payload,
    parse_vtt_with_words,
    sanitize_cues,
)
from app.services.segmenter import REAL, SemanticSentenceSegmenter, SentenceIntegrityValidator

_ACTIVE_JOB_CTX: ContextVar[dict[str, Any] | None] = ContextVar("_ACTIVE_JOB_CTX", default=None)
_CANCEL_LOCK = threading.Lock()
_CANCELLED_JOBS: set[str] = set()
# Transient ASR output only. Never insert unverified rows into the study database.
_ASR_PREVIEWS: dict[str, list[dict[str, Any]]] = {}
_ZH_SOURCE_INTERP_RE = re.compile(r"汉英|中译英|汉译俄|中译俄|汉译西|中译西|交传|口译素材|口译练习")


def _preview_cue(job: str, cue, language: str = "") -> None:
    with _CANCEL_LOCK:
        if job in _CANCELLED_JOBS:
            return
        if cue.cue_index == 0:
            _ASR_PREVIEWS[job] = []
        stream = _ASR_PREVIEWS.setdefault(job, [])
        row = {"start_ms": cue.start_ms, "end_ms": cue.end_ms, "text": cue.text}
        if language:
            row["language"] = language
        stream.append(row)
    if cue.cue_index == 0 and language in SUPPORTED_LANGS:
        # One consumer per recognition pass. No network waits in Whisper's callback.
        context = copy_context()
        threading.Thread(
            target=context.run, args=(asyncio.run, _translate_preview(job, stream, language)),
            name="subtitle-preview", daemon=True,
        ).start()


async def _translate_preview(job, stream, language):
    from app.services.translation import (
        _attach_context, _free_with_context, is_builtin_free_translate_enabled, is_valid_free_mt,
    )

    if not is_builtin_free_translate_enabled():
        return
    cursor = 0
    failures = 0
    while failures < 2:
        # Whisper emits a burst of cues for each window. Coalesce adjacent
        # lines for context while keeping the very first request small.
        await asyncio.sleep(.2)
        with _CANCEL_LOCK:
            if _ASR_PREVIEWS.get(job) is not stream:
                return
            if cursor >= len(stream):
                continue
            end = min(len(stream), cursor + (4 if not cursor else 12))
            start = max(0, cursor - 1)
            batch = [{"text_ru": c["text"]} for c in stream[start:end+1]]
        _attach_context(batch)
        targets = batch[cursor-start:end-start]

        async def translate(target, field):
            try:
                lines = await asyncio.wait_for(_free_with_context(targets, language, target), timeout=12)
            except Exception:
                return False  # Final translation can retry failed previews.
            accepted = False
            with _CANCEL_LOCK:
                if _ASR_PREVIEWS.get(job) is not stream:
                    return False
                for pos, text in enumerate(lines, cursor):
                    if is_valid_free_mt(stream[pos]["text"], text, language, target):
                        stream[pos] = {
                            **stream[pos], field: text,
                            "_context": targets[pos - cursor]["context_hash"],
                        }
                        accepted = True
            return accepted

        tasks = [translate("zh-CN", "text_zh")]
        if language != "en":
            tasks.append(translate("en", "text_en"))
        ok = await asyncio.gather(*tasks)
        failures = 0 if any(ok) else failures + 1
        cursor = end


def asr_preview(job: str) -> list[dict[str, Any]]:
    with _CANCEL_LOCK:
        snapshot = list(_ASR_PREVIEWS.get(job, ()))
    return [{k: v for k, v in row.items() if k != "_context"} for row in snapshot]


CONNECT_TIMEOUT_SEC = 8.0
READ_TIMEOUT_SEC = 20.0
CAPTION_BUDGET_SEC = 120.0
STALE_HEARTBEAT_SEC = 150.0
STALE_ASR_HEARTBEAT_SEC = 600.0

YT_URL_PATTERNS = [
    re.compile(r"(?:[?&]v=|/v/|/embed/|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})(?:[?&#/]|$)"),
    re.compile(r"youtube\.com/watch\?(?:[^#]*&)?v=([A-Za-z0-9_-]{11})(?:[?&#]|$)"),
]


class InvalidTrack(ValueError):
    pass


class NoSource(ValueError):
    pass


class CaptionBodyEmpty(ValueError):
    pass


class CaptionFetchError(RuntimeError):
    """Structured error carrying an explicit unified error_code and user-facing Chinese message."""

    def __init__(self, error_code: str, message: str, detail: str = "", detected_language: str = ""):
        super().__init__(message)
        self.error_code = error_code
        self.user_message = message
        self.detail = detail or message
        self.detected_language = detected_language


class JobCancelled(RuntimeError):
    pass


class CaptionTimeout(TimeoutError):
    pass


def is_cancelled(job_id: str | None) -> bool:
    if not job_id:
        return False
    with _CANCEL_LOCK:
        return job_id in _CANCELLED_JOBS


def cancel_job(conn: sqlite3.Connection, video_id: int, job_id: str | None) -> bool:
    if job_id:
        with _CANCEL_LOCK:
            _CANCELLED_JOBS.add(job_id)
            _ASR_PREVIEWS.pop(job_id, None)
    now = utc_now()
    cur = conn.execute(
        """
        UPDATE main.videos
        SET caption_state = CASE WHEN caption_state IN ('fetching', 'checking') THEN 'cancelled' ELSE caption_state END,
            pipeline_stage = CASE WHEN caption_state IN ('fetching', 'checking') THEN 'CANCELLED' ELSE pipeline_stage END,
            caption_job = '',
            caption_message = CASE WHEN caption_state IN ('fetching', 'checking') THEN '已取消字幕获取任务' ELSE caption_message END,
            caption_error_code = CASE WHEN caption_state IN ('fetching', 'checking') THEN 'TASK_INTERRUPTED' ELSE caption_error_code END,
            caption_heartbeat_at = ?,
            updated_at = ?
        WHERE user_id=current_user_id() AND id = ?
        """,
        (now, now, video_id),
    )
    return cur.rowcount > 0


def recover_stale_job(conn: sqlite3.Connection, video_id: int | None = None) -> int:
    """Detect and release zombie fetching/checking jobs whose heartbeat has gone stale."""
    where = """WHERE (caption_state IN ('fetching', 'checking')
                OR (caption_state='ready' AND pipeline_stage IN ('TRANSLATING', 'translating_zh', 'translating_en')))"""
    params: list[Any] = []
    if video_id is not None:
        where += " AND id = ?"
        params.append(video_id)
    rows = conn.execute(
        f"SELECT id, caption_state, caption_job, pipeline_stage, caption_heartbeat_at, updated_at FROM videos {where}",
        params,
    ).fetchall()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    recovered = 0
    for r in rows:
        ts_raw = r["caption_heartbeat_at"] or r["updated_at"] or ""
        if not ts_raw:
            continue
        try:
            last_dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        stage = (r["pipeline_stage"] or "").lower()
        limit = STALE_ASR_HEARTBEAT_SEC if "transcrib" in stage else STALE_HEARTBEAT_SEC
        if r["caption_state"] == "ready":
            # A service restart can strand a saved lesson in the translating state.
            if (now_dt - last_dt).total_seconds() > 300:
                recovered += conn.execute(
                    """UPDATE main.videos SET pipeline_stage='partial', caption_job='', pipeline_progress=100,
                          caption_message='后台翻译已中断，原文和已译内容已保留，可补全缺失翻译。',
                          caption_error_code='TASK_INTERRUPTED', updated_at=?
                       WHERE user_id=current_user_id() AND id=? AND caption_state='ready' AND caption_job=? AND pipeline_stage=?
                       AND caption_heartbeat_at IS ?""",
                    (now_iso, r["id"], r["caption_job"], r["pipeline_stage"], r["caption_heartbeat_at"]),
                ).rowcount
            continue
        if (now_dt - last_dt).total_seconds() > limit:
            if r["caption_job"]:
                with _CANCEL_LOCK:
                    _CANCELLED_JOBS.add(r["caption_job"])
            conn.execute(
                """
                UPDATE main.videos
                SET caption_state = 'failed',
                    pipeline_stage = 'FAILED',
                    caption_job = '',
                    caption_error_code = 'TASK_INTERRUPTED',
                    caption_message = '任务长时间无心跳响应，已自动释放，请点击「重试获取字幕」',
                    caption_heartbeat_at = ?,
                    updated_at = ?
                WHERE user_id=current_user_id() AND id = ? AND caption_state IN ('fetching', 'checking')
                """,
                (now_iso, now_iso, r["id"]),
            )
            recovered += 1
    return recovered


def classify_caption_error(exc: Exception) -> tuple[str, str]:
    """Map any exception to the unified error taxonomy + clear Chinese user message (no secrets/URLs)."""
    if isinstance(exc, CaptionFetchError):
        return exc.error_code, exc.user_message
    if getattr(exc, "status_code", None) == 429 and "额度" in str(getattr(exc, "detail", "")):
        return "TRANSCRIPTION_UNAVAILABLE", "今日云端转写额度不足，请稍后重试或导入字幕。"
    raw = str(exc or "").strip()
    low = raw.lower()
    if isinstance(exc, (JobCancelled, InterruptedError)):
        return "TASK_INTERRUPTED", "已取消字幕获取任务。"
    if isinstance(exc, (CaptionTimeout, TimeoutError, httpx.TimeoutException)) or "timed out" in low or "timeout" in low:
        return "NETWORK_TIMEOUT", "字幕获取已超时，视频和已有学习记录已保留，请点击重试或手动导入字幕。"
    if isinstance(exc, sqlite3.OperationalError) and "locked" in low:
        return "DATABASE_LOCKED", "本地数据库暂时繁忙，请稍后重试。"
    if "socks" in low or "proxy" in low:
        return "PROXY_ERROR", "当前网络代理无法连接字幕服务，请检查代理节点或设置。"
    if "getaddrinfo" in low or "name or service not known" in low or "dns" in low:
        return "DNS_ERROR", "域名解析失败，请检查网络连接或代理 DNS 设置。"
    if "ssl" in low or "certificate" in low or "tls" in low:
        return "TLS_ERROR", "安全连接（TLS）校验失败，请检查系统时间或网络环境。"
    if getattr(exc, "error_code", None) in {"REQUEST_BLOCKED", "LOGIN_REQUIRED", "AUDIO_UNAVAILABLE"}:
        return str(exc.error_code), raw[:180] or "平台请求受限，请稍后重试或检查登录配置。"
    if isinstance(exc, PoTokenRequired) or "po token" in low or "exp=xpe" in low:
        return "REQUEST_BLOCKED", "YouTube 对该视频的字幕正文启用了额外的浏览器验证令牌限制（本工具不绕过验证）。可直接点击「粘贴 YouTube 文字记录」或「导入字幕」。"
    if isinstance(exc, RequestBlocked) and not isinstance(exc, IpBlocked):
        # RequestBlocked's generic help text mentions “too many requests” even for login challenges.
        return "REQUEST_BLOCKED", "YouTube 要求访问验证，已停止自动获取。"
    if isinstance(exc, IpBlocked) or "429" in low or "too many requests" in low or "rate limit" in low or "限流" in raw:
        return "RATE_LIMITED", "YouTube 字幕正文接口暂时返回 429 限流，请稍后再试，或直接点击「粘贴 YouTube 文字记录」。"
    if isinstance(exc, RequestBlocked) or "人机验证" in raw or "not a bot" in low or "confirm you’re not a bot" in low or "confirm you're not a bot" in low:
        return "REQUEST_BLOCKED", "YouTube 对当前请求触发了访问验证（本工具不绕过验证）。可稍后重试，或点击「粘贴 YouTube 文字记录」/「导入字幕」。"
    if "private video" in low or "私有视频" in raw:
        return "PRIVATE_VIDEO", "该视频为私有视频，无权访问。"
    if "sign in" in low or "登录" in raw or "年龄验证" in raw or "会员专享" in raw:
        return "LOGIN_REQUIRED", "视频需要登录、会员权限或年龄验证，当前平台不绕过访问限制。"
    if isinstance(exc, VideoUnavailable) or "unavailable" in low or "已下架" in raw:
        return "VIDEO_UNAVAILABLE", "视频不可用、已删除或已下架。"
    if isinstance(exc, TranscriptsDisabled) or "disabled" in low or "关闭字幕" in raw or "暂无原语言字幕" in raw:
        return "NO_CAPTIONS", "该视频未开启或没有提供字幕，可尝试导入本地音视频转写或手动导入字幕。"
    if isinstance(exc, NoTranscriptFound) or "未提供原语言字幕" in raw or "未提供可用字幕" in raw or "没有匹配课程语言" in raw or "原声轨与课程语言不符" in raw:
        return "LANGUAGE_NOT_FOUND", raw[:140] or "该视频未提供匹配课程语言的原文字幕轨道。"
    if isinstance(exc, CaptionBodyEmpty) or "正文为空" in raw or "返回了空内容" in raw or "empty" in low:
        return "CAPTION_BODY_EMPTY", "已找到字幕轨道，但字幕正文响应为空，请稍后重试或点击「粘贴 YouTube 文字记录」。"
    if isinstance(exc, CaptionParseError) or "parseerror" in type(exc).__name__.lower() or "syntax error" in low:
        return "PARSING_FAILED", f"字幕格式解析失败：{raw[:80]}"
    if getattr(exc, "status_code", None) == 422 and isinstance(getattr(exc, "detail", None), list):
        return "VALIDATION_FAILED", "字幕已取回，分句或时间轴未通过完整性检查，已保留原有学习记录。"
    if isinstance(exc, InvalidTrack):
        return "VALIDATION_FAILED", f"字幕复验失败 · {raw[:100]}"
    if isinstance(exc, asr.TranscriptionUnavailableError):
        return "TRANSCRIPTION_UNAVAILABLE", raw[:140] or "本地语音转写模块或模型暂不可用。"
    from app.services.media_sources.base import MediaMetadata, MediaUnavailableError

    if isinstance(exc, (asr.AudioDownloadError, MediaUnavailableError)):
        return "AUDIO_UNAVAILABLE", raw[:140] or "无法获取该视频的音频流，无法执行本地转写。"
    if isinstance(exc, NoSource):
        return "LANGUAGE_NOT_FOUND", raw[:140] or "未能获取到可用原语言字幕。"
    return "INTERNAL_ERROR", f"字幕处理异常（{type(exc).__name__}），已有学习数据已保留，请点击重试。"


def _sanitize_text(text: str, limit: int = 180) -> str:
    safe = re.sub(r"https?://\S+", "[url]", str(text or ""))
    safe = re.sub(r"(?i)(cookie|token|api[_-]?key|authorization|signature)\s*[=:]\s*\S+", r"\1=[redacted]", safe)
    return safe[:limit]


class _JobTracer:
    """Collects sanitized per-stage telemetry persisted into caption_diagnostics_json."""

    def __init__(self, task_id: str, video_id: str, language: str):
        self.task_id = task_id
        self.video_id = video_id
        self.language = language
        self.started_at = utc_now()
        self._t0 = time.monotonic()
        self.provider = ""
        self.final_source = ""
        self.fallback_reason = ""
        self.detected_language = ""
        self.asr_provider = ""
        self.asr_model = ""
        self.asr_avg_confidence: float | None = None
        self.asr_beam_size: int = 0
        self.events: list[dict[str, Any]] = []

    def set_asr_meta(
        self,
        *,
        provider: str = "",
        model: str = "",
        avg_confidence: float | None = None,
        beam_size: int = 0,
    ) -> None:
        if provider:
            self.asr_provider = str(provider)
        if model:
            self.asr_model = str(model)
        if isinstance(avg_confidence, (int, float)):
            self.asr_avg_confidence = round(float(avg_confidence), 3)
        if isinstance(beam_size, int) and beam_size > 0:
            self.asr_beam_size = beam_size

    def record(
        self,
        stage: str,
        *,
        provider: str = "",
        status: str = "ok",
        language_code: str = "",
        is_generated: bool | None = None,
        is_translated: bool | None = None,
        selection_reason: str = "",
        body_requested: bool | None = None,
        http_status: int | None = None,
        error_code: str = "",
        exception_type: str = "",
        tracks_count: int | None = None,
        cues_count: int | None = None,
        valid_text_length: int | None = None,
        fallback_reason: str = "",
        final_source: str = "",
        detail: str = "",
    ) -> None:
        if provider:
            self.provider = provider
        if fallback_reason:
            self.fallback_reason = fallback_reason
        if final_source:
            self.final_source = final_source
        ev: dict[str, Any] = {
            "stage": stage,
            "provider": provider or self.provider,
            "status": status,
            "elapsed_ms": int((time.monotonic() - self._t0) * 1000),
            "at": utc_now(),
        }
        if language_code:
            ev["language_code"] = language_code
        if is_generated is not None:
            ev["is_generated"] = is_generated
        if is_translated is not None:
            ev["is_translated"] = is_translated
        if selection_reason:
            ev["selection_reason"] = _sanitize_text(selection_reason, 120)
        if body_requested is not None:
            ev["body_requested"] = body_requested
        if http_status is not None:
            ev["http_status"] = http_status
        if error_code:
            ev["error_code"] = error_code
        if exception_type:
            ev["exception_type"] = exception_type
        if tracks_count is not None:
            ev["tracks_count"] = tracks_count
        if cues_count is not None:
            ev["cues_count"] = cues_count
        if valid_text_length is not None:
            ev["valid_text_length"] = valid_text_length
        if fallback_reason:
            ev["fallback_reason"] = _sanitize_text(fallback_reason, 140)
        if final_source:
            ev["final_source"] = final_source
        if detail:
            ev["detail"] = _sanitize_text(detail, 180)
        self.events.append(ev)
        if len(self.events) > 40:
            self.events = self.events[-40:]

    def to_json(self) -> str:
        asr_installed = False
        try:
            asr_installed = bool(asr.get_asr_capabilities().get("installed"))
        except Exception:
            asr_installed = False
        payload: dict[str, Any] = {
            "task_id": self.task_id,
            "video_id": self.video_id,
            "language": self.language,
            "provider": self.provider,
            "final_source": self.final_source,
            "fallback_reason": self.fallback_reason,
            "asr_available": asr_installed,
            "started_at": self.started_at,
            "elapsed_ms": int((time.monotonic() - self._t0) * 1000),
            "events": self.events,
        }
        if self.detected_language:
            payload["detected_language"] = self.detected_language
        if self.asr_provider:
            payload["asr_provider"] = self.asr_provider
        if self.asr_model:
            payload["asr_model"] = self.asr_model
        if self.asr_avg_confidence is not None:
            payload["asr_avg_confidence"] = self.asr_avg_confidence
        if self.asr_beam_size > 0:
            payload["asr_beam_size"] = self.asr_beam_size
        return json.dumps(payload, ensure_ascii=False)


@dataclass
class TrackBundle:
    video_id: str
    course_lang: str
    language_code: str
    is_generated: bool | None
    extractor_level: str
    title: str = ""
    channel: str = ""
    duration_ms: int = 0
    raw_cues: list[ParsedCue] = field(default_factory=list)
    sentences: list[PreparedSentence] = field(default_factory=list)
    aux_zh_cues: list[ParsedCue] = field(default_factory=list)
    aux_en_cues: list[ParsedCue] = field(default_factory=list)
    verification_level: str = "stage2_structural_semantic"
    verification_summary: str = ""
    word_timing_source: str = ""
    word_timing_coverage: float = 0.0
    job_id: str = ""
    detected_language: str = ""
    asr_model: str = ""
    protect_edits: bool = False


def extract_youtube_id(raw_url: str) -> str:
    raw = (raw_url or "").strip()
    if not raw:
        raise ValueError("请输入 YouTube 视频链接或 11 位视频 ID")
    # Support pasted share text that contains a URL among extra words (with or without scheme)
    url_match = re.search(r"https?://\S+", raw)
    if not url_match:
        url_match = re.search(
            r"(?:(?:www\.|m\.|music\.)?youtube(?:-nocookie)?\.com/\S+|(?:www\.)?youtu\.be/\S+)",
            raw,
            re.IGNORECASE,
        )
    candidate = url_match.group(0).rstrip(".,);]>\"'!?，。！？】）") if url_match else raw
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
        return candidate
    parts = urlsplit(candidate if "://" in candidate else "https://" + candidate)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("https", "http") or not (
        host in ("youtu.be", "youtube.com", "www.youtu.be", "www.youtube-nocookie.com")
        or host.endswith(".youtube.com")
    ):
        raise ValueError("请粘贴 YouTube 视频链接或 11 位视频 ID")
    qs = parse_qs(parts.query)
    if parts.path == "/playlist" and "v" not in qs:
        raise ValueError("当前提供的是播放列表链接，请粘贴具体单个视频的 YouTube 链接")
    v_vals = qs.get("v") or []
    if v_vals and re.fullmatch(r"[A-Za-z0-9_-]{11}", v_vals[0]):
        return v_vals[0]
    path_segs = [seg for seg in (parts.path or "").split("/") if seg]
    if host in ("youtu.be", "www.youtu.be") and path_segs and re.fullmatch(r"[A-Za-z0-9_-]{11}", path_segs[0]):
        return path_segs[0]
    if len(path_segs) >= 2 and path_segs[0].lower() in ("shorts", "live", "embed", "v") and re.fullmatch(r"[A-Za-z0-9_-]{11}", path_segs[1]):
        return path_segs[1]
    for pat in YT_URL_PATTERNS:
        m = pat.search(candidate)
        if m:
            return m.group(1)
    raise ValueError("无法从链接中识别有效的 YouTube 视频 ID（支持 watch?v=、youtu.be/、shorts/、live/、embed/ 或 11 位 ID）")


_YOUTUBE_PROXY_SETTING_KEY = "youtube_proxy_config"
_ALLOWED_PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h"})


def normalize_proxy_url(raw: str | None) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if any(ch.isspace() for ch in val):
        raise ValueError("代理地址不能包含空格或换行")
    parts = urlsplit(val)
    scheme = (parts.scheme or "").lower()
    if scheme not in _ALLOWED_PROXY_SCHEMES or not parts.hostname:
        raise ValueError("代理地址格式无效，请使用 http://、https:// 或 socks5://（例如 http://127.0.0.1:7891）")
    if parts.port is not None and not (1 <= parts.port <= 65535):
        raise ValueError("代理端口号无效（需在 1–65535 之间）")
    return val


def mask_proxy_url(raw: str | None) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    parts = urlsplit(val)
    if parts.username or parts.password:
        host = f"[{parts.hostname}]" if parts.hostname and ":" in parts.hostname else (parts.hostname or "")
        netloc = f"***@{host}{f':{parts.port}' if parts.port else ''}"
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    return val


def _detect_os_proxy() -> str:
    """Detect active HTTP(S)/SOCKS proxy from env vars or OS/Windows system proxy settings."""
    for env_key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            try:
                return normalize_proxy_url(raw)
            except ValueError:
                continue
    try:
        from urllib.request import getproxies

        sys_proxies = getproxies() or {}
    except Exception:
        sys_proxies = {}
    for scheme in ("https", "http", "all", "socks"):
        raw = str(sys_proxies.get(scheme) or "").strip()
        if not raw:
            continue
        if scheme == "socks" and "://" not in raw:
            raw = f"socks5://{raw}"
        elif scheme == "socks" and raw.lower().startswith("http://"):
            # Windows registry `socks=host:port` is sometimes prefixed as http:// by urllib on Windows.
            raw = "socks5://" + raw[len("http://"):]
        try:
            return normalize_proxy_url(raw)
        except ValueError:
            continue
    return ""


def get_youtube_proxy_settings() -> dict[str, Any]:
    youtube_proxy = ""
    auto_heal_enabled = True
    try:
        with get_conn(system=True) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE user_id=? AND key = ?",
                (ADMIN_ID, _YOUTUBE_PROXY_SETTING_KEY),
            ).fetchone()
            if row and row["value_json"]:
                data = json.loads(row["value_json"])
                if isinstance(data, dict):
                    youtube_proxy = str(data.get("youtube_proxy") or "").strip()
                    if "auto_heal_enabled" in data:
                        auto_heal_enabled = bool(data["auto_heal_enabled"])
    except Exception:
        pass
    env_proxy = (os.environ.get("SLUSHAY_YOUTUBE_PROXY") or "").strip()
    os_proxy = "" if os.environ.get("PYTEST_CURRENT_TEST") else _detect_os_proxy()
    effective = youtube_proxy or env_proxy or os_proxy
    return {
        "youtube_proxy": youtube_proxy,
        "effective_proxy": mask_proxy_url(effective),
        "using_env_fallback": bool(not youtube_proxy and (env_proxy or os_proxy)),
        "auto_heal_enabled": auto_heal_enabled,
    }


def save_youtube_proxy_settings(
    youtube_proxy: str | None = None,
    auto_heal_enabled: bool | None = None,
) -> dict[str, Any]:
    cur = get_youtube_proxy_settings()
    next_proxy = cur["youtube_proxy"] if youtube_proxy is None else normalize_proxy_url(youtube_proxy)
    next_heal = cur["auto_heal_enabled"] if auto_heal_enabled is None else bool(auto_heal_enabled)
    payload = {"youtube_proxy": next_proxy, "auto_heal_enabled": next_heal}
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO main.app_settings (key, value_json) VALUES (?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json
            """,
            (_YOUTUBE_PROXY_SETTING_KEY, json.dumps(payload, ensure_ascii=False)),
        )
    if next_proxy != cur["youtube_proxy"] or next_heal:
        word_timing_healer.wake(force=(next_proxy != cur["youtube_proxy"]))
    return get_youtube_proxy_settings()


def get_effective_youtube_proxy() -> str:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        # Allow tests to explicitly configure DB/env proxy without leaking host proxy
        cfg = get_youtube_proxy_settings()
        return cfg["youtube_proxy"] or (os.environ.get("SLUSHAY_YOUTUBE_PROXY") or "").strip()
    cfg = get_youtube_proxy_settings()
    return cfg["youtube_proxy"] or (os.environ.get("SLUSHAY_YOUTUBE_PROXY") or "").strip() or _detect_os_proxy()


def _httpx_get_youtube(url: str, *, timeout: Any, proxy: str | None = None, **kwargs: Any) -> httpx.Response:
    eff = get_effective_youtube_proxy() if proxy is None else proxy
    if eff:
        with httpx.Client(proxy=eff, trust_env=False, timeout=timeout, follow_redirects=kwargs.pop("follow_redirects", True)) as cli:
            return cli.get(url, **kwargs)
    return httpx.get(url, timeout=timeout, **kwargs)


def test_youtube_proxy(proxy_url: str | None = None, probe_video_id: str = "") -> dict[str, Any]:
    """Probe whether a YouTube proxy can fetch native word-level timedtext (json3) without 429."""
    eff_proxy = normalize_proxy_url(proxy_url) if proxy_url is not None else get_effective_youtube_proxy()
    vid = (probe_video_id or "").strip()
    probe_lang = "en"
    if not vid:
        try:
            with get_conn() as conn:
                row = conn.execute(
                    """
                    SELECT youtube_id, language_code FROM videos
                    WHERE channel != 'Слушай Built-in Fixture' AND LENGTH(youtube_id) = 11
                    ORDER BY CASE WHEN word_timing_source = 'estimated' THEN 0 ELSE 1 END, id DESC
                    LIMIT 1
                    """
                ).fetchone()
                if row:
                    vid = str(row["youtube_id"])
                    probe_lang = str(row["language_code"] or "en")
        except Exception:
            pass
    if not vid:
        vid = "M7lc1UVf-VE"
        probe_lang = "en"

    t0 = time.monotonic()
    status_out: dict[str, Any] = {}
    try:
        words = retrieve_asr_word_stream(vid, probe_lang, proxy=eff_proxy, status_out=status_out, allow_in_pytest=True)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        if words:
            return {
                "ok": True,
                "timedtext_ok": True,
                "words_count": len(words),
                "probe_video_id": vid,
                "latency_ms": elapsed_ms,
                "proxy_used": mask_proxy_url(eff_proxy) or "系统默认代理",
                "error_code": "",
                "detail": f"连接可用！已通过该出口成功拉取 {len(words)} 个原生逐词毫秒时间戳（{elapsed_ms}ms），可稳定实现 97% 精确逐词同步。",
            }
        err_code = str(status_out.get("error_code") or "")
        if err_code == "RATE_LIMITED":
            return {
                "ok": False,
                "timedtext_ok": False,
                "words_count": 0,
                "probe_video_id": vid,
                "latency_ms": elapsed_ms,
                "proxy_used": mask_proxy_url(eff_proxy) or "系统默认代理",
                "error_code": "RATE_LIMITED",
                "detail": "该代理出口访问 YouTube timedtext 仍返回 HTTP 429 限流。请尝试在代理软件中为该端口切换另一个地区的节点。",
            }
        if err_code == "REQUEST_BLOCKED":
            return {
                "ok": False,
                "timedtext_ok": False,
                "words_count": 0,
                "probe_video_id": vid,
                "latency_ms": elapsed_ms,
                "proxy_used": mask_proxy_url(eff_proxy) or "系统默认代理",
                "error_code": "REQUEST_BLOCKED",
                "detail": "YouTube 拒绝了此次字幕请求。请在原站检查是否需要登录或验证。",
            }
        return {
            "ok": False,
            "timedtext_ok": False,
            "words_count": 0,
            "probe_video_id": vid,
            "latency_ms": elapsed_ms,
            "proxy_used": mask_proxy_url(eff_proxy) or "系统默认代理",
            "error_code": err_code or "NO_WORD_STREAM",
            "detail": status_out.get("detail") or f"探测视频 {vid} 未返回逐词字幕流（可能该视频无自动轨或代理不可达）。",
        }
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        code, msg = classify_caption_error(exc)
        return {
            "ok": False,
            "timedtext_ok": False,
            "words_count": 0,
            "probe_video_id": vid,
            "latency_ms": elapsed_ms,
            "proxy_used": mask_proxy_url(eff_proxy) or "系统默认代理",
            "error_code": code,
            "detail": f"代理连接失败（{code}）：{msg}",
        }


class TimedSession(Session):
    duration = 0
    actual_id = None
    title = ""
    channel = ""

    def __init__(self, proxy: str | None = None):
        super().__init__()
        eff = get_effective_youtube_proxy() if proxy is None else (proxy or "").strip()
        if eff:
            self.trust_env = False
            self.proxies = {"http": eff, "https": eff}

    def request(self, *args, **kwargs):
        kwargs["timeout"] = (8, 18)
        result = super().request(*args, **kwargs)
        if "/youtubei/v1/player" in result.url and result.ok:
            try:
                meta = result.json().get("videoDetails", {})
                self.duration = int(meta.get("lengthSeconds") or 0) * 1000
                self.actual_id = meta.get("videoId")
                self.title = str(meta.get("title") or "").strip()
                self.channel = str(meta.get("author") or "").strip()
            except Exception:
                pass
        return result


def base(code: str) -> str:
    return (code or "").lower().replace("_", "-").split("-")[0]


def _lang_rank(code: str, target_lang: str) -> int:
    norm = (code or "").lower().replace("_", "-")
    t = (target_lang or "ru").lower()
    if norm == t:
        return 0
    if norm.startswith(f"{t}-"):
        return 1
    return -1


SUPPORTED_LANGS = ("en", "ru", "es")
_LANG_LABELS = {"ru": "俄语", "en": "英语", "es": "西班牙语", "auto": "原语言"}


def _lang_label(lang: str) -> str:
    return _LANG_LABELS.get(lang or "", "原语言")


def _detect_auto_lang_from_yta(
    tracks: list[Any],
    title: str = "",
    channel: str = "",
    description: str = "",
    preferred_lang: str = "",
) -> str:
    """Detect spoken language from YouTube transcript tracks (ASR track first, disambiguated by metadata)."""
    pref = preferred_lang if preferred_lang in SUPPORTED_LANGS else ""
    asr_codes: list[str] = []
    for t in tracks:
        if getattr(t, "is_generated", False):
            b = base(getattr(t, "language_code", ""))
            if b in SUPPORTED_LANGS and b not in asr_codes:
                asr_codes.append(b)
    if len(asr_codes) == 1:
        return asr_codes[0]
    if len(asr_codes) > 1:
        meta_guess = youtube_panel._infer_spoken_lang_from_meta(
            title, channel=channel, description=description, available_langs=asr_codes
        )
        if meta_guess in asr_codes:
            return meta_guess
        if pref and pref in asr_codes:
            return pref
        guessed = youtube_panel._guess_text_language(title)
        if guessed in asr_codes:
            return guessed
        return asr_codes[0]
    manual_codes: list[str] = []
    for t in tracks:
        b = base(getattr(t, "language_code", ""))
        if b in SUPPORTED_LANGS and b not in manual_codes:
            manual_codes.append(b)
    if len(manual_codes) == 1:
        return manual_codes[0]
    if manual_codes:
        meta_guess = youtube_panel._infer_spoken_lang_from_meta(
            title, channel=channel, description=description, available_langs=manual_codes
        )
        if meta_guess in manual_codes:
            return meta_guess
        if pref and pref in manual_codes:
            return pref
        guessed = youtube_panel._guess_text_language(title)
        if guessed in manual_codes:
            return guessed
        return manual_codes[0]
    return ""


def _detect_any_spoken_lang_from_yta(
    tracks: list[Any],
    title: str = "",
    channel: str = "",
    description: str = "",
) -> str:
    """Detect the video's spoken language from YTA tracks (including languages outside SUPPORTED_LANGS)."""
    supported = _detect_auto_lang_from_yta(tracks, title=title, channel=channel, description=description)
    if supported:
        return supported
    for t in tracks:
        if getattr(t, "is_generated", False):
            b = base(getattr(t, "language_code", ""))
            if b:
                return b
    for t in tracks:
        b = base(getattr(t, "language_code", ""))
        if b:
            return b
    return ""


def _detect_auto_lang_from_ytdlp(info: dict[str, Any], preferred_lang: str = "") -> str:
    """Detect spoken language from yt-dlp metadata (-orig automatic_captions, then language field, then subtitles)."""
    pref = preferred_lang if preferred_lang in SUPPORTED_LANGS else ""
    meta_lang = base(str(info.get("language") or ""))
    title = str(info.get("title") or "")
    channel = str(info.get("channel") or info.get("uploader") or "")
    description = str(info.get("description") or "")
    auto_map = info.get("automatic_captions") or {}
    if isinstance(auto_map, dict):
        # 1) Prefer explicit *-orig keys (YouTube's ground-truth original ASR track)
        strict_orig: list[str] = []
        for k in auto_map:
            kl = str(k).lower()
            b = base(kl)
            if b in SUPPORTED_LANGS and kl.endswith("-orig") and b not in strict_orig:
                strict_orig.append(b)
        if len(strict_orig) == 1:
            return strict_orig[0]
        if len(strict_orig) > 1:
            meta_guess = youtube_panel._infer_spoken_lang_from_meta(
                title, channel=channel, description=description, available_langs=strict_orig
            )
            if meta_guess in strict_orig:
                return meta_guess
            if pref and pref in strict_orig:
                return pref
            guessed = youtube_panel._guess_text_language(title)
            if guessed in strict_orig:
                return guessed
            return strict_orig[0]

        if meta_lang in SUPPORTED_LANGS:
            return meta_lang
        # 2) Fallback to exact base keys only when no -orig key is present
        orig_codes: list[str] = []
        for k in auto_map:
            b = base(str(k))
            if b in SUPPORTED_LANGS and str(k).lower() == b and b not in orig_codes:
                orig_codes.append(b)
        if len(orig_codes) == 1:
            return orig_codes[0]
        if len(orig_codes) > 1:
            meta_guess = youtube_panel._infer_spoken_lang_from_meta(
                title, channel=channel, description=description, available_langs=orig_codes
            )
            if meta_guess in orig_codes:
                return meta_guess
            if pref and pref in orig_codes:
                return pref
            guessed = youtube_panel._guess_text_language(title)
            if guessed in orig_codes:
                return guessed
            return orig_codes[0]
        for k in auto_map:
            b = base(str(k))
            if b in SUPPORTED_LANGS:
                return b
    sub_map = info.get("subtitles") or {}
    if isinstance(sub_map, dict):
        sub_codes = [base(str(k)) for k in sub_map if base(str(k)) in SUPPORTED_LANGS]
        if sub_codes:
            meta_guess = youtube_panel._infer_spoken_lang_from_meta(
                title, channel=channel, description=description, available_langs=sub_codes
            )
            if meta_guess in sub_codes:
                return meta_guess
            if pref and pref in sub_codes:
                return pref
            guessed = youtube_panel._guess_text_language(title)
            if guessed in sub_codes:
                return guessed
            return sub_codes[0]
    return ""


def _detect_any_spoken_lang_from_ytdlp(info: dict[str, Any]) -> str:
    """Detect spoken language from yt-dlp metadata including unsupported languages (for ASR mismatch guard)."""
    meta_lang = base(str(info.get("language") or ""))
    auto_map = info.get("automatic_captions") or {}
    if isinstance(auto_map, dict):
        for k in auto_map:
            kl = str(k).lower()
            if kl.endswith("-orig"):
                b = base(kl)
                if b:
                    return b
    return meta_lang or _detect_auto_lang_from_ytdlp(info)


def choose(tracks, lang):
    """Preserve strict unit-test contract for direct track selection."""
    originals = {base(t.language_code) for t in tracks if t.is_generated}
    if originals and lang not in originals:
        raise NoSource("视频原声轨与课程语言不符，请检查语言选择")
    options = [t for t in tracks if base(t.language_code) == lang]
    if not options:
        raise NoSource("没有匹配课程语言的原文字幕")
    return sorted(options, key=lambda t: (t.is_generated, t.language_code != lang))


def parse(source):
    return [ParsedCue(i, round(s.start * 1000), round((s.start + s.duration) * 1000), s.text) for i, s in enumerate(source.snippets)]


def verify(source, cues, yt, lang, duration):
    if source.video_id != yt or base(source.language_code) != lang:
        raise InvalidTrack("视频 ID 或语言不匹配")
    if not cues or len(source.snippets) != len(cues):
        raise InvalidTrack("字幕为空或条数不符")
    previous = -1
    for i, (s, c) in enumerate(zip(source.snippets, cues)):
        if not c.text.strip() or c.text != s.text or c.cue_index != i:
            raise InvalidTrack(f"第 {i + 1} 条原文缺失或错位")
        if not (0 <= c.start_ms < c.end_ms and c.start_ms >= previous):
            raise InvalidTrack(f"第 {i + 1} 条时间无效或乱序")
        if abs(s.start * 1000 - c.start_ms) > 0.501 or abs((c.end_ms - c.start_ms) - s.duration * 1000) > 1.001:
            raise InvalidTrack(f"第 {i + 1} 条与原轨时间不符")
        if duration and c.end_ms > duration + 5000:
            raise InvalidTrack("字幕尾部超出视频时长")
        previous = c.start_ms
    text = " ".join(c.text for c in cues)
    ru = len(re.findall("[А-Яа-яЁё]", text))
    latin = len(re.findall("[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if (lang == "ru" and not is_russian_track(text)) or (lang in ("es", "en") and latin <= ru):
        raise InvalidTrack("字幕文字与课程语言不符")


def fetch_youtube_metadata(yt_id: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "title": "",
        "channel": "",
        "duration_ms": 0,
        "thumbnail_url": f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg" if yt_id else "",
    }
    try:
        r = _httpx_get_youtube(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={yt_id}", "format": "json"},
            timeout=5.0,
        )
        if r.status_code == 200:
            data = r.json()
            meta["title"] = str(data.get("title") or "").strip()
            meta["channel"] = str(data.get("author_name") or "").strip()
            thumb = str(data.get("thumbnail_url") or "").strip()
            if thumb:
                meta["thumbnail_url"] = thumb
    except Exception:
        pass
    return meta


def _json3_url(track_url: str) -> str:
    parts = urlsplit(track_url)
    q = parse_qs(parts.query)
    q["fmt"] = ["json3"]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q, doseq=True), parts.fragment))


def _is_valid_source_track(track_url: str, yt_id: str, expected_base_lang: str) -> bool:
    if not track_url:
        return True
    args = parse_qs(urlsplit(track_url).query)
    if "tlang" in args:
        return False
    if args.get("v") and args.get("v") != [yt_id]:
        return False
    url_langs = args.get("lang") or []
    if url_langs and base(url_langs[0]) != base(expected_base_lang):
        return False
    return True


def _looks_like_html_error(text: str) -> bool:
    head = (text or "").lstrip()[:200].lower()
    return head.startswith("<!doctype") or head.startswith("<html") or "<title>sorry" in head


def select_original_language_track(tracks: list[Any], target_lang: str, yt_id: str) -> list[tuple[Any, str]]:
    """Select original-language tracks in strict priority order:
    1) Manual original-language exact -> regional
    2) Auto-generated original-language exact -> regional
    Never selects translated tracks (tlang=) or wrong languages.
    """
    manual: list[Any] = []
    auto: list[Any] = []
    for t in tracks:
        rank = _lang_rank(getattr(t, "language_code", ""), target_lang)
        if rank < 0:
            continue
        url = getattr(t, "_url", "")
        if not _is_valid_source_track(url, yt_id, getattr(t, "language_code", "")):
            continue
        if getattr(t, "is_generated", False):
            auto.append(t)
        else:
            manual.append(t)

    manual.sort(key=lambda t: _lang_rank(t.language_code, target_lang))
    auto.sort(key=lambda t: _lang_rank(t.language_code, target_lang))

    ordered: list[tuple[Any, str]] = []
    for t in manual:
        exact = _lang_rank(t.language_code, target_lang) == 0
        reason = f"优先选择原语言人工字幕 ({t.language_code})" if exact else f"选择原语言地区变体人工字幕 ({t.language_code})"
        ordered.append((t, reason))
    for t in auto:
        exact = _lang_rank(t.language_code, target_lang) == 0
        reason = f"无人工字幕，选择原语言自动字幕 ({t.language_code})" if exact else f"无人工字幕，选择原语言地区变体自动字幕 ({t.language_code})"
        ordered.append((t, reason))
    return ordered


def _fetch_yta_track(
    session: Session,
    track: Any,
    yt_id: str,
    *,
    tracer: _JobTracer | None = None,
    provider_label: str = "youtube-transcript-api",
) -> tuple[list[ParsedCue], list[TimedWord], str]:
    url = getattr(track, "_url", "")
    lang_code = getattr(track, "language_code", "")
    is_gen = bool(getattr(track, "is_generated", False))

    if not _is_valid_source_track(url, yt_id, lang_code):
        raise InvalidTrack("字幕轨来源与视频或语言不符")
    if url and "&exp=xpe" in url:
        raise PoTokenRequired(yt_id)

    # 1) Prefer fmt=json3 for real word-level tOffsetMs offsets (never hammer timedtext again on 429/HTML block!)
    if url:
        json3_target = _json3_url(url)
        for attempt in range(2):
            try:
                resp = session.get(json3_target, timeout=(CONNECT_TIMEOUT_SEC, READ_TIMEOUT_SEC))
            except Exception as exc:
                low = str(exc).lower()
                is_transient = ("timed out" in low or "timeout" in low or "connection" in low) and "socks" not in low
                if attempt == 0 and is_transient:
                    time.sleep(0.6)
                    continue
                raise
            if resp.status_code == 429:
                if tracer:
                    tracer.record(
                        "FETCHING_CAPTION_BODY",
                        provider=provider_label,
                        status="blocked",
                        language_code=lang_code,
                        is_generated=is_gen,
                        is_translated=False,
                        body_requested=True,
                        http_status=429,
                        error_code="RATE_LIMITED",
                        exception_type="IpBlocked",
                        detail="timedtext (json3) 返回 HTTP 429 限流，停止重复请求",
                    )
                raise IpBlocked(yt_id)
            if resp.status_code in (401, 403) or _looks_like_html_error(resp.text):
                if tracer:
                    tracer.record(
                        "FETCHING_CAPTION_BODY",
                        provider=provider_label,
                        status="blocked",
                        language_code=lang_code,
                        is_generated=is_gen,
                        is_translated=False,
                        body_requested=True,
                        http_status=resp.status_code,
                        error_code="REQUEST_BLOCKED",
                        exception_type="RequestBlocked",
                        detail="timedtext (json3) 返回 HTML 错误/拦截页",
                    )
                raise RequestBlocked(yt_id)
            if resp.ok and resp.text.strip().startswith("{"):
                try:
                    cues, words = parse_json3_payload(resp.json())
                except Exception as exc:
                    if tracer:
                        tracer.record(
                            "PARSING_CAPTIONS",
                            provider=provider_label,
                            status="error",
                            language_code=lang_code,
                            is_generated=is_gen,
                            error_code="PARSING_FAILED",
                            exception_type=type(exc).__name__,
                            detail=f"json3 解析失败: {exc}",
                        )
                    cues, words = [], []
                if cues:
                    text_len = sum(len(c.text) for c in cues)
                    if tracer:
                        tracer.record(
                            "FETCHING_CAPTION_BODY",
                            provider=provider_label,
                            status="ok",
                            language_code=lang_code,
                            is_generated=is_gen,
                            is_translated=False,
                            body_requested=True,
                            http_status=resp.status_code,
                            cues_count=len(cues),
                            valid_text_length=text_len,
                            detail=f"fmt=json3 words={len(words)}",
                        )
                    return cues, words, "json3"
            break

    # 2) Standard official youtube-transcript-api track.fetch() (XML)
    try:
        fetched = track.fetch()
    except (IpBlocked, PoTokenRequired, RequestBlocked) as exc:
        if tracer:
            code, _ = classify_caption_error(exc)
            tracer.record(
                "FETCHING_CAPTION_BODY",
                provider=provider_label,
                status="blocked",
                language_code=lang_code,
                is_generated=is_gen,
                is_translated=False,
                body_requested=True,
                http_status=429 if isinstance(exc, IpBlocked) else None,
                error_code=code,
                exception_type=type(exc).__name__,
                detail=f"track.fetch() 受限: {type(exc).__name__}",
            )
        raise
    except Exception as exc:
        if tracer:
            code, _ = classify_caption_error(exc)
            tracer.record(
                "FETCHING_CAPTION_BODY",
                provider=provider_label,
                status="error",
                language_code=lang_code,
                is_generated=is_gen,
                is_translated=False,
                body_requested=True,
                error_code=code,
                exception_type=type(exc).__name__,
                detail=f"track.fetch() 失败: {exc}",
            )
        raise

    raw_cues = [
        ParsedCue(
            i,
            max(0, round(s.start * 1000)),
            max(round(s.start * 1000) + 120, round((s.start + s.duration) * 1000)),
            clean_caption_text(s.text),
        )
        for i, s in enumerate(fetched.snippets)
        if clean_caption_text(s.text)
    ]
    if not raw_cues:
        if tracer:
            tracer.record(
                "FETCHING_CAPTION_BODY",
                provider=provider_label,
                status="empty",
                language_code=lang_code,
                is_generated=is_gen,
                is_translated=False,
                body_requested=True,
                cues_count=0,
                valid_text_length=0,
                error_code="CAPTION_BODY_EMPTY",
                detail="track.fetch() 返回 0 条有效字幕",
            )
        raise CaptionBodyEmpty("字幕轨道存在，但字幕正文响应为空")

    text_len = sum(len(c.text) for c in raw_cues)
    if tracer:
        tracer.record(
            "FETCHING_CAPTION_BODY",
            provider=provider_label,
            status="ok",
            language_code=lang_code,
            is_generated=is_gen,
            is_translated=False,
            body_requested=True,
            http_status=200,
            cues_count=len(raw_cues),
            valid_text_length=text_len,
            detail="fmt=xml (track.fetch)",
        )
    return raw_cues, [], "xml"


def _compare_tracks_stage3(manual_sentences: list[PreparedSentence], asr_words: list[TimedWord]) -> tuple[float, int | None]:
    if not manual_sentences or not asr_words:
        return 0.0, None
    cap_words: list[TimedWord] = []
    for s in manual_sentences:
        for w in s.words:
            if w.timing_source in ("caption", "aligned", "asr"):
                cap_words.append(w)
    if not cap_words:
        return 0.0, None

    matched = 0
    drifts: list[int] = []
    total = 0
    for s in manual_sentences:
        toks = [norm_match_token(w.text) for w in s.words if norm_match_token(w.text)]
        total += len(toks)
        win = [w for w in asr_words if s.start_ms - 1800 <= w.start_ms <= s.end_ms + 1800]
        if not win or not toks:
            continue
        sm = difflib.SequenceMatcher(None, toks, [norm_match_token(w.text) for w in win], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                matched += i2 - i1
                for k in range(i2 - i1):
                    if i1 + k < len(s.words) and s.words[i1 + k].timing_source == "caption":
                        drifts.append(abs(s.words[i1 + k].start_ms - win[j1 + k].start_ms))

    ratio = round(matched / max(1, total), 3)
    med = int(statistics.median(drifts)) if drifts else None
    return ratio, med


def _verify_bundle_stage1(bundle: TrackBundle, tracer: _JobTracer | None = None) -> None:
    """Stage A (Structural) + Stage B (Source Consistency) validation.
    Explicitly never claims Stage C audio accuracy verification without audio checks.
    """
    if not bundle.sentences:
        raise InvalidTrack("未提取到有效字幕句子")
    if base(bundle.language_code) != base(bundle.course_lang):
        raise InvalidTrack(f"字幕语言 ({bundle.language_code}) 与课程语言 ({bundle.course_lang}) 不符")

    # Stage A: structural timestamp & ordering check (allows reasonable auto-caption overlap!)
    prev_start = -1
    for i, s in enumerate(bundle.sentences):
        if not s.text or not s.text.strip():
            raise InvalidTrack(f"第 {i + 1} 句正文为空")
        if s.start_ms < 0 or s.end_ms <= s.start_ms:
            raise InvalidTrack(f"第 {i + 1} 句时间戳范围无效 ({s.start_ms}..{s.end_ms})")
        if prev_start >= 0 and s.start_ms + 250 < prev_start:
            raise InvalidTrack(f"第 {i + 1} 句起始时间明显倒序")
        prev_start = max(prev_start, s.start_ms)

    if bundle.duration_ms and bundle.sentences[-1].end_ms > bundle.duration_ms + 18000:
        raise InvalidTrack("字幕尾部明显超出视频总时长")

    text = " ".join(s.text for s in bundle.sentences)
    ru = len(re.findall(r"[А-Яа-яЁё]", text))
    latin = len(re.findall(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", text))
    if len(text) >= 24:
        if bundle.course_lang == "ru" and not is_russian_track(text):
            raise InvalidTrack("提取到的字幕文字与俄语课程不符")
        if bundle.course_lang in ("es", "en") and latin <= ru:
            raise InvalidTrack(f"提取到的字幕文字与{_lang_label(bundle.course_lang)}课程不符")

    # Stage B: Source consistency sampling (start, middle, end) between raw_cues and processed sentences
    if bundle.raw_cues:
        raw_toks = [norm_match_token(w) for c in bundle.raw_cues for w in c.text.split() if norm_match_token(w)]
        sent_toks = [norm_match_token(w) for s in bundle.sentences for w in s.text.split() if norm_match_token(w)]
        if raw_toks and not sent_toks:
            raise InvalidTrack("断句处理后正文词元全部丢失")
        if len(raw_toks) >= 12 and len(sent_toks) < int(len(raw_toks) * 0.55):
            raise InvalidTrack("字幕解析或断句过程存在明显文本丢失")
        # Check start / middle / end anchor tokens appear in processed text
        sent_set = set(sent_toks)
        sample_indices = {0, len(raw_toks) // 2, len(raw_toks) - 1}
        hits = sum(1 for idx in sample_indices if raw_toks[idx] in sent_set)
        if hits == 0 and len(raw_toks) >= 6:
            raise InvalidTrack("抽样比对（开头/中间/结尾）发现处理后文本与原始字幕不一致")

    if tracer:
        tracer.record(
            "VALIDATING_CAPTIONS",
            provider=bundle.extractor_level,
            status="ok",
            language_code=bundle.language_code,
            is_generated=bundle.is_generated,
            is_translated=False,
            cues_count=len(bundle.sentences),
            valid_text_length=len(text),
            detail=f"Stage A/B 校验通过 (sentences={len(bundle.sentences)}, raw_cues={len(bundle.raw_cues)})",
        )


def _build_bundle_from_tracks(
    *,
    yt_id: str,
    course_lang: str,
    track_lang: str,
    is_generated: bool | None,
    extractor_level: str,
    raw_cues: list[ParsedCue],
    words: list[TimedWord],
    companion_asr_words: list[TimedWord],
    aux_zh: list[ParsedCue],
    aux_en: list[ParsedCue],
    title: str,
    channel: str,
    duration_ms: int,
    job_id: str,
    tracer: _JobTracer | None = None,
) -> TrackBundle:
    cleaned_cues = sanitize_cues(raw_cues)
    if words:
        words = [w for w in words if not is_filler_word(w.text)]
    if companion_asr_words:
        companion_asr_words = [w for w in companion_asr_words if not is_filler_word(w.text)]
    if is_generated and not words and extractor_level != "youtube_panel":
        cleaned_cues = deduplicate_rolling_cues(cleaned_cues)
    if not cleaned_cues:
        raise CaptionBodyEmpty("字幕清洗后无有效内容")

    if tracer:
        tracer.record(
            "PARSING_CAPTIONS",
            provider=extractor_level,
            status="ok",
            language_code=track_lang,
            is_generated=is_generated,
            cues_count=len(cleaned_cues),
            valid_text_length=sum(len(c.text) for c in cleaned_cues),
        )

    if words:
        sentences = SemanticSentenceSegmenter(course_lang).segment(cleaned_cues, words, strict_words=False)
        word_source = "caption"
        aligned_cnt = sum(1 for s in sentences for w in s.words if w.timing_source != "estimated")
        coverage = aligned_cnt / max(1, sum(len(c.text.split()) for c in cleaned_cues))
        ver_level = "stageB_source_consistency"
        kind = "自动" if is_generated else "人工"
        ver_msg = f"YouTube {kind}字幕 ({track_lang}) · {len(sentences)} 句 · 含精确词级时间戳"
    else:
        sentences = SemanticSentenceSegmenter(course_lang).segment(cleaned_cues, strict_words=False)
        if companion_asr_words:
            coverage = align_words_to_sentences(sentences, companion_asr_words, course_lang, source_tag="caption")
            word_source = "caption" if coverage >= 0.4 else "estimated"
            overlap, med_drift = _compare_tracks_stage3(sentences, companion_asr_words)
            ver_level = "stageB_dual_track"
            drift_s = f"，偏差 {med_drift}ms" if med_drift is not None else ""
            ver_msg = (
                f"YouTube 人工字幕 ({track_lang}) · {len(sentences)} 句 · "
                f"双轨一致性复验（对齐 {int(coverage * 100)}%{drift_s}）"
            )
        else:
            coverage = 0.0
            word_source = "estimated"
            ver_level = "stageB_source_consistency"
            kind = "自动" if is_generated else "人工"
            ver_msg = f"YouTube {kind}字幕 ({track_lang}) · {len(sentences)} 句（句级时间轴）"

    if tracer:
        tracer.record(
            "PROCESSING_SENTENCES",
            provider=extractor_level,
            status="ok",
            language_code=track_lang,
            is_generated=is_generated,
            cues_count=len(sentences),
            valid_text_length=sum(len(s.text) for s in sentences),
            detail=f"word_source={word_source} cov={int(round(coverage * 100))}%",
        )

    bundle = TrackBundle(
        video_id=yt_id,
        course_lang=course_lang,
        language_code=track_lang,
        is_generated=is_generated,
        extractor_level=extractor_level,
        title=title,
        channel=channel,
        duration_ms=duration_ms,
        raw_cues=cleaned_cues,
        sentences=sentences,
        aux_zh_cues=aux_zh,
        aux_en_cues=aux_en,
        verification_level=ver_level,
        verification_summary=ver_msg,
        word_timing_source=word_source,
        word_timing_coverage=round(coverage, 3),
        job_id=job_id,
    )
    _verify_bundle_stage1(bundle, tracer=tracer)
    return bundle


_ACCESS_DENIALS = {"RATE_LIMITED", "REQUEST_BLOCKED", "LOGIN_REQUIRED"}


def _retrieve_via_ytdlp(
    yt_id: str,
    lang: str,
    job_id: str,
    update_cb: Callable[[str, int, str], None] | None,
    *,
    deadline: float | None = None,
    tracer: _JobTracer | None = None,
    fallback_reason: str = "",
) -> TrackBundle | None:
    import yt_dlp

    if is_cancelled(job_id):
        raise JobCancelled("cancelled")
    if deadline and time.monotonic() > deadline:
        raise CaptionTimeout("字幕获取超出时间预算")
    if update_cb:
        update_cb("LISTING_TRACKS", 40, "正在尝试备用来源（yt-dlp）查找字幕轨道…")

    sub_langs = (
        ["en", "en-*", "ru", "ru-*", "es", "es-*"]
        if lang == "auto"
        else [lang, f"{lang}-*"]
    )
    eff_proxy = get_effective_youtube_proxy()
    base_opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": sub_langs,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 16,
    }
    if eff_proxy:
        base_opts["proxy"] = eff_proxy
    # One extraction per attempt. The outer recovery loop handles transient
    # transport failures, but a verification challenge ends the current job.
    try:
        with yt_dlp.YoutubeDL(base_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
        if not isinstance(info, dict):
            raise InvalidTrack("未取得视频信息")
    except Exception as exc:
        code, _ = classify_caption_error(exc)
        if tracer:
            if not tracer.fallback_reason:
                tracer.fallback_reason = fallback_reason or f"{code}: {_sanitize_text(str(exc), 120)}"
            tracer.record(
                "LISTING_TRACKS", provider="yt-dlp",
                status="blocked" if code in _ACCESS_DENIALS else "error",
                error_code=code, exception_type=type(exc).__name__,
                fallback_reason=tracer.fallback_reason, detail=str(exc),
            )
        raise CaptionFetchError(code, asr.classify_ytdlp_error(str(exc)), detail=str(exc)) from exc

    title = str(info.get("title") or "").strip()
    channel = str(info.get("uploader") or info.get("channel") or "").strip()
    duration_ms = int((info.get("duration") or 0) * 1000)

    def _pick_formats(sub_map: dict | None, expected_base: str) -> tuple[str, list[dict]] | None:
        if not isinstance(sub_map, dict):
            return None
        matched_keys = [k for k in sub_map if _lang_rank(k, expected_base) >= 0]
        matched_keys.sort(key=lambda k: _lang_rank(k, expected_base))
        for k in matched_keys:
            fmts = [
                f for f in (sub_map.get(k) or [])
                if isinstance(f, dict) and f.get("url") and _is_valid_source_track(str(f["url"]), yt_id, expected_base)
            ]
            if fmts:
                return k, fmts
        return None

    detected_any = _detect_any_spoken_lang_from_ytdlp(info)
    ctx_pref = str((_ACTIVE_JOB_CTX.get() or {}).get("preferred_lang") or "")
    effective_lang = _detect_auto_lang_from_ytdlp(info, preferred_lang=ctx_pref) if lang == "auto" else lang
    if not effective_lang:
        return TrackBundle(
            video_id=yt_id,
            course_lang="ru",
            language_code="ru",
            is_generated=True,
            extractor_level="NO_CAPTIONS_META",
            title=title,
            channel=channel,
            duration_ms=duration_ms,
            job_id=job_id,
            detected_language=detected_any,
        )

    manual_pick = _pick_formats(info.get("subtitles"), effective_lang)
    auto_pick = _pick_formats(info.get("automatic_captions"), effective_lang)
    req_subs = list((info.get("requested_subtitles") or {}).keys())

    if tracer:
        tracer.record(
            "LISTING_TRACKS",
            provider="yt-dlp",
            status="ok",
            tracks_count=len(info.get("subtitles") or {}) + len(info.get("automatic_captions") or {}),
            fallback_reason=fallback_reason,
            detail=f"manual={1 if manual_pick else 0} auto={1 if auto_pick else 0} requested={req_subs}",
        )

    last_dl_status: int | None = None
    last_dl_error_code = ""

    def _download_fmts(fmts: list[dict], track_lang: str, is_generated: bool) -> tuple[list[ParsedCue], list[TimedWord]]:
        nonlocal last_dl_status, last_dl_error_code
        if last_dl_error_code in ("RATE_LIMITED", "REQUEST_BLOCKED"):
            return [], []
        # Prefer json3 & srv3 & vtt directly (preserve native word-level timestamps without FFmpeg dependency)
        priority = {"json3": 0, "srv3": 1, "vtt": 2, "srt": 3, "ttml": 4, "srv1": 5}
        ordered = sorted(fmts, key=lambda f: priority.get(str(f.get("ext", "")).lower(), 99))
        for f in ordered:
            if is_cancelled(job_id):
                raise JobCancelled("cancelled")
            if deadline and time.monotonic() > deadline:
                raise CaptionTimeout("下载字幕超时")
            ext = str(f.get("ext", "")).lower()
            if ext not in ("json3", "srv3", "vtt", "srt"):
                continue
            try:
                r = _httpx_get_youtube(
                    str(f["url"]),
                    timeout=httpx.Timeout(connect=CONNECT_TIMEOUT_SEC, read=READ_TIMEOUT_SEC, write=8.0, pool=8.0),
                    proxy=eff_proxy,
                    follow_redirects=True,
                )
                last_dl_status = r.status_code
                if r.status_code == 429:
                    last_dl_error_code = "RATE_LIMITED"
                    if tracer:
                        tracer.record(
                            "FETCHING_CAPTION_BODY",
                            provider=f"yt-dlp:{ext}",
                            status="blocked",
                            language_code=track_lang,
                            is_generated=is_generated,
                            is_translated=False,
                            body_requested=True,
                            http_status=429,
                            error_code="RATE_LIMITED",
                            detail="yt-dlp 字幕正文返回 HTTP 429，停止冗余重试",
                        )
                    break
                if r.status_code in (401, 403) or _looks_like_html_error(r.text):
                    last_dl_error_code = "REQUEST_BLOCKED"
                    if tracer:
                        tracer.record(
                            "FETCHING_CAPTION_BODY",
                            provider=f"yt-dlp:{ext}",
                            status="blocked",
                            language_code=track_lang,
                            is_generated=is_generated,
                            is_translated=False,
                            body_requested=True,
                            http_status=r.status_code,
                            error_code="REQUEST_BLOCKED",
                            detail="yt-dlp 字幕正文返回 HTML 错误页",
                        )
                    break
                if r.status_code != 200 or not r.text.strip():
                    last_dl_error_code = "CAPTION_BODY_EMPTY"
                    if tracer:
                        tracer.record(
                            "FETCHING_CAPTION_BODY",
                            provider=f"yt-dlp:{ext}",
                            status="empty",
                            language_code=track_lang,
                            is_generated=is_generated,
                            is_translated=False,
                            body_requested=True,
                            http_status=r.status_code,
                            cues_count=0,
                            valid_text_length=0,
                            error_code="CAPTION_BODY_EMPTY",
                        )
                    continue
                if ext == "json3" or r.text.lstrip().startswith("{"):
                    cues, words = parse_json3_payload(r.json())
                    if cues:
                        if tracer:
                            tracer.record(
                                "FETCHING_CAPTION_BODY",
                                provider="yt-dlp:json3",
                                status="ok",
                                language_code=track_lang,
                                is_generated=is_generated,
                                is_translated=False,
                                body_requested=True,
                                http_status=200,
                                cues_count=len(cues),
                                valid_text_length=sum(len(c.text) for c in cues),
                            )
                        return cues, words
                elif ext == "srv3":
                    cues, words = parse_srv3_payload(r.text)
                    if cues:
                        if tracer:
                            tracer.record(
                                "FETCHING_CAPTION_BODY",
                                provider="yt-dlp:srv3",
                                status="ok",
                                language_code=track_lang,
                                is_generated=is_generated,
                                is_translated=False,
                                body_requested=True,
                                http_status=200,
                                cues_count=len(cues),
                                valid_text_length=sum(len(c.text) for c in cues),
                                detail=f"fmt=srv3 words={len(words)}",
                            )
                        return cues, words
                elif ext == "vtt":
                    cues, words = parse_vtt_with_words(r.text)
                    if cues:
                        if tracer:
                            tracer.record(
                                "FETCHING_CAPTION_BODY",
                                provider="yt-dlp:vtt",
                                status="ok",
                                language_code=track_lang,
                                is_generated=is_generated,
                                is_translated=False,
                                body_requested=True,
                                http_status=200,
                                cues_count=len(cues),
                                valid_text_length=sum(len(c.text) for c in cues),
                                detail=f"fmt=vtt words={len(words)}",
                            )
                        return cues, words
                elif ext == "srt":
                    _, cues = parse_captions(r.text, "auto")
                    if cues:
                        if tracer:
                            tracer.record(
                                "FETCHING_CAPTION_BODY",
                                provider="yt-dlp:srt",
                                status="ok",
                                language_code=track_lang,
                                is_generated=is_generated,
                                is_translated=False,
                                body_requested=True,
                                http_status=200,
                                cues_count=len(cues),
                                valid_text_length=sum(len(c.text) for c in cues),
                            )
                        return cues, []
            except Exception as exc:
                code, _ = classify_caption_error(exc)
                last_dl_error_code = code
                if tracer:
                    tracer.record(
                        "FETCHING_CAPTION_BODY",
                        provider=f"yt-dlp:{ext}",
                        status="error",
                        language_code=track_lang,
                        is_generated=is_generated,
                        is_translated=False,
                        body_requested=True,
                        error_code=code,
                        exception_type=type(exc).__name__,
                        detail=str(exc),
                    )
                continue
        return [], []

    aux_zh: list[ParsedCue] = []
    aux_en: list[ParsedCue] = []

    def _load_manual_aux() -> None:
        zh_pick = _pick_formats(info.get("subtitles"), "zh")
        en_pick = None if effective_lang == "en" else _pick_formats(info.get("subtitles"), "en")
        if zh_pick:
            c, _ = _download_fmts(zh_pick[1], zh_pick[0], False)
            aux_zh.extend(c)
        if en_pick and last_dl_error_code not in ("RATE_LIMITED", "REQUEST_BLOCKED"):
            c, _ = _download_fmts(en_pick[1], en_pick[0], False)
            aux_en.extend(c)

    if manual_pick:
        if tracer:
            tracer.record(
                "SELECTING_TRACK",
                provider="yt-dlp",
                status="ok",
                language_code=manual_pick[0],
                is_generated=False,
                is_translated=False,
                selection_reason=f"备用引擎选择原语言人工字幕 ({manual_pick[0]})",
            )
        if update_cb:
            update_cb("FETCHING_CAPTION_BODY", 50, "正在通过备用来源获取人工字幕正文…")
        m_cues, m_words = _download_fmts(manual_pick[1], manual_pick[0], False)
        if m_cues:
            try:
                _load_manual_aux()
            except Exception:
                pass
            asr_words: list[TimedWord] = []
            if auto_pick and last_dl_error_code not in ("RATE_LIMITED", "REQUEST_BLOCKED") and (not deadline or time.monotonic() < deadline - 12):
                try:
                    _, asr_words = _download_fmts(auto_pick[1], auto_pick[0], True)
                except Exception:
                    asr_words = []
            if update_cb:
                update_cb("PROCESSING_SENTENCES", 68, "正在校验字幕并整理完整句子…")
            return _build_bundle_from_tracks(
                yt_id=yt_id,
                course_lang=effective_lang,
                track_lang=manual_pick[0],
                is_generated=False,
                extractor_level="L3_ytdlp_manual",
                raw_cues=m_cues,
                words=m_words,
                companion_asr_words=asr_words,
                aux_zh=aux_zh,
                aux_en=aux_en,
                title=title,
                channel=channel,
                duration_ms=duration_ms,
                job_id=job_id,
                tracer=tracer,
            )

    if auto_pick and last_dl_error_code not in ("RATE_LIMITED", "REQUEST_BLOCKED"):
        if tracer:
            tracer.record(
                "SELECTING_TRACK",
                provider="yt-dlp",
                status="ok",
                language_code=auto_pick[0],
                is_generated=True,
                is_translated=False,
                selection_reason=f"备用引擎选择原语言自动字幕 ({auto_pick[0]})",
            )
        if update_cb:
            update_cb("FETCHING_CAPTION_BODY", 52, "正在通过备用来源获取自动字幕正文…")
        a_cues, a_words = _download_fmts(auto_pick[1], auto_pick[0], True)
        if a_cues:
            try:
                _load_manual_aux()
            except Exception:
                pass
            if update_cb:
                update_cb("PROCESSING_SENTENCES", 68, "正在校验字幕并整理完整句子…")
            return _build_bundle_from_tracks(
                yt_id=yt_id,
                course_lang=effective_lang,
                track_lang=auto_pick[0],
                is_generated=True,
                extractor_level="L3_ytdlp_auto",
                raw_cues=a_cues,
                words=a_words,
                companion_asr_words=[],
                aux_zh=aux_zh,
                aux_en=aux_en,
                title=title,
                channel=channel,
                duration_ms=duration_ms,
                job_id=job_id,
                tracer=tracer,
            )

    if manual_pick or auto_pick:
        if last_dl_status == 429 or last_dl_error_code == "RATE_LIMITED":
            raise CaptionFetchError(
                "RATE_LIMITED",
                "已找到原语言字幕轨道，但 YouTube 字幕正文接口返回 429 限流。请稍后重试，或点击「粘贴 YouTube 文字记录」。",
            )
        if last_dl_error_code == "REQUEST_BLOCKED":
            raise CaptionFetchError(
                "REQUEST_BLOCKED",
                "已找到字幕轨道，但字幕正文被 YouTube 拦截。请稍后重试或点击「粘贴 YouTube 文字记录」。",
            )
        raise CaptionFetchError(
            "CAPTION_BODY_EMPTY",
            "已找到字幕轨道，但字幕正文返回为空，请稍后重试或点击「粘贴 YouTube 文字记录」。",
        )

    # No matching captions via yt-dlp -> update metadata context before checking L4 ASR
    return TrackBundle(
        video_id=yt_id,
        course_lang=effective_lang,
        language_code=effective_lang,
        is_generated=True,
        extractor_level="NO_CAPTIONS_META",
        title=title,
        channel=channel,
        duration_ms=duration_ms,
        job_id=job_id,
        detected_language=detected_any,
    )


def _fetch_ytdlp_word_stream(
    yt_id: str,
    lang: str,
    *,
    proxy: str = "",
    status_out: dict[str, Any] | None = None,
) -> list[TimedWord]:
    """Secondary best-effort word-level stream extractor via yt-dlp (json3/srv3/vtt, zero video download)."""
    import yt_dlp

    ydl_opts: dict[str, Any] = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": [lang, f"{lang}-*"],
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 12,
    }
    if proxy:
        ydl_opts["proxy"] = proxy

    info = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
    except Exception as exc:
        code, _ = classify_caption_error(exc)
        if status_out is not None and not status_out.get("error_code"):
            status_out["error_code"] = code
            status_out["detail"] = str(exc)[:200]
        return []
    if not isinstance(info, dict):
        return []

    sub_sources = [info.get("automatic_captions") or {}, info.get("subtitles") or {}]
    priority = {"json3": 0, "srv3": 1, "vtt": 2}
    for sub_map in sub_sources:
        if not isinstance(sub_map, dict):
            continue
        matched_keys = [k for k in sub_map if _lang_rank(k, lang) >= 0]
        matched_keys.sort(key=lambda k: _lang_rank(k, lang))
        for k in matched_keys:
            fmts = [
                f for f in (sub_map.get(k) or [])
                if isinstance(f, dict) and f.get("url") and str(f.get("ext", "")).lower() in priority
                and _is_valid_source_track(str(f["url"]), yt_id, lang)
            ]
            fmts.sort(key=lambda f: priority.get(str(f.get("ext", "")).lower(), 99))
            for f in fmts:
                ext = str(f.get("ext", "")).lower()
                try:
                    r = _httpx_get_youtube(
                        str(f["url"]),
                        timeout=httpx.Timeout(connect=CONNECT_TIMEOUT_SEC, read=14.0, write=6.0, pool=6.0),
                        proxy=proxy,
                        follow_redirects=True,
                    )
                    if r.status_code == 429:
                        if status_out is not None:
                            status_out["error_code"] = "RATE_LIMITED"
                            status_out["detail"] = "yt-dlp timedtext 返回 HTTP 429"
                        return []
                    if r.status_code != 200 or _looks_like_html_error(r.text):
                        if r.status_code in (401, 403) and status_out is not None and not status_out.get("error_code"):
                            status_out["error_code"] = "REQUEST_BLOCKED"
                        continue
                    if ext == "json3":
                        _, words = parse_json3_payload(r.json())
                    elif ext == "srv3":
                        _, words = parse_srv3_payload(r.text)
                    else:
                        _, words = parse_vtt_with_words(r.text)
                    if words:
                        return words
                except Exception:
                    continue
    return []


def retrieve_asr_word_stream(
    yt_id: str,
    lang: str,
    *,
    proxy: str | None = None,
    status_out: dict[str, Any] | None = None,
    allow_in_pytest: bool = False,
) -> list[TimedWord]:
    """Multi-tier best-effort fetch of native word-level offsets (YTA json3 -> yt-dlp json3/srv3/vtt)."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not allow_in_pytest:
        return []  # Offline tests supply word streams by replacing this fetcher.
    eff_proxy = get_effective_youtube_proxy() if proxy is None else (proxy or "").strip()
    yta_rate_limited = False
    try:
        with TimedSession(proxy=eff_proxy) as session:
            tracks = list(YouTubeTranscriptApi(http_client=session).list(yt_id))
            auto_opts = [t for t in tracks if _lang_rank(t.language_code, lang) >= 0 and t.is_generated]
            auto_opts.sort(key=lambda t: _lang_rank(t.language_code, lang))
            for t in auto_opts:
                try:
                    _, words, _ = _fetch_yta_track(session, t, yt_id)
                except IpBlocked as exc:
                    yta_rate_limited = True
                    if status_out is not None:
                        status_out["error_code"] = "RATE_LIMITED"
                        status_out["detail"] = str(exc)[:200]
                    return []
                except (PoTokenRequired, RequestBlocked) as exc:
                    if status_out is not None:
                        status_out["error_code"] = "REQUEST_BLOCKED"
                        status_out["detail"] = str(exc)[:200]
                    return []
                if words:
                    return words
    except IpBlocked as exc:
        yta_rate_limited = True
        if status_out is not None:
            status_out["error_code"] = "RATE_LIMITED"
            status_out["detail"] = str(exc)[:200]
        return []
    except Exception as exc:
        code, _ = classify_caption_error(exc)
        if status_out is not None and not status_out.get("error_code"):
            status_out["error_code"] = code
            status_out["detail"] = str(exc)[:200]
        if code in {"RATE_LIMITED", "REQUEST_BLOCKED", "LOGIN_REQUIRED"}:
            return []

    if not yta_rate_limited:
        words = _fetch_ytdlp_word_stream(yt_id, lang, proxy=eff_proxy, status_out=status_out)
        if words:
            return words
    return []


def _probe_auto_lang_from_yta(
    yt_id: str,
    *,
    proxy: str | None = None,
    allow_in_pytest: bool = False,
    preferred_lang: str = "",
) -> tuple[str, dict[str, Any]]:
    """Fast, locale-neutral spoken-language probe via Innertube track metadata.
    Prevents watch-page `hl=en` defaults from selecting a translated English subtitle
    on Russian/Spanish videos when `lang == 'auto'`."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not allow_in_pytest:
        # Still run when a unit test explicitly monkeypatches YouTubeTranscriptApi.
        if getattr(YouTubeTranscriptApi, "__module__", "").startswith("youtube_transcript_api"):
            return "", {}
    eff_proxy = get_effective_youtube_proxy() if proxy is None else (proxy or "").strip()
    try:
        with TimedSession(proxy=eff_proxy) as session:
            tracks = list(YouTubeTranscriptApi(http_client=session).list(yt_id))
            if session.actual_id and session.actual_id != yt_id:
                return "", {}
            detected = _detect_auto_lang_from_yta(
                tracks,
                title=session.title,
                channel=session.channel or "",
                preferred_lang=preferred_lang,
            )
            meta = {
                "title": session.title or "",
                "channel": session.channel or "",
                "duration_ms": session.duration or 0,
            }
            # Creator-uploaded subtitles may be translations. Keep auto detection
            # open until we can inspect the public transcript and audio metadata.
            if not any(t.is_generated for t in tracks):
                return "", meta
            return detected, meta
    except Exception as exc:
        code, message = classify_caption_error(exc)
        if code in _ACCESS_DENIALS:
            raise CaptionFetchError(code, message) from exc
        return "", {}


def retrieve(yt: str, lang: str):
    """Unified multi-provider YouTube caption retriever:
    Public watch-page transcript (whole-second starts and inferred ends), then:
    Provider 1: youtube-transcript-api (original manual -> original auto; stops IMMEDIATELY once valid basic captions obtained!)
    Provider 2: yt-dlp subtitle fallback (invoked ONLY if Provider 1 fails to get valid basic captions)
    Provider 3: faster-whisper local ASR (ONLY when video genuinely has no captions and audio is legally accessible)
    """
    ctx = _ACTIVE_JOB_CTX.get() or {}
    job_id = str(ctx.get("job_id") or uuid4().hex)
    update_cb: Callable[[str, int, str], None] | None = ctx.get("update_cb")
    tracer: _JobTracer | None = ctx.get("tracer")
    allow_lang_reconcile = bool(ctx.get("allow_lang_reconcile", False))
    preferred_lang = str(ctx.get("preferred_lang") or "")
    hint_title = str(ctx.get("video_title") or "")
    hint_channel = str(ctx.get("video_channel") or "")
    deadline = time.monotonic() + CAPTION_BUDGET_SEC
    lang_label = _lang_label(lang)

    if is_cancelled(job_id):
        raise JobCancelled("cancelled")
    eff_proxy = get_effective_youtube_proxy()
    probed_meta: dict[str, Any] = {}
    panel_pref_lang = preferred_lang
    if lang == "auto":
        if update_cb:
            update_cb("FETCHING_METADATA", 8, "正在识别视频原语言轨道…")
        probed_lang, probed_meta = _probe_auto_lang_from_yta(yt, proxy=eff_proxy, preferred_lang=preferred_lang)
        if probed_lang in SUPPORTED_LANGS:
            lang = probed_lang
            lang_label = _lang_label(lang)
            if tracer:
                tracer.detected_language = probed_lang
                tracer.record(
                    "FETCHING_METADATA",
                    provider="youtube-transcript-api",
                    status="ok",
                    language_code=probed_lang,
                    detail=f"自动识别视频原语言为 {probed_lang}（按原语言界面读取字幕）",
                )
        else:
            meta_hint = youtube_panel._infer_spoken_lang_from_meta(
                str(probed_meta.get("title") or hint_title),
                channel=str(probed_meta.get("channel") or hint_channel),
                available_langs=SUPPORTED_LANGS,
            )
            if meta_hint in SUPPORTED_LANGS:
                panel_pref_lang = meta_hint
    if is_cancelled(job_id):
        raise JobCancelled("cancelled")
    if update_cb:
        update_cb("FETCHING_METADATA", 10, f"正在读取 YouTube 公开的{lang_label}文字记录…")
    try:
        def _call_read_panel(target_lang: str):
            kwargs: dict[str, Any] = {}
            if eff_proxy:
                kwargs["proxy"] = eff_proxy
            if target_lang == "auto" and panel_pref_lang in SUPPORTED_LANGS:
                try:
                    import inspect
                    if "preferred_lang" in inspect.signature(youtube_panel.read_panel).parameters:
                        kwargs["preferred_lang"] = panel_pref_lang
                except (TypeError, ValueError):
                    pass
            return youtube_panel.read_panel(yt, target_lang, lambda: is_cancelled(job_id), **kwargs)

        try:
            cues, title, channel, duration, panel_track = _call_read_panel(lang)
        except youtube_panel.PanelLanguageMismatch as mm:
            det_lang = base(mm.detected_lang)
            if allow_lang_reconcile and det_lang in SUPPORTED_LANGS and det_lang != lang:
                if tracer:
                    tracer.detected_language = det_lang
                    tracer.record(
                        "SELECTING_TRACK",
                        provider="youtube_panel",
                        status="ok",
                        language_code=det_lang,
                        detail=f"空课程原语种自动校准：{lang} -> {det_lang}",
                    )
                if update_cb:
                    update_cb("FETCHING_METADATA", 15, f"检测到视频原语言为{_lang_label(det_lang)}，自动切换并读取文字记录…")
                lang = det_lang
                lang_label = _lang_label(lang)
                cues, title, channel, duration, panel_track = _call_read_panel(det_lang)
            else:
                raise
        if is_cancelled(job_id):
            raise JobCancelled("cancelled")
        title = title or str(probed_meta.get("title") or "")
        channel = channel or str(probed_meta.get("channel") or "")
        duration = duration or int(probed_meta.get("duration_ms") or 0)
        track, generated, _ = panel_track
        effective_lang = base(track) if lang == "auto" else lang
        if effective_lang not in SUPPORTED_LANGS:
            cue_sample = " ".join(c.text for c in cues[:25])
            cue_guess = youtube_panel._guess_text_language(cue_sample)
            effective_lang = (
                cue_guess
                if cue_guess in SUPPORTED_LANGS
                else (panel_pref_lang if panel_pref_lang in SUPPORTED_LANGS else ("en" if lang == "auto" else lang))
            )
        if tracer:
            tracer.record("FETCHING_CAPTION_BODY", provider="youtube_panel", status="ok",
                          language_code=track, cues_count=len(cues), body_requested=True,
                          is_generated=generated,
                          detail="公开文字记录，结束时间为估算" if generated is not None else f"公开{_lang_label(effective_lang)}文字记录，人工或自动轨道未标明，结束时间为估算")
        if update_cb:
            update_cb("PROCESSING_SENTENCES", 62, f"已读取 {len(cues)} 段文字记录，正在整理句子…")
        panel_word_stream: list[TimedWord] = []
        if not is_cancelled(job_id):
            panel_word_stream = retrieve_asr_word_stream(yt, effective_lang)
        bundle = _build_bundle_from_tracks(
            yt_id=yt, course_lang=effective_lang, track_lang=track, is_generated=generated,
            extractor_level="youtube_panel", raw_cues=cues, words=[], companion_asr_words=panel_word_stream,
            aux_zh=[], aux_en=[], title=title, channel=channel, duration_ms=duration,
            job_id=job_id, tracer=tracer,
        )
        panel_originals = [w for s in bundle.sentences for w in s.words if w.timing_source in REAL]
        panel_report = SentenceIntegrityValidator().validate(bundle.raw_cues, bundle.sentences, panel_originals)
        panel_hard_issues = [
            issue for issue in (panel_report.get("issues") or [])
            if issue not in ("orphan conjunction", "merged dialogue", "sentence exceeds hard limit")
        ]
        if panel_hard_issues:
            raise InvalidTrack(f"YouTube 文字记录完整性校验未通过 ({', '.join(panel_hard_issues)})")
        if bundle.word_timing_source == "caption" and bundle.word_timing_coverage > 0:
            bundle.verification_summary = (
                f"YouTube 文字记录 · {len(bundle.sentences)} 句 · "
                f"已对齐原生词级时间戳 ({int(round(bundle.word_timing_coverage * 100))}%)"
            )
        else:
            has_subsec = any((c.start_ms % 1000) != 0 for c in cues)
            precision_tag = "毫秒级段首锚点，结束时间为估算" if has_subsec else "整秒起点，结束时间为估算"
            bundle.verification_summary = f"YouTube 文字记录 · {len(bundle.sentences)} 句 · {precision_tag}"
        if tracer:
            tracer.final_source = f"youtube_panel ({track})"
        return bundle
    except (JobCancelled, InterruptedError):
        raise JobCancelled("cancelled")
    except youtube_panel.PanelLanguageMismatch as mm:
        det_base = base(mm.detected_lang)
        if tracer:
            tracer.detected_language = det_base
            tracer.record(
                "SELECTING_TRACK",
                provider="youtube_panel",
                status="empty",
                language_code=det_base,
                error_code="LANGUAGE_NOT_FOUND",
                detail=f"公开页面确认视频原语言为 {det_base}，与课程语言 {lang} 不符，已跳过冗余抓取与本地转写",
            )
        det_label = _lang_label(det_base)
        raise CaptionFetchError(
            "LANGUAGE_NOT_FOUND",
            f"检测到该视频原语言为{det_label}，与当前课程语言（{lang_label}）不符。可点击「切换为{det_label}并获取」，或手动导入字幕。",
            detected_language=det_base,
        ) from mm
    except youtube_panel.PanelProxyError as exc:
        message = "代理连接失败，请检查「设置 → 代理」中的代理地址与端口是否可用，或清空代理改用直连。"
        if tracer:
            tracer.record(
                "FETCHING_CAPTION_BODY",
                provider="youtube_panel",
                status="error",
                error_code="PROXY_ERROR",
                detail=f"{message} ({_sanitize_text(str(exc), 80)})",
            )
        raise CaptionFetchError("PROXY_ERROR", message, detail=str(exc)) from exc
    except youtube_panel.PanelRestricted as exc:
        reason = str(exc)
        code = "RATE_LIMITED" if reason == "HTTP 429" else "REQUEST_BLOCKED"
        descriptions = {
            "HTTP 429": "YouTube 暂时限流，请稍后重试，或点击「粘贴 YouTube 文字记录」。",
            "HTTP 401": "YouTube 要求身份验证，匿名访问未获授权。",
            "HTTP 403": "YouTube 拒绝了公开页面请求。可粘贴 YouTube 文字记录。",
            "LOGIN_REQUIRED": "YouTube 要求登录或人机验证，已停止自动获取。可导入字幕或粘贴文字记录。",
            "AGE_CHECK_REQUIRED": "YouTube 要求年龄验证，无法匿名读取。",
            "CONTENT_CHECK_REQUIRED": "YouTube 要求确认内容，无法匿名读取。",
        }
        message = descriptions.get(reason, "YouTube 要求访问验证，已停止自动获取。")
        if tracer:
            tracer.record("FETCHING_CAPTION_BODY", provider="youtube_panel", status="blocked",
                          error_code=code, detail=message,
                          http_status=int(reason[-3:]) if reason.startswith("HTTP ") and reason[-3:].isdigit() else None)
        raise CaptionFetchError(code, message) from exc
    except Exception as exc:
        if tracer:
            tracer.record("FETCHING_CAPTION_BODY", provider="youtube_panel", status="error",
                          exception_type=type(exc).__name__,
                          detail=str(exc) if isinstance(exc, (youtube_panel.PanelInvalid, InvalidTrack)) else "未取得完整的原语言文字记录，检查独立字幕轨")
    if update_cb:
        update_cb("FETCHING_METADATA", 10, "正在读取视频信息…")
    # Caption listings already carry the title and channel. Defer oEmbed to
    # successful but incomplete listings instead of blocking every first attempt.
    title = channel = ""
    duration_ms = 0

    if is_cancelled(job_id):
        raise JobCancelled("cancelled")
    if update_cb:
        update_cb("LISTING_TRACKS", 20, f"正在查找{lang_label}字幕…")

    p1_fallback_reason = ""
    p1_error_code = ""
    p1_no_captions = False
    detected_spoken_lang = ""

    try:
        with TimedSession() as session:
            tracks = list(YouTubeTranscriptApi(http_client=session).list(yt))
            if session.actual_id and session.actual_id != yt:
                raise InvalidTrack("视频 ID 不匹配")
            duration_ms = session.duration or 0
            title = session.title or title
            channel = session.channel or channel

            detected_spoken_lang = _detect_any_spoken_lang_from_yta(tracks, title=title, channel=channel)
            p1_lang = (
                _detect_auto_lang_from_yta(tracks, title=title, channel=channel, preferred_lang=preferred_lang)
                if lang == "auto"
                else lang
            )
            p1_lang_label = _lang_label(p1_lang or lang)
            ordered_candidates = select_original_language_track(tracks, p1_lang, yt) if p1_lang else []
            manual_cnt = sum(1 for t, _ in ordered_candidates if not t.is_generated)
            auto_cnt = sum(1 for t, _ in ordered_candidates if t.is_generated)
            avail_langs = [f"{t.language_code}{'(auto)' if t.is_generated else ''}" for t in tracks[:8]]

            if tracer:
                tracer.record(
                    "LISTING_TRACKS",
                    provider="youtube-transcript-api",
                    status="ok",
                    tracks_count=len(tracks),
                    detail=f"lang={p1_lang or lang} manual={manual_cnt} auto={auto_cnt} avail={','.join(avail_langs)}",
                )

            if not ordered_candidates:
                p1_error_code = "LANGUAGE_NOT_FOUND"
                p1_fallback_reason = f"youtube-transcript-api 未找到{p1_lang_label}原语言轨道 (avail={','.join(avail_langs)})"
                if tracer:
                    tracer.record(
                        "SELECTING_TRACK",
                        provider="youtube-transcript-api",
                        status="empty",
                        error_code="LANGUAGE_NOT_FOUND",
                        fallback_reason=p1_fallback_reason,
                        detail=p1_fallback_reason,
                    )
            else:
                for cand_track, reason in ordered_candidates:
                    if is_cancelled(job_id):
                        raise JobCancelled("cancelled")
                    if time.monotonic() > deadline:
                        raise CaptionTimeout("字幕下载超时")

                    kind_label = "自动" if cand_track.is_generated else "人工"
                    if tracer:
                        tracer.record(
                            "SELECTING_TRACK",
                            provider="youtube-transcript-api",
                            status="ok",
                            language_code=cand_track.language_code,
                            is_generated=bool(cand_track.is_generated),
                            is_translated=False,
                            selection_reason=reason,
                        )
                    if update_cb:
                        update_cb("FETCHING_CAPTION_BODY", 32, f"已找到{p1_lang_label}{kind_label}字幕，正在获取字幕正文…")

                    try:
                        cues, words, _fmt_used = _fetch_yta_track(
                            session,
                            cand_track,
                            yt,
                            tracer=tracer,
                            provider_label="youtube-transcript-api",
                        )
                        if not cues:
                            raise CaptionBodyEmpty("字幕轨道存在，但正文为空")

                        if update_cb:
                            update_cb("PROCESSING_SENTENCES", 62, f"正在校验字幕并整理完整句子…")

                        # Enhancement-only companion tracks: ONLY fetched AFTER primary body succeeds, strictly non-fatal!
                        aux_zh: list[ParsedCue] = []
                        aux_en: list[ParsedCue] = []
                        companion_asr_words: list[TimedWord] = []
                        if time.monotonic() < deadline - 15:
                            stop_extras = False
                            if not cand_track.is_generated:
                                auto_companions = [t for t, _ in ordered_candidates if t.is_generated]
                                if auto_companions:
                                    try:
                                        _, companion_asr_words, _ = _fetch_yta_track(session, auto_companions[0], yt)
                                    except (IpBlocked, PoTokenRequired, RequestBlocked):
                                        stop_extras = True
                                    except Exception:
                                        companion_asr_words = []
                            aux_pairs = (("zh", aux_zh),) if p1_lang == "en" else (("zh", aux_zh), ("en", aux_en))
                            for aux_lang, dest in aux_pairs:
                                if stop_extras:
                                    break
                                aux_cands = [
                                    t for t in tracks
                                    if base(t.language_code) == aux_lang
                                    and not t.is_generated
                                    and _is_valid_source_track(getattr(t, "_url", ""), yt, t.language_code)
                                ]
                                if aux_cands:
                                    try:
                                        ac, _, _ = _fetch_yta_track(session, aux_cands[0], yt)
                                        dest.extend(ac)
                                    except (IpBlocked, PoTokenRequired, RequestBlocked):
                                        break
                                    except Exception:
                                        pass

                        if not title and time.monotonic() < deadline - 6:
                            meta = fetch_youtube_metadata(yt)
                            title = meta["title"]
                            channel = channel or meta["channel"]
                        bundle = _build_bundle_from_tracks(
                            yt_id=yt,
                            course_lang=p1_lang,
                            track_lang=cand_track.language_code,
                            is_generated=bool(cand_track.is_generated),
                            extractor_level="L2_auto" if cand_track.is_generated else "L1_manual",
                            raw_cues=cues,
                            words=words,
                            companion_asr_words=companion_asr_words,
                            aux_zh=aux_zh,
                            aux_en=aux_en,
                            title=title,
                            channel=channel,
                            duration_ms=duration_ms,
                            job_id=job_id,
                            tracer=tracer,
                        )
                        if tracer:
                            tracer.final_source = f"youtube-transcript-api ({'auto' if cand_track.is_generated else 'manual'}:{cand_track.language_code})"
                        # IMMEDIATELY return once Provider 1 obtains & validates basic captions — NEVER invoke yt-dlp!
                        return bundle
                    except (IpBlocked, PoTokenRequired, RequestBlocked) as exc:
                        code, _ = classify_caption_error(exc)
                        p1_error_code = code
                        p1_fallback_reason = f"youtube-transcript-api 正文获取受限 ({code}: {type(exc).__name__})"
                        break
                    except (JobCancelled, CaptionTimeout):
                        raise
                    except InvalidTrack as exc:
                        # A malformed manual track must not disqualify an independent
                        # auto track. Each candidate still undergoes the same validation.
                        p1_error_code = "VALIDATION_FAILED"
                        p1_fallback_reason = f"{kind_label}字幕校验未通过"
                        if tracer:
                            tracer.record("VALIDATING_CAPTIONS", provider="youtube-transcript-api", status="error",
                                          language_code=cand_track.language_code, error_code=p1_error_code,
                                          detail=str(exc))
                        continue
                    except Exception as exc:
                        code, _ = classify_caption_error(exc)
                        p1_error_code = code
                        p1_fallback_reason = f"youtube-transcript-api 正文获取失败 ({code}: {type(exc).__name__})"
                        if code in _ACCESS_DENIALS:
                            break
                        continue
    except TranscriptsDisabled as exc:
        p1_no_captions = True
        p1_error_code = "NO_CAPTIONS"
        p1_fallback_reason = "youtube-transcript-api 显示该视频已关闭字幕"
        if tracer:
            tracer.record("LISTING_TRACKS", provider="youtube-transcript-api", status="empty", error_code="NO_CAPTIONS", exception_type=type(exc).__name__, fallback_reason=p1_fallback_reason)
    except NoTranscriptFound as exc:
        p1_error_code = "LANGUAGE_NOT_FOUND"
        p1_fallback_reason = f"youtube-transcript-api 未找到{lang_label}字幕"
        if tracer:
            tracer.record("LISTING_TRACKS", provider="youtube-transcript-api", status="empty", error_code="LANGUAGE_NOT_FOUND", exception_type=type(exc).__name__, fallback_reason=p1_fallback_reason)
    except (IpBlocked, PoTokenRequired, RequestBlocked) as exc:
        p1_error_code, _ = classify_caption_error(exc)
        p1_fallback_reason = f"youtube-transcript-api 列表查询受限 ({p1_error_code})"
        if tracer:
            tracer.record("LISTING_TRACKS", provider="youtube-transcript-api", status="blocked", error_code=p1_error_code, exception_type=type(exc).__name__, fallback_reason=p1_fallback_reason)
    except VideoUnavailable as exc:
        raise CaptionFetchError("VIDEO_UNAVAILABLE", "视频不可访问、已删除或已下架。") from exc
    except (InvalidTrack, JobCancelled, CaptionTimeout):
        raise
    except Exception as exc:
        p1_error_code, _ = classify_caption_error(exc)
        p1_fallback_reason = f"youtube-transcript-api 异常 ({p1_error_code}: {type(exc).__name__})"
        if tracer:
            tracer.record("LISTING_TRACKS", provider="youtube-transcript-api", status="error", error_code=p1_error_code, exception_type=type(exc).__name__, fallback_reason=p1_fallback_reason, detail=str(exc))

    if p1_error_code == "RATE_LIMITED":
        raise CaptionFetchError(
            "RATE_LIMITED",
            "YouTube 字幕接口返回 429 限流，请稍后重试。",
            detail=p1_fallback_reason,
        )

    if p1_error_code in _ACCESS_DENIALS:
        raise CaptionFetchError(
            p1_error_code, "YouTube 要求访问验证，已停止自动获取。可导入字幕或粘贴文字记录。",
            detail=p1_fallback_reason,
        )

    def _raise_language_mismatch(det_lang: str) -> None:
        det_base = base(det_lang)
        if tracer:
            tracer.detected_language = det_base
            tracer.record(
                "SELECTING_TRACK",
                provider="language_guard",
                status="empty",
                language_code=det_base,
                error_code="LANGUAGE_NOT_FOUND",
                detail=f"视频原语言为 {det_base}，与课程语言 {lang} 不符，已跳过冗余抓取与错误语种的本地语音转写",
            )
        if det_base in SUPPORTED_LANGS:
            det_label = _lang_label(det_base)
            raise CaptionFetchError(
                "LANGUAGE_NOT_FOUND",
                f"检测到该视频原语言为{det_label}，与当前课程语言（{lang_label}）不符。可点击「切换为{det_label}并获取」，或手动导入字幕。",
                detected_language=det_base,
            )
        raise CaptionFetchError(
            "LANGUAGE_NOT_FOUND",
            f"检测到该视频原语言为 {det_base}，未提供{lang_label}原语言字幕轨道，请点击「粘贴 YouTube 文字记录」或「导入字幕」。",
            detected_language=det_base,
        )

    # Fast-fail when Provider 1 already listed tracks and confirmed the video's spoken language differs.
    if (
        p1_error_code == "LANGUAGE_NOT_FOUND"
        and lang != "auto"
        and detected_spoken_lang
        and base(detected_spoken_lang) != base(lang)
    ):
        _raise_language_mismatch(detected_spoken_lang)

    ytdlp_res = _retrieve_via_ytdlp(
        yt, lang, job_id, update_cb, deadline=deadline, tracer=tracer,
        fallback_reason=p1_fallback_reason,
    )
    if ytdlp_res and ytdlp_res.extractor_level != "NO_CAPTIONS_META":
        if tracer:
            tracer.final_source = f"yt-dlp ({ytdlp_res.extractor_level}:{ytdlp_res.language_code})"
        return ytdlp_res
    if ytdlp_res and ytdlp_res.extractor_level == "NO_CAPTIONS_META":
        title = ytdlp_res.title or title
        channel = ytdlp_res.channel or channel
        duration_ms = ytdlp_res.duration_ms or duration_ms
        if ytdlp_res.detected_language:
            detected_spoken_lang = ytdlp_res.detected_language

    # Guard 1: NEVER run local ASR forcing a wrong language when YouTube already confirmed the video's spoken language differs!
    if lang != "auto" and detected_spoken_lang and base(detected_spoken_lang) != base(lang):
        _raise_language_mismatch(detected_spoken_lang)

    # Provider 3: Local CPU INT8 / GPU faster-whisper or Cloud ASR (ONLY when video genuinely lacks matching captions!)
    has_cloud_asr = asr._cloud_provider() is not None
    if (os.environ.get("SLUSHAY_DISABLE_ASR") == "1" and not has_cloud_asr) or (
        os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("SLUSHAY_ALLOW_TEST_ASR") != "1"
    ):
        if p1_no_captions:
            raise CaptionFetchError("NO_CAPTIONS", "该视频未提供字幕，且当前未启用本地自动语音转写。可导入本地音视频转写或手动粘贴文字记录。")
        raise CaptionFetchError("LANGUAGE_NOT_FOUND", f"该视频未提供{lang_label}原语言字幕轨道，可点击「粘贴 YouTube 文字记录」或导入字幕。")

    # Guard 2: Avoid silently freezing CPU for 15–40 minutes on long captionless videos.
    asr_device, _ = asr._detect_asr_device()
    try:
        max_cpu_sec = int(os.environ.get("SLUSHAY_ASR_MAX_CPU_DURATION_SEC", "1200") or "1200")
    except ValueError:
        max_cpu_sec = 1200

    def _guard_cpu_asr_duration(dur_ms_check: int) -> None:
        if not has_cloud_asr and asr_device == "cpu" and max_cpu_sec > 0 and dur_ms_check > max_cpu_sec * 1000:
            dur_min = max(1, round(dur_ms_check / 60000))
            lim_min = max(1, max_cpu_sec // 60)
            if tracer:
                tracer.record(
                    "TRANSCRIBING",
                    provider="asr_guard",
                    status="empty",
                    error_code="NO_CAPTIONS",
                    detail=f"视频时长 {dur_min} 分钟超过 CPU 自动转写上限 ({lim_min} 分钟)，已跳过",
                )
            raise CaptionFetchError(
                "NO_CAPTIONS",
                f"该视频无可用字幕且时长约 {dur_min} 分钟，超过 CPU 自动转写上限（{lim_min} 分钟），已避免长时间卡顿。建议导入 SRT/VTT 字幕或使用「本地音视频转写」。",
            )

    _guard_cpu_asr_duration(duration_ms)

    if update_cb:
        update_cb("TRANSCRIBING", 30, f"该视频暂无{lang_label}字幕，正在尝试获取音轨用于语音转写…")

    audio_path = None
    try:
        audio_path, dl_meta = asr.download_youtube_audio(yt, job_id, proxy=get_effective_youtube_proxy())
        title = dl_meta.get("title") or title
        channel = dl_meta.get("channel") or channel
        duration_ms = dl_meta.get("duration_ms") or duration_ms
        _guard_cpu_asr_duration(duration_ms)
        if update_cb:
            update_cb("TRANSCRIBING", 38, "音轨就绪，正在执行语音转写…")

        def _asr_prog(pct: int, msg: str) -> None:
            if update_cb:
                scaled = 38 + int(pct * 0.36)
                update_cb("TRANSCRIBING", scaled, msg)

        # Never hardcode English when lang == 'auto' — let Whisper auto-detect spoken language
        # (or honor clear Cyrillic/Spanish metadata cues) so Russian videos never turn into EN+ZH!
        req_asr_lang = lang
        if req_asr_lang == "auto":
            meta_asr_guess = youtube_panel._infer_spoken_lang_from_meta(
                title or hint_title,
                channel=channel or hint_channel,
                available_langs=SUPPORTED_LANGS,
            )
            if meta_asr_guess in SUPPORTED_LANGS:
                req_asr_lang = meta_asr_guess
        asr_lang_res: dict[str, Any] = {}
        raw_cues, words, dur_out, avg_conf, engine = asr.transcribe_audio_auto(
            audio_path,
            req_asr_lang,
            duration_ms=duration_ms,
            progress_cb=_asr_prog,
            cancel_check=lambda: is_cancelled(job_id),
            language_result=asr_lang_res,
        )
        duration_ms = dur_out or duration_ms
        if not raw_cues or not words:
            raise CaptionFetchError("TRANSCRIPTION_UNAVAILABLE", "语音转写未能检测到可辨识的对应语言语音内容。")

        if req_asr_lang == "auto":
            det_asr = base(str(asr_lang_res.get("detected_language") or ""))
            cue_sample = " ".join(c.text for c in raw_cues[:25])
            cue_guess = youtube_panel._guess_text_language(cue_sample)
            if det_asr in SUPPORTED_LANGS:
                asr_lang = det_asr
            elif cue_guess in SUPPORTED_LANGS:
                asr_lang = cue_guess
            elif preferred_lang in SUPPORTED_LANGS:
                asr_lang = preferred_lang
            else:
                asr_lang = "en"
        else:
            asr_lang = req_asr_lang

        used_provider = str(asr_lang_res.get("asr_provider") or engine or "local")
        used_model = str(asr_lang_res.get("asr_model") or (asr._resolve_model_size() if engine == "local" else ""))
        used_beam = int(asr_lang_res.get("asr_beam_size") or 0)
        used_conf = asr_lang_res.get("asr_avg_confidence")
        if not isinstance(used_conf, (int, float)):
            used_conf = float(avg_conf) if isinstance(avg_conf, (int, float)) else 0.0
        ext_level = "L4_local_asr" if engine == "local" else f"L4_{engine}_asr"
        sentences = SemanticSentenceSegmenter(asr_lang).segment(raw_cues, words, strict_words=False)
        model_label = used_model or ("faster-whisper" if engine == "local" else engine)
        bundle = TrackBundle(
            video_id=yt,
            course_lang=asr_lang,
            language_code=asr_lang,
            is_generated=True,
            extractor_level=ext_level,
            title=title,
            channel=channel,
            duration_ms=duration_ms,
            raw_cues=raw_cues,
            sentences=sentences,
            verification_level="stageC_local_asr" if engine == "local" else "stageC_cloud_asr",
            verification_summary=f"语音转写 ({model_label} · {len(sentences)} 句 · 置信度 {int(float(used_conf) * 100)}%)",
            word_timing_source="asr",
            word_timing_coverage=1.0,
            job_id=job_id,
            asr_model=used_model,
        )
        _verify_bundle_stage1(bundle, tracer=tracer)
        if tracer:
            tracer.set_asr_meta(
                provider=used_provider,
                model=used_model,
                avg_confidence=float(used_conf),
                beam_size=used_beam,
            )
            tracer.final_source = f"{used_provider}_asr ({model_label})"
        return bundle
    finally:
        asr.cleanup_audio_file(audio_path)


def has_valid_cached_captions(conn: sqlite3.Connection, video_id: int) -> bool:
    """Provider 0 integrity check: confirm valid persisted basic captions exist locally."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS cnt,
               SUM(CASE WHEN TRIM(COALESCE(text_ru, '')) != '' AND start_ms >= 0 AND end_ms > start_ms THEN 1 ELSE 0 END) AS valid_cnt
        FROM sentences
        WHERE video_id = ?
        """,
        (video_id,),
    ).fetchone()
    return bool(row and row["cnt"] > 0 and row["cnt"] == row["valid_cnt"])


def _serialize_cues(cues: list[ParsedCue]) -> str:
    return json.dumps(
        [
            [c.cue_index, c.start_ms, c.end_ms, c.text, 1 if c.inferred_end else 0]
            for c in cues
        ],
        ensure_ascii=False,
    )


def _deserialize_cues(raw: str) -> list[ParsedCue]:
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    out: list[ParsedCue] = []
    for item in items:
        if isinstance(item, list) and len(item) >= 4:
            out.append(
                ParsedCue(
                    cue_index=int(item[0]),
                    start_ms=int(item[1]),
                    end_ms=int(item[2]),
                    text=str(item[3]),
                    inferred_end=bool(item[4]) if len(item) >= 5 else False,
                )
            )
    return out


def _serialize_words(bundle: TrackBundle) -> str:
    words: list[list[Any]] = []
    for s in bundle.sentences:
        for w in s.words:
            if w.timing_source in ("caption", "aligned", "asr"):
                words.append([w.text, w.start_ms, w.end_ms, w.timing_source, w.confidence])
    return json.dumps(words, ensure_ascii=False)


def _deserialize_words(raw: str) -> list[TimedWord]:
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    out: list[TimedWord] = []
    for item in items:
        if isinstance(item, list) and len(item) >= 4:
            out.append(
                TimedWord(
                    text=str(item[0]),
                    start_ms=int(item[1]),
                    end_ms=int(item[2]),
                    timing_source=str(item[3]),
                    confidence=float(item[4]) if len(item) >= 5 else 0.9,
                )
            )
    return out


def save_caption_cache(conn: sqlite3.Connection, bundle: TrackBundle) -> None:
    """Persist validated raw cues & native word timings by (youtube_id, language_code)."""
    if not bundle.video_id or not bundle.raw_cues or bundle.course_lang not in SUPPORTED_LANGS:
        return
    now = utc_now()
    gen_val = None if bundle.is_generated is None else (1 if bundle.is_generated else 0)
    cache_ext_level = bundle.extractor_level
    if bundle.asr_model and cache_ext_level.endswith("_asr") and "@" not in cache_ext_level:
        cache_ext_level = f"{cache_ext_level}@{bundle.asr_model}"
    conn.execute(
        """
        INSERT INTO main.caption_cache (
            youtube_id, language_code, track_lang, is_generated, extractor_level,
            title, channel, duration_ms, raw_cues_json, words_json,
            aux_zh_json, aux_en_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, youtube_id, language_code) DO UPDATE SET
            track_lang = excluded.track_lang,
            is_generated = excluded.is_generated,
            extractor_level = excluded.extractor_level,
            title = COALESCE(NULLIF(excluded.title, ''), caption_cache.title),
            channel = COALESCE(NULLIF(excluded.channel, ''), caption_cache.channel),
            duration_ms = CASE WHEN excluded.duration_ms > 0 THEN excluded.duration_ms ELSE caption_cache.duration_ms END,
            raw_cues_json = excluded.raw_cues_json,
            words_json = CASE
                WHEN LENGTH(excluded.words_json) > 2 THEN excluded.words_json
                ELSE caption_cache.words_json
            END,
            aux_zh_json = CASE
                WHEN LENGTH(excluded.aux_zh_json) > 2 THEN excluded.aux_zh_json
                ELSE caption_cache.aux_zh_json
            END,
            aux_en_json = CASE
                WHEN LENGTH(excluded.aux_en_json) > 2 THEN excluded.aux_en_json
                ELSE caption_cache.aux_en_json
            END,
            updated_at = excluded.updated_at
        """,
        (
            bundle.video_id,
            bundle.course_lang,
            bundle.language_code,
            gen_val,
            cache_ext_level,
            bundle.title,
            bundle.channel,
            bundle.duration_ms,
            _serialize_cues(bundle.raw_cues),
            _serialize_words(bundle),
            _serialize_cues(bundle.aux_zh_cues),
            _serialize_cues(bundle.aux_en_cues),
            now,
            now,
        ),
    )


def load_caption_cache(
    conn: sqlite3.Connection,
    yt_id: str,
    lang: str,
    job_id: str,
    tracer: _JobTracer | None = None,
) -> TrackBundle | None:
    """Hydrate a validated TrackBundle from persistent caption_cache with zero network calls."""
    try:
        if lang == "auto":
            row = conn.execute(
                "SELECT * FROM caption_cache WHERE youtube_id = ? ORDER BY updated_at DESC LIMIT 1",
                (yt_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM caption_cache WHERE youtube_id = ? AND language_code = ?",
                (yt_id, lang),
            ).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row:
        return None
    # Self-heal legacy poisoned cache rows where an hl=en panel cached English captions for a Russian/Spanish video.
    if lang == "auto" and row["language_code"] == "en":
        inferred_cached = youtube_panel._infer_spoken_lang_from_meta(
            row["title"] or "",
            channel=row["channel"] or "",
            available_langs=["en", "ru", "es"],
        )
        if inferred_cached in ("ru", "es") or is_russian_track(row["title"] or ""):
            return None
    raw_cues = _deserialize_cues(row["raw_cues_json"])
    if not raw_cues:
        return None
    words = _deserialize_words(row["words_json"])
    aux_zh = _deserialize_cues(row["aux_zh_json"])
    aux_en = _deserialize_cues(row["aux_en_json"])
    course_lang = row["language_code"]
    is_gen = None if row["is_generated"] is None else bool(row["is_generated"])
    ext_level = row["extractor_level"] or "local_cache"
    # Bypass stale local `base` ASR cache when the user has upgraded to a stronger local model or cloud ASR.
    is_legacy_base_asr = (
        ext_level.endswith("_local_asr")
        or ext_level.endswith("_local_asr@base")
        or ext_level.endswith("_upload_asr")
        or ext_level.endswith("_upload_asr@base")
    )
    if is_legacy_base_asr:
        try:
            eff_cloud = asr._cloud_provider() is not None
        except Exception:
            eff_cloud = False
        if eff_cloud or asr._resolve_model_size() != "base":
            return None
    try:
        bundle = _build_bundle_from_tracks(
            yt_id=yt_id,
            course_lang=course_lang,
            track_lang=row["track_lang"] or course_lang,
            is_generated=is_gen,
            extractor_level=f"cache:{ext_level}",
            raw_cues=raw_cues,
            words=words if ext_level != "youtube_panel" else [],
            companion_asr_words=words if ext_level == "youtube_panel" else [],
            aux_zh=aux_zh,
            aux_en=aux_en,
            title=row["title"] or "",
            channel=row["channel"] or "",
            duration_ms=int(row["duration_ms"] or 0),
            job_id=job_id,
            tracer=tracer,
        )
    except Exception:
        return None
    if ext_level.startswith(("bilibili_", "podcast_", "direct_", "generic_")):
        if words and "_asr" in ext_level:
            bundle.word_timing_source = "asr"
        bundle.verification_summary = f"{ext_level.split('_')[0]} · {len(bundle.sentences)} 句"
    bundle.verification_summary = f"本地字幕缓存命中 · {bundle.verification_summary}"
    if tracer:
        tracer.final_source = f"caption_cache ({bundle.language_code})"
    return bundle


def _serialize_word_list(words: list[TimedWord]) -> str:
    return json.dumps(
        [
            [w.text, int(w.start_ms), int(w.end_ms), str(w.timing_source or "caption"), float(w.confidence or 0.9)]
            for w in words
            if w.timing_source in ("caption", "aligned", "asr")
        ],
        ensure_ascii=False,
    )


def _update_caption_cache_words(conn: sqlite3.Connection, yt_id: str, lang: str, words: list[TimedWord]) -> None:
    """Persist upgraded word-level timestamps back into caption_cache so future re-imports start at 97%+."""
    if not yt_id or lang not in SUPPORTED_LANGS or not words:
        return
    serialized = _serialize_word_list(words)
    if len(serialized) <= 2:
        return
    try:
        conn.execute(
            """
            UPDATE main.caption_cache
            SET words_json = ?, updated_at = ?
            WHERE user_id=current_user_id() AND youtube_id = ? AND language_code = ?
            """,
            (serialized, utc_now(), yt_id, lang),
        )
    except sqlite3.OperationalError:
        pass


def _apply_word_stream_to_video(
    vid: int,
    yt_id: str,
    lang: str,
    sents: list[dict[str, Any]],
    word_stream: list[TimedWord],
    word_src: str = "caption",
    *,
    update_caption_message: bool = False,
) -> float:
    """Align a real word-level stream onto existing sentences without touching texts, translations, notes, or edits."""
    from app.routers.captions import _upsert_tokens_for_sentence, save_raw_words

    if not sents or not word_stream:
        return 0.0
    prepared = [
        PreparedSentence(start_ms=int(s["start_ms"]), end_ms=int(s["end_ms"]), text=str(s["text_ru"]))
        for s in sents
    ]
    cov = align_words_to_sentences(prepared, word_stream, lang, source_tag=word_src)
    if cov <= 0:
        return 0.0
    all_aligned = [w for ps in prepared for w in ps.words]
    now = utc_now()
    with get_conn() as conn:
        for s_row, ps in zip(sents, prepared):
            if s_row.get("is_edited"):
                conn.execute(
                    "UPDATE main.sentences SET timing_source = ? WHERE user_id=current_user_id() AND id = ?",
                    (ps.timing_source, s_row["id"]),
                )
            else:
                conn.execute(
                    "UPDATE main.sentences SET start_ms = ?, end_ms = ?, timing_source = ? WHERE user_id=current_user_id() AND id = ?",
                    (ps.start_ms, ps.end_ms, ps.timing_source, s_row["id"]),
                )
            _upsert_tokens_for_sentence(
                conn, vid, s_row["id"], s_row["text_ru"], lang, aligned_words=ps.words
            )
        save_raw_words(conn, vid, all_aligned)
        pct = int(round(cov * 100))
        src_label = "本地音频离线词级对齐" if word_src == "asr" else "原生逐词毫秒对齐"
        if update_caption_message:
            conn.execute(
                """
                UPDATE main.videos
                SET word_timing_source = ?,
                    word_timing_coverage = ?,
                    caption_message = ?,
                    verification_level = CASE WHEN verification_level='' THEN 'stageB_dual_track' ELSE verification_level END,
                    updated_at = ?
                WHERE user_id=current_user_id() AND id = ?
                """,
                (word_src, round(cov, 3), f"字幕已就绪 · {src_label} {pct}%", now, vid),
            )
        else:
            conn.execute(
                """
                UPDATE main.videos
                SET word_timing_source = ?,
                    word_timing_coverage = ?,
                    verification_level = CASE WHEN verification_level='' THEN 'stageB_dual_track' ELSE verification_level END,
                    updated_at = ?
                WHERE user_id=current_user_id() AND id = ?
                """,
                (word_src, round(cov, 3), now, vid),
            )
        _update_caption_cache_words(conn, yt_id, lang, word_stream)
    return cov


def _call_word_stream_fetcher(
    yt_id: str,
    lang: str,
    *,
    proxy: str | None = None,
    status_out: dict[str, Any] | None = None,
    allow_in_pytest: bool = False,
) -> list[TimedWord]:
    try:
        return retrieve_asr_word_stream(
            yt_id,
            lang,
            proxy=proxy,
            status_out=status_out,
            allow_in_pytest=allow_in_pytest,
        )
    except TypeError:
        return retrieve_asr_word_stream(yt_id, lang)


def list_low_precision_videos(conn: sqlite3.Connection, video_ids: list[int] | None = None) -> list[dict[str, Any]]:
    """Return ready real YouTube courses whose word-level timing is still estimated or below 85% coverage."""
    sql = """
        SELECT v.id, v.youtube_id, v.language_code, v.title, v.duration_ms,
               v.word_timing_source, COALESCE(v.word_timing_coverage, 0.0) AS word_timing_coverage
        FROM videos v
        WHERE v.caption_state = 'ready'
          AND v.channel != 'Слушай Built-in Fixture'
          AND v.source_platform = 'youtube' AND LENGTH(v.youtube_id) = 11
          AND COALESCE(v.caption_job, '') = ''
          AND EXISTS (SELECT 1 FROM sentences s WHERE s.video_id = v.id)
          AND (
              COALESCE(v.word_timing_source, '') NOT IN ('caption', 'asr')
              OR COALESCE(v.word_timing_coverage, 0.0) < 0.85
          )
    """
    params: list[Any] = []
    if video_ids:
        placeholders = ",".join("?" for _ in video_ids)
        sql += f" AND v.id IN ({placeholders})"
        params.extend(int(x) for x in video_ids)
    sql += " ORDER BY v.id DESC"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


class WordTimingHealer:
    """Low-frequency background healer that upgrades estimated courses to 97%+ word-level precision
    once YouTube timedtext 429 cooldown clears or a dedicated YouTube proxy is configured."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._cooldown_until: float = 0.0
        self._backoff_sec: int = 900  # 15m -> 30m -> 60m on 429
        self._skip_until: dict[int, float] = {}
        self._priority_ids: list[int] = []
        self._current_video_id: int | None = None
        self._upgraded_count: int = 0
        self._last_error_code: str = ""
        self._last_message: str = ""
        self._last_run_at: str = ""

    def start(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="word-timing-healer")
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def wake(self, *, force: bool = False, video_ids: list[int] | None = None) -> None:
        with self._lock:
            if force:
                self._cooldown_until = 0.0
                self._backoff_sec = 900
                self._skip_until.clear()
            if video_ids:
                for vid in video_ids:
                    if vid not in self._priority_ids:
                        self._priority_ids.append(int(vid))
        self._wake_event.set()

    def get_status(self) -> dict[str, Any]:
        pending_ids: list[int] = []
        try:
            with get_conn() as conn:
                pending_ids = [int(r["id"]) for r in list_low_precision_videos(conn)]
        except Exception:
            pass
        now_m = time.monotonic()
        with self._lock:
            rem = max(0, int(round(self._cooldown_until - now_m))) if self._cooldown_until > now_m else 0
            running = bool(self._thread and self._thread.is_alive())
            cur_vid = self._current_video_id
            upgraded = self._upgraded_count
            err_code = self._last_error_code
            last_msg = self._last_message
            last_at = self._last_run_at
        cfg = get_youtube_proxy_settings()
        return {
            "enabled": bool(cfg["auto_heal_enabled"]),
            "running": running,
            "pending_count": len(pending_ids),
            "pending_video_ids": pending_ids,
            "upgraded_count": upgraded if user_id() == ADMIN_ID else 0,
            "current_video_id": cur_vid if cur_vid in pending_ids else None,
            "last_error_code": err_code,
            "last_message": last_msg if user_id() == ADMIN_ID else "",
            "last_run_at": last_at,
            "cooldown_remaining_sec": rem,
        }

    def _try_local_asr_align(self, vid: int, yt_id: str, lang: str, duration_ms: int) -> list[TimedWord]:
        """Offline local Whisper fallback when YouTube timedtext is rate-limited/unavailable.
        Only runs if faster-whisper and its configured model are already cached locally (zero surprise downloads or cloud calls)."""
        if os.environ.get("SLUSHAY_DISABLE_ASR"):
            return []
        caps = asr.get_asr_capabilities()
        if not caps.get("available"):
            return []
        model_size = asr._resolve_model_size()
        if not asr._is_model_cached(model_size):
            if asr._is_model_cached("base") or asr._bundled_model("base") is not None:
                model_size = "base"
            else:
                return []
        device, _ = asr._detect_asr_device()
        try:
            max_cpu_sec = int(os.environ.get("SLUSHAY_ASR_MAX_CPU_DURATION_SEC", "1200") or "1200")
        except ValueError:
            max_cpu_sec = 1200
        if device == "cpu" and max_cpu_sec > 0 and duration_ms > max_cpu_sec * 1000:
            return []
        audio_p = None
        try:
            audio_p, _ = asr.download_youtube_audio(yt_id, f"heal_{vid}", proxy=get_effective_youtube_proxy())
            _, asr_words, _, _ = asr.transcribe_audio_with_whisper(
                audio_p,
                lang,
                duration_ms=duration_ms,
                cancel_check=lambda: self._stop_event.is_set(),
                model_size=model_size,
            )
            return list(asr_words or [])
        except Exception:
            return []
        finally:
            asr.cleanup_audio_file(audio_p)

    def heal_once(
        self,
        *,
        video_ids: list[int] | None = None,
        allow_in_pytest: bool = False,
        allow_local_asr: bool | None = None,
    ) -> dict[str, Any]:
        """Run one gentle probe/upgrade step for a single low-precision video."""
        now_m = time.monotonic()
        with self._lock:
            if not video_ids and self._cooldown_until > now_m:
                return {"action": "cooldown", "cooldown_remaining_sec": int(self._cooldown_until - now_m)}
            target_ids = list(video_ids) if video_ids else (list(self._priority_ids) if self._priority_ids else None)

        with get_conn() as conn:
            candidates = list_low_precision_videos(conn, video_ids=target_ids)
            if not candidates and target_ids:
                with self._lock:
                    self._priority_ids.clear()
                candidates = list_low_precision_videos(conn)

        picked = None
        with self._lock:
            for cand in candidates:
                vid_i = int(cand["id"])
                if not video_ids and self._skip_until.get(vid_i, 0.0) > now_m:
                    continue
                picked = cand
                break
            if picked is None:
                return {"action": "idle", "pending_count": len(candidates)}
            vid = int(picked["id"])
            if vid in self._priority_ids:
                self._priority_ids.remove(vid)
            self._current_video_id = vid

        yt_id = str(picked["youtube_id"])
        lang = str(picked["language_code"] or "ru")
        duration_ms = int(picked.get("duration_ms") or 0)
        eff_allow_local_asr = (not bool(os.environ.get("PYTEST_CURRENT_TEST"))) if allow_local_asr is None else bool(allow_local_asr)
        status_out: dict[str, Any] = {}
        try:
            words = _call_word_stream_fetcher(yt_id, lang, status_out=status_out, allow_in_pytest=allow_in_pytest)
            word_src = "caption"
            if not words and eff_allow_local_asr:
                local_words = self._try_local_asr_align(vid, yt_id, lang, duration_ms)
                if local_words:
                    words = local_words
                    word_src = "asr"
            if words:
                with get_conn() as conn:
                    sents = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
                            (vid,),
                        ).fetchall()
                    ]
                cov = _apply_word_stream_to_video(
                    vid, yt_id, lang, sents, words, word_src, update_caption_message=True
                )
                with self._lock:
                    if word_src == "caption":
                        self._backoff_sec = 900
                        self._cooldown_until = 0.0
                        self._last_error_code = ""
                    self._last_run_at = utc_now()
                    if cov > 0:
                        self._upgraded_count += 1
                        label = "本地音频离线词级对齐" if word_src == "asr" else "原生逐词毫秒"
                        self._last_message = f"课程 #{vid} 已自动升级为{label}（{int(round(cov * 100))}%）"
                        return {"action": "upgraded", "video_id": vid, "coverage": round(cov, 3), "word_source": word_src}
                    self._skip_until[vid] = time.monotonic() + 21600
                    self._last_message = f"课程 #{vid} 词流未能匹配现有句段，稍后重试"
                    return {"action": "no_match", "video_id": vid}

            err_code = str(status_out.get("error_code") or "")
            with self._lock:
                self._last_run_at = utc_now()
                self._last_error_code = err_code
                if err_code == "RATE_LIMITED":
                    wait_s = self._backoff_sec
                    self._cooldown_until = time.monotonic() + wait_s
                    self._backoff_sec = min(3600, self._backoff_sec * 2)
                    self._last_message = f"YouTube timedtext 仍处于 429 限流，已进入 {wait_s // 60} 分钟温和冷却（配置独立代理后可立即解除）"
                    return {"action": "rate_limited", "video_id": vid, "cooldown_sec": wait_s}
                self._skip_until[vid] = time.monotonic() + 21600
                self._last_message = f"课程 #{vid} 暂未获取到在线逐词流（{err_code or 'NO_WORD_STREAM'}），可用本地音频离线对齐"
                return {"action": "skipped", "video_id": vid, "error_code": err_code or "NO_WORD_STREAM"}
        except Exception as exc:
            code, _ = classify_caption_error(exc)
            with self._lock:
                self._last_run_at = utc_now()
                self._last_error_code = code
                self._cooldown_until = time.monotonic() + 900
                self._last_message = f"后台逐词补全暂缓（{code}）"
            return {"action": "error", "video_id": vid, "error_code": code}
        finally:
            with self._lock:
                self._current_video_id = None

    def _loop(self) -> None:
        # Initial short settle delay after server startup so boot stays instantaneous
        self._wake_event.wait(timeout=12.0)
        while not self._stop_event.is_set():
            self._wake_event.clear()
            cfg = get_youtube_proxy_settings()
            if not cfg["auto_heal_enabled"]:
                self._wake_event.wait(timeout=180.0)
                continue
            with get_conn(system=True) as conn:
                owners = [r[0] for r in conn.execute("SELECT id FROM users WHERE is_active=1")]
            res = {"action": "idle"}
            for uid in owners:
                with as_user(uid):
                    res = self.heal_once()
                if res.get("action") != "idle":
                    break
            act = res.get("action")
            if act == "upgraded":
                # Gentle pacing between successful upgrades so we don't burst YouTube
                self._wake_event.wait(timeout=4.0)
            elif act == "cooldown":
                rem = max(30, min(600, int(res.get("cooldown_remaining_sec") or 300)))
                self._wake_event.wait(timeout=float(rem))
            elif act == "rate_limited":
                self._wake_event.wait(timeout=float(min(600, int(res.get("cooldown_sec") or 900))))
            elif act == "skipped":
                self._wake_event.wait(timeout=6.0)
            else:
                self._wake_event.wait(timeout=300.0)


word_timing_healer = WordTimingHealer()


def enqueue(conn, tasks, video, action: str = "full", force: bool = False, asr_model: str | None = None):
    preempting = action == "retranscribe" or (force and asr_model is not None)
    if video["caption_job"] and video["pipeline_stage"] in ("TRANSLATING", "translating_zh", "translating_en", "ALIGNING"):
        if not preempting:
            return
    if video["caption_state"] in ("fetching", "checking") and action in ("full", "retranscribe"):
        if not preempting:
            return
    if preempting and (video["caption_job"] or video["caption_state"] in ("fetching", "checking")):
        cancel_job(conn, video["id"], video["caption_job"])
    if action == "full" and video["caption_error_code"] == "RATE_LIMITED":
        last = datetime.fromisoformat(video["caption_heartbeat_at"] or utc_now())
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        remaining = 60 - int((datetime.now(timezone.utc) - last).total_seconds())
        if remaining > 0:
            conn.execute("UPDATE main.videos SET caption_message=? WHERE user_id=current_user_id() AND id=?",
                         (f"YouTube 返回 429 限流，请在 {remaining} 秒后重试。", video["id"]))
            return
    job = uuid4().hex
    stage = (
        "TRANSLATING"
        if action == "retranslate"
        else (
            "TRANSCRIBING"
            if action == "retranscribe"
            else (
                "aligning_words"
                if action == "align_words"
                else ("verifying_captions" if action == "verify_audio" else "parsing_video")
            )
        )
    )
    prog = 75 if action == "retranslate" else 5
    v_lang = video["language_code"] or "ru"
    msg = {
        "retranslate": "正在生成中文翻译…" if v_lang == "en" else "正在生成中文与英文翻译…",
        "retranscribe": (
            f"正在使用 {asr_model} 模型重新语音转写…" if asr_model else "正在重新下载音轨并高精度语音转写…"
        ),
        "align_words": "正在补全单词级时间戳…",
        "verify_audio": "正在执行音频抽样复验…",
    }.get(action, "正在解析视频信息与字幕轨道…")
    now = utc_now()
    conn.execute(
        """
        UPDATE main.videos
        SET caption_job = ?,
            caption_state = ?,
            pipeline_stage = ?,
            pipeline_progress = ?,
            caption_message = ?,
            caption_error_code = '',
            caption_started_at = ?,
            caption_heartbeat_at = ?,
            caption_attempt_count = COALESCE(caption_attempt_count, 0) + 1
        WHERE user_id=current_user_id() AND id = ?
        """,
        (job, "ready" if action == "retranslate" else "fetching", stage, prog, msg, now, now, video["id"]),
    )
    if asr_model is not None:
        tasks.add_task(run_owned, user_id(), process, dict(video), job, action, force, asr_model)
    else:
        tasks.add_task(run_owned, user_id(), process, dict(video), job, action, force)


def _retrieve_with_recovery(yt, lang, job, tracer, progress):
    """One bounded retry for a transient transport failure, never for denial."""
    started = time.monotonic()
    try:
        return retrieve(yt, lang)
    except Exception as exc:
        code, _ = classify_caption_error(exc)
        if code not in {"NETWORK_TIMEOUT", "DNS_ERROR", "CAPTION_BODY_EMPTY"}:
            raise
        if time.monotonic() - started > 30 or any(e["status"] == "blocked" for e in tracer.events):
            raise
        tracer.record("FETCHING_METADATA", provider="recovery", status="retry", error_code=code)
        progress("FETCHING_METADATA", 8, "网络响应不完整，稍后自动重试一次…")
        for _ in range(8):
            if is_cancelled(job):
                raise JobCancelled("cancelled")
            time.sleep(0.5)
        return retrieve(yt, lang)


def _media_source(video):
    from app.services.media_sources.base import MediaSourceRef
    from app.services.media_sources.registry import get_provider

    platform = video["source_platform"]
    ref = MediaSourceRef(platform, video.get("source_id") or video["youtube_id"], video["url"],
                         video.get("title", ""), video.get("thumbnail_url", ""),
                         json.loads(video.get("source_meta_json") or "{}"))
    return get_provider(platform), ref


def _retranscribe_youtube(
    yt: str,
    lang: str,
    job: str,
    tracer: _JobTracer | None,
    progress: Callable[[str, int, str], None],
    *,
    video: dict[str, Any],
    asr_model: str | None = None,
) -> TrackBundle:
    """Bypass YouTube CC/cache and directly download audio + run ASR (with optional model_size override)."""
    audio_path = None
    progress("TRANSCRIBING", 20, "正在下载 YouTube 音轨用于重新语音转写…")
    try:
        audio_path, dl_meta = asr.download_youtube_audio(yt, job, proxy=get_effective_youtube_proxy())
        title = dl_meta.get("title") or str(video.get("title") or "")
        channel = dl_meta.get("channel") or str(video.get("channel") or "")
        duration_ms = dl_meta.get("duration_ms") or int(video.get("duration_ms") or 0)
        progress("TRANSCRIBING", 35, f"音轨就绪，正在使用 {asr_model or asr._resolve_model_size()} 转写…")
        asr_meta: dict[str, Any] = {}
        raw_cues, words, dur_out, avg_conf, engine = asr.transcribe_audio_auto(
            audio_path,
            lang,
            video=video,
            duration_ms=duration_ms,
            progress_cb=lambda pct, msg: progress("TRANSCRIBING", 35 + int(pct * 0.38), msg),
            cancel_check=lambda: is_cancelled(job),
            model_size=asr_model,
            language_result=asr_meta,
        )
        duration_ms = dur_out or duration_ms
        if not raw_cues:
            raise CaptionFetchError("TRANSCRIPTION_UNAVAILABLE", "重新语音转写未检测到可识别语音内容。")
        resolved_lang = lang
        if resolved_lang == "auto":
            det = base(str(asr_meta.get("detected_language") or video.get("detected_language") or ""))
            resolved_lang = det if det in SUPPORTED_LANGS else "en"
        used_provider = str(asr_meta.get("asr_provider") or engine or "local")
        used_model = str(asr_meta.get("asr_model") or (asr_model or (asr._resolve_model_size() if engine == "local" else "")))
        used_beam = int(asr_meta.get("asr_beam_size") or 0)
        used_conf = asr_meta.get("asr_avg_confidence")
        if not isinstance(used_conf, (int, float)):
            used_conf = float(avg_conf) if isinstance(avg_conf, (int, float)) else 0.0
        ext_level = f"L4_{engine}_asr@{used_model}" if used_model else f"L4_{engine}_asr"
        sentences = SemanticSentenceSegmenter(resolved_lang).segment(raw_cues, words, strict_words=False)
        model_label = used_model or engine
        bundle = TrackBundle(
            video_id=yt,
            course_lang=resolved_lang,
            language_code=resolved_lang,
            is_generated=True,
            extractor_level=ext_level,
            title=title,
            channel=channel,
            duration_ms=duration_ms,
            raw_cues=raw_cues,
            sentences=sentences,
            verification_level="stageC_local_asr" if engine == "local" else "stageC_cloud_asr",
            verification_summary=f"youtube · {model_label} · {len(sentences)} 句",
            word_timing_source="asr" if words else "estimated",
            word_timing_coverage=1.0 if words else 0.0,
            job_id=job,
        )
        _verify_bundle_stage1(bundle, tracer=tracer)
        if tracer:
            tracer.set_asr_meta(
                provider=used_provider,
                model=used_model,
                avg_confidence=float(used_conf),
                beam_size=used_beam,
            )
            tracer.final_source = f"youtube_{engine}_asr ({model_label})"
        return bundle
    finally:
        asr.cleanup_audio_file(audio_path)


def _retrieve_media(video, lang, job, tracer, progress, *, skip_cc: bool = False, asr_model: str | None = None):
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from requests import RequestException

    from app.services.media_sources.base import MediaMetadata, MediaUnavailableError
    from app.services.media_sources.bilibili_provider import (
        BilibiliLoginRequiredError,
        BilibiliRequestBlockedError,
    )

    provider, ref = _media_source(video)
    native = None
    if not skip_cc and ref.platform != "direct":
        progress("FETCHING_CAPTION_BODY", 15, "正在查找原生字幕…")
        try:
            native = provider.fetch_captions(ref, lang)
        except (BilibiliRequestBlockedError, BilibiliLoginRequiredError) as exc:
            asr_caps = asr.get_asr_capabilities()
            can_local_asr = bool(
                asr_caps.get("installed")
                and (asr_caps.get("model_cached") or any(m.get("installed") for m in (asr_caps.get("models") or [])))
            )
            # Expired SESSDATA must fail fast so users who configured credentials know their token expired.
            # Unauthenticated Bilibili CC login walls automatically fall back to cached local Whisper ASR.
            if getattr(exc, "expired", False) or not can_local_asr:
                tracer.fallback_reason = f"{exc.error_code}: {_sanitize_text(str(exc), 120)}"
                base_msg = _sanitize_text(str(exc), 140)
                if not base_msg:
                    base_msg = (
                        "B 站需要登录后获取字幕，请在「设置 → 字幕」配置 B 站 SESSDATA。"
                        if exc.error_code == "LOGIN_REQUIRED"
                        else "B 站接口触发风控拦截，请在「设置 → 字幕」配置 B 站 SESSDATA。"
                    )
                elif "SESSDATA" not in base_msg:
                    base_msg = base_msg.rstrip("。.") + "，请在「设置 → 字幕」配置 B 站 SESSDATA。"
                if "导入" not in base_msg:
                    base_msg = base_msg.rstrip("。.") + "，或手动导入字幕。"
                raise CaptionFetchError(exc.error_code, base_msg, detail=str(exc)) from exc
            if isinstance(exc, BilibiliLoginRequiredError):
                tracer.fallback_reason = (
                    f"{exc.error_code}: 未登录状态下 B 站 CC 字幕需登录，已自动回退本地语音转写"
                )
            else:
                tracer.fallback_reason = f"{exc.error_code}: {_sanitize_text(str(exc), 120)}"
            native = None
        except (RequestException, MediaUnavailableError, ValueError, OSError) as exc:
            err_code, _ = classify_caption_error(exc)
            detail = _sanitize_text(str(exc), 120) or type(exc).__name__
            tracer.fallback_reason = f"{err_code} ({type(exc).__name__}): {detail}"
            native = None
        else:
            if not native or not native[0]:
                tracer.fallback_reason = "NO_CC_CAPTIONS: 平台未提供匹配语言的原生 CC 字幕"
    elif skip_cc and tracer:
        tracer.record(
            "TRANSCRIBING",
            provider="retranscribe",
            status="ok",
            detail=f"跳过平台 CC 字幕，直接下载音轨重新转写（{asr_model or asr._resolve_model_size()}）",
        )
    duration = video.get("duration_ms") or 0
    title, channel = "", ""
    used_model = ""
    low_conf_note = ""
    if native and native[0]:
        cues, words, code = native
        lang = base(code) if lang == "auto" else lang
        source = ref.platform + "_cc"
        timing = "caption"
        if base(code) != lang:
            raise InvalidTrack("字幕轨道与课程语言不一致")
        if not video.get("title") or f"({ref.source_id})" in str(video.get("title") or ""):
            try:
                m = provider.fetch_metadata(ref)
                if isinstance(m, MediaMetadata):
                    title, channel = m.title, m.channel
                    duration = m.duration_ms or duration
            except Exception:
                pass
    else:
        asr_caps = asr.get_asr_capabilities()
        if (
            not asr_caps.get("installed")
            and not asr._cloud_provider()
            and getattr(asr.transcribe_audio_auto, "__module__", "") == "app.services.asr"
        ):
            raise asr.TranscriptionUnavailableError(
                "该视频未提供匹配语言的原生 CC 字幕，且当前未启用离线语音识别"
                "（如使用 Lite 轻量版，请改用内置离线转写的 Full 完整版，或在「设置」中配置云端转写 / 手动导入字幕）。"
            )
        if (
            asr_model is not None
            and asr_model != "base"
            and not asr._is_model_cached(asr_model)
            and not asr._cloud_provider()
            and getattr(asr.transcribe_audio_auto, "__module__", "") == "app.services.asr"
        ):
            with asr._MODEL_DOWNLOAD_LOCK:
                dl_state = (asr._MODEL_DOWNLOAD_STATES.get(asr_model) or {}).get("state")
            if dl_state == "downloading":
                raise asr.TranscriptionUnavailableError(f"语音模型 {asr_model} 正在后台下载中，请等待下载完成后再切换。")
            raise asr.TranscriptionUnavailableError(f"语音模型 {asr_model} 尚未下载，请先在「设置 → 字幕」中下载。")
        progress(
            "TRANSCRIBING",
            25,
            "正在下载直链音频并准备转写…"
            if ref.platform == "direct"
            else ("正在重新下载音轨准备高精度转写…" if skip_cc else "未找到可用字幕，正在下载音轨…"),
        )
        eff_warm_model = asr_model or asr._resolve_model_size()
        if asr_caps.get("installed") and asr._is_model_cached(eff_warm_model):
            asr.warm_bundled_model(asr_model)
        with TemporaryDirectory(prefix="slushay_asr_") as tmp:
            try:
                path, meta = provider.download_audio(ref, Path(tmp), job)
            except Exception as exc:
                if ref.platform == "direct" or not tracer.fallback_reason:
                    err_code, _ = classify_caption_error(exc)
                    detail = _sanitize_text(str(exc), 120) or type(exc).__name__
                    tracer.fallback_reason = f"DOWNLOAD_FAILED ({err_code}/{type(exc).__name__}): {detail}"
                raise
            title, channel = meta.title, meta.channel
            desc = str((meta.meta or {}).get("description") or "")
            pref_lang = str((ref.meta or {}).get("preferred_language") or "")
            eff_title = title or str(video.get("title") or "")
            is_zh_interp = bool(_ZH_SOURCE_INTERP_RE.search(eff_title))
            asr_lang = lang
            if lang == "auto" and not is_zh_interp:
                from app.services import youtube_panel

                inferred = youtube_panel._infer_spoken_lang_from_meta(
                    eff_title,
                    channel=channel or str(video.get("channel") or ""),
                    description=desc,
                    available_langs=SUPPORTED_LANGS,
                )
                if inferred in SUPPORTED_LANGS:
                    asr_lang = inferred
            asr_meta: dict[str, Any] = {}

            def emit_preview(cue):
                language = asr_meta.get("detected_language") or asr_lang
                _preview_cue(job, cue, language)

            preview = emit_preview if ref.platform == "bilibili" else None
            cues, words, duration, avg_conf, engine = asr.transcribe_audio_auto(
                path,
                asr_lang,
                preferred_language="" if is_zh_interp else pref_lang,
                preview_cb=preview,
                video=video,
                duration_ms=meta.duration_ms or duration,
                progress_cb=lambda pct, msg: progress("TRANSCRIBING", 35 + int(pct * .38), msg),
                cancel_check=lambda: is_cancelled(job),
                model_size=asr_model,
                language_result=asr_meta,
            )
            if lang == "auto":
                detected = asr_lang if asr_lang in SUPPORTED_LANGS else str(video.get("detected_language") or "")
                if detected in SUPPORTED_LANGS:
                    lang = detected
                elif pref_lang in SUPPORTED_LANGS and not is_zh_interp:
                    progress("TRANSCRIBING", 36, f"检测到片头非目标语言，改用{_lang_label(pref_lang)}重新识别…")
                    asr_meta = {}
                    asr_lang = pref_lang
                    cues, words, duration, avg_conf, engine = asr.transcribe_audio_auto(
                        path,
                        pref_lang,
                        preview_cb=preview,
                        video=video,
                        duration_ms=meta.duration_ms or duration,
                        progress_cb=lambda pct, msg: progress("TRANSCRIBING", 36 + int(pct * .37), msg),
                        cancel_check=lambda: is_cancelled(job),
                        model_size=asr_model,
                        language_result=asr_meta,
                    )
                    lang = pref_lang
                else:
                    lang = detected
        used_provider = str(asr_meta.get("asr_provider") or engine or "local")
        used_model = str(asr_meta.get("asr_model") or (asr_model or (asr._resolve_model_size() if engine == "local" else "")))
        used_beam = int(asr_meta.get("asr_beam_size") or 0)
        used_conf = asr_meta.get("asr_avg_confidence")
        if not isinstance(used_conf, (int, float)):
            used_conf = float(avg_conf) if isinstance(avg_conf, (int, float)) else None
        if tracer:
            tracer.set_asr_meta(
                provider=used_provider,
                model=used_model,
                avg_confidence=used_conf,
                beam_size=used_beam,
            )
            tracer.final_source = f"{ref.platform}_{engine}_asr ({used_model or lang})"
        spoken_ms = sum(max(0, c.end_ms - c.start_ms) for c in cues)
        if duration >= 60_000 and len(cues) <= 1 and (spoken_ms / duration) < 0.02:
            raise asr.TranscriptionUnavailableError(
                "当前模型未识别出足够的语音，建议尝试更高精度模型或手动导入字幕"
            )
        if isinstance(used_conf, (int, float)) and used_conf < 0.62 and (used_conf > 0.0 or bool(words)):
            pct_conf = int(round(used_conf * 100))
            low_conf_note = f"识别置信度偏低（{pct_conf}%），建议核对原声语言或切换更高精度模型"
            if tracer:
                if tracer.fallback_reason:
                    tracer.fallback_reason = f"{tracer.fallback_reason}；LOW_CONFIDENCE: {low_conf_note}"
                else:
                    tracer.fallback_reason = f"LOW_CONFIDENCE: {low_conf_note}"
                tracer.record(
                    "TRANSCRIBING",
                    provider=used_provider,
                    status="warning",
                    detail=low_conf_note,
                )
        source = f"{ref.platform}_{engine}_asr@{used_model}" if used_model else f"{ref.platform}_{engine}_asr"
        timing = "asr"
    if lang not in SUPPORTED_LANGS:
        raise InvalidTrack("无法确定课程语言，请指定俄语、西语或英语")
    sentences = SemanticSentenceSegmenter(lang).segment(cues, words, strict_words=False)
    aligned = sum(w.timing_source != "estimated" for s in sentences for w in s.words)
    coverage = min(1.0, aligned / max(1, sum(len(c.text.split()) for c in cues)))
    ver_summary = (
        f"{ref.platform} · {used_model} · {len(sentences)} 句"
        if timing == "asr" and used_model
        else f"{ref.platform} · {len(sentences)} 句"
    )
    if timing == "asr" and ref.platform == "bilibili" and asr.suspect_coverage(
        [(s.start_ms, s.end_ms) for s in sentences], duration
    ):
        ver_summary += " · 存在较长无字幕区间，请核对原声或使用一键修复"
    if low_conf_note:
        ver_summary = f"{ver_summary} · {low_conf_note}"
    bundle = TrackBundle(
        video_id=video["youtube_id"], course_lang=lang, language_code=lang, is_generated=timing == "asr",
        extractor_level=source, title=title, channel=channel, duration_ms=duration,
        raw_cues=cues, sentences=sentences, verification_summary=ver_summary,
        word_timing_source=timing if aligned else "estimated", word_timing_coverage=coverage, job_id=job,
    )
    _verify_bundle_stage1(bundle, tracer)
    return bundle


def process(video: dict[str, Any], job: str, action: str = "full", force: bool = False, asr_model: str | None = None):
    from app.routers.captions import (
        _upsert_tokens_for_sentence,
        ingest_sentences_for_video,
        save_raw_words,
    )
    from app.services.translation import translate_video_sentences

    vid = video["id"]
    yt = video["youtube_id"]
    lang = video.get("language_code") or "ru"
    external = video.get("source_platform") in {"bilibili", "podcast", "direct", "generic"}
    tracer = _JobTracer(job, yt, lang)
    if action == "retranslate":
        # Replacing a translation never changes the source or precision of the cues.
        try:
            prior = json.loads(video.get("caption_diagnostics_json") or "{}")
            if isinstance(prior, dict):
                tracer.final_source = str(prior.get("final_source") or "")[:128]
                tracer.set_asr_meta(
                    provider=str(prior.get("asr_provider") or ""),
                    model=str(prior.get("asr_model") or ""),
                    avg_confidence=prior.get("asr_avg_confidence"),
                    beam_size=int(prior.get("asr_beam_size") or 0),
                )
        except (ValueError, TypeError):
            pass

    def mark(
        state: str,
        msg: str = "",
        *,
        stage: str | None = None,
        progress: int | None = None,
        error_code: str | None = None,
        clear_job: bool = False,
    ) -> int:
        now = utc_now()
        with get_conn() as conn:
            sets = [
                "caption_state = ?",
                "caption_message = ?",
                "caption_heartbeat_at = ?",
                "caption_diagnostics_json = ?",
                "updated_at = ?",
            ]
            vals: list[Any] = [state, msg, now, tracer.to_json(), now]
            if stage is not None:
                sets.append("pipeline_stage = ?")
                vals.append(stage)
            if progress is not None:
                sets.append("pipeline_progress = ?")
                vals.append(max(0, min(100, int(progress))))
            if error_code is not None:
                sets.append("caption_error_code = ?")
                vals.append(error_code)
            if clear_job:
                sets.append("caption_job = ''")
            vals.extend([vid, job])
            updated = conn.execute(
                f"UPDATE main.videos SET {', '.join(sets)} WHERE user_id=current_user_id() AND id = ? AND caption_job = ?",
                vals,
            ).rowcount
            if state == "failed" and updated > 0:
                try:
                    from app.services.telemetry import classify_error_code, record_event

                    record_event(error_code=classify_error_code(f"{error_code or ''} {msg}"))
                except Exception:
                    pass
            return updated

    def update_progress(stage: str, pct: int, msg: str) -> None:
        if is_cancelled(job):
            raise JobCancelled("cancelled")
        mark("fetching", msg, stage=stage, progress=pct, clear_job=False)

    with get_conn() as conn:
        has_existing_sentences = bool(
            conn.execute("SELECT 1 FROM sentences WHERE video_id = ? LIMIT 1", (vid,)).fetchone()
        )
    allow_reconcile = (action == "full") and (not has_existing_sentences)

    pref_lang = ""
    try:
        smeta = json.loads(video.get("source_meta_json") or "{}")
        if isinstance(smeta, dict) and smeta.get("preferred_language") in SUPPORTED_LANGS:
            pref_lang = str(smeta["preferred_language"])
    except (TypeError, ValueError):
        pass

    token = _ACTIVE_JOB_CTX.set(
        {
            "job_id": job,
            "update_cb": update_progress,
            "tracer": tracer,
            "allow_lang_reconcile": allow_reconcile,
            "preferred_lang": pref_lang,
            "video_title": str(video.get("title") or ""),
            "video_channel": str(video.get("channel") or ""),
        }
    )
    basic_saved = False
    repair_sparse = False
    try:
        if action in ("auto_repair", "retranslate", "align_words", "verify_audio"):
            with get_conn() as conn:
                vrow = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
                if not vrow:
                    return
                sents = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC", (vid,)).fetchall()
                ]
                tok_stats = conn.execute(
                    """
                    SELECT COUNT(*) AS total_non_punct,
                           SUM(CASE WHEN timing_source IN ('caption', 'aligned', 'asr') THEN 1 ELSE 0 END) AS real_cnt
                    FROM token_occurrences
                    WHERE video_id = ? AND is_punctuation = 0
                    """,
                    (vid,),
                ).fetchone()
                has_real_words = bool(tok_stats and tok_stats["total_non_punct"] and (tok_stats["real_cnt"] or 0) > 0)
                missing_trans = missing_count(conn, vid, lang)

            # Repair missing metadata title if placeholder
            if not external and action != "retranslate" and (not vrow["title"] or f"({yt})" in vrow["title"]):
                meta = fetch_youtube_metadata(yt)
                if meta["title"]:
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE main.videos SET title = ?, channel = COALESCE(NULLIF(channel, ''), ?) WHERE user_id=current_user_id() AND id = ?",
                            (meta["title"], meta["channel"], vid),
                        )

            if (action == "auto_repair" and vrow["source_platform"] == "bilibili"
                    and sents and not any(s["is_edited"] for s in sents)
                    and (asr.suspect_coverage([(s["start_ms"], s["end_ms"]) for s in sents], vrow["duration_ms"] or 0)
                         or any(b["start_ms"] - a["end_ms"] >= 10000 for a, b in zip(sents, sents[1:])))):
                with get_conn() as conn:
                    sources = [r[0] for r in conn.execute(
                        "SELECT DISTINCT source_type FROM raw_cues WHERE video_id=?", (vid,)
                    )]
                repair_sparse = bool(sources) and all((src or "").startswith("bilibili_local_asr") for src in sources)
            # If historical lesson has no sentences at all, promote to full fetch
            if repair_sparse:
                basic_saved = True
                asr_model = asr._resolve_model_size()
                action = "retranscribe"
            elif not sents and action == "auto_repair":
                action = "full"
            else:
                basic_saved = bool(sents)
                if action in ("align_words", "auto_repair") and (force or not has_real_words):
                    mark("ready" if basic_saved else "checking", "字幕已就绪 · 正在后台补全单词级时间戳…", stage="ALIGNING", progress=60)
                    try:
                        status_out: dict[str, Any] = {}
                        asr_words = [] if external else _call_word_stream_fetcher(yt, lang, status_out=status_out)
                        if not asr_words and action == "align_words":
                            audio_p = None
                            try:
                                if external:
                                    provider, ref = _media_source(video)
                                    audio_p, _ = provider.download_audio(ref, asr.get_tmp_audio_dir(), f"align_{job}")
                                    _, asr_words, _, _, _ = asr.transcribe_audio_auto(
                                        audio_p, lang, video=video, duration_ms=vrow["duration_ms"],
                                        cancel_check=lambda: is_cancelled(job),
                                    )
                                else:
                                    audio_p, _ = asr.download_youtube_audio(yt, f"align_{job}", proxy=get_effective_youtube_proxy())
                                    _, asr_words, _, _, _ = asr.transcribe_audio_auto(
                                        audio_p, lang, video=video, duration_ms=vrow["duration_ms"],
                                        cancel_check=lambda: is_cancelled(job),
                                    )
                                word_src = "asr"
                            finally:
                                asr.cleanup_audio_file(audio_p)
                        else:
                            word_src = "caption"

                        if asr_words:
                            _apply_word_stream_to_video(vid, yt, lang, sents, asr_words, word_src)
                        elif status_out.get("error_code"):
                            tracer.record(
                                "ALIGNING",
                                provider="word_stream",
                                status="blocked" if status_out["error_code"] in ("RATE_LIMITED", "REQUEST_BLOCKED") else "empty",
                                error_code=str(status_out["error_code"]),
                                detail=str(status_out.get("detail") or ""),
                            )
                    except Exception as exc:
                        # Enhancement failure must NEVER invalidate basic captions!
                        code, _ = classify_caption_error(exc)
                        tracer.record("ALIGNING", provider="enhancement", status="error", error_code=code, exception_type=type(exc).__name__, detail=str(exc))

                if action == "verify_audio":
                    mark("ready" if basic_saved else "checking", "字幕已就绪 · 正在执行音频抽样复验…", stage="VALIDATING_CAPTIONS", progress=70)
                    try:
                        with get_conn() as conn:
                            rows_s = [dict(r) for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index", (vid,)).fetchall()]
                            toks = conn.execute("SELECT * FROM token_occurrences WHERE video_id = ? ORDER BY sentence_id, token_index", (vid,)).fetchall()
                            tok_map: dict[int, list[dict]] = {}
                            for t in toks:
                                tok_map.setdefault(t["sentence_id"], []).append(dict(t))
                            for r in rows_s:
                                r["tokens"] = tok_map.get(r["id"], [])
                        ver = asr.verify_audio_samples(yt, lang, rows_s, vrow["duration_ms"], job,
                                                       **({"media": _media_source(video)} if external else {}))
                        with get_conn() as conn:
                            conn.execute(
                                "UPDATE main.videos SET verification_level = ?, caption_message = ?, updated_at = ? WHERE user_id=current_user_id() AND id = ?",
                                ("stageC_audio_verified" if ver.get("verified") else vrow["verification_level"], ver["message"], utc_now(), vid),
                            )
                    except Exception as exc:
                        code, _ = classify_caption_error(exc)
                        tracer.record("VALIDATING_CAPTIONS", provider="audio_verify", status="error", error_code=code, exception_type=type(exc).__name__, detail=str(exc))

                tr_engine = ""
                tr_partial_err = ""
                tr_translated = 0
                if action in ("retranslate", "auto_repair") and (force or missing_trans > 0):
                    from app.services.translation import is_builtin_free_translate_enabled

                    tr_verb = "中文翻译" if lang == "en" else "中英文翻译"
                    tr_label = "正在补全中文译文" if lang == "en" else "正在补全中英译文"
                    mark("ready" if basic_saved else "checking", f"字幕已就绪 · 正在后台生成{tr_verb}…", stage="TRANSLATING", progress=78)

                    def _tr_prog(stage_name: str, done: int, total: int) -> None:
                        pct = 78 + int((done / max(1, total)) * 20)
                        mark("ready" if basic_saved else "checking", f"字幕已就绪 · {tr_label} ({done}/{total})…", stage="TRANSLATING", progress=pct)

                    try:
                        res_tr = asyncio.run(
                            translate_video_sentences(
                                video_id=vid,
                                force=(action == "retranslate" and force),
                                builtin_only=(is_builtin_free_translate_enabled() and not (action == "retranslate" and force)),
                                progress_cb=_tr_prog,
                            )
                        )
                        tr_engine = str((res_tr or {}).get("engine") or "")
                        tr_partial_err = str((res_tr or {}).get("partial_error") or "")
                        tr_translated = int((res_tr or {}).get("translated") or 0)
                    except Exception as exc:
                        code, _ = classify_caption_error(exc)
                        tr_partial_err = str(exc)
                        tracer.record("TRANSLATING", provider="translation", status="error", error_code=code, exception_type=type(exc).__name__, detail=str(exc))

                with get_conn() as conn:
                    still_missing = missing_count(conn, vid, lang)
                    v_after = conn.execute("SELECT caption_message, word_timing_coverage, verification_level, word_timing_source FROM videos WHERE id = ?", (vid,)).fetchone()
                    cov_pct = int(round((v_after["word_timing_coverage"] or 0) * 100))
                    prev_msg = v_after["caption_message"] or ""
                    tr_err_code = ""
                    if still_missing and tr_engine == "disabled":
                        tr_err_code = "FREE_TRANSLATE_DISABLED"
                        summary = "字幕已就绪 · 未启用内置免费翻译兜底，请一键启用或配置翻译模型"
                    elif still_missing and tr_translated == 0 and tr_partial_err:
                        tr_err_code = "FREE_TRANSLATE_UNAVAILABLE"
                        summary = "内置免费翻译暂不可用，请配置翻译模型，或导入中英文字幕"
                    elif prev_msg.startswith("正在") or prev_msg.startswith("字幕已就绪"):
                        src_label = "词级时间轴" if cov_pct > 0 else "句级时间轴"
                        ver_label = "双轨一致性复验" if v_after["verification_level"] in ("stage3_dual_track", "stageB_dual_track") else "字幕已就绪"
                        ready_lang_label = "双语已就绪" if lang == "en" else "三语已就绪"
                        summary = f"{ver_label} · 词轴 {cov_pct}% · {ready_lang_label if not still_missing else '基础字幕可用，部分翻译可稍后补全'}" if cov_pct else f"{src_label} · {ready_lang_label if not still_missing else '基础字幕可用，部分翻译可稍后补全'}"
                    else:
                        summary = prev_msg or f"字幕与词轴已更新（词级对齐 {cov_pct}%）"
                    conn.execute(
                        """
                        UPDATE main.videos
                        SET caption_state = 'ready',
                            caption_job = '',
                            pipeline_stage = ?,
                            pipeline_progress = 100,
                            caption_message = ?,
                            caption_error_code = ?,
                            caption_diagnostics_json = ?,
                            updated_at = ?
                        WHERE user_id=current_user_id() AND id = ? AND caption_job = ?
                        """,
                        ("partial" if still_missing else "completed", summary, tr_err_code, tracer.to_json(), utc_now(), vid, job),
                    )
                return

        # Provider 0: Local cache check (never re-fetch YouTube or overwrite valid existing captions unless force=True or retranscribe)
        cached_bundle: TrackBundle | None = None
        if not force and action != "retranscribe":
            with get_conn() as conn:
                cached_ok = has_valid_cached_captions(conn, vid)
                if not cached_ok:
                    cached_bundle = load_caption_cache(conn, yt, lang, job, tracer)
            if cached_ok:
                basic_saved = True
                tracer.record(
                    "READY",
                    provider="local_cache",
                    status="ok",
                    language_code=lang,
                    final_source="local_cache",
                    detail="命中本地有效字幕缓存，跳过远程请求",
                )
                mark("ready", "已从本地缓存加载字幕", stage="READY", progress=100, error_code="", clear_job=True)
                return

        if cached_bundle is not None:
            tracer.record(
                "FETCHING_CAPTION_BODY",
                provider="caption_cache",
                status="ok",
                language_code=cached_bundle.language_code,
                is_generated=cached_bundle.is_generated,
                cues_count=len(cached_bundle.raw_cues),
                final_source=f"caption_cache ({cached_bundle.language_code})",
                detail="命中跨课程持久化字幕缓存，免网络请求恢复字幕",
            )
            fetched: Any = cached_bundle
        elif action == "retranscribe":
            mark("fetching", "正在准备重新语音转写…", stage="TRANSCRIBING", progress=10)
            if external:
                fetched = _retrieve_media(video, lang, job, tracer, update_progress, skip_cc=True, asr_model=asr_model)
            else:
                fetched = _retranscribe_youtube(yt, lang, job, tracer, update_progress, video=video, asr_model=asr_model)
        else:
            # Full pipeline: retrieve captions -> validate -> atomic save basic captions -> isolated background translation
            mark("fetching", "正在读取视频信息…", stage="FETCHING_METADATA", progress=8)
            try:
                if external:
                    fetched = _retrieve_media(video, lang, job, tracer, update_progress, asr_model=asr_model)
                else:
                    fetched = _retrieve_with_recovery(yt, lang, job, tracer, update_progress)
            except CaptionFetchError as mm_exc:
                det_lang = base(mm_exc.detected_language)
                if (
                    allow_reconcile
                    and mm_exc.error_code == "LANGUAGE_NOT_FOUND"
                    and det_lang in SUPPORTED_LANGS
                    and det_lang != lang
                ):
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE main.videos SET language_code = ?, updated_at = ? WHERE user_id=current_user_id() AND id = ? AND caption_job = ?",
                            (det_lang, utc_now(), vid, job),
                        )
                    lang = det_lang
                    tracer.language = det_lang
                    mark("fetching", f"检测到视频原语言为{_lang_label(det_lang)}，自动切换并获取字幕…", stage="FETCHING_METADATA", progress=15)
                    fetched = _retrieve_with_recovery(yt, det_lang, job, tracer, update_progress)
                else:
                    raise

        # Compatibility branch for unit tests monkeypatching yt.retrieve() -> (source, duration)
        if isinstance(fetched, tuple):
            source, duration = fetched
            if not mark("checking", "正在核对字幕文本与时间…", stage="VALIDATING_CAPTIONS", progress=70):
                return
            cues = parse(source)
            duration = duration or video.get("duration_ms", 0)
            verify(source, cues, yt, lang, duration)
            kind = "自动" if source.is_generated else "人工"
            reason = f"YouTube {kind} · {source.language_code} · {len(cues)} 条原文与时间已核对"
            if not duration:
                reason += " · 未取得总时长"
            ingest_sentences_for_video(vid, "", track_lang=lang, verified=(job, yt, cues, kind, reason, duration))
            basic_saved = True
            return

        bundle: TrackBundle = fetched
        if repair_sparse:
            old_span = sum(s["end_ms"] - s["start_ms"] for s in sents)
            new_span = sum(s.end_ms - s.start_ms for s in bundle.sentences)
            if (new_span <= old_span or len(bundle.sentences) < len(sents) or asr.repetitive_cues(bundle.raw_cues)
                    or asr.suspect_coverage([(s.start_ms, s.end_ms) for s in bundle.sentences], bundle.duration_ms)
                    or not bundle.sentences):
                mark("ready", "新识别结果未改善覆盖，已保留原字幕。建议核对语言或导入字幕。",
                     stage="READY", progress=100, clear_job=True)
                return
            bundle.protect_edits = True
        if bundle.course_lang in SUPPORTED_LANGS and lang != bundle.course_lang:
            if allow_reconcile or lang == "auto":
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE main.videos SET language_code = ?, updated_at = ? WHERE user_id=current_user_id() AND id = ? AND caption_job = ?",
                        (bundle.course_lang, utc_now(), vid, job),
                    )
            lang = bundle.course_lang
            tracer.language = lang
        if not mark("checking", "正在保存字幕…", stage="SAVING_CAPTIONS", progress=76):
            return

        ingest_sentences_for_video(vid, "", track_lang=lang, bundle=bundle)
        if not str(bundle.extractor_level or "").startswith("cache:"):
            try:
                with get_conn() as conn:
                    save_caption_cache(conn, bundle)
            except Exception:
                pass
        basic_saved = True
        tracer.record(
            "SAVING_CAPTIONS",
            provider=bundle.extractor_level,
            status="ok",
            language_code=bundle.language_code,
            is_generated=bundle.is_generated,
            cues_count=len(bundle.sentences),
            valid_text_length=sum(len(s.text) for s in bundle.sentences),
            final_source=tracer.final_source or bundle.extractor_level,
        )
        tracer.record(
            "READY",
            provider=bundle.extractor_level,
            status="ok",
            language_code=bundle.language_code,
            is_generated=bundle.is_generated,
            cues_count=len(bundle.sentences),
            final_source=tracer.final_source or bundle.extractor_level,
            detail="基础字幕已保存并可立即开始学习",
        )
        # Immediately transition caption_state to 'ready' so user can study basic captions right away!
        mark("ready", f"字幕已就绪 · {bundle.verification_summary}", stage="TRANSLATING", progress=90, error_code="", clear_job=False)

        # Close the temporary stream. Only exact text + neighbor matches
        # can be reused after sentence segmentation and optional ASR review.
        with _CANCEL_LOCK:
            preview_rows = _ASR_PREVIEWS.pop(job, ())
        preview_pairs = {
            (row["text"], row["_context"]): {"zh": row.get("text_zh", ""), "en": row.get("text_en", "")}
            for row in preview_rows if row.get("_context") and row.get("language") == lang
        }

        # Enhancement stage (strictly isolated: translation failures NEVER fail or wipe basic captions!)
        with get_conn() as conn:
            need_tr = missing_count(conn, vid, lang)

        tr_note = ""
        tr_err_code = ""
        if need_tr > 0:
            tr_label = "正在补全中文译文" if lang == "en" else "正在补全中英译文"
            tr_done_label = "中文翻译" if lang == "en" else "中英翻译"

            def _tr_prog(stage_name: str, done: int, total: int) -> None:
                pct = 90 + int((done / max(1, total)) * 9)
                mark("ready", f"字幕已就绪 · {tr_label} ({done}/{total})…", stage="TRANSLATING", progress=pct)

            try:
                mark("ready", "字幕已就绪 · 正在后台生成翻译…", stage="TRANSLATING", progress=90)
                res_tr = asyncio.run(translate_video_sentences(
                    video_id=vid, builtin_only=True, progress_cb=_tr_prog,
                    **({"preview_pairs": preview_pairs} if preview_pairs else {}),
                ))
                if res_tr.get("engine") == "disabled":
                    tr_err_code = "FREE_TRANSLATE_DISABLED"
                    tr_note = " · 未启用免费翻译兜底，请一键启用或配置翻译模型"
                elif res_tr.get("translated"):
                    tr_note = f" · 已生成{tr_done_label} ({res_tr['translated']} 句)"
                elif res_tr.get("partial_error"):
                    tr_err_code = "FREE_TRANSLATE_UNAVAILABLE"
                    tr_note = " · 翻译暂未就绪（内置免费翻译暂不可用，请配置翻译模型，或导入中英文字幕）"
            except Exception as exc:
                code, _ = classify_caption_error(exc)
                tracer.record("TRANSLATING", provider="translation", status="error", error_code=code, exception_type=type(exc).__name__, detail=str(exc))
                tr_err_code = "FREE_TRANSLATE_UNAVAILABLE"
                tr_note = " · 翻译暂未就绪（内置免费翻译暂不可用，请配置翻译模型，或导入中英文字幕）"

        with get_conn() as conn:
            still_missing = missing_count(conn, vid, lang)
            final_msg = f"{bundle.verification_summary}{tr_note}"
            conn.execute(
                """
                UPDATE main.videos
                SET caption_state = 'ready',
                    caption_job = '',
                    pipeline_stage = ?,
                    pipeline_progress = 100,
                    caption_message = ?,
                    caption_error_code = '',
                    caption_diagnostics_json = ?,
                    updated_at = ?
                WHERE user_id=current_user_id() AND id = ? AND caption_job = ?
                """,
                ("partial" if still_missing else "completed", final_msg, tracer.to_json(), utc_now(), vid, job),
            )
        if not external and (bundle.word_timing_source not in ("caption", "asr") or (bundle.word_timing_coverage or 0.0) < 0.85):
            word_timing_healer.wake(force=False, video_ids=[vid])
    except (JobCancelled, InterruptedError):
        tracer.record("CANCELLED", status="cancelled", error_code="TASK_INTERRUPTED")
        if basic_saved:
            mark("ready", "基础字幕已保存，后续增强任务已取消", stage="partial", progress=100, error_code="", clear_job=True)
        elif action == "retranscribe" and has_existing_sentences:
            mark("ready", "已取消重新转写，原有字幕已保留", stage="completed", progress=100, error_code="", clear_job=True)
        else:
            mark("cancelled", "已取消字幕获取任务", stage="CANCELLED", progress=0, error_code="TASK_INTERRUPTED", clear_job=True)
    except Exception as e:
        code, msg = classify_caption_error(e)
        if not tracer.fallback_reason:
            tracer.fallback_reason = f"{code}: {_sanitize_text(str(e), 140)}"
        tracer.record("FAILED", status="error", error_code=code, exception_type=type(e).__name__, fallback_reason=tracer.fallback_reason, detail=str(e))
        if basic_saved:
            # Never fail a course whose basic captions are already safely persisted!
            mark("ready", f"基础字幕已就绪，后台增强未完成（{code}），可稍后单独重试", stage="partial", progress=100, error_code="", clear_job=True)
        elif action == "retranscribe" and has_existing_sentences:
            mark("ready", f"重新转写失败，已保留原有字幕：{msg}", stage="completed", progress=100, error_code=code, clear_job=True)
        else:
            mark("failed", msg, stage="FAILED", progress=0, error_code=code, clear_job=True)
    finally:
        # Absolute guarantee: never leave this job stuck in fetching/checking
        with get_conn() as conn:
            stuck = conn.execute(
                "SELECT caption_state FROM videos WHERE id = ? AND caption_job = ?",
                (vid, job),
            ).fetchone()
            if stuck and stuck["caption_state"] in ("fetching", "checking"):
                now = utc_now()
                if basic_saved or (action == "retranscribe" and has_existing_sentences):
                    conn.execute(
                        """
                        UPDATE main.videos
                        SET caption_state = 'ready',
                            pipeline_stage = 'partial',
                            pipeline_progress = 100,
                            caption_job = '',
                            caption_heartbeat_at = ?,
                            caption_diagnostics_json = ?,
                            updated_at = ?
                        WHERE user_id=current_user_id() AND id = ? AND caption_job = ?
                        """,
                        (now, tracer.to_json(), now, vid, job),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE main.videos
                        SET caption_state = 'failed',
                            pipeline_stage = 'FAILED',
                            caption_job = '',
                            caption_error_code = 'TASK_INTERRUPTED',
                            caption_message = '任务异常结束，已自动释放状态，请点击重试',
                            caption_heartbeat_at = ?,
                            caption_diagnostics_json = ?,
                            updated_at = ?
                        WHERE user_id=current_user_id() AND id = ? AND caption_job = ?
                        """,
                        (now, tracer.to_json(), now, vid, job),
                    )
        with _CANCEL_LOCK:
            _CANCELLED_JOBS.discard(job)
            _ASR_PREVIEWS.pop(job, None)
        _ACTIVE_JOB_CTX.reset(token)


def enqueue_local_audio(
    conn: sqlite3.Connection,
    tasks: Any,
    video: Any,
    audio_path: Any,
    mode: str = "transcribe",
    asr_model: str | None = None,
) -> str:
    job = uuid4().hex
    now = utc_now()
    is_align = mode == "align"
    conn.execute(
        """
        UPDATE main.videos
        SET caption_job = ?,
            caption_state = ?,
            pipeline_stage = ?,
            pipeline_progress = 10,
            caption_message = ?,
            caption_error_code = '',
            caption_started_at = ?,
            caption_heartbeat_at = ?,
            caption_attempt_count = COALESCE(caption_attempt_count, 0) + 1
        WHERE user_id=current_user_id() AND id = ?
        """,
        (
            job,
            "ready" if is_align else "fetching",
            "ALIGNING" if is_align else "TRANSCRIBING",
            "字幕已就绪 · 正在用本地音频离线对齐逐词时间轴（faster-whisper）…" if is_align else "正在准备本地音视频语音转写（faster-whisper）…",
            now,
            now,
            video["id"],
        ),
    )
    tasks.add_task(run_owned, user_id(), process_local_audio, dict(video), job, str(audio_path), mode, asr_model)
    return job


def process_local_audio(
    video: dict[str, Any],
    job: str,
    audio_path_str: str,
    mode: str = "transcribe",
    asr_model: str | None = None,
) -> None:
    """Transcribe or align a user-provided local audio/video file in background without blocking the web main thread.
    When mode == 'align', existing sentence texts, translations, notes, and bookmarks are 100% preserved."""
    from pathlib import Path
    from app.routers.captions import ingest_sentences_for_video
    from app.services.translation import translate_video_sentences

    vid = video["id"]
    yt = video["youtube_id"]
    lang = video.get("language_code") or "ru"
    audio_path = Path(audio_path_str)
    tracer = _JobTracer(job, yt, lang)
    is_align = mode == "align"
    basic_saved = is_align

    def mark(state: str, msg: str = "", *, stage: str | None = None, progress: int | None = None, error_code: str | None = None, clear_job: bool = False) -> int:
        now = utc_now()
        with get_conn() as conn:
            sets = ["caption_state = ?", "caption_message = ?", "caption_heartbeat_at = ?", "caption_diagnostics_json = ?", "updated_at = ?"]
            vals: list[Any] = [state, msg, now, tracer.to_json(), now]
            if stage is not None:
                sets.append("pipeline_stage = ?")
                vals.append(stage)
            if progress is not None:
                sets.append("pipeline_progress = ?")
                vals.append(max(0, min(100, int(progress))))
            if error_code is not None:
                sets.append("caption_error_code = ?")
                vals.append(error_code)
            if clear_job:
                sets.append("caption_job = ''")
            vals.extend([vid, job])
            return conn.execute(f"UPDATE main.videos SET {', '.join(sets)} WHERE user_id=current_user_id() AND id = ? AND caption_job = ?", vals).rowcount

    try:
        mark(
            "ready" if is_align else "fetching",
            "字幕已就绪 · 正在解码本地音轨并加载 faster-whisper 模型（离线逐词对齐）…" if is_align else "正在解码本地音轨并加载 faster-whisper 模型…",
            stage="ALIGNING" if is_align else "TRANSCRIBING",
            progress=18,
        )

        def _prog(pct: int, msg: str) -> None:
            if is_cancelled(job):
                raise JobCancelled("cancelled")
            mark(
                "ready" if is_align else "fetching",
                f"字幕已就绪 · 离线音频逐词对齐中（{pct}%）…" if is_align else msg,
                stage="ALIGNING" if is_align else "TRANSCRIBING",
                progress=20 + int(pct * 0.65 if is_align else pct * 0.55),
            )

        asr_meta: dict[str, Any] = {}
        raw_cues, words, dur_ms, avg_conf, engine = asr.transcribe_audio_auto(
            audio_path,
            lang,
            video=video,
            duration_ms=int(video.get("duration_ms") or 0),
            progress_cb=_prog,
            cancel_check=lambda: is_cancelled(job),
            model_size=asr_model,
            language_result=asr_meta,
        )
        used_provider = str(asr_meta.get("asr_provider") or engine or "local")
        used_model = str(asr_meta.get("asr_model") or (asr_model or (asr._resolve_model_size() if engine == "local" else "")))
        used_beam = int(asr_meta.get("asr_beam_size") or 0)
        used_conf = asr_meta.get("asr_avg_confidence")
        if not isinstance(used_conf, (int, float)):
            used_conf = float(avg_conf) if isinstance(avg_conf, (int, float)) else 0.0
        tracer.set_asr_meta(
            provider=used_provider,
            model=used_model,
            avg_confidence=float(used_conf),
            beam_size=used_beam,
        )
        if not raw_cues or (is_align and not words):
            raise CaptionFetchError("TRANSCRIPTION_UNAVAILABLE", "本地音频未能识别出有效的逐词语音时间轴。")

        if is_align:
            mark("ready", "字幕已就绪 · 正在将本地音频逐词时间轴无损对齐到现有字幕…", stage="ALIGNING", progress=90)
            with get_conn() as conn:
                sents = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC", (vid,)).fetchall()
                ]
            if not sents:
                raise CaptionFetchError("VALIDATION_FAILED", "当前课程尚无字幕可对齐，请改用「本地音视频转写」。")
            cov = _apply_word_stream_to_video(vid, yt, lang, sents, words, "asr")
            if cov <= 0:
                raise CaptionFetchError("VALIDATION_FAILED", "本地音频内容与当前课程字幕匹配度过低，已保留原有字幕与时间轴。")
            tracer.record(
                "ALIGNING",
                provider="local_asr_align",
                status="ok",
                language_code=lang,
                cues_count=len(sents),
                final_source=f"local_asr_align ({lang})",
                detail=f"离线本地音频对齐成功：覆盖率 {int(round(cov * 100))}%，保留全部原字幕/译文/笔记",
            )
            with get_conn() as conn:
                incomplete = missing_count(conn, vid, lang)
            mark(
                "ready",
                f"字幕已就绪 · 本地音频离线逐词对齐 {int(round(cov * 100))}%（原字幕与笔记已完整保留）",
                stage="partial" if incomplete else "completed",
                progress=100,
                error_code="",
                clear_job=True,
            )
            return

        tracer.record("PARSING_CAPTIONS", provider=f"{used_provider}_asr", status="ok", language_code=lang, is_generated=True, cues_count=len(raw_cues), valid_text_length=sum(len(c.text) for c in raw_cues))
        mark("checking", "正在整理完整句子与词级时间戳…", stage="PROCESSING_SENTENCES", progress=78)
        sentences = SemanticSentenceSegmenter(lang).segment(raw_cues, words, strict_words=False)
        model_label = used_model or engine
        ext_level = f"L4_local_upload_asr@{used_model}" if used_model else "L4_local_upload_asr"
        bundle = TrackBundle(
            video_id=yt,
            course_lang=lang,
            language_code=lang,
            is_generated=True,
            extractor_level=ext_level,
            title=video.get("title") or "",
            channel=video.get("channel") or "",
            duration_ms=dur_ms or int(video.get("duration_ms") or 0),
            raw_cues=raw_cues,
            sentences=sentences,
            verification_level="stageC_local_asr" if engine == "local" else "stageC_cloud_asr",
            verification_summary=f"本地音视频转写 ({model_label} · {len(sentences)} 句 · 置信度 {int(float(used_conf) * 100)}%)",
            word_timing_source="asr" if words else "estimated",
            word_timing_coverage=1.0 if words else 0.0,
            job_id=job,
        )
        _verify_bundle_stage1(bundle, tracer=tracer)
        mark("checking", "正在保存转写字幕…", stage="SAVING_CAPTIONS", progress=84)
        ingest_sentences_for_video(vid, "", track_lang=lang, bundle=bundle)
        if not str(bundle.extractor_level or "").startswith("cache:"):
            try:
                with get_conn() as conn:
                    save_caption_cache(conn, bundle)
            except Exception:
                pass
        basic_saved = True
        tracer.record("READY", provider="local_asr", status="ok", language_code=lang, cues_count=len(sentences), final_source=f"local_asr ({lang})")
        mark("ready", f"字幕已就绪 · {bundle.verification_summary}", stage="TRANSLATING", progress=92)

        tr_note = ""
        try:
            mark("ready", "字幕已就绪 · 正在后台生成翻译…", stage="TRANSLATING", progress=94)
            def _local_progress(_stage: str, done: int, total: int) -> None:
                mark("ready", f"字幕已就绪 · 正在补全中英译文 ({done}/{total})…", stage="TRANSLATING",
                     progress=94 + int(5 * done / max(total, 1)))

            res_tr = asyncio.run(translate_video_sentences(video_id=vid, builtin_only=True, progress_cb=_local_progress))
            tr_note = f" · 已生成中英翻译 ({res_tr['translated']} 句)"
        except Exception:
            tr_note = " · 翻译暂未就绪，可稍后单独补全"

        with get_conn() as conn:
            incomplete = missing_count(conn, vid, lang)
        mark("ready", f"{bundle.verification_summary}{tr_note}", stage="partial" if incomplete else "completed",
             progress=100, error_code="", clear_job=True)
    except (JobCancelled, InterruptedError):
        tracer.record("CANCELLED", status="cancelled", error_code="TASK_INTERRUPTED")
        if basic_saved:
            mark("ready", "基础转写字幕已保存，后续增强已取消", stage="partial", progress=100, error_code="", clear_job=True)
        else:
            mark("cancelled", "已取消本地语音转写任务", stage="CANCELLED", progress=0, error_code="TASK_INTERRUPTED", clear_job=True)
    except Exception as e:
        code, msg = classify_caption_error(e)
        tracer.record("FAILED", status="error", error_code=code, exception_type=type(e).__name__, detail=str(e))
        if basic_saved:
            mark("ready", f"基础转写字幕已就绪，后台翻译未完成（{code}）", stage="partial", progress=100, error_code="", clear_job=True)
        else:
            mark("failed", msg, stage="FAILED", progress=0, error_code=code, clear_job=True)
    finally:
        asr.cleanup_audio_file(audio_path)
        with _CANCEL_LOCK:
            _CANCELLED_JOBS.discard(job)
