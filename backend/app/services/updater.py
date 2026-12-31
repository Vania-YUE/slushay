"""Zero-telemetry release checker & safe one-click updater (Windows installer, macOS app, Git source)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit
import zipfile

import httpx

from app.db import ROOT_DIR, get_conn, get_db_path, utc_now
from app.tenancy import ADMIN_ID
from app.version import APP_VERSION, GITHUB_REPO

_UPDATE_PREFS_KEY = "app_update_prefs"
_CACHE_TTL_SEC = 60.0  # 1 minute cache so newly published releases surface promptly without hammering GitHub API
_MAX_LOCAL_PATCH_BYTES = 64 * 1024 * 1024  # 64 MiB safety cap for manually imported app-patch .zip files
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", re.I)
_ALLOWED_DOWNLOAD_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"

_STATE_LOCK = threading.Lock()
_START_LOCK = threading.Lock()
_RESTART = threading.Event()
_PENDING: dict[str, Any] = {}
_CACHE: dict[str, Any] = {
    "fetched_at": 0.0,
    "release": None,
    "patch_manifest_url": "",
    "patch_manifest": None,
    "patch_manifest_fetched_at": 0.0,
}
_PATCH_ALLOWED_DIR_PREFIXES = (
    "backend/app/",
    "frontend/dist/",
    "launcher/",
)
_PATCH_ALLOWED_EXACT_FILES = frozenset(
    {
        "backend/scripts/build_ru_stress_lexicon.py",
        "LICENSE",
        "COMMERCIAL_LICENSE.md",
        "THIRD_PARTY_LICENSES.md",
        "README.md",
        "README.zh-CN.md",
        "patch_manifest.json",
    }
)
_JOB_STATE: dict[str, Any] = {
    "state": "idle",  # idle | downloading | verifying | ready | installing | restarting | done | error
    "progress": 0,
    "target_version": "",
    "message": "",
    "error": "",
    "updated_at": "",
}


def normalize_version(raw: str | None) -> str:
    val = (raw or "").strip()
    if val.lower().startswith("v"):
        val = val[1:]
    return val


def parse_semver(raw: str | None) -> tuple[int, int, int] | None:
    m = _SEMVER_RE.match((raw or "").strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def is_newer_version(latest: str | None, current: str | None) -> bool:
    lv = parse_semver(latest)
    cv = parse_semver(current)
    if lv is None or cv is None:
        return False
    return lv > cv


def _read_build_meta() -> dict[str, Any]:
    for candidate in (ROOT_DIR / "build_meta.json", Path(__file__).resolve().parents[3] / "build_meta.json"):
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return {}


def _detect_git_tag_version() -> str:
    if not (ROOT_DIR / ".git").exists():
        return ""
    try:
        kwargs: dict[str, Any] = {
            "cwd": str(ROOT_DIR),
            "capture_output": True,
            "text": True,
            "timeout": 4,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(["git", "describe", "--tags", "--exact-match", "--match", "v[0-9]*"], **kwargs)
        if res.returncode == 0 and res.stdout.strip():
            ver = normalize_version(res.stdout.strip())
            if parse_semver(ver):
                return ver
    except Exception:
        pass
    return ""


def get_runtime_install_info() -> dict[str, Any]:
    """Detect current app version, install mode, and whether 1-click self-update is supported."""
    meta = _read_build_meta()
    env_override_ver = normalize_version(os.environ.get("SLUSHAY_APP_VERSION"))
    env_override_mode = (os.environ.get("SLUSHAY_INSTALL_MODE") or "").strip().lower()

    is_windows_packaged = (
        sys.platform == "win32"
        and (ROOT_DIR / "launcher" / "slushay_desktop.py").is_file()
        and (ROOT_DIR / "python" / "pythonw.exe").is_file()
    )
    is_macos_packaged = (
        sys.platform == "darwin"
        and (ROOT_DIR / "launcher" / "slushay_server.py").is_file()
    )
    is_docker = Path("/.dockerenv").exists() or os.environ.get("SLUSHAY_IN_DOCKER") == "1"
    is_git = (ROOT_DIR / ".git").exists()

    valid_modes = ("windows_installer", "macos_app", "git_source", "docker", "other")
    if env_override_mode in valid_modes:
        install_mode = env_override_mode
    elif meta.get("install_mode") in valid_modes:
        install_mode = str(meta["install_mode"])
    elif is_windows_packaged:
        install_mode = "windows_installer"
    elif is_macos_packaged:
        install_mode = "macos_app"
    elif is_docker:
        install_mode = "docker"
    elif is_git:
        install_mode = "git_source"
    else:
        install_mode = "other"

    if install_mode in ("windows_installer", "macos_app"):
        variant = str(meta.get("variant") or ("Lite" if (ROOT_DIR / "lite.marker").exists() else "Full"))
        if variant not in ("Full", "Lite"):
            variant = "Full"
    elif install_mode == "git_source":
        variant = "source"
    elif install_mode == "docker":
        variant = "docker"
    else:
        variant = "local"

    version = (
        env_override_ver
        or normalize_version(str(meta.get("version") or ""))
        or (_detect_git_tag_version() if install_mode == "git_source" else "")
        or normalize_version(APP_VERSION)
    )
    if not parse_semver(version):
        version = normalize_version(APP_VERSION)

    deps_hash = str(os.environ.get("SLUSHAY_DEPS_HASH") or meta.get("deps_hash") or "").strip().lower()
    raw_patch_schema = os.environ.get("SLUSHAY_PATCH_SCHEMA")
    if raw_patch_schema is None:
        raw_patch_schema = meta.get("patch_schema")
    try:
        patch_schema = int(raw_patch_schema or 0)
    except (TypeError, ValueError):
        patch_schema = 0

    can_auto_update = install_mode in ("windows_installer", "git_source")
    return {
        "current_version": version,
        "install_mode": install_mode,
        "variant": variant,
        "can_auto_update": can_auto_update,
        "deps_hash": deps_hash,
        "patch_schema": patch_schema,
    }


def _get_patch_applier_path() -> Path:
    override = (os.environ.get("SLUSHAY_PATCH_APPLIER") or "").strip()
    if override:
        return Path(override)
    return ROOT_DIR / "launcher" / "apply_patch.py"


def get_instance_id() -> str:
    """Return a non-sensitive stable ID for this installation's active DB."""
    db_real = os.path.normcase(os.path.realpath(str(get_db_path())))
    return hashlib.sha256(db_real.encode("utf-8")).hexdigest()[:16]


def get_current_version() -> str:
    return str(get_runtime_install_info()["current_version"])


def get_ignored_version() -> str:
    try:
        with get_conn(system=True) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE user_id=? AND key=?",
                (ADMIN_ID, _UPDATE_PREFS_KEY),
            ).fetchone()
            if row and row["value_json"]:
                data = json.loads(row["value_json"])
                if isinstance(data, dict):
                    return normalize_version(str(data.get("ignored_version") or ""))
    except Exception:
        pass
    return ""


