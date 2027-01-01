"""Local CPU INT8 speech recognition (faster-whisper + PyAV) and Stage 3 audio verification."""
from __future__ import annotations

import difflib
import gc
import inspect
import json
import os
import re
import shutil
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import httpx

from app.db import get_conn, get_db_path
from app.services.captions import ParsedCue, TimedWord, clean_caption_text, norm_match_token
from app.tenancy import ADMIN_ID

_MODEL_LOCK = threading.Lock()
_MODELS: dict[str, Any] = {}
_MODEL_DOWNLOAD_LOCK = threading.Lock()
_MODEL_DOWNLOAD_STATES: dict[str, dict[str, Any]] = {}
_MODEL_DOWNLOAD_CANCEL: set[str] = set()
_HF_MIRROR_URL = "https://hf-mirror.com"
_ASR_SETTING_KEY = "asr_settings"
ASR_PROVIDER_MODES = ("local", "cloud", "auto")

ASR_MODEL_SPECS: dict[str, dict[str, Any]] = {
    "base": {
        "id": "base",
        "repo": "Systran/faster-whisper-base",
        "alt_repos": (),
        "approx_size_mb": 145,
        "label": "Base · 极速内置",
        "recommended_for": "速度最快，俄语/复杂口语误差偏大",
        "builtin": True,
    },
    "small": {
        "id": "small",
        "repo": "Systran/faster-whisper-small",
        "alt_repos": (),
        "approx_size_mb": 465,
        "label": "Small · 均衡推荐",
        "recommended_for": "俄/西/英日常推荐，比 Base 误听减少 85%+",
        "builtin": False,
    },
    "medium": {
        "id": "medium",
        "repo": "Systran/faster-whisper-medium",
        "alt_repos": (),
        "approx_size_mb": 1460,
        "label": "Medium · 高精离线",
        "recommended_for": "高准确度俄/西语，CPU 耗时较长",
        "builtin": False,
    },
    "large-v3-turbo": {
        "id": "large-v3-turbo",
        "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "alt_repos": ("deepdml/faster-whisper-large-v3-turbo-ct2",),
        "approx_size_mb": 1540,
        "label": "Large-v3-Turbo · 最高精度",
        "recommended_for": "接近人工听写精度，支持快速解码",
        "builtin": False,
    },
}

_ASR_INITIAL_PROMPTS: dict[str, str] = {
    "ru": "Привет! Это русская речь с правильной орфографией и пунктуацией.",
    "es": "¡Hola! Esto es español hablado con ortografía y puntuación correctas.",
    "en": "Hello! This is spoken English with accurate spelling and punctuation.",
}


def _apply_hf_mirror() -> None:
    os.environ["HF_ENDPOINT"] = _HF_MIRROR_URL
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    try:
        import huggingface_hub.constants as hf_constants

        hf_constants.ENDPOINT = _HF_MIRROR_URL
        hf_constants.HUGGINGFACE_CO_URL_TEMPLATE = (
            f"{_HF_MIRROR_URL}/{{repo_id}}/resolve/{{revision}}/{{filename}}"
        )
        if hasattr(hf_constants, "HF_HUB_DISABLE_XET"):
            hf_constants.HF_HUB_DISABLE_XET = True
    except Exception:
        pass
    try:
        import huggingface_hub.hf_api as hf_api

        if getattr(hf_api, "api", None) is not None:
            hf_api.api.endpoint = _HF_MIRROR_URL
    except Exception:
        pass


def _is_huggingface_reachable(timeout: float = 4.0) -> bool:
    try:
        resp = httpx.head("https://huggingface.co", timeout=timeout, follow_redirects=False)
        return 200 <= resp.status_code < 400
    except Exception:
        return False


class AudioDownloadError(RuntimeError):
    pass


class TranscriptionUnavailableError(RuntimeError):
    pass


def _detect_asr_device() -> tuple[str, str]:
    forced = (os.environ.get("SLUSHAY_WHISPER_DEVICE") or "").strip().lower()
    if forced == "cpu":
        return "cpu", "int8"
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def _bundled_model(size: str) -> Path | None:
    path = Path(__file__).resolve().parents[3] / "data" / "whisper-base"
    if size == "base" and all((path / name).is_file() for name in (
        "config.json", "model.bin", "tokenizer.json", "vocabulary.txt",
    )):
        return path
    return None


def get_models_dir() -> Path:
    d = get_db_path().parent / "whisper-models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _hf_candidate_repos(size: str) -> list[str]:
    repos: list[str] = []
    spec = ASR_MODEL_SPECS.get(size)
    if spec:
        repos.append(str(spec["repo"]))
        for alt in spec.get("alt_repos", ()):
            if alt not in repos:
                repos.append(str(alt))
    try:
        from faster_whisper import utils as fw_utils

        fw_repo = getattr(fw_utils, "_MODELS", {}).get(size)
        if isinstance(fw_repo, str) and "/" in fw_repo and fw_repo not in repos:
            repos.append(fw_repo)
    except Exception:
        pass
    default_repo = f"Systran/faster-whisper-{size}"
    if default_repo not in repos:
        repos.append(default_repo)
    return repos


def _local_model_dir(size: str) -> Path | None:
    bundled = _bundled_model(size)
    if bundled is not None:
        return bundled
    managed = get_db_path().parent / "whisper-models" / size
    model_bin = managed / "model.bin"
    if (
        model_bin.is_file()
        and model_bin.stat().st_size > 0
        and (managed / "config.json").is_file()
    ):
        return managed
    try:
        from huggingface_hub import try_to_load_from_cache

        for repo in _hf_candidate_repos(size):
            hit = try_to_load_from_cache(repo, "model.bin")
            if isinstance(hit, str) and Path(hit).is_file():
                return Path(hit).parent
    except Exception:
        pass
    return None


def _is_model_cached(model_size: str) -> bool:
    """Check whether faster-whisper CTranslate2 model is already cached locally without downloading."""
    return _local_model_dir(model_size) is not None


def _dir_size_mb(path: Path | None) -> float:
    if path is None or not path.exists():
        return 0.0
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    except OSError:
        return 0.0
    return round(total / (1024 * 1024), 1)


def _read_db_asr_settings() -> dict[str, Any]:
    try:
        with get_conn(system=True) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE user_id=? AND key = ?",
                (ADMIN_ID, _ASR_SETTING_KEY),
            ).fetchone()
            if row and row["value_json"]:
                data = json.loads(row["value_json"])
                if isinstance(data, dict):
                    return data
    except Exception:
        pass
    return {}


def _resolve_model_size(explicit: str | None = None) -> str:
    if explicit and str(explicit).strip():
        return str(explicit).strip()
    db_cfg = _read_db_asr_settings()
    db_model = str(db_cfg.get("model_size") or "").strip()
    if db_model in ASR_MODEL_SPECS:
        return db_model
    env_model = (os.environ.get("SLUSHAY_WHISPER_MODEL") or "").strip()
    if env_model:
        return env_model
    return "small" if _is_model_cached("small") else "base"


def _resolve_provider_mode() -> str:
    db_cfg = _read_db_asr_settings()
    db_mode = str(db_cfg.get("provider_mode") or "").strip().lower()
    if db_mode in ASR_PROVIDER_MODES:
        return db_mode
    env_mode = (os.environ.get("SLUSHAY_ASR_PROVIDER") or "").strip().lower()
    if env_mode in ASR_PROVIDER_MODES:
        return env_mode
    if env_mode in ("groq", "openai"):
        return "cloud"
    return "auto"


def _resolve_configured_beam_size() -> int:
    db_cfg = _read_db_asr_settings()
    raw = db_cfg.get("beam_size", 0)
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return 0
    return val if 0 <= val <= 5 else 0


def _resolve_auto_cleanup() -> bool:
    db_cfg = _read_db_asr_settings()
    raw = db_cfg.get("auto_cleanup_old_models")
    if isinstance(raw, bool):
        return raw
    return True


def _resolve_effective_beam_size(size: str, device: str, lang: str = "") -> int:
    db_beam = _resolve_configured_beam_size()
    if 1 <= db_beam <= 5:
        return db_beam
    env_beam = (os.environ.get("SLUSHAY_WHISPER_BEAM_SIZE") or "").strip()
    if env_beam.isdigit() and int(env_beam) >= 1:
        return int(env_beam)
    if device != "cpu":
        return 5
    if size == "large-v3-turbo":
        return 1
    if lang == "en" and size in ("base", "small"):
        return 1
    return 3


