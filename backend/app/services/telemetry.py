"""Opt-in anonymous usage statistics (strict allowlist, no device ID, no PII).

Privacy & safety invariants:
- Default consent is ``undecided`` (strictly opt-in). Until ``consent == "accepted"``:
  - ``record_event`` and ``record_error`` are strict no-ops (nothing accumulated on disk).
  - ``flush_telemetry`` makes zero network requests.
- Switching consent to ``declined`` immediately clears any locally buffered counts/errors.
- No device ID, username, hostname, IP address, URL, video title, local file path,
  transcript text, note, or API key is ever collected or transmitted.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from typing import Any
from urllib.parse import urlparse
import urllib.error
import urllib.request

from app.db import get_db_path
from app.services.updater import get_current_version, get_runtime_install_info

logger = logging.getLogger("slushay.telemetry")

# Default Cloudflare Worker relay URL; override via SLUSHAY_TELEMETRY_URL env var.
DEFAULT_TELEMETRY_ENDPOINT = "https://slushay-telemetry.18311594013.workers.dev"

ALLOWED_CONSENTS = frozenset({"undecided", "accepted", "declined"})
ALLOWED_OS = frozenset({"windows", "macos", "linux", "unknown"})
ALLOWED_INSTALL_MODES = frozenset(
    {"windows_installer", "macos_bundle", "git_source", "docker", "unknown"}
)
ALLOWED_LANGUAGES = frozenset({"ru", "es", "en", "other"})
ALLOWED_THEMES = frozenset({"classic", "print", "film", "other"})
ALLOWED_COUNTS = frozenset(
    {
        "app_launch",
        "import_youtube",
        "import_bilibili",
        "import_local",
        "import_other",
        "word_click",
        "blind_mode_toggle",
        "corpus_save",
        "word_save",
        "sentence_save",
        "subtitle_export",
    }
)
ALLOWED_ERRORS = frozenset(
    {
        "yt_dlp_429",
        "yt_dlp_network",
        "yt_dlp_unavailable",
        "bilibili_auth",
        "bilibili_fetch",
        "whisper_failed",
        "whisper_oom",
        "caption_parse",
        "translate_failed",
        "local_media_failed",
        "update_failed",
        "other_error",
    }
)

_REPORT_INTERVAL_SEC = 120
_HTTP_TIMEOUT_SEC = 4.0
_LOCK = threading.Lock()
_SEND_LOCK = threading.Lock()


def _utc8_today() -> str:
    now = datetime.now(timezone.utc) + timedelta(hours=8)
    return now.strftime("%Y-%m-%d")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_path() -> Path:
    return get_db_path().parent / "telemetry_state.json"


def _detect_os_family() -> str:
    plat = sys.platform.lower()
    if plat.startswith("win"):
        return "windows"
    if plat == "darwin":
        return "macos"
    if plat.startswith("linux"):
        return "linux"
    return "unknown"


def _normalize_install_mode(raw: str) -> str:
    clean = (raw or "").strip().lower()
    if clean in ALLOWED_INSTALL_MODES:
        return clean
    if clean == "macos_app":
        return "macos_bundle"
    return "unknown"


def _normalize_language(raw: str | None) -> str:
    clean = (raw or "").strip().lower()
    return clean if clean in ALLOWED_LANGUAGES else "other"


def _normalize_theme(raw: str | None) -> str:
    clean = (raw or "").strip().lower()
    return clean if clean in ALLOWED_THEMES else "other"


def get_telemetry_endpoint() -> str:
    env_url = os.getenv("SLUSHAY_TELEMETRY_URL")
    raw = (env_url if env_url is not None else DEFAULT_TELEMETRY_ENDPOINT).strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        return ""
    return raw


def _default_state() -> dict[str, Any]:
    return {
        "consent": "undecided",
        "consent_updated_at": None,
        "pending_date": _utc8_today(),
        "language": "ru",
        "theme": "classic",
        "counts": {},
        "errors": {},
        "last_sent_at": None,
        "last_sent_date": None,
        "last_error": None,
    }


def _load_state_unlocked() -> dict[str, Any]:
    path = _state_path()
    base = _default_state()
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return base
    if not isinstance(raw, dict):
        return base
    consent = str(raw.get("consent") or "undecided").strip().lower()
    base["consent"] = consent if consent in ALLOWED_CONSENTS else "undecided"
    base["consent_updated_at"] = raw.get("consent_updated_at") or None
    base["pending_date"] = (
        str(raw.get("pending_date"))
        if isinstance(raw.get("pending_date"), str) and len(str(raw.get("pending_date"))) == 10
        else _utc8_today()
    )
    base["language"] = _normalize_language(raw.get("language"))
    base["theme"] = _normalize_theme(raw.get("theme"))

    counts: dict[str, int] = {}
    if isinstance(raw.get("counts"), dict):
        for k, v in raw["counts"].items():
            if k in ALLOWED_COUNTS and isinstance(v, (int, float)) and int(v) > 0:
                counts[k] = min(10000, int(v))
    base["counts"] = counts

    errors: dict[str, int] = {}
    if isinstance(raw.get("errors"), dict):
        for k, v in raw["errors"].items():
            if k in ALLOWED_ERRORS and isinstance(v, (int, float)) and int(v) > 0:
                errors[k] = min(500, int(v))
    base["errors"] = errors

    base["last_sent_at"] = raw.get("last_sent_at") or None
    base["last_sent_date"] = raw.get("last_sent_date") or None
    base["last_error"] = raw.get("last_error") or None
    return base


def _save_state_unlocked(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".telemetry-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _build_payload(state: dict[str, Any], *, preview_sample: bool = False) -> dict[str, Any]:
    counts = dict(state.get("counts") or {})
    errors = dict(state.get("errors") or {})
    if preview_sample and not counts:
        counts = {"app_launch": 1}
    return {
        "schema_version": 1,
        "date": state.get("pending_date") or _utc8_today(),
        "env": {
            "app_version": get_current_version(),
            "os": _detect_os_family(),
            "install_mode": _normalize_install_mode(str(get_runtime_install_info().get("install_mode") or "")),
        },
        "preferences": {
            "language": _normalize_language(state.get("language")),
            "theme": _normalize_theme(state.get("theme")),
        },
        "counts": dict(sorted(counts.items())),
        "errors": dict(sorted(errors.items())),
    }


def _public_status_unlocked(state: dict[str, Any]) -> dict[str, Any]:
    endpoint = get_telemetry_endpoint()
    host = urlparse(endpoint).netloc if endpoint else ""
    consent = state["consent"]
    return {
        "consent": consent,
        "enabled": consent == "accepted",
        "endpoint_configured": bool(endpoint),
        "endpoint_host": host,
        "last_sent_at": state.get("last_sent_at"),
        "last_error": state.get("last_error"),
        "pending_events": sum(state.get("counts", {}).values()) + sum(state.get("errors", {}).values()),
        "preview_payload": _build_payload(state, preview_sample=True),
    }


def get_telemetry_status() -> dict[str, Any]:
    with _LOCK:
        state = _load_state_unlocked()
        return _public_status_unlocked(state)


def set_telemetry_consent(
    consent: str,
    *,
    language: str | None = None,
    theme: str | None = None,
    trigger_flush: bool = True,
) -> dict[str, Any]:
    clean = (consent or "").strip().lower()
    if clean not in ("accepted", "declined"):
        raise ValueError("consent 仅支持 accepted 或 declined")

    should_bg_flush = False
    with _LOCK:
        state = _load_state_unlocked()
        state["consent"] = clean
        state["consent_updated_at"] = _utc_now_iso()
        if language is not None:
            state["language"] = _normalize_language(language)
        if theme is not None:
            state["theme"] = _normalize_theme(theme)

        if clean == "declined":
            state["counts"] = {}
            state["errors"] = {}
            state["last_error"] = None
        else:
            state["pending_date"] = _utc8_today()
            if not state["counts"]:
                state["counts"]["app_launch"] = 1
            should_bg_flush = trigger_flush and bool(get_telemetry_endpoint())
        _save_state_unlocked(state)
        result = _public_status_unlocked(state)

    if should_bg_flush and not os.getenv("PYTEST_CURRENT_TEST"):
        schedule_background_flush(delay_sec=1.5)
    return result


def record_event(
    event: str | None = None,
    *,
    delta: int = 1,
    error_code: str | None = None,
    language: str | None = None,
    theme: str | None = None,
) -> bool:
    """Record an allowlisted usage counter or error category when consent == accepted."""
    with _LOCK:
        state = _load_state_unlocked()
        if state["consent"] != "accepted":
            return False

        changed = False
        today = _utc8_today()
        if state.get("pending_date") != today and not state["counts"] and not state["errors"]:
            state["pending_date"] = today

        if language is not None:
            norm_lang = _normalize_language(language)
            if norm_lang != state["language"]:
                state["language"] = norm_lang
                changed = True
        if theme is not None:
            norm_theme = _normalize_theme(theme)
            if norm_theme != state["theme"]:
                state["theme"] = norm_theme
                changed = True

        step = max(1, min(500, int(delta or 1)))
        if event and event in ALLOWED_COUNTS:
            keys = (event, "corpus_save") if event in ("word_save", "sentence_save") else (event,)
            for key in keys:
                cur = int(state["counts"].get(key, 0))
                state["counts"][key] = min(10000, cur + step)
            changed = True

        if error_code and error_code in ALLOWED_ERRORS:
            cur_err = int(state["errors"].get(error_code, 0))
            state["errors"][error_code] = min(500, cur_err + step)
            changed = True

        if changed:
            _save_state_unlocked(state)
        return changed


def record_corpus_save(item_type: str, language: str) -> None:
    event = {"word": "word_save", "sentence": "sentence_save"}.get(item_type, "corpus_save")
    try:
        record_event(event, language=language)
    except Exception:
        logger.debug("Could not record corpus counter", exc_info=True)


def record_video_import(platform: str | None) -> None:
    clean = (platform or "").strip().lower()
    if clean == "youtube":
        ev = "import_youtube"
    elif clean == "bilibili":
        ev = "import_bilibili"
    elif clean in ("local", "local_media"):
        ev = "import_local"
    else:
        ev = "import_other"
    try:
        record_event(ev)
    except Exception:
        pass


def classify_error_code(message: str | None) -> str:
    text = (message or "").lower()
    if "429" in text or "rate_limited" in text or "too many requests" in text or "限流" in text:
        return "yt_dlp_429"
    if "video_unavailable" in text:
        return "yt_dlp_unavailable"
    if "bilibili" in text or "b站" in text or "sessdata" in text:
        return "bilibili_auth" if ("sessdata" in text or "登录" in text or "401" in text) else "bilibili_fetch"
    if "whisper" in text or "faster-whisper" in text or "asr" in text:
        return "whisper_oom" if ("memory" in text or "oom" in text or "内存" in text) else "whisper_failed"
    if "yt-dlp" in text or "youtube" in text:
        if "unavailable" in text or "private" in text or "不可用" in text:
            return "yt_dlp_unavailable"
        return "yt_dlp_network"
    if "translate" in text or "翻译" in text:
        return "translate_failed"
    if "srt" in text or "vtt" in text or "字幕" in text:
        return "caption_parse"
    return "other_error"


def _send_http_post(url: str, payload: dict[str, Any]) -> tuple[bool, str | None]:
    target = f"{url}/v1/usage" if not url.endswith("/v1/usage") else url
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        target,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Slushay-Telemetry/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT_SEC) as resp:
            if 200 <= resp.status < 300:
                return True, None
            return False, f"http_{resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"http_{exc.code}"
    except Exception:
        return False, "network_error"


def flush_telemetry(*, force: bool = False) -> dict[str, Any]:
    """Send buffered anonymous counts if consent == accepted and endpoint is configured."""
    # Serialize the snapshot/send/ack cycle without blocking local event recording.
    with _SEND_LOCK:
        return _flush_once(force)


def _flush_once(force: bool) -> dict[str, Any]:
    endpoint = get_telemetry_endpoint()
    with _LOCK:
        state = _load_state_unlocked()
        if state["consent"] != "accepted":
            return {"sent": False, "reason": "consent_not_accepted", "status": _public_status_unlocked(state)}
        if not endpoint:
            return {"sent": False, "reason": "endpoint_not_configured", "status": _public_status_unlocked(state)}
        if not force and not state["counts"] and not state["errors"]:
            return {"sent": False, "reason": "throttled_or_empty", "status": _public_status_unlocked(state)}
        payload = _build_payload(state, preview_sample=force)
        snapshot_counts = dict(state["counts"])
        snapshot_errors = dict(state["errors"])

    ok, err_reason = _send_http_post(endpoint, payload)

    with _LOCK:
        state = _load_state_unlocked()
        if ok:
            # Subtract only what we actually transmitted so concurrent increments aren't lost.
            for k, sent_v in snapshot_counts.items():
                rem = int(state["counts"].get(k, 0)) - sent_v
                if rem > 0:
                    state["counts"][k] = rem
                else:
                    state["counts"].pop(k, None)
            for k, sent_v in snapshot_errors.items():
                rem = int(state["errors"].get(k, 0)) - sent_v
                if rem > 0:
                    state["errors"][k] = rem
                else:
                    state["errors"].pop(k, None)
            state["pending_date"] = _utc8_today()
            state["last_sent_at"] = _utc_now_iso()
            state["last_sent_date"] = _utc8_today()
            state["last_error"] = None
            _save_state_unlocked(state)
            return {"sent": True, "reason": "ok", "status": _public_status_unlocked(state)}
        state["last_error"] = err_reason
        _save_state_unlocked(state)
        return {"sent": False, "reason": err_reason or "network_error", "status": _public_status_unlocked(state)}


def start_reporting(*, initial_delay: float = 15.0) -> tuple[threading.Event, threading.Thread]:
    """One local server session. Stop wakes the worker for a final non-empty batch."""
    stop = threading.Event()

    def run() -> None:
        delay = initial_delay
        while True:
            closing = stop.wait(delay)
            try:
                flush_telemetry()
            except Exception:
                logger.debug("Usage report deferred", exc_info=True)
            if closing:
                return
            delay = _REPORT_INTERVAL_SEC

    worker = threading.Thread(target=run, name="slushay-usage", daemon=True)
    worker.start()
    return stop, worker


def stop_reporting(session: tuple[threading.Event, threading.Thread]) -> None:
    stop, worker = session
    stop.set()
    worker.join(timeout=_HTTP_TIMEOUT_SEC + 0.2)


def schedule_background_flush(delay_sec: float = 15.0) -> None:
    """Fire-and-forget daemon flush; never blocks app startup or raises to caller."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return

    def _worker() -> None:
        if delay_sec > 0:
            time.sleep(delay_sec)
        try:
            flush_telemetry(force=False)
        except Exception:
            logger.debug("Telemetry background flush ignored", exc_info=True)

    t = threading.Thread(target=_worker, name="slushay-telemetry-flush", daemon=True)
    t.start()