def set_ignored_version(version: str) -> str:
    clean = normalize_version(version)
    if clean and not parse_semver(clean):
        raise ValueError("版本号格式无效")
    payload = {"ignored_version": clean, "updated_at": utc_now()}
    with get_conn(system=True) as conn:
        conn.execute(
            """
            INSERT INTO main.app_settings (user_id, key, value_json) VALUES (?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json
            """,
            (ADMIN_ID, _UPDATE_PREFS_KEY, json.dumps(payload, ensure_ascii=False)),
        )
    return clean


def _get_job_snapshot() -> dict[str, Any]:
    with _STATE_LOCK:
        return dict(_JOB_STATE)


def _set_job_state(
    state: str,
    progress: int | None = None,
    *,
    target_version: str | None = None,
    message: str | None = None,
    error: str | None = None,
) -> None:
    with _STATE_LOCK:
        _JOB_STATE["state"] = state
        if progress is not None:
            _JOB_STATE["progress"] = max(0, min(100, int(progress)))
        if target_version is not None:
            _JOB_STATE["target_version"] = target_version
        if message is not None:
            _JOB_STATE["message"] = message
        if error is not None:
            _JOB_STATE["error"] = error
        _JOB_STATE["updated_at"] = utc_now()


def _summarize_release_notes(raw_body: str, max_chars: int = 360) -> str:
    lines: list[str] = []
    for raw in (raw_body or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("### Notes") or "Windows SmartScreen" in line or "PolyForm Noncommercial" in line:
            break
        cleaned = re.sub(r"`([^`]+)`", r"\1", line)
        cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
        cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
        lines.append(cleaned)
        if sum(len(x) for x in lines) >= max_chars:
            break
    summary = "\n".join(lines).strip()
    if len(summary) > max_chars:
        summary = summary[: max_chars - 1].rstrip() + "…"
    return summary


def _pick_windows_asset(assets: list[dict[str, Any]], version: str, variant: str) -> tuple[str, str, int, str]:
    """Return (asset_name, download_url, size, sha256sums_url)."""
    expected_suffix = f"-{variant}.exe".lower()
    asset_name = ""
    download_url = ""
    asset_size = 0
    sums_url = ""
    has_assets = bool(assets)

    for item in assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        low = name.lower()
        if low == "sha256sums.txt" and url.startswith(_ALLOWED_DOWNLOAD_PREFIX):
            sums_url = url
        elif low.startswith("slushay-setup-") and low.endswith(expected_suffix) and url.startswith(_ALLOWED_DOWNLOAD_PREFIX):
            asset_name = name
            download_url = url
            asset_size = int(item.get("size") or 0)

    if not asset_name and not has_assets and version:
        tag = f"v{version}"
        asset_name = f"Slushay-Setup-{version}-{variant}.exe"
        download_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/{asset_name}"
    if not sums_url and version:
        tag = f"v{version}"
        sums_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/SHA256SUMS.txt"
    return asset_name, download_url, asset_size, sums_url


def _pick_windows_patch_assets(assets: list[dict[str, Any]], version: str) -> tuple[str, str, int, str, str]:
    """Return (patch_name, patch_url, patch_size, manifest_url, sums_url)."""
    exact_patch_name = f"slushay-apppatch-{normalize_version(version).lower()}.zip" if version else ""
    patch_name = ""
    patch_url = ""
    patch_size = 0
    manifest_url = ""
    sums_url = ""

    for item in assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        low = name.lower()
        if not url.startswith(_ALLOWED_DOWNLOAD_PREFIX):
            continue
        if low == "sha256sums.txt":
            sums_url = url
        elif low == "patch-manifest.json":
            manifest_url = url
        elif low == exact_patch_name or (
            not patch_name and low.startswith("slushay-apppatch-") and low.endswith(".zip")
        ):
            patch_name = name
            patch_url = url
            patch_size = int(item.get("size") or 0)

    return patch_name, patch_url, patch_size, manifest_url, sums_url


def _fetch_patch_manifest(manifest_url: str, *, force: bool = False) -> dict[str, Any] | None:
    """Fetch and cache patch-manifest.json alongside release metadata in _CACHE."""
    if not manifest_url:
        return None
    try:
        _validate_download_url(manifest_url)
    except ValueError:
        return None

    now = time.monotonic()
    with _STATE_LOCK:
        cached_url = str(_CACHE.get("patch_manifest_url") or "")
        cached_data = _CACHE.get("patch_manifest")
        cached_at = float(_CACHE.get("patch_manifest_fetched_at") or 0.0)
    if not force and cached_url == manifest_url and (now - cached_at) < _CACHE_TTL_SEC:
        return dict(cached_data) if isinstance(cached_data, dict) else None

    timeout = httpx.Timeout(connect=6.0, read=10.0, write=6.0, pool=6.0)
    headers = {"User-Agent": f"Slushay/{get_current_version()}"}
    manifest: dict[str, Any] | None = None
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as cli:
            resp = cli.get(manifest_url, headers=headers)
            if resp.status_code == 200:
                parsed = resp.json()
                if isinstance(parsed, dict):
                    manifest = parsed
    except Exception:
        manifest = None

    with _STATE_LOCK:
        _CACHE["patch_manifest_url"] = manifest_url
        _CACHE["patch_manifest"] = dict(manifest) if manifest is not None else None
        _CACHE["patch_manifest_fetched_at"] = now
    return manifest


def _macos_install_command(variant: str) -> str:
    base = f"curl -fsSL https://raw.githubusercontent.com/{GITHUB_REPO}/main/packaging/macos/install_macos.sh | bash"
    if (variant or "").lower() == "lite":
        return f"{base} -s -- --lite"
    return base


def _pick_macos_asset(assets: list[dict[str, Any]], version: str, variant: str) -> tuple[str, str, int, str]:
    """Return (asset_name, download_url, size, sha256sums_url) for macOS (never Windows .exe)."""
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"
    dmg_suffix = f"-macos-{arch}-{variant}.dmg".lower()
    dmg_hit: tuple[str, str, int] | None = None
    bundle_hit: tuple[str, str, int] | None = None
    sums_url = ""
    mac_sums_url = ""

    for item in assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        url = str(item.get("browser_download_url") or "")
        low = name.lower()
        if not url.startswith(_ALLOWED_DOWNLOAD_PREFIX):
            continue
        if low == "sha256sums.txt":
            sums_url = url
        elif low == "sha256sums-macos.txt":
            mac_sums_url = url
        elif low.startswith("slushay-") and low.endswith(dmg_suffix):
            dmg_hit = (name, url, int(item.get("size") or 0))
        elif low == "slushay-macos-bundle.tar.gz":
            bundle_hit = (name, url, int(item.get("size") or 0))

    if dmg_hit is not None:
        asset_name, download_url, asset_size = dmg_hit
        chosen_sums = mac_sums_url or sums_url
    elif bundle_hit is not None:
        asset_name, download_url, asset_size = bundle_hit
        chosen_sums = sums_url or mac_sums_url
    elif version:
        tag = f"v{version}"
        asset_name = "slushay-macos-bundle.tar.gz"
        download_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/{asset_name}"
        asset_size = 0
        chosen_sums = sums_url or f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/SHA256SUMS.txt"
    else:
        asset_name, download_url, asset_size, chosen_sums = "", "", 0, ""

    if not chosen_sums and version:
        chosen_sums = f"{_ALLOWED_DOWNLOAD_PREFIX}v{version}/SHA256SUMS.txt"
    return asset_name, download_url, asset_size, chosen_sums


def fetch_latest_release(*, force: bool = False) -> dict[str, Any] | None:
    """Fetch latest GitHub Release metadata anonymously (API first, redirect fallback on 403/429)."""
    now = time.monotonic()
    with _STATE_LOCK:
        cached = _CACHE.get("release")
        fetched_at = float(_CACHE.get("fetched_at") or 0.0)
    if not force and cached is not None and (now - fetched_at) < _CACHE_TTL_SEC:
        return dict(cached)

    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("SLUSHAY_ALLOW_TEST_UPDATE_NET") != "1":
        return None

    headers = {
        "User-Agent": f"Slushay/{get_current_version()}",
        "Accept": "application/vnd.github+json",
    }
    timeout = httpx.Timeout(connect=6.0, read=10.0, write=6.0, pool=6.0)
    release: dict[str, Any] | None = None

    # 1. Primary: GitHub Releases REST API
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as cli:
            resp = cli.get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest", headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                tag = str(data.get("tag_name") or "").strip()
                ver = normalize_version(tag)
                if parse_semver(ver) and not data.get("draft") and not data.get("prerelease"):
                    release = {
                        "tag_name": tag,
                        "version": ver,
                        "name": str(data.get("name") or f"Слушай (Slushay) {tag}").strip(),
                        "body": str(data.get("body") or ""),
                        "notes_summary": _summarize_release_notes(str(data.get("body") or "")),
                        "html_url": str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"),
                        "published_at": str(data.get("published_at") or ""),
                        "assets": data.get("assets") or [],
                    }
    except Exception:
        release = None

    # 2. Fallback: public /releases/latest redirect (immune to 60/hr shared-VPN API rate limits)
    if release is None:
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as cli:
                resp = cli.get(
                    f"https://github.com/{GITHUB_REPO}/releases/latest",
                    headers={"User-Agent": f"Slushay/{get_current_version()}"},
                )
                final_url = str(resp.url)
                m = re.search(r"/releases/tag/([^/?#]+)", final_url)
                if resp.status_code == 200 and m:
                    tag = m.group(1)
                    ver = normalize_version(tag)
                    if parse_semver(ver):
                        release = {
                            "tag_name": tag,
                            "version": ver,
                            "name": f"Слушай (Slushay) {tag}",
                            "body": "",
                            "notes_summary": "",
                            "html_url": f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}",
                            "published_at": "",
                            "assets": [],
                        }
        except Exception:
            release = None

    if release is not None:
        with _STATE_LOCK:
            old_release = _CACHE.get("release")
            old_tag = old_release.get("tag_name") if isinstance(old_release, dict) else ""
            _CACHE["release"] = dict(release)
            _CACHE["fetched_at"] = now
            if force or old_tag != release.get("tag_name"):
                _CACHE["patch_manifest_url"] = ""
                _CACHE["patch_manifest"] = None
                _CACHE["patch_manifest_fetched_at"] = 0.0
    return release