def _write_db_asr_settings(cfg: dict[str, Any]) -> None:
    with get_conn(system=True) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (user_id, key, value_json) VALUES (?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json
            """,
            (ADMIN_ID, _ASR_SETTING_KEY, json.dumps(cfg, ensure_ascii=False)),
        )


def _cleanup_orphaned_tmp_dirs(models_root: Path, max_age_sec: int = 600) -> None:
    if not models_root.exists():
        return
    with _MODEL_DOWNLOAD_LOCK:
        active_tmps = {
            str(st.get("tmp_dir"))
            for st in _MODEL_DOWNLOAD_STATES.values()
            if st.get("state") == "downloading" and st.get("tmp_dir")
        }
    now = time.time()
    for pattern in (".*.tmp.*", ".stale.*", ".trash.*"):
        for candidate in models_root.glob(pattern):
            if not candidate.is_dir():
                continue
            if str(candidate) in active_tmps:
                continue
            if pattern == ".*.tmp.*":
                try:
                    if (now - candidate.stat().st_mtime) <= max_age_sec:
                        continue
                except OSError:
                    continue
            shutil.rmtree(candidate, ignore_errors=True)


def _cleanup_other_downloaded_models(keep_size: str) -> list[dict[str, Any]]:
    """Remove other user-downloaded Whisper model directories to free disk space.
    Never deletes the bundled `base` model or the target `keep_size`.
    """
    cleaned: list[dict[str, Any]] = []
    models_root = get_db_path().parent / "whisper-models"
    cleaned_ids: set[str] = set()
    for mid, spec in ASR_MODEL_SPECS.items():
        if mid == keep_size or spec.get("builtin"):
            continue
        managed = models_root / mid
        if not managed.exists():
            continue
        freed_mb = _dir_size_mb(managed)
        with _MODEL_LOCK:
            popped = _MODELS.pop(mid, None)
        if popped is not None:
            del popped
            gc.collect()
        trash = models_root / f".trash.{mid}.{uuid4().hex[:8]}"
        try:
            managed.replace(trash)
        except OSError:
            # Windows mmap/handle lock: leave directory intact rather than half-deleting config.json.
            continue
        shutil.rmtree(trash, ignore_errors=True)
        with _MODEL_DOWNLOAD_LOCK:
            _MODEL_DOWNLOAD_STATES.pop(mid, None)
        cleaned.append({"id": mid, "freed_mb": freed_mb})
        cleaned_ids.add(mid)
    if cleaned_ids:
        db_cfg = _read_db_asr_settings()
        if db_cfg.get("model_size") in cleaned_ids:
            db_cfg["model_size"] = "base"
            try:
                _write_db_asr_settings(db_cfg)
            except Exception:
                pass
    return cleaned


def get_asr_settings() -> dict[str, Any]:
    return {
        "model_size": _resolve_model_size(),
        "provider_mode": _resolve_provider_mode(),
        "beam_size": _resolve_configured_beam_size(),
    }


def save_asr_settings(
    *,
    model_size: str | None = None,
    provider_mode: str | None = None,
    beam_size: int | None = None,
    auto_cleanup_old_models: bool | None = None,
) -> dict[str, Any]:
    updated = dict(_read_db_asr_settings())
    if model_size is not None:
        ms = str(model_size).strip()
        if ms not in ASR_MODEL_SPECS:
            raise ValueError(f"不支持的语音识别模型：{ms}")
        updated["model_size"] = ms
    if provider_mode is not None:
        pm = str(provider_mode).strip().lower()
        if pm not in ASR_PROVIDER_MODES:
            raise ValueError(f"不支持的转写模式：{pm}")
        updated["provider_mode"] = pm
    if beam_size is not None:
        if isinstance(beam_size, bool) or not isinstance(beam_size, int) or not (0 <= beam_size <= 5):
            raise ValueError("beam_size 必须为 0-5 的整数")
        updated["beam_size"] = beam_size
    if auto_cleanup_old_models is not None:
        updated["auto_cleanup_old_models"] = bool(auto_cleanup_old_models)
    with get_conn(system=True) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (user_id, key, value_json) VALUES (?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json
            """,
            (ADMIN_ID, _ASR_SETTING_KEY, json.dumps(updated, ensure_ascii=False)),
        )
    cleaned: list[dict[str, Any]] = []
    if model_size is not None and _resolve_auto_cleanup():
        ms = updated["model_size"]
        if ms == "base" or _is_model_cached(ms):
            cleaned = _cleanup_other_downloaded_models(keep_size=ms)
    caps = get_asr_capabilities()
    if cleaned:
        caps["cleaned_models"] = cleaned
    return caps


def _build_model_item(size: str, active_model: str | None = None) -> dict[str, Any]:
    spec = ASR_MODEL_SPECS[size]
    active = active_model if active_model is not None else _resolve_model_size()
    installed = (size in _MODELS) or _is_model_cached(size)
    local_dir = _local_model_dir(size) if installed else None
    with _MODEL_DOWNLOAD_LOCK:
        dl = dict(_MODEL_DOWNLOAD_STATES.get(size) or {})
    if dl.get("state") == "downloading":
        state = "downloading"
        progress = int(dl.get("progress") or 5)
        tmp_dir_str = dl.get("tmp_dir")
        if tmp_dir_str:
            dl_mb = _dir_size_mb(Path(tmp_dir_str))
            if dl_mb > 0 and spec["approx_size_mb"] > 0:
                est = min(92, max(progress, int((dl_mb / spec["approx_size_mb"]) * 90)))
                progress = est
        message = str(dl.get("message") or f"正在下载 {size} 模型…")
    elif installed:
        state = "ready"
        progress = 100
        if dl.get("state") == "ready" and dl.get("message"):
            message = str(dl["message"])
        elif spec["builtin"] and _bundled_model(size) is not None:
            message = "内置模型已就绪"
        else:
            message = "已安装"
    elif dl.get("state") == "error":
        state = "error"
        progress = int(dl.get("progress") or 0)
        message = str(dl.get("message") or "下载失败")
    else:
        state = "not_installed"
        progress = 0
        message = str(dl.get("message") or "")
    item = {
        "id": size,
        "label": spec["label"],
        "approx_size_mb": int(spec["approx_size_mb"]),
        "disk_size_mb": _dir_size_mb(local_dir) if installed else 0.0,
        "recommended_for": spec["recommended_for"],
        "builtin": bool(spec["builtin"]),
        "installed": bool(installed),
        "active": size == active,
        "state": state,
        "progress": progress,
        "message": message,
    }
    if dl.get("cleaned_models"):
        item["cleaned_models"] = list(dl["cleaned_models"])
    return item


def cancel_model_download(size: str) -> dict[str, Any]:
    size = str(size or "").strip()
    if size not in ASR_MODEL_SPECS:
        raise ValueError(f"不支持的语音识别模型：{size}")
    tmp_dir_str: str | None = None
    with _MODEL_DOWNLOAD_LOCK:
        _MODEL_DOWNLOAD_CANCEL.add(size)
        prev = _MODEL_DOWNLOAD_STATES.get(size) or {}
        if prev.get("tmp_dir"):
            tmp_dir_str = str(prev["tmp_dir"])
        _MODEL_DOWNLOAD_STATES[size] = {
            "state": "not_installed",
            "progress": 0,
            "message": "已取消下载",
        }
    if tmp_dir_str:
        shutil.rmtree(Path(tmp_dir_str), ignore_errors=True)
    return _build_model_item(size)


def start_model_download(
    size: str,
    *,
    activate: bool = True,
    cleanup_others: bool | None = None,
) -> dict[str, Any]:
    size = str(size or "").strip()
    if size not in ASR_MODEL_SPECS:
        raise ValueError(f"不支持的语音识别模型：{size}")
    do_cleanup = _resolve_auto_cleanup() if cleanup_others is None else bool(cleanup_others)
    if _is_model_cached(size):
        with _MODEL_DOWNLOAD_LOCK:
            _MODEL_DOWNLOAD_CANCEL.discard(size)
            _MODEL_DOWNLOAD_STATES[size] = {"state": "ready", "progress": 100, "message": "模型已就绪"}
        cleaned: list[dict[str, Any]] = []
        if activate:
            res = save_asr_settings(model_size=size)
            cleaned = list(res.get("cleaned_models") or [])
        elif do_cleanup:
            cleaned = _cleanup_other_downloaded_models(keep_size=size)
        item = _build_model_item(size)
        if cleaned:
            item["cleaned_models"] = cleaned
        return item

    with _MODEL_DOWNLOAD_LOCK:
        cur = _MODEL_DOWNLOAD_STATES.get(size)
        if cur and cur.get("state") == "downloading":
            already = True
        else:
            already = False
            _MODEL_DOWNLOAD_CANCEL.discard(size)
            _MODEL_DOWNLOAD_STATES[size] = {
                "state": "downloading",
                "progress": 5,
                "message": f"正在准备下载 {size} 模型…",
            }
    if already:
        return _build_model_item(size)

    def _is_download_cancelled() -> bool:
        with _MODEL_DOWNLOAD_LOCK:
            return size in _MODEL_DOWNLOAD_CANCEL

    def _abort_cancelled(tmp_path: Path) -> None:
        shutil.rmtree(tmp_path, ignore_errors=True)
        with _MODEL_DOWNLOAD_LOCK:
            _MODEL_DOWNLOAD_CANCEL.discard(size)

    def _worker() -> None:
        models_root = get_models_dir()
        _cleanup_orphaned_tmp_dirs(models_root)
        target_dir = models_root / size
        tmp_dir = models_root / f".{size}.tmp.{uuid4().hex[:8]}"
        try:
            if _is_download_cancelled():
                _abort_cancelled(tmp_dir)
                return
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            try:
                import huggingface_hub.constants as hf_constants

                if hasattr(hf_constants, "HF_HUB_DISABLE_XET"):
                    hf_constants.HF_HUB_DISABLE_XET = True
            except Exception:
                pass
            with _MODEL_DOWNLOAD_LOCK:
                if size in _MODEL_DOWNLOAD_CANCEL:
                    _MODEL_DOWNLOAD_CANCEL.discard(size)
                    return
                _MODEL_DOWNLOAD_STATES[size] = {
                    "state": "downloading",
                    "progress": 10,
                    "message": f"正在连接模型仓库下载 {size}…",
                    "tmp_dir": str(tmp_dir),
                }
            if not os.environ.get("HF_ENDPOINT") and not _is_huggingface_reachable(timeout=4.0):
                _apply_hf_mirror()
            from faster_whisper import download_model

            spec = ASR_MODEL_SPECS[size]
            candidate_repos = [str(spec["repo"])]
            for alt in spec.get("alt_repos", ()):
                alt_s = str(alt).strip()
                if alt_s and alt_s not in candidate_repos:
                    candidate_repos.append(alt_s)

            last_exc: Exception | None = None
            downloaded_ok = False
            for idx, repo_or_size in enumerate(candidate_repos):
                if _is_download_cancelled():
                    _abort_cancelled(tmp_dir)
                    return
                if idx > 0 and tmp_dir.exists():
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                tmp_dir.mkdir(parents=True, exist_ok=True)
                with _MODEL_DOWNLOAD_LOCK:
                    if size in _MODEL_DOWNLOAD_CANCEL:
                        _MODEL_DOWNLOAD_CANCEL.discard(size)
                        shutil.rmtree(tmp_dir, ignore_errors=True)
                        return
                    _MODEL_DOWNLOAD_STATES[size] = {
                        "state": "downloading",
                        "progress": 20,
                        "message": f"正在下载 {size} 模型（约 {spec['approx_size_mb']} MB）…",
                        "tmp_dir": str(tmp_dir),
                    }
                try:
                    download_model(repo_or_size, output_dir=str(tmp_dir))
                except Exception as exc:
                    if _is_download_cancelled():
                        _abort_cancelled(tmp_dir)
                        return
                    if not os.environ.get("HF_ENDPOINT"):
                        _apply_hf_mirror()
                        try:
                            download_model(repo_or_size, output_dir=str(tmp_dir))
                        except Exception as exc_mirror:
                            last_exc = exc_mirror
                            continue
                    else:
                        last_exc = exc
                        continue

                if _is_download_cancelled():
                    _abort_cancelled(tmp_dir)
                    return
                model_bin = tmp_dir / "model.bin"
                if model_bin.is_file() and model_bin.stat().st_size > 0 and (tmp_dir / "config.json").is_file():
                    downloaded_ok = True
                    break
                last_exc = RuntimeError("模型下载完成但缺少 model.bin 或 config.json")

            if not downloaded_ok:
                raise last_exc or RuntimeError("模型下载失败")

            if _is_download_cancelled():
                _abort_cancelled(tmp_dir)
                return

            with _MODEL_DOWNLOAD_LOCK:
                if size in _MODEL_DOWNLOAD_CANCEL:
                    _MODEL_DOWNLOAD_CANCEL.discard(size)
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return
                _MODEL_DOWNLOAD_STATES[size] = {
                    "state": "downloading",
                    "progress": 95,
                    "message": "正在校验并安装模型…",
                }

            stale_dir: Path | None = None
            if target_dir.exists():
                stale_dir = models_root / f".stale.{size}.{uuid4().hex[:8]}"
                try:
                    target_dir.replace(stale_dir)
                except OSError:
                    stale_dir = None
                    shutil.rmtree(target_dir, ignore_errors=True)
            tmp_dir.replace(target_dir)
            if stale_dir is not None:
                shutil.rmtree(stale_dir, ignore_errors=True)
            for p in models_root.glob(".stale.*"):
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)

            with _MODEL_LOCK:
                _MODELS.pop(size, None)

            cleaned: list[dict[str, Any]] = []
            if do_cleanup:
                cleaned = _cleanup_other_downloaded_models(keep_size=size)
            if activate:
                if cleanup_others is False:
                    updated_cfg = dict(_read_db_asr_settings())
                    updated_cfg["model_size"] = size
                    _write_db_asr_settings(updated_cfg)
                else:
                    res = save_asr_settings(model_size=size)
                    if not cleaned:
                        cleaned = list(res.get("cleaned_models") or [])

            ready_msg = "下载完成，已就绪"
            if cleaned:
                ids = "、".join(str(c["id"]) for c in cleaned)
                freed_total = round(sum(float(c.get("freed_mb") or 0.0) for c in cleaned), 1)
                ready_msg = f"下载完成，已就绪（已清理旧模型 {ids}，释放 {freed_total} MB）"
            with _MODEL_DOWNLOAD_LOCK:
                ready_state: dict[str, Any] = {
                    "state": "ready",
                    "progress": 100,
                    "message": ready_msg,
                }
                if cleaned:
                    ready_state["cleaned_models"] = cleaned
                _MODEL_DOWNLOAD_STATES[size] = ready_state
        except Exception as exc:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            with _MODEL_DOWNLOAD_LOCK:
                if size in _MODEL_DOWNLOAD_CANCEL:
                    _MODEL_DOWNLOAD_CANCEL.discard(size)
                    return
                _MODEL_DOWNLOAD_STATES[size] = {
                    "state": "error",
                    "progress": 0,
                    "message": f"下载失败：{str(exc)[:140]}",
                }

    threading.Thread(target=_worker, daemon=True, name=f"whisper-dl-{size}").start()
    return _build_model_item(size)


def delete_asr_model(size: str) -> dict[str, Any]:
    size = str(size or "").strip()
    if size not in ASR_MODEL_SPECS:
        raise ValueError(f"不支持的语音识别模型：{size}")
    if size == "base" and _bundled_model("base") is not None:
        raise ValueError("内置 Base 模型不可删除")
    with _MODEL_LOCK:
        popped = _MODELS.pop(size, None)
    if popped is not None:
        del popped
        gc.collect()
    managed = get_db_path().parent / "whisper-models" / size
    if managed.exists():
        trash = managed.parent / f".trash.{size}.{uuid4().hex[:8]}"
        try:
            managed.replace(trash)
            shutil.rmtree(trash, ignore_errors=True)
        except OSError:
            shutil.rmtree(managed, ignore_errors=True)
    with _MODEL_DOWNLOAD_LOCK:
        _MODEL_DOWNLOAD_STATES.pop(size, None)
    if _read_db_asr_settings().get("model_size") == size:
        save_asr_settings(model_size="base")
    return _build_model_item(size)


def get_asr_capabilities() -> dict[str, Any]:
    size = _resolve_model_size()
    provider_mode = _resolve_provider_mode()
    beam_size = _resolve_configured_beam_size()
    fw_installed = False
    av_installed = False
    try:
        if os.getenv("SLUSHAY_DISABLE_ASR") != "1":
            import faster_whisper  # noqa: F401
            fw_installed = True
    except Exception:
        pass
    try:
        import av  # noqa: F401
        av_installed = True
    except Exception:
        pass
    device, compute_type = _detect_asr_device()
    cached = (size in _MODELS or _is_model_cached(size)) if fw_installed else False
    cloud_prov = None
    try:
        cloud_prov = _find_configured_cloud_provider("auto")
    except Exception:
        cloud_prov = None
    cloud_configured = cloud_prov is not None
    cloud_label = ""
    if cloud_prov:
        cname = str(cloud_prov.get("name") or "").strip()
        cmodel = str(cloud_prov.get("model") or "").strip()
        cloud_label = f"{cname} ({cmodel})" if (cname and cmodel) else (cname or cmodel)
    models = [_build_model_item(mid, active_model=size) for mid in ASR_MODEL_SPECS]
    return {
        "installed": fw_installed and av_installed,
        "faster_whisper": fw_installed,
        "pyav": av_installed,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "device": device,
        "compute_type": compute_type,
        "model_size": size,
        "model_cached": cached,
        "cpu_count": os.cpu_count() or 2,
        "provider_mode": provider_mode,
        "beam_size": beam_size,
        "auto_cleanup_old_models": _resolve_auto_cleanup(),
        "cloud_configured": cloud_configured,
        "cloud_provider_label": cloud_label,
        "models": models,
    }