def get_update_status(*, force: bool = False) -> dict[str, Any]:
    """Assemble full update status payload for the frontend."""
    info = get_runtime_install_info()
    current_ver = info["current_version"]
    ignored_ver = get_ignored_version()
    job = _get_job_snapshot()
    release = fetch_latest_release(force=force)

    latest_ver = release["version"] if release else current_ver
    update_available = bool(release and is_newer_version(latest_ver, current_ver))
    ignored = bool(update_available and ignored_ver and normalize_version(ignored_ver) == normalize_version(latest_ver))

    can_auto_update = bool(info["can_auto_update"])
    asset_name = ""
    asset_url = ""
    asset_size = 0
    full_asset_size = 0
    sums_url = ""
    update_kind = ""
    patch_expected_sha256 = ""
    target_deps_hash = ""
    manual_update_command = ""
    patch_only_incompatible_msg = ""

    if release and info["install_mode"] == "windows_installer":
        release_assets = release.get("assets") or []
        full_name, full_url, full_size, full_sums_url = _pick_windows_asset(
            release_assets,
            latest_ver,
            info["variant"],
        )
        full_asset_size = full_size
        patch_name, patch_url, patch_size, manifest_url, patch_sums_url = _pick_windows_patch_assets(
            release_assets,
            latest_ver,
        )
        # When GitHub REST API is rate-limited (403) and fell back to redirect with empty assets,
        # still probe patch-manifest.json on github.com directly so users get fast AppPatch downloads.
        if update_available and not release_assets and not manifest_url and latest_ver:
            tag = f"v{latest_ver}"
            patch_name = f"Slushay-AppPatch-{latest_ver}.zip"
            patch_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/{patch_name}"
            manifest_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/patch-manifest.json"
            patch_sums_url = full_sums_url

        # If release already lists assets (e.g. macOS bundle finished first) but NO Windows asset
        # (neither AppPatch nor Setup .exe) has uploaded yet, wait silently instead of showing
        # a premature "go to GitHub" fallback before background download is ready.
        has_any_windows_asset = bool(patch_name or full_name)
        if update_available and release_assets and not has_any_windows_asset:
            update_available = False
            ignored = False
        else:
            local_deps_hash = str(info.get("deps_hash") or "").strip().lower()
            local_patch_schema = int(info.get("patch_schema") or 0)
            applier_exists = _get_patch_applier_path().is_file()

            patch_eligible = False
            if (
                update_available
                and patch_name
                and patch_url
                and manifest_url
                and local_deps_hash
                and local_patch_schema >= 1
                and applier_exists
            ):
                manifest = _fetch_patch_manifest(manifest_url, force=force)
                if manifest:
                    manifest_ver = normalize_version(str(manifest.get("version") or ""))
                    manifest_asset = str(manifest.get("patch_asset") or "").strip()
                    manifest_sha = str(manifest.get("patch_sha256") or "").strip().lower()
                    deps_map = manifest.get("deps_hashes")
                    try:
                        min_schema = int(manifest.get("min_launcher_schema", 1))
                    except (TypeError, ValueError):
                        min_schema = 999999
                    expected_deps = (
                        str(deps_map.get(info["variant"]) or "").strip().lower()
                        if isinstance(deps_map, dict)
                        else ""
                    )
                    sha_valid = (not manifest_sha) or bool(re.fullmatch(r"[0-9a-f]{64}", manifest_sha))
                    if (
                        manifest_ver == normalize_version(latest_ver)
                        and min_schema <= local_patch_schema
                        and expected_deps == local_deps_hash
                        and manifest_asset == patch_name
                        and sha_valid
                    ):
                        patch_eligible = True
                        update_kind = "patch"
                        asset_name = patch_name
                        asset_url = patch_url
                        asset_size = patch_size or int(manifest.get("patch_size") or 0)
                        sums_url = patch_sums_url or full_sums_url
                        patch_expected_sha256 = manifest_sha
                        target_deps_hash = local_deps_hash

            if not patch_eligible:
                if full_name and full_url:
                    update_kind = "full"
                    asset_name = full_name
                    asset_url = full_url
                    asset_size = full_size
                    sums_url = full_sums_url
                else:
                    update_kind = "full"
                    can_auto_update = False
                    if update_available:
                        patch_only_incompatible_msg = (
                            "当前安装环境不满足本次增量更新条件，且该版本未附带完整安装包，"
                            "请前往 GitHub Releases 页面下载完整安装包覆盖升级。"
                        )
    elif info["install_mode"] == "macos_app":
        manual_update_command = _macos_install_command(info["variant"])
        if release:
            asset_name, asset_url, asset_size, sums_url = _pick_macos_asset(
                release.get("assets") or [],
                latest_ver,
                info["variant"],
            )

    display_message = job["message"]
    if (
        info["install_mode"] == "macos_app"
        and update_available
        and job["state"] == "idle"
        and not display_message
    ):
        display_message = (
            f"macOS 请点「查看新版本」前往 Releases，或在终端重新运行一键安装命令无损升级：{manual_update_command}"
        )
    elif patch_only_incompatible_msg and job["state"] == "idle" and not display_message:
        display_message = patch_only_incompatible_msg

    return {
        "current_version": current_ver,
        "latest_version": latest_ver,
        "update_available": update_available,
        "ignored": ignored,
        "ignored_version": ignored_ver,
        "install_mode": info["install_mode"],
        "variant": info["variant"],
        "can_auto_update": can_auto_update,
        "manual_update_command": manual_update_command,
        "release_name": release["name"] if release else "",
        "release_notes": release["notes_summary"] if release else "",
        "release_url": release["html_url"] if release else f"https://github.com/{GITHUB_REPO}/releases",
        "published_at": release["published_at"] if release else "",
        "asset_name": asset_name,
        "asset_size": asset_size,
        "update_kind": update_kind,
        "full_asset_size": full_asset_size,
        "checked": release is not None,
        "state": job["state"],
        "progress": job["progress"],
        "target_version": job["target_version"],
        "message": display_message,
        "error": job["error"],
        "_asset_url": asset_url,
        "_sums_url": sums_url,
        "_patch_expected_sha256": patch_expected_sha256,
        "_target_deps_hash": target_deps_hash,
    }