def get_tmp_audio_dir() -> Path:
    d = get_db_path().parent / "tmp_audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_whisper_model(model_size: str | None = None):
    if os.getenv("SLUSHAY_DISABLE_ASR") == "1":
        raise TranscriptionUnavailableError("已禁用本地语音转写")
    size = _resolve_model_size(model_size)
    with _MODEL_LOCK:
        if size in _MODELS:
            return _MODELS[size]
        if _MODELS:
            _MODELS.clear()
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise TranscriptionUnavailableError("本地语音转写模块 (faster-whisper) 未安装") from exc

        local_dir = _local_model_dir(size) if size in ASR_MODEL_SPECS else _bundled_model(size)
        is_remote = local_dir is None
        if local_dir is not None:
            model_path = str(local_dir)
        else:
            model_path = str(ASR_MODEL_SPECS[size]["repo"]) if size in ASR_MODEL_SPECS else size
        if is_remote and not os.environ.get("HF_ENDPOINT") and not _is_huggingface_reachable(timeout=4.0):
            _apply_hf_mirror()

        device, compute_type = _detect_asr_device()
        # Reserve CPU for decoding and playback. Eight inference threads can
        # contend heavily on hybrid laptop CPUs.
        cores = os.cpu_count() or 4
        threads = min(cores, 2 if size == "base" else (4 if cores <= 16 else 8))
        def _init_whisper(dev: str, ctype: str):
            if local_dir is not None:
                try:
                    return WhisperModel(
                        model_path,
                        device=dev,
                        compute_type=ctype,
                        cpu_threads=threads,
                        local_files_only=True,
                    )
                except TypeError:
                    return WhisperModel(model_path, device=dev, compute_type=ctype, cpu_threads=threads)
            return WhisperModel(model_path, device=dev, compute_type=ctype, cpu_threads=threads)

        last_exc: Exception | None = None
        try:
            model = _init_whisper(device, compute_type)
        except Exception as exc:
            last_exc = exc
            model = None
            if device != "cpu":
                try:
                    model = _init_whisper("cpu", "int8")
                except Exception as exc_cpu:
                    last_exc = exc_cpu
            if model is None and is_remote and not os.environ.get("HF_ENDPOINT"):
                _apply_hf_mirror()
                try:
                    model = _init_whisper("cpu", "int8")
                except Exception as exc_mirror:
                    last_exc = exc_mirror
            if model is None:
                raise TranscriptionUnavailableError(f"无法加载本地语音识别模型 ({size}): {last_exc}") from last_exc
        _MODELS[size] = model
        return model


def warm_bundled_model(model_size: str | None = None) -> None:
    # Overlap local model loading with audio download, never initiate a download here.
    size = _resolve_model_size(model_size)
    if size in _MODELS or not _is_model_cached(size) or _cloud_provider():
        return

    def load():
        try:
            get_whisper_model(size)
        except TranscriptionUnavailableError:
            pass  # The actual transcription call reports any persistent failure.

    threading.Thread(target=load, daemon=True, name="whisper-warmup").start()


def cleanup_audio_file(path: Path | None) -> None:
    if not path:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
    # Also remove any .part leftover for same stem
    if path.parent.exists():
        for extra in path.parent.glob(f"{path.stem}*"):
            try:
                if extra.is_file():
                    extra.unlink()
            except OSError:
                pass


def classify_ytdlp_error(raw: str, *, context: str = "caption") -> str:
    low = (raw or "").lower()
    if "private video" in low or "is private" in low:
        return "该视频为私有视频，无权访问。"
    if "not a bot" in low or "confirm you’re not a bot" in low or "confirm you're not a bot" in low:
        if context == "playback":
            return "YouTube 要求对媒体请求进行人机验证，已停止自动加载。请在原站完成验证后点「重试 YouTube 嵌入」，或选择本地音视频。"
        return "YouTube 要求对字幕请求进行人机验证，已停止自动获取。可导入字幕或粘贴文字记录。"
    if "sign in to confirm" in low or ("age" in low and "confirm" in low):
        return "视频需要登录或年龄验证，当前平台不绕过访问限制。"
    if "not available in your country" in low or "geo" in low and "blocked" in low:
        return "该视频存在地区访问限制，无法在当前网络获取。"
    if "members-only" in low or "join this channel" in low:
        return "该视频为频道会员专享内容，无法自动获取。"
    if (
        "live event will begin" in low
        or "live stream recording is not available" in low
        or "is currently live" in low
        or "正在直播" in low
        or "直播流" in low
        or ("is a live" in low and ("soon" in low or "event" in low or "stream" in low))
    ):
        return "该视频为正在直播或未结束的直播流，暂不支持下载或自动提取完整字幕。"
    if "video unavailable" in low or "video is unavailable" in low or "removed" in low:
        return "视频不可用、已删除或已下架。"
    if "ffmpeg is not installed" in low or "ffmpeg not found" in low:
        return "本机未安装 ffmpeg，无法合并高画质音视频流。"
    if "429" in low or "too many requests" in low:
        return "YouTube 暂时限流，请稍后重试。"
    return f"无法读取该视频信息（{(raw or '').strip()[:120]}）"


def get_youtube_cookies_file() -> str:
    """Return optional user-supplied Netscape cookies.txt path for yt-dlp if configured and present."""
    raw = (os.environ.get("SLUSHAY_YOUTUBE_COOKIES") or "").strip()
    if not raw:
        return ""
    candidate = Path(raw).expanduser()
    try:
        if candidate.is_file():
            return str(candidate)
    except OSError:
        return ""
    return ""


def cleanup_stale_tmp_audio(max_age_sec: int = 7200) -> int:
    """Remove orphaned temporary audio downloads older than max_age_sec."""
    tmp_dir = get_tmp_audio_dir()
    cutoff = time.time() - max(60, max_age_sec)
    removed = 0
    for item in tmp_dir.iterdir():
        if not item.is_file():
            continue
        try:
            if item.stat().st_mtime < cutoff:
                item.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def download_youtube_audio(
    yt_id: str,
    job_id: str,
    proxy: str = "",
    *,
    dest_dir: Path | None = None,
    error_context: str = "caption",
) -> tuple[Path, dict[str, Any]]:
    import yt_dlp

    if dest_dir is None:
        cleanup_stale_tmp_audio()
    tmp_dir = dest_dir or get_tmp_audio_dir()
    outtmpl = str(tmp_dir / f"{yt_id}_{job_id}.%(ext)s")
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 2,
        "socket_timeout": 20,
        "noplaylist": True,
    }
    if proxy:
        ydl_opts["proxy"] = proxy
    cookies_file = get_youtube_cookies_file()
    if cookies_file:
        ydl_opts["cookiefile"] = cookies_file
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            probe = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
            if isinstance(probe, dict):
                if probe.get("is_live") or probe.get("live_status") in ("is_live", "is_upcoming"):
                    raise AudioDownloadError("该视频为正在直播或未开始的直播流，暂不支持自动下载。")
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=True)
            filename = ydl.prepare_filename(info)
    except AudioDownloadError:
        raise
    except Exception as exc:
        raise AudioDownloadError(classify_ytdlp_error(str(exc), context=error_context)) from exc

    audio_path = Path(filename)
    if not audio_path.exists():
        matches = list(tmp_dir.glob(f"{yt_id}_{job_id}.*"))
        if not matches:
            raise AudioDownloadError("音频下载完成但未找到本地临时文件。")
        audio_path = matches[0]

    meta = {
        "title": str(info.get("title") or "").strip(),
        "channel": str(info.get("uploader") or info.get("channel") or "").strip(),
        "duration_ms": int((info.get("duration") or 0) * 1000),
    }
    return audio_path, meta