def public_update_status(*, force: bool = False) -> dict[str, Any]:
    # Keep the verified target stable even when the network drops or a newer release appears.
    with _STATE_LOCK:
        raw = {**_PENDING, **_JOB_STATE} if _PENDING and _JOB_STATE["state"] in (
            "downloading", "verifying", "ready", "installing", "restarting"
        ) else None
    if raw is None:
        raw = get_update_status(force=force)
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def _parse_sha256sums(text: str, filename: str) -> str:
    target = filename.strip().lower()
    for line in (text or "").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            name = parts[-1].lstrip("*").strip().lower()
            if name == target and re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
    return ""


def _validate_download_url(url: str) -> None:
    if not url or not url.startswith(_ALLOWED_DOWNLOAD_PREFIX):
        raise ValueError("更新下载地址不在官方 GitHub Releases 白名单内，已拒绝下载")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "github.com":
        raise ValueError("更新下载地址协议或域名不受信任")


def _await_restart(status: dict[str, Any], path: Path, digest: str) -> None:
    if not status.get("_defer_restart"):
        return
    _set_job_state("ready", 100, message="更新已下载，可在学习结束后重启。")
    _RESTART.wait()
    _set_job_state("verifying", 86, message="正在复核更新文件…")
    with path.open("rb") as stream:
        if not hmac.compare_digest(hashlib.file_digest(stream, "sha256").hexdigest(), digest):
            raise RuntimeError("更新文件已变化，请重新下载")


def _backup_sqlite_before_update(target_version: str) -> Path | None:
    db_path = get_db_path()
    if not db_path.exists():
        return None
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", target_version or "latest")
    dest = backup_dir / f"pre-update-v{safe_ver}.db"
    src_conn = sqlite3.connect(str(db_path), timeout=15)
    dst_conn = sqlite3.connect(str(dest), timeout=15)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dest


def _windows_installer_log_path(installer_path: Path) -> Path:
    return installer_path.with_suffix(".install.log")


def _windows_installer_cmd(installer_path: Path) -> list[str]:
    """Use /VERYSILENT so Inno Setup never pops up its legacy progress window; progress is shown in Slushay UI."""
    return [
        str(installer_path),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/SP-",
        f"/LOG={_windows_installer_log_path(installer_path)}",
    ]