def _decode_audio_window(audio_path: Path, start_ms: int = 0, window_ms: int | None = 16000):
    """Decode [start_ms, start_ms + window_ms] (or full audio when window_ms is None) to 16kHz mono float32 PCM using PyAV."""
    import numpy as np

    chunks = list(_audio_frames(audio_path, start_ms, window_ms))
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def _audio_frames(audio_path, start_ms=0, window_ms=None):
    import av
    import numpy as np

    # A remote file can be a disguised playlist. Never let FFmpeg fetch its references.
    container = av.open(str(audio_path), options={"protocol_whitelist": "file", "format_whitelist":
                        "wav,mp3,ogg,flac,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,aac"})
    try:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise AudioDownloadError("未找到音轨")
        if start_ms > 0 and stream.time_base:
            target_ts = int((start_ms / 1000.0) / float(stream.time_base))
            container.seek(target_ts, stream=stream, backward=True)

        resampler = av.audio.resampler.AudioResampler(format="flt", layout="mono", rate=16000)
        end_sec = ((start_ms + window_ms) / 1000.0) if window_ms is not None else None
        start_sec = start_ms / 1000.0

        for packet in container.demux(stream):
            for frame in packet.decode():
                pts_sec = float(frame.pts * frame.time_base) if frame.pts is not None and frame.time_base else start_sec
                if start_ms > 0 and pts_sec + 1.5 < start_sec:
                    continue
                for resampled in resampler.resample(frame):
                    arr = resampled.to_ndarray().reshape(-1).astype(np.float32)
                    yield arr
                if end_sec is not None and pts_sec >= end_sec:
                    break
            else:
                continue
            break

        for resampled in resampler.resample(None):
            arr = resampled.to_ndarray().reshape(-1).astype(np.float32)
            yield arr

    finally:
        container.close()


def _speech_blocks(frames, cancel_check):
    """Read once. Split only inside a quiet interval, never on a fixed word boundary."""
    import numpy as np

    pending = []
    count = 0
    threshold = 40 * 16000
    max_block = 240 * 16000
    for frame in frames:
        if cancel_check and cancel_check():
            raise InterruptedError("cancelled")
        pending.append(frame)
        count += len(frame)
        if count < threshold:
            continue
        # Inspect only the last ten seconds. Never rescan or copy an
        # ever-growing recording when there is continuous speech.
        tail = []
        length = 0
        for chunk in reversed(pending):
            tail.append(chunk)
            length += len(chunk)
            if length >= 10 * 16000:
                break
        samples = np.concatenate(tail[::-1])[-10 * 16000:]
        from faster_whisper.vad import get_speech_timestamps

        speech = get_speech_timestamps(samples, min_silence_duration_ms=600, speech_pad_ms=100)
        boundaries = [0, *(t for span in speech for t in (span["start"], span["end"])), len(samples)]
        gap = next(((a+b)//2 for a, b in zip(boundaries[::2], boundaries[1::2]) if b-a >= 6400), None)
        if gap is None:
            if count >= max_block:
                audio = np.concatenate(pending)
                pending = []
                yield audio
                del audio
                count = 0
                threshold = 120 * 16000
                continue
            threshold = min(max_block, threshold + 9 * 16000)
            continue
        cut = (count - len(samples) + gap) // 16 * 16
        audio = np.concatenate(pending)
        pending = [audio[cut:].copy()]
        yield audio[:cut]
        del audio
        count -= cut
        threshold = 120 * 16000
    if pending:
        yield np.concatenate(pending)


def _coalesce_whisper_segment_words(seg_words) -> list[tuple[str, int, int, float]]:
    """Merge faster-whisper subword/contraction/hyphen/punctuation continuations
    inside a single segment when a piece has no leading whitespace and the
    previous piece did not end with whitespace (e.g. ' It' + "'s" -> "It's",
    ' well' + '-known' -> 'well-known', ' по' + '-русски' -> 'по-русски',
    ' 50' + '%.' -> '50%.'). Never merges across segments or whitespace.
    """
    grouped: list[tuple[str, int, int, list[float]]] = []
    prev_ended_space = True
    for w in seg_words:
        raw = getattr(w, "word", None) or ""
        if not raw.strip():
            prev_ended_space = True
            continue
        starts_space = raw[0].isspace()
        ws = max(0, round(float(w.start) * 1000))
        we = max(ws + 80, round(float(w.end) * 1000))
        prob = getattr(w, "probability", None)
        prob = float(prob) if prob is not None else 0.85
        if grouped and not starts_space and not prev_ended_space:
            p_raw, p_start, p_end, p_probs = grouped[-1]
            grouped[-1] = (p_raw + raw, p_start, max(p_end, we), p_probs + [prob])
        else:
            grouped.append((raw, ws, we, [prob]))
        prev_ended_space = raw[-1].isspace()

    out: list[tuple[str, int, int, float]] = []
    for raw, ws, we, probs_list in grouped:
        cleaned = clean_caption_text(raw)
        if not cleaned:
            continue
        avg_p = sum(probs_list) / len(probs_list)
        out.append((cleaned, ws, max(ws + 80, we), avg_p))
    # Intro VAD splice guard: if word 0 is anchored before a >=4s non-speech intro
    # gap inside the same segment (e.g. "Let's" at 0.0-1.48s then "talk" at 16.36s),
    # re-anchor word 0 directly before word 1.
    if len(out) >= 2 and (out[1][1] - out[0][2]) >= 4000:
        w0_txt, w0_start, w0_end, w0_prob = out[0]
        new_end = max(0, out[1][1] - 40)
        new_dur = min(600, max(120, w0_end - w0_start))
        new_start = max(0, new_end - new_dur)
        out[0] = (w0_txt, new_start, max(new_start + 80, new_end), w0_prob)
    return out


def _review_memory_available() -> bool:
    """Avoid paging in a second model under memory pressure."""
    if os.name != "nt":
        try:
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            return (page_size * phys_pages) >= 12 * 1024**3
        except (AttributeError, OSError, ValueError):
            return False
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
            ("remaining_fields", ctypes.c_ulonglong * 5),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    return bool(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))) and status.available >= 3 * 1024**3


def _review_uncertain_audio(duration_ms, lang, cues, words, candidates, cancel_check, progress_cb):
    """Second opinion only on isolated speech. Keep the first pass on any ambiguity."""
    if not candidates or lang not in _ASR_INITIAL_PROMPTS or not _is_model_cached("large-v3-turbo"):
        return False
    if not _review_memory_available():
        return False
    # Bound both encoder passes and audio duration.
    limit = min(3, 1 + duration_ms // 180000)
    chosen = sorted(candidates)[:limit]
    changed = False
    reviewer = None
    for confidence, index, lo, hi, clip in chosen:
        if cancel_check and cancel_check():
            raise InterruptedError("cancelled")
        cue = cues[index]
        start, end = cue.start_ms, cue.end_ms
        if (lo and words[lo-1].end_ms > start) or (hi < len(words) and words[hi].start_ms < end):
            continue
        if progress_cb:
            progress_cb(98, "正在用本地 Turbo 复核低置信度片段…")
        try:
            if reviewer is None:
                reviewer = get_whisper_model("large-v3-turbo")
            segments, _ = reviewer.transcribe(
                clip, language=lang, beam_size=1, temperature=0,
                condition_on_previous_text=False, word_timestamps=True,
            )
            segments = list(segments)
        except Exception:
            break  # Optional review must not discard a completed transcription.
        if cancel_check and cancel_check():
            raise InterruptedError("cancelled")
        if len(segments) != 1:
            continue
        seg = segments[0]
        text = clean_caption_text(seg.text or "")
        parts = _coalesce_whisper_segment_words(seg.words or [])
        if not text or not parts or text == cue.text:
            continue
        if statistics.mean(w[3] for w in parts) < max(.83, confidence + .15):
            continue
        # Require lexical anchors on both sides of a correction and no
        # dropped words, hallucinated repetitions or shifted timestamps.
        old = [re.sub(r"\W", "", w.text.lower()) for w in words[lo:hi]]
        new = [re.sub(r"\W", "", w[0].lower()) for w in parts]
        if (len(old) != len(new) or old[0] != new[0] or old[-1] != new[-1]
                or sum(a != b for a, b in zip(old, new)) > len(old) // 3
                or re.sub(r"\W", "", text.lower()) != "".join(new)):
            continue
        for j, (_, ws, we, prob) in enumerate(parts):
            boundary = start + parts[j+1][1] if j+1 < len(parts) else end
            stop = min(end, start + we, boundary)
            if stop <= start + ws or abs(start + ws - words[lo+j].start_ms) > 500:
                break
            if old[j] != new[j] and (prob < .8 or prob <= words[lo+j].confidence):
                break
        else:
            # Keep the original full-recording clock for every matching word.
            cue.text = text
            for word, (token, _, _, probability) in zip(words[lo:hi], parts):
                word.text = token
                word.confidence = round(probability, 3)
            changed = True
    return changed


def suspect_coverage(spans, duration_ms):
    """Screen for large holes, not a claim that every pause contains speech."""
    if duration_ms < 30_000 or not spans:
        return False
    edges = [(0, 0), *spans, (duration_ms, duration_ms)]
    gap = max(b[0] - a[1] for a, b in zip(edges, edges[1:]))
    return gap >= 30_000 or spans[0][0] >= min(25_000, duration_ms * .3)


def repetitive_cues(cues):
    lines = [c.text.strip().casefold() for c in cues]
    return any(a == b == c == d for a, b, c, d in zip(lines, lines[1:], lines[2:], lines[3:]))


def _fill_spoken_gaps(cues, words, duration_ms, decode, transcribe, cancel_check):
    """Recheck only uncovered speech. Preserve every original cue and word."""
    from faster_whisper.vad import get_speech_timestamps

    edges = [(0, 0), *((c.start_ms, c.end_ms) for c in cues), (duration_ms, duration_ms)]
    gaps = [(a[1], b[0]) for a, b in zip(edges, edges[1:]) if b[0] - a[1] >= 6000]
    budget = 90000
    for start, end in sorted(gaps, key=lambda pair: pair[0] - pair[1])[:6]:
        if cancel_check and cancel_check():
            raise InterruptedError("cancelled")
        if end - start > budget:
            continue
        budget -= end - start
        try:
            audio = decode(start, end - start)
            speech = get_speech_timestamps(audio, min_speech_duration_ms=350, speech_pad_ms=0)
            if sum(s["end"] - s["start"] for s in speech) < 16000:
                continue
            extra, timed, _ = transcribe(audio, iter(()))
        except (AudioDownloadError, OSError, ValueError):
            continue
        if not extra or not timed or repetitive_cues(extra) or statistics.mean(w.confidence for w in timed) < .4:
            continue
        if any(x.start_ms < 0 or x.end_ms > end-start or x.end_ms <= x.start_ms for x in [*extra, *timed]):
            continue
        if any(w.start_ms < end and w.end_ms > start for w in words):
            continue
        for item in [*extra, *timed]:
            item.start_ms += start
            item.end_ms += start
        cues.extend(extra)
        words.extend(timed)
    if gaps:
        cues.sort(key=lambda c: c.start_ms)
        words.sort(key=lambda w: w.start_ms)
        for i, cue in enumerate(cues):
            cue.cue_index = i


def transcribe_audio_with_whisper(
    audio_path: Path,
    lang: str,
    duration_ms: int = 0,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    *,
    language_result: dict | None = None,
    preview_cb: Callable[[ParsedCue], None] | None = None,
    model_size: str | None = None,
    preferred_language: str = "",
) -> tuple[list[ParsedCue], list[TimedWord], int, float]:
    """Run CPU INT8 / GPU faster-whisper transcription with word timestamps and cooperative cancellation."""
    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    size = _resolve_model_size(model_size)
    # Prevent silent multi-minute blocking download inside a live transcription request
    # when the real model loader is in use and the selected model isn't locally installed yet.
    if getattr(get_whisper_model, "__module__", "") == __name__ and size != "base" and not _is_model_cached(size):
        with _MODEL_DOWNLOAD_LOCK:
            dl_state = (_MODEL_DOWNLOAD_STATES.get(size) or {}).get("state")
        if model_size is not None:
            if dl_state == "downloading":
                raise TranscriptionUnavailableError(f"语音模型 {size} 正在后台下载中，请等待下载完成后再切换。")
            raise TranscriptionUnavailableError(f"语音模型 {size} 尚未下载，请先在「设置 → 字幕」中下载。")
        if _bundled_model("base") is not None:
            if progress_cb:
                progress_cb(5, f"模型 {size} 尚未就绪，临时改用内置 base 模型…")
            size = "base"
    if progress_cb:
        progress_cb(5, f"正在加载语音识别模型 ({size})…")
    if model_size is not None:
        model = get_whisper_model(size)
    else:
        try:
            model = get_whisper_model(size)
        except TypeError:
            model = get_whisper_model()
    if progress_cb:
        progress_cb(8, f"模型已就绪，正在解码首段音轨 ({size})…")
    # Decode via PyAV directly (av==19.1.0 lacks av.open(..., metadata_errors=...) expected by faster-whisper 1.2.1)
    used_streaming_blocks = bool(preview_cb and duration_ms >= 180000)
    if used_streaming_blocks:
        blocks = _speech_blocks(_audio_frames(audio_path), cancel_check)
    else:
        blocks = iter([_decode_audio_window(audio_path, 0, None)])
    pcm = next(blocks, None)
    if pcm is None or len(pcm) < 1600:
        raise AudioDownloadError("音轨解码后为空，无法执行本地语音识别")
    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    if progress_cb:
        progress_cb(11, f"正在识别首段语音 ({size})…")
    pcm_dur_ms = round(len(pcm) / 16)
    device, _ = _detect_asr_device()
    try:
        beam_size = _resolve_effective_beam_size(size, device, lang)
    except TypeError:
        beam_size = _resolve_effective_beam_size(size, device)
    # Bilibili preview jobs on the bundled CPU model: avoid repeated temperature
    # fallback decodes and propagation of errors across 30-second windows.
    fast_preview = preview_cb is not None and device == "cpu" and size == "base"
    if fast_preview and not _resolve_configured_beam_size() and not os.getenv("SLUSHAY_WHISPER_BEAM_SIZE"):
        beam_size = 1
    transcribe_kwargs: dict[str, Any] = {
        "language": None if lang == "auto" else lang,
        "beam_size": beam_size,
        "word_timestamps": True,
        "vad_filter": True,
        "vad_parameters": {"min_silence_duration_ms": 700, "speech_pad_ms": 400},
        "condition_on_previous_text": True,
        "compression_ratio_threshold": 2.4,
        "no_speech_threshold": 0.6,
        "repetition_penalty": 1.05,
        "hallucination_silence_threshold": 2.0,
    }
    prompt = _ASR_INITIAL_PROMPTS.get(lang)
    if prompt:
        transcribe_kwargs["initial_prompt"] = prompt

    if fast_preview:
        transcribe_kwargs.update(temperature=0.0, condition_on_previous_text=False, no_repeat_ngram_size=8)
    options = dict(transcribe_kwargs)
    try:
        sig = inspect.signature(model.transcribe)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if not has_var_kw:
            options = {k: v for k, v in options.items() if k in sig.parameters}
    except (TypeError, ValueError):
        pass

    # A Chinese introduction to a foreign-language lesson is a poor prompt
    # for the following speech. Detect it before paying for a full failed pass.
    mixed = False
    if (fast_preview and lang in _ASR_INITIAL_PROMPTS and not used_streaming_blocks
            and 30_000 <= pcm_dur_ms <= 180_000 and hasattr(model, "detect_language")):
        intro = model.detect_language(audio=pcm[:160000])
        mixed = intro[0] == "zh"
    recovering = False

    def independent_windows(audio):
        options.pop("initial_prompt", None)
        options.pop("hallucination_silence_threshold", None)
        if lang in _ASR_INITIAL_PROMPTS:
            options["language"] = None
        window = 10 * 16000
        # Attach a sub-second tail to the preceding window.
        return (audio[i:None if i + window + 16000 > len(audio) else i + window]
                for i in range(0, len(audio) - 15999, window))

    def recognize(block):
        call_kwargs = dict(options)
        try:
            segments_iter, info = model.transcribe(block, **call_kwargs)
        except TypeError:
            fallback_kwargs = {
                k: v
                for k, v in options.items()
                if k in ("language", "beam_size", "word_timestamps", "vad_filter", "vad_parameters", "condition_on_previous_text")
            }
            call_kwargs = fallback_kwargs
            segments_iter, info = model.transcribe(block, **call_kwargs)
        # A teaching video can alternate Chinese explanations with target-language examples.
        # Keep the selected course language for ambiguous / unrelated detections.
        if (mixed or recovering) and lang in _ASR_INITIAL_PROMPTS and getattr(info, "language", "") not in (lang, "zh"):
            call_kwargs["language"] = lang
            segments_iter, info = model.transcribe(block, **call_kwargs)
        # Whisper detects language before its lazy segment iterator is consumed.
        # Skip a full discarded pass when a foreign intro triggers a retry.
        if (lang == "auto" and preferred_language in _ASR_INITIAL_PROMPTS
                and getattr(info, "language", "") not in _ASR_INITIAL_PROMPTS and "language" in call_kwargs):
            call_kwargs["language"] = preferred_language
            segments_iter, info = model.transcribe(block, **call_kwargs)
        if mixed or recovering:
            segments_iter = list(segments_iter)
            if not segments_iter and lang in _ASR_INITIAL_PROMPTS:
                from faster_whisper.vad import get_speech_timestamps
                if get_speech_timestamps(block, min_speech_duration_ms=500):
                    call_kwargs.update(language=lang, no_speech_threshold=None, vad_filter=False)
                    segments_iter, info = model.transcribe(block, **call_kwargs)
        return segments_iter, getattr(info, "language", "")

    detected = ""
    est_dur_ms = duration_ms or pcm_dur_ms

    def timeline(first_block, rest_blocks):
        nonlocal detected
        offset = 0
        block = first_block
        while block is not None:
            if cancel_check and cancel_check():
                raise InterruptedError("cancelled")
            segments, language = recognize(block)
            for segment in segments:
                if not detected:
                    detected = language
                    if language_result is not None:
                        language_result["detected_language"] = detected
                    if lang == "auto" and detected:
                        options["language"] = detected
                yield offset, block, segment
            offset += round(len(block) / 16)
            block = next(rest_blocks, None)

    last_reported = 11
    last_report_ts = time.monotonic()

    def _run_pass(first_block, rest_blocks):
        nonlocal last_reported, last_report_ts
        pass_cues: list[ParsedCue] = []
        pass_words: list[TimedWord] = []
        pass_candidates = []
        for offset, block, seg in timeline(first_block, rest_blocks):
            if cancel_check and cancel_check():
                raise InterruptedError("cancelled")
            text = clean_caption_text(seg.text or "")
            if not text:
                continue
            s_ms = offset + max(0, round(seg.start * 1000))
            e_ms = max(s_ms + 150, offset + round(seg.end * 1000))

            seg_words = getattr(seg, "words", None) or []
            coalesced = _coalesce_whisper_segment_words(seg_words) if seg_words else []
            if coalesced and (offset + coalesced[0][1]) - s_ms >= 3000 and (offset + coalesced[0][1]) < e_ms:
                s_ms = offset + coalesced[0][1]
                e_ms = max(s_ms + 150, e_ms)

            pass_cues.append(ParsedCue(cue_index=len(pass_cues), start_ms=s_ms, end_ms=e_ms, text=text))

            if preview_cb is not None and not recovering:
                preview_cb(pass_cues[-1])

            if coalesced:
                lo = len(pass_words)
                for w_txt, ws, we, prob in coalesced:
                    ws += offset
                    we += offset
                    if pass_words and ws <= pass_words[-1].start_ms:
                        ws = pass_words[-1].start_ms + 30
                        we = max(ws + 80, we)
                    if pass_words:
                        pass_words[-1].end_ms = min(pass_words[-1].end_ms, ws)
                    pass_words.append(
                        TimedWord(
                            text=w_txt,
                            start_ms=ws,
                            end_ms=we,
                            timing_source="asr",
                            confidence=round(prob, 3),
                        )
                    )

                if model_size is None and size == "small" and len(pass_words) - lo >= 3 and 1000 <= e_ms - s_ms <= 12000:
                    confidence = statistics.mean(w.confidence for w in pass_words[lo:])
                    if confidence < .68 and pass_words[lo].start_ms >= s_ms and pass_words[-1].end_ms <= e_ms:
                        clip = block[(s_ms-offset)*16:(e_ms-offset)*16]
                        pass_candidates.append((confidence, len(pass_cues)-1, lo, len(pass_words), clip.copy() if hasattr(clip, "copy") else clip))
                        pass_candidates = sorted(pass_candidates)[:3]

            if progress_cb and est_dur_ms > 0:
                pct = min(98, max(12, 12 + int((e_ms / est_dur_ms) * 86)))
                now_ts = time.monotonic()
                if pct > last_reported or (now_ts - last_report_ts) >= 4.0:
                    last_reported = max(last_reported, pct)
                    last_report_ts = now_ts
                    progress_cb(last_reported, f"本地语音识别中 ({size} · {last_reported}%)…")
        return pass_cues, pass_words, pass_candidates

    if mixed:
        windows = independent_windows(pcm)
        cues, words, candidates = _run_pass(next(windows), windows)
    else:
        cues, words, candidates = _run_pass(pcm, blocks)

    # Heavy BGM / quiet speech low-yield fallback: retry once with vad_filter=False
    spoken_ms = sum(max(0, c.end_ms - c.start_ms) for c in cues)
    low_yield = (not cues) or (len(cues) <= 2 and (spoken_ms / max(1, est_dur_ms)) < 0.05)
    # Never trade a long transcript for a truncated retry of the first ten minutes.
    coverage_retry = fast_preview and (suspect_coverage(
        [(c.start_ms, c.end_ms) for c in cues], est_dur_ms
    ) or repetitive_cues(cues))
    if (
        30_000 <= est_dur_ms <= 600_000
        and not mixed and (low_yield or coverage_retry)
        and options.get("vad_filter") is True
        and not (cancel_check and cancel_check())
    ):
        retry_pcm = None
        if used_streaming_blocks:
            if isinstance(audio_path, Path):
                try:
                    retry_pcm = _decode_audio_window(audio_path, 0, None)
                except Exception:
                    retry_pcm = None
        else:
            retry_pcm = pcm
        if retry_pcm is not None and 1600 <= len(retry_pcm) <= 600 * 16000:
            last_reported = max(last_reported, 14)
            if progress_cb:
                progress_cb(last_reported, f"识别出的语音较少，自动关闭静音过滤重试 ({size})…")
            options["vad_filter"] = False
            if lang == "auto":
                detected = ""
                if "language" in options:
                    options["language"] = None
            if coverage_retry:
                recovering = True
                windows = independent_windows(retry_pcm)
                retry_cues, retry_words, retry_candidates = _run_pass(next(windows), windows)
            else:
                retry_cues, retry_words, retry_candidates = _run_pass(retry_pcm, iter(()))
            improved = len(retry_words) > len(words) or len(retry_cues) > len(cues)
            if coverage_retry:
                improved = bool(retry_cues) and not suspect_coverage(
                    [(c.start_ms, c.end_ms) for c in retry_cues], est_dur_ms
                ) and (improved or repetitive_cues(cues))
                if lang == "ru" and improved:
                    from app.services.study_rows import is_russian_track
                    improved = is_russian_track(" ".join(c.text for c in retry_cues))
            if improved and not repetitive_cues(retry_cues):
                cues, words, candidates = retry_cues, retry_words, retry_candidates

    if fast_preview and cues and isinstance(audio_path, Path):
        recovering = True
        options.pop("initial_prompt", None)
        options.pop("hallucination_silence_threshold", None)
        options.update(language=lang if lang != "auto" else detected or None, vad_filter=False)

        def gap_audio(start, length):
            if used_streaming_blocks:
                return _decode_audio_window(audio_path, start, length)
            return pcm[start*16:(start+length)*16]

        _fill_spoken_gaps(cues, words, est_dur_ms, gap_audio, _run_pass, cancel_check)

    if candidates and model_size is None:
        del model
        corrected = _review_uncertain_audio(
            est_dur_ms, detected if lang == "auto" else lang,
            cues, words, candidates, cancel_check, progress_cb,
        )
        if corrected:
            size += "+large-v3-turbo"
    avg_conf = round(statistics.mean(w.confidence for w in words), 3) if words else 0.0
    if language_result is not None:
        language_result["asr_provider"] = "local"
        language_result["asr_model"] = size
        language_result["asr_beam_size"] = beam_size
        language_result["asr_avg_confidence"] = avg_conf
    return cues, words, est_dur_ms, avg_conf


def _find_configured_cloud_provider(mode: str = "auto") -> dict[str, Any] | None:
    try:
        from app.services import billing

        db_provider = billing.resolve_provider("asr")
        if db_provider and db_provider.get("id") != "env":
            return db_provider
    except Exception:
        pass
    url = os.getenv("SLUSHAY_ASR_BASE_URL", "").strip()
    key = os.getenv("SLUSHAY_ASR_API_KEY", "").strip()
    model = os.getenv("SLUSHAY_ASR_MODEL", "").strip()
    name = mode
    if mode in ("auto", "cloud"):
        name = "groq" if "groq.com" in url or (not url and model.startswith("whisper-large")) else "openai"
    if not key and not url:
        for candidate in (("groq", "openai") if mode in ("auto", "cloud") else (mode,)):
            key = os.getenv("SLUSHAY_" + candidate.upper() + "_API_KEY", "").strip()
            if key:
                name = candidate
                break
    if not key:
        if mode in ("auto", "cloud"):
            return None
        raise TranscriptionUnavailableError("未配置云端转写密钥")
    groq = name == "groq"
    return {
        "id": "env",
        "name": name,
        "api_key": key,
        "base_url": url or ("https://api.groq.com/openai/v1" if groq else "https://api.openai.com/v1"),
        "model": model or ("whisper-large-v3-turbo" if groq else "whisper-1"),
    }


def _cloud_provider():
    db_mode = str(_read_db_asr_settings().get("provider_mode") or "").strip().lower()
    env_mode = (os.getenv("SLUSHAY_ASR_PROVIDER") or "").strip().lower()
    if db_mode == "local" or (not db_mode and env_mode == "local"):
        return None
    if db_mode in ("cloud", "auto"):
        raw_mode = env_mode if (db_mode == "auto" and env_mode in ("groq", "openai")) else db_mode
    else:
        raw_mode = env_mode or "auto"
    if raw_mode not in {"auto", "cloud", "groq", "openai"}:
        raise TranscriptionUnavailableError("未知语音转写服务")
    return _find_configured_cloud_provider(raw_mode)


def _call_local_whisper(
    audio_path: Path,
    lang: str,
    *,
    duration_ms: int = 0,
    progress_cb=None,
    cancel_check=None,
    language_result: dict[str, Any] | None = None,
    preview_cb=None,
    model_size: str | None = None,
    preferred_language: str = "",
):
    fn = transcribe_audio_with_whisper
    kwargs: dict[str, Any] = {
        "duration_ms": duration_ms,
        "progress_cb": progress_cb,
        "cancel_check": cancel_check,
    }
    if language_result is not None:
        kwargs["language_result"] = language_result
    if preferred_language:
        kwargs["preferred_language"] = preferred_language
    if preview_cb is not None:
        kwargs["preview_cb"] = preview_cb
    if model_size is not None:
        kwargs["model_size"] = model_size
    try:
        sig = inspect.signature(fn)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if not has_var_kw:
            kwargs = {k: v for k, v in kwargs.items() if k in sig.parameters}
    except (TypeError, ValueError):
        pass
    return fn(audio_path, lang, **kwargs)


def transcribe_audio_auto(
    audio_path: Path,
    lang: str,
    *,
    video: dict[str, Any] | None = None,
    preferred_language: str = "",
    duration_ms: int = 0,
    progress_cb=None,
    cancel_check=None,
    preview_cb=None,
    model_size: str | None = None,
    language_result: dict[str, Any] | None = None,
) -> tuple[list[ParsedCue], list[TimedWord], int, float, str]:
    from fastapi import HTTPException

    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    eff_mode = _resolve_provider_mode()
    raw_env_mode = (os.getenv("SLUSHAY_ASR_PROVIDER") or "").strip().lower()
    provider = None if model_size is not None else _cloud_provider()
    disabled = os.getenv("SLUSHAY_DISABLE_ASR") == "1"
    if provider:
        from app.services.cloud_asr import transcribe_path

        try:
            cues, words, duration, detected = transcribe_path(audio_path, lang, provider, progress_cb, cancel_check)
            if lang == "auto" and video is not None:
                video["detected_language"] = detected
            confidence = round(sum(w.confidence for w in words) / max(1, len(words)), 3) if words else 0.0
            if language_result is not None:
                language_result["detected_language"] = detected
                language_result["asr_provider"] = str(provider.get("name") or "cloud")
                language_result["asr_model"] = str(provider.get("model") or "")
                language_result["asr_avg_confidence"] = confidence
                language_result["asr_beam_size"] = 0
            return cues, words, duration, confidence, str(provider.get("name") or "cloud")
        except HTTPException as exc:
            allow_fallback = (
                exc.status_code == 502
                and not disabled
                and eff_mode == "auto"
                and raw_env_mode in ("", "auto")
            )
            if not allow_fallback:
                raise
    elif model_size is None and eff_mode == "cloud":
        raise TranscriptionUnavailableError("已选择仅云端语音转写，但尚未配置可用的云端 ASR 服务")
    if disabled:
        raise TranscriptionUnavailableError("本地语音转写已禁用，且未配置云端转写")
    # Expose Whisper's detected language to the first preview callback.
    res_meta = language_result if language_result is not None else {}
    result = _call_local_whisper(
        audio_path,
        lang,
        duration_ms=duration_ms,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
        language_result=res_meta,
        preferred_language=preferred_language,
        preview_cb=preview_cb,
        model_size=model_size,
    )
    if lang == "auto" and video is not None and res_meta.get("detected_language"):
        video["detected_language"] = res_meta["detected_language"]
    if language_result is not None:
        if res_meta.get("detected_language"):
            language_result["detected_language"] = res_meta["detected_language"]
        resolved_size = str(res_meta.get("asr_model") or _resolve_model_size(model_size))
        dev, _ = _detect_asr_device()
        language_result["asr_provider"] = str(res_meta.get("asr_provider") or "local")
        language_result["asr_model"] = resolved_size
        language_result["asr_avg_confidence"] = (
            float(res_meta["asr_avg_confidence"])
            if isinstance(res_meta.get("asr_avg_confidence"), (int, float))
            else round(float(result[3]), 3)
        )
        language_result["asr_beam_size"] = int(
            res_meta.get("asr_beam_size") or _resolve_effective_beam_size(resolved_size, dev)
        )
    return (*result, "local")


def verify_audio_samples(
    yt_id: str,
    lang: str,
    sentences: list[dict],
    duration_ms: int,
    job_id: str,
    *, media=None,
) -> dict[str, Any]:
    """Stage 3 real audio verification: sample start/middle/end windows, run Whisper on 16kHz windows, and measure match & drift."""
    if not sentences:
        raise ValueError("没有可复验的句子")

    audio_path: Path | None = None
    try:
        if media:
            provider, ref = media
            audio_path, info = provider.download_audio(ref, get_tmp_audio_dir(), f"verify_{job_id}")
            meta = {"duration_ms": info.duration_ms}
        else:
            audio_path, meta = download_youtube_audio(yt_id, f"verify_{job_id}")
        dur = duration_ms or meta.get("duration_ms") or sentences[-1]["end_ms"]
        if dur <= 20000:
            sample_starts = [0]
        elif dur <= 90000:
            sample_starts = [max(0, int(dur * 0.1)), max(0, int(dur * 0.65))]
        else:
            sample_starts = [
                max(0, min(int(dur * 0.10), dur - 18000)),
                max(0, min(int(dur * 0.50), dur - 18000)),
                max(0, min(int(dur * 0.85), dur - 18000)),
            ]

        model = get_whisper_model()
        asr_words: list[TimedWord] = []
        cap_words: list[TimedWord] = []

        for s_start in sample_starts:
            s_end = s_start + 16000
            pcm = _decode_audio_window(audio_path, s_start, 16000)
            if len(pcm) < 3200:
                continue
            segs, _ = model.transcribe(pcm, language=lang, word_timestamps=True, vad_filter=True)
            for seg in segs:
                for w in (getattr(seg, "words", None) or []):
                    wt = (w.word or "").strip()
                    if wt:
                        asr_words.append(
                            TimedWord(
                                text=wt,
                                start_ms=s_start + round(w.start * 1000),
                                end_ms=s_start + round(w.end * 1000),
                                timing_source="asr",
                                confidence=float(getattr(w, "probability", 0.85) or 0.85),
                            )
                        )
            for sent in sentences:
                if sent["end_ms"] < s_start or sent["start_ms"] > s_end:
                    continue
                for tok in (sent.get("tokens") or []):
                    if tok.get("is_punctuation") or tok.get("start_ms") is None:
                        continue
                    if s_start <= tok["start_ms"] <= s_end:
                        cap_words.append(
                            TimedWord(
                                text=tok["surface"],
                                start_ms=int(tok["start_ms"]),
                                end_ms=int(tok.get("end_ms") or tok["start_ms"] + 200),
                                timing_source=str(tok.get("timing_source") or "caption"),
                            )
                        )

        if not asr_words or not cap_words:
            return {
                "verified": False,
                "windows": len(sample_starts),
                "word_match_ratio": 0.0,
                "median_drift_ms": None,
                "message": "抽样音频片段中未检测到足够可对比语音，保留原字幕",
            }

        cap_norms = [norm_match_token(w.text) for w in cap_words]
        asr_norms = [norm_match_token(w.text) for w in asr_words]
        sm = difflib.SequenceMatcher(None, cap_norms, asr_norms, autojunk=False)
        matched = 0
        drifts: list[int] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                matched += (i2 - i1)
                for k in range(i2 - i1):
                    drifts.append(abs(cap_words[i1 + k].start_ms - asr_words[j1 + k].start_ms))

        ratio = round(matched / max(1, len(cap_norms)), 3)
        med_drift = int(statistics.median(drifts)) if drifts else None
        drift_note = f"，中位偏差 {med_drift}ms" if med_drift is not None else ""
        return {
            "verified": True,
            "windows": len(sample_starts),
            "word_match_ratio": ratio,
            "median_drift_ms": med_drift,
            "message": f"三级复验（音频抽样 {len(sample_starts)} 段 · 词重合率 {int(ratio*100)}%{drift_note}）",
        }
    finally:
        cleanup_audio_file(audio_path)