def _launch_windows_installer(installer_path: Path) -> subprocess.Popen | None:
    cmd = _windows_installer_cmd(installer_path)
    kwargs: dict[str, Any] = {
        "cwd": str(installer_path.parent),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    return subprocess.Popen(cmd, **kwargs)


def _run_windows_installer_update(status: dict[str, Any]) -> None:
    target_ver = status["latest_version"]
    asset_name = status["asset_name"]
    asset_url = status["_asset_url"]
    sums_url = status["_sums_url"]
    updates_dir = get_db_path().parent.parent / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    final_path = updates_dir / asset_name
    part_path = updates_dir / f"{asset_name}.part"

    try:
        _validate_download_url(asset_url)
        _validate_download_url(sums_url)

        _set_job_state("downloading", 2, target_version=target_ver, message=f"正在连接 GitHub 下载 v{target_ver}…", error="")

        timeout = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
        headers = {"User-Agent": f"Slushay/{status['current_version']}"}
        hasher = hashlib.sha256()

        with httpx.Client(timeout=timeout, follow_redirects=True) as cli:
            with cli.stream("GET", asset_url, headers=headers) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"安装包下载失败（HTTP {resp.status_code}）")
                total = int(resp.headers.get("content-length") or status.get("asset_size") or 0)
                downloaded = 0
                last_pct = 2
                with part_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(100, max(3, int((downloaded / total) * 100)))
                            if pct > last_pct:
                                last_pct = pct
                                mb_done = downloaded / (1024 * 1024)
                                mb_all = total / (1024 * 1024)
                                _set_job_state(
                                    "downloading",
                                    pct,
                                    message=f"正在下载 v{target_ver}（{mb_done:.1f} / {mb_all:.1f} MB）…",
                                )

            _set_job_state("verifying", 86, message="正在核验安装包 SHA-256 完整性校验码…")
            sums_resp = cli.get(sums_url, headers=headers)
            if sums_resp.status_code != 200:
                raise RuntimeError(f"无法获取官方 SHA256SUMS.txt 校验文件（HTTP {sums_resp.status_code}）")
            expected_sha = _parse_sha256sums(sums_resp.text, asset_name)
            if not expected_sha:
                raise RuntimeError(f"SHA256SUMS.txt 中未找到 {asset_name} 的校验记录，已中止安装")
            actual_sha = hasher.hexdigest().lower()
            if not hmac.compare_digest(actual_sha, expected_sha):
                raise RuntimeError("安装包 SHA-256 校验不匹配，文件可能已损坏，已中止安装")

        if final_path.exists():
            final_path.unlink(missing_ok=True)
        part_path.replace(final_path)
        _await_restart(status, final_path, actual_sha)

        _set_job_state("installing", 90, message="正在备份本地学习数据库…")
        _backup_sqlite_before_update(target_ver)

        _set_job_state("restarting", 92, message=f"校验通过，正在后台静默安装 v{target_ver}…")
        install_log = _windows_installer_log_path(final_path)
        proc = _launch_windows_installer(final_path)
        if proc is not None and hasattr(proc, "wait"):
            rc = proc.wait()
            # A successful in-place upgrade stops this old backend process before setup exits.
            # If wait() returns here, setup exited without replacing us — surface the error immediately.
            _set_job_state(
                "error",
                0,
                message="",
                error=(
                    f"安装程序已提前退出（退出码 {rc}），未能完成自动安装。"
                    f"请重试或前往发布页手动下载安装（日志：{install_log.name}）。"
                ),
            )
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        _set_job_state("error", 0, message="", error=str(exc) or "自动更新失败，请前往发布页手动下载。")


def _is_allowed_patch_member(raw_name: str) -> bool:
    if not raw_name or "\x00" in raw_name:
        return False
    normalized = raw_name.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("~"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    pure = PurePosixPath(normalized)
    parts = pure.parts
    if not parts or any(p in ("..", ".") for p in parts):
        return False
    clean = "/".join(parts)
    if normalized.endswith("/"):
        return (
            any(
                f"{clean}/".startswith(prefix) or prefix.startswith(f"{clean}/")
                for prefix in _PATCH_ALLOWED_DIR_PREFIXES
            )
            or clean in ("backend", "backend/scripts", "frontend")
        )
    if clean in _PATCH_ALLOWED_EXACT_FILES:
        return True
    return any(clean.startswith(prefix) for prefix in _PATCH_ALLOWED_DIR_PREFIXES)


def _validate_patch_zip(zip_path: Path) -> None:
    """Validate patch archive integrity, symlink safety, and strict allowlist before touching local files."""
    if not zip_path.is_file():
        raise ValueError("增量更新压缩包不存在，已中止更新")
    try:
        zf_ctx = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"增量更新压缩包已损坏，已中止更新：{exc}") from exc

    with zf_ctx as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"增量更新包条目损坏（{bad_member}），已中止更新")
        infos = zf.infolist()
        if not infos:
            raise ValueError("增量更新压缩包为空，已中止更新")
        has_backend = False
        has_frontend = False
        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise ValueError(f"增量更新包包含非法软链接（{info.filename}），已拒绝应用")
            if not _is_allowed_patch_member(info.filename):
                raise ValueError(f"增量更新包包含不安全路径（{info.filename}），已拒绝应用")
            norm = info.filename.replace("\\", "/")
            if not info.is_dir():
                if norm.startswith("backend/app/"):
                    has_backend = True
                elif norm.startswith("frontend/dist/"):
                    has_frontend = True
        if not has_backend or not has_frontend:
            raise ValueError("增量更新包缺少必需的 backend/app 或 frontend/dist 文件，已拒绝应用")


def _read_inner_patch_manifest(zip_path: Path) -> dict[str, Any]:
    """Read and parse patch_manifest.json embedded inside a Slushay-AppPatch-*.zip archive."""
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            try:
                raw = zf.read("patch_manifest.json")
            except KeyError as exc:
                raise ValueError(
                    "增量更新包缺少 patch_manifest.json 清单文件，请确认选择的是官方 Slushay-AppPatch-*.zip 文件"
                ) from exc
    except zipfile.BadZipFile as exc:
        raise ValueError(f"增量更新压缩包已损坏，已中止更新：{exc}") from exc

    try:
        parsed = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        raise ValueError("增量更新包内的 patch_manifest.json 格式无效，已拒绝应用") from exc
    if not isinstance(parsed, dict):
        raise ValueError("增量更新包内的 patch_manifest.json 格式无效，已拒绝应用")
    return parsed


def _run_ready_local_patch_apply(status: dict[str, Any]) -> None:
    target_ver = str(status.get("latest_version") or "")
    variant = str(status.get("variant") or "Full")
    target_deps_hash = str(status.get("_target_deps_hash") or "").strip().lower()
    expected_sha = str(status.get("_local_patch_sha256") or "").strip().lower()
    final_path = Path(str(status.get("_local_patch_path") or ""))
    user_root = get_db_path().parent.parent

    try:
        _set_job_state("verifying", 86, target_version=target_ver, message="正在复核离线增量更新包…", error="")
        if not final_path.is_file():
            raise RuntimeError("离线增量更新包已被移除，请重新导入")
        with final_path.open("rb") as stream:
            actual_sha = hashlib.file_digest(stream, "sha256").hexdigest().lower()
        if not expected_sha or not hmac.compare_digest(actual_sha, expected_sha):
            raise RuntimeError("离线增量更新包在导入后发生变化，请重新导入")
        _validate_patch_zip(final_path)

        _set_job_state("installing", 90, message="正在备份本地学习数据库…")
        _backup_sqlite_before_update(target_ver)

        _set_job_state("restarting", 92, message=f"校验通过，正在快速增量更新至 v{target_ver}…")
        patch_log = _windows_patch_log_path(final_path)
        proc = _launch_windows_patch_applier(
            patch_zip=final_path,
            install_dir=ROOT_DIR,
            user_root=user_root,
            target_version=target_ver,
            variant=variant,
            deps_hash=target_deps_hash,
            log_path=patch_log,
        )
        if proc is not None and hasattr(proc, "wait"):
            rc = proc.wait()
            _set_job_state(
                "error",
                0,
                message="",
                error=(
                    f"增量更新程序已提前退出（退出码 {rc}），未能完成自动安装。"
                    f"请重试或使用完整安装包覆盖安装（日志：{patch_log.name}）。"
                ),
            )
    except Exception as exc:
        _set_job_state("error", 0, message="", error=str(exc) or "离线增量更新失败，请重试。")


def import_local_patch_update(staged_path: Path, original_filename: str) -> dict[str, Any]:
    """Validate and stage an offline Slushay-AppPatch-*.zip for 1-click deferred restart installation."""
    try:
        clean_name = (original_filename or "").strip()
        if not clean_name.lower().endswith(".zip"):
            raise ValueError("请选择 .zip 格式的官方增量更新包（Slushay-AppPatch-*.zip）")
        if not staged_path.is_file():
            raise ValueError("未收到上传的更新包文件")
        file_size = staged_path.stat().st_size
        if file_size <= 0:
            raise ValueError("更新包文件为空")
        if file_size > _MAX_LOCAL_PATCH_BYTES:
            raise ValueError("更新包体积超过 64 MB 限制，请确认选择的是增量补丁包而非完整安装包")

        info = get_runtime_install_info()
        if info["install_mode"] != "windows_installer":
            raise ValueError("仅 Windows 安装版支持导入离线增量更新包（.zip）")

        current_ver = str(info["current_version"])
        variant = str(info.get("variant") or "Full")
        local_deps_hash = str(info.get("deps_hash") or "").strip().lower()
        local_patch_schema = int(info.get("patch_schema") or 0)
        if not local_deps_hash or local_patch_schema < 1 or not _get_patch_applier_path().is_file():
            raise ValueError("当前安装环境不支持增量热更新，请下载新版完整安装包（.exe）覆盖升级")

        _validate_patch_zip(staged_path)
        manifest = _read_inner_patch_manifest(staged_path)

        target_ver = normalize_version(str(manifest.get("version") or ""))
        if not parse_semver(target_ver):
            raise ValueError("增量更新包内的版本号无效，已拒绝应用")
        if parse_semver(target_ver) == parse_semver(current_ver):
            raise ValueError(f"该更新包版本（v{target_ver}）与当前版本一致，无需重复安装")
        if not is_newer_version(target_ver, current_ver):
            raise ValueError(f"该更新包版本（v{target_ver}）低于当前版本（v{current_ver}），已拒绝降级安装")

        try:
            min_schema = int(manifest.get("min_launcher_schema", 1))
        except (TypeError, ValueError):
            min_schema = 999999
        if min_schema > local_patch_schema:
            raise ValueError("当前安装版启动器较旧，不兼容此增量更新包，请使用新版完整安装包（.exe）覆盖升级")

        deps_map = manifest.get("deps_hashes")
        expected_deps = (
            str(deps_map.get(variant) or "").strip().lower()
            if isinstance(deps_map, dict)
            else ""
        )
        if not expected_deps or expected_deps != local_deps_hash:
            raise ValueError(f"该增量更新包与当前 {variant} 运行环境依赖不兼容，请使用新版完整安装包（.exe）覆盖升级")

        with staged_path.open("rb") as stream:
            actual_sha = hashlib.file_digest(stream, "sha256").hexdigest().lower()

        updates_dir = get_db_path().parent.parent / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        final_name = f"Slushay-AppPatch-{target_ver}.zip"
        final_path = updates_dir / final_name

        with _START_LOCK:
            curr_state = _get_job_snapshot()["state"]
            if curr_state in ("downloading", "verifying", "installing", "restarting"):
                raise ValueError("当前已有更新任务正在进行，请等待完成后再试")

            if final_path.exists():
                final_path.unlink(missing_ok=True)
            shutil.move(str(staged_path), str(final_path))

            pending_status: dict[str, Any] = {
                "current_version": current_ver,
                "latest_version": target_ver,
                "update_available": True,
                "ignored": False,
                "ignored_version": "",
                "install_mode": info["install_mode"],
                "variant": variant,
                "can_auto_update": True,
                "manual_update_command": "",
                "release_name": f"Слушай (Slushay) v{target_ver}",
                "release_notes": f"已导入本地离线增量更新包 v{target_ver}",
                "release_url": f"https://github.com/{GITHUB_REPO}/releases/tag/v{target_ver}",
                "published_at": "",
                "asset_name": final_name,
                "asset_size": file_size,
                "update_kind": "patch",
                "full_asset_size": 0,
                "checked": True,
                "_defer_restart": True,
                "_local_patch_path": str(final_path),
                "_local_patch_sha256": actual_sha,
                "_target_deps_hash": local_deps_hash,
            }
            with _STATE_LOCK:
                _PENDING.clear()
                _PENDING.update(pending_status)
            _set_job_state(
                "ready",
                100,
                target_version=target_ver,
                message=f"离线增量包 v{target_ver} 校验通过，可在学习结束后点击「立即重启」完成更新。",
                error="",
            )
        return public_update_status(force=False)
    finally:
        staged_path.unlink(missing_ok=True)


def _windows_patch_log_path(patch_zip: Path) -> Path:
    return patch_zip.with_suffix(".patch.log")


def _windows_patch_applier_cmd(
    runner_path: Path,
    *,
    install_dir: Path,
    user_root: Path,
    patch_zip: Path,
    target_version: str,
    variant: str,
    deps_hash: str,
    log_path: Path | None = None,
) -> list[str]:
    pythonw = install_dir / "python" / "pythonw.exe"
    python_alt = install_dir / "python" / "python.exe"
    python_exe = pythonw if pythonw.is_file() else (python_alt if python_alt.is_file() else pythonw)
    actual_log = log_path or _windows_patch_log_path(patch_zip)
    return [
        str(python_exe),
        "-I",
        str(runner_path),
        "--install-dir",
        str(install_dir),
        "--user-root",
        str(user_root),
        "--patch-zip",
        str(patch_zip),
        "--target-version",
        target_version,
        "--variant",
        variant,
        "--deps-hash",
        deps_hash,
        "--log",
        str(actual_log),
    ]


def _launch_windows_patch_applier(
    *,
    patch_zip: Path,
    install_dir: Path,
    user_root: Path,
    target_version: str,
    variant: str,
    deps_hash: str,
    log_path: Path | None = None,
) -> subprocess.Popen | None:
    src_applier = _get_patch_applier_path()
    if not src_applier.is_file():
        raise RuntimeError(f"缺少增量更新执行器 {src_applier}，无法应用增量补丁")
    runner_path = patch_zip.parent / "apply_patch_runner.py"
    shutil.copy2(src_applier, runner_path)
    cmd = _windows_patch_applier_cmd(
        runner_path,
        install_dir=install_dir,
        user_root=user_root,
        patch_zip=patch_zip,
        target_version=target_version,
        variant=variant,
        deps_hash=deps_hash,
        log_path=log_path,
    )
    kwargs: dict[str, Any] = {
        "cwd": str(patch_zip.parent),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    return subprocess.Popen(cmd, **kwargs)


def _run_windows_patch_update(status: dict[str, Any]) -> None:
    target_ver = status["latest_version"]
    asset_name = status["asset_name"]
    asset_url = status["_asset_url"]
    sums_url = status["_sums_url"]
    manifest_sha = str(status.get("_patch_expected_sha256") or "").strip().lower()
    target_deps_hash = str(status.get("_target_deps_hash") or "").strip().lower()
    variant = str(status.get("variant") or "Full")
    user_root = get_db_path().parent.parent
    updates_dir = user_root / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    final_path = updates_dir / asset_name
    part_path = updates_dir / f"{asset_name}.part"

    try:
        _validate_download_url(asset_url)
        _validate_download_url(sums_url)

        _set_job_state(
            "downloading",
            2,
            target_version=target_ver,
            message=f"正在连接 GitHub 下载增量更新 v{target_ver}…",
            error="",
        )

        timeout = httpx.Timeout(connect=10.0, read=60.0, write=10.0, pool=10.0)
        headers = {"User-Agent": f"Slushay/{status['current_version']}"}
        hasher = hashlib.sha256()

        with httpx.Client(timeout=timeout, follow_redirects=True) as cli:
            with cli.stream("GET", asset_url, headers=headers) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"增量更新包下载失败（HTTP {resp.status_code}）")
                total = int(resp.headers.get("content-length") or status.get("asset_size") or 0)
                downloaded = 0
                last_pct = 2
                with part_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = min(100, max(3, int((downloaded / total) * 100)))
                            if pct > last_pct:
                                last_pct = pct
                                mb_done = downloaded / (1024 * 1024)
                                mb_all = total / (1024 * 1024)
                                _set_job_state(
                                    "downloading",
                                    pct,
                                    message=f"正在下载增量更新 v{target_ver}（{mb_done:.1f} / {mb_all:.1f} MB）…",
                                )

            _set_job_state("verifying", 86, message="正在核验增量更新包 SHA-256 与结构安全…")
            sums_resp = cli.get(sums_url, headers=headers)
            if sums_resp.status_code != 200:
                raise RuntimeError(f"无法获取官方 SHA256SUMS.txt 校验文件（HTTP {sums_resp.status_code}）")
            expected_sha = _parse_sha256sums(sums_resp.text, asset_name)
            if not expected_sha:
                raise RuntimeError(f"SHA256SUMS.txt 中未找到 {asset_name} 的校验记录，已中止更新")
            actual_sha = hasher.hexdigest().lower()
            if not hmac.compare_digest(actual_sha, expected_sha):
                raise RuntimeError("增量更新包 SHA-256 校验不匹配，文件可能已损坏，已中止更新")
            if manifest_sha:
                if not re.fullmatch(r"[0-9a-f]{64}", manifest_sha) or not hmac.compare_digest(actual_sha, manifest_sha):
                    raise RuntimeError("增量更新包与 manifest SHA-256 校验不匹配，已中止更新")

        _validate_patch_zip(part_path)

        if final_path.exists():
            final_path.unlink(missing_ok=True)
        part_path.replace(final_path)
        _await_restart(status, final_path, actual_sha)

        _set_job_state("installing", 90, message="正在备份本地学习数据库…")
        _backup_sqlite_before_update(target_ver)

        _set_job_state("restarting", 92, message=f"校验通过，正在快速增量更新至 v{target_ver}…")
        patch_log = _windows_patch_log_path(final_path)
        proc = _launch_windows_patch_applier(
            patch_zip=final_path,
            install_dir=ROOT_DIR,
            user_root=user_root,
            target_version=target_ver,
            variant=variant,
            deps_hash=target_deps_hash,
            log_path=patch_log,
        )
        if proc is not None and hasattr(proc, "wait"):
            rc = proc.wait()
            _set_job_state(
                "error",
                0,
                message="",
                error=(
                    f"增量更新程序已提前退出（退出码 {rc}），未能完成自动更新。"
                    f"请重试或前往发布页手动下载安装（日志：{patch_log.name}）。"
                ),
            )
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        _set_job_state("error", 0, message="", error=str(exc) or "增量更新失败，请前往发布页手动下载。")


def _run_cmd(args: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(args, **kwargs)


def _detect_git_source_bind(argv: list[str] | None = None) -> tuple[str, int]:
    args = list(sys.argv if argv is None else argv)
    host = "127.0.0.1"
    port = 8765
    for idx, token in enumerate(args):
        if token == "--host" and idx + 1 < len(args):
            host = args[idx + 1].strip() or host
        elif token.startswith("--host="):
            host = token.split("=", 1)[1].strip() or host
        elif token in ("--port", "-p") and idx + 1 < len(args):
            raw = args[idx + 1].strip()
            if raw.isdigit() and 1024 <= int(raw) <= 65535:
                port = int(raw)
        elif token.startswith("--port="):
            raw = token.split("=", 1)[1].strip()
            if raw.isdigit() and 1024 <= int(raw) <= 65535:
                port = int(raw)
        else:
            m = re.search(r"\bport\s*=\s*(\d{2,5})\b", token)
            if m and 1024 <= int(m.group(1)) <= 65535:
                port = int(m.group(1))
    if host not in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
        host = "127.0.0.1"
    return host, port


_GIT_SOURCE_RESTART_SCRIPT = """
import os, signal, socket, subprocess, sys, time
old_pid = int(sys.argv[1])
backend_dir = sys.argv[2]
python_exe = sys.argv[3]
host = sys.argv[4]
port = int(sys.argv[5])
time.sleep(0.4)
if sys.platform == "win32":
    subprocess.run(["taskkill", "/PID", str(old_pid), "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
else:
    try:
        os.kill(old_pid, signal.SIGTERM)
    except OSError:
        pass
deadline = time.monotonic() + 8.0
while time.monotonic() < deadline:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host if host != "::1" else "127.0.0.1", port))
            break
        except OSError:
            time.sleep(0.2)
cmd = [python_exe, "-m", "uvicorn", "app.main:app", "--host", host, "--port", str(port)]
kwargs = {"cwd": backend_dir, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
if sys.platform == "win32":
    kwargs["creationflags"] = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
else:
    kwargs["start_new_session"] = True
subprocess.Popen(cmd, **kwargs)
""".strip()


def _launch_git_source_restart_helper(*, pid: int, backend_dir: Path, python_exe: str, host: str, port: int) -> None:
    cmd = [python_exe, "-c", _GIT_SOURCE_RESTART_SCRIPT, str(pid), str(backend_dir), python_exe, host, str(port)]
    kwargs: dict[str, Any] = {
        "cwd": str(backend_dir),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


def _run_ready_git_source_restart() -> None:
    try:
        time.sleep(0.35)
        try:
            from app.db import checkpoint_db
            checkpoint_db()
        except Exception:
            pass
        host, port = _detect_git_source_bind()
        _launch_git_source_restart_helper(
            pid=os.getpid(),
            backend_dir=ROOT_DIR / "backend",
            python_exe=sys.executable,
            host=host,
            port=port,
        )
    except Exception as exc:
        _set_job_state("error", 0, message="", error=f"自动重启本地服务失败：{exc}")


def _run_git_source_update(status: dict[str, Any]) -> None:
    target_ver = status["latest_version"]
    try:
        _set_job_state("verifying", 10, target_version=target_ver, message="正在检查本地 Git 工作区状态…", error="")
        st = _run_cmd(["git", "status", "--porcelain"], ROOT_DIR, timeout=15)
        if st.returncode != 0:
            raise RuntimeError("无法读取 Git 状态，请手动执行 git pull 更新。")
        if st.stdout.strip():
            raise RuntimeError("检测到本地工作区有未提交改动，为避免覆盖你的代码已停止自动更新；请先提交/暂存后再试。")

        old_head = _run_cmd(["git", "rev-parse", "HEAD"], ROOT_DIR, timeout=10).stdout.strip()

        _set_job_state("downloading", 28, message="正在从 GitHub 拉取最新版本…")
        fetch = _run_cmd(["git", "fetch", "origin", "--tags"], ROOT_DIR, timeout=60)
        if fetch.returncode != 0:
            raise RuntimeError(f"git fetch 失败：{(fetch.stderr or fetch.stdout).strip()[:160]}")

        merge = _run_cmd(["git", "merge", "--ff-only", "@{u}"], ROOT_DIR, timeout=30)
        if merge.returncode != 0:
            raise RuntimeError("本地分支与上游已分叉，无法安全快进合并，请手动执行 git pull。")

        new_head = _run_cmd(["git", "rev-parse", "HEAD"], ROOT_DIR, timeout=10).stdout.strip()
        diff_files: list[str] = []
        if old_head and new_head and old_head != new_head:
            diff = _run_cmd(["git", "diff", "--name-only", old_head, new_head], ROOT_DIR, timeout=15)
            diff_files = [line.strip() for line in diff.stdout.splitlines() if line.strip()]

        _set_job_state("installing", 55, message="正在备份本地学习数据库…")
        _backup_sqlite_before_update(target_ver)

        if any(f.startswith("backend/pyproject.toml") or f.startswith("backend/uv.lock") for f in diff_files):
            _set_job_state("installing", 68, message="检测到后端依赖更新，正在同步 Python 环境…")
            uv_res = _run_cmd(["uv", "sync"], ROOT_DIR / "backend", timeout=240)
            if uv_res.returncode != 0:
                raise RuntimeError(f"后端依赖同步失败：{(uv_res.stderr or uv_res.stdout).strip()[:160]}")

        if any(f.startswith("frontend/") for f in diff_files):
            _set_job_state("installing", 82, message="正在重新构建前端界面…")
            npm = "npm.cmd" if sys.platform == "win32" else "npm"
            build = _run_cmd([npm, "run", "build"], ROOT_DIR / "frontend", timeout=240)
            if build.returncode != 0:
                raise RuntimeError(f"前端构建失败：{(build.stderr or build.stdout).strip()[:160]}")

        with _STATE_LOCK:
            _PENDING.pop("_local_patch_path", None)
            _PENDING["_git_source_ready"] = True
        _set_job_state("ready", 92, target_version=target_ver, message=f"源码已更新至 v{target_ver}，点击「立即重启」重启本地服务并自动刷新。")
    except Exception as exc:
        _set_job_state("error", 0, message="", error=str(exc) or "源码自动更新失败")


def start_update(*, force_refresh: bool = False, restart: bool = False) -> dict[str, Any]:
    with _START_LOCK:
        state = _get_job_snapshot()["state"]
        if state == "ready" and restart:
            with _STATE_LOCK:
                pending_snapshot = dict(_PENDING)
            is_local_patch = bool(pending_snapshot.get("_local_patch_path"))
            is_git_source = bool(pending_snapshot.get("_git_source_ready"))
            _set_job_state("restarting", 92, message="正在准备重启…")
            response = public_update_status(force=False)
            if is_local_patch:
                threading.Thread(
                    target=_run_ready_local_patch_apply,
                    args=(pending_snapshot,),
                    daemon=True,
                    name="slushay-local-patch-updater",
                ).start()
            elif is_git_source:
                threading.Thread(
                    target=_run_ready_git_source_restart,
                    daemon=True,
                    name="slushay-git-source-restart",
                ).start()
            else:
                _RESTART.set()
            return response
        elif state not in ("downloading", "verifying", "ready", "installing", "restarting"):
            if restart:
                raise ValueError("更新尚未准备好，请重新检查更新")
            _start_download(force_refresh)
    return public_update_status(force=False)


def _start_download(force_refresh: bool) -> None:
    status = get_update_status(force=force_refresh)
    if not status["update_available"]:
        raise ValueError("当前已是最新版本，无需更新")
    if not status["can_auto_update"]:
        if status["install_mode"] == "macos_app":
            cmd = status.get("manual_update_command") or _macos_install_command(status.get("variant") or "Full")
            raise ValueError(
                f"macOS 版暂不支持应用内静默覆盖升级，请打开 GitHub Releases（{status['release_url']}），或在终端重新运行一键安装命令无损升级（保留全部学习数据）：{cmd}"
            )
        if status["install_mode"] == "windows_installer" and status.get("message"):
            raise ValueError(status["message"])
        raise ValueError("当前部署方式不支持应用内自更新，请前往 GitHub Release 页面手动升级")

    # Clear ignored flag if user explicitly chooses to update now
    if status["ignored"]:
        set_ignored_version("")

    target_ver = status["latest_version"]
    _RESTART.clear()
    status = {**status, "_defer_restart": True}
    with _STATE_LOCK:
        _PENDING.clear()
        _PENDING.update(status)
    _set_job_state("downloading", 1, target_version=target_ver, message=f"准备更新至 v{target_ver}…", error="")

    if status["install_mode"] == "windows_installer":
        worker_fn = (
            _run_windows_patch_update
            if status.get("update_kind") == "patch"
            else _run_windows_installer_update
        )
    else:
        worker_fn = _run_git_source_update
    threading.Thread(target=worker_fn, args=(status,), daemon=True, name="slushay-updater").start()
