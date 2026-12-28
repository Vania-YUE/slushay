"""Zero-telemetry release checker & safe one-click updater (Windows installer, macOS app, Git source)."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.db import ROOT_DIR, get_conn, get_db_path, utc_now
from app.tenancy import ADMIN_ID
from app.version import APP_VERSION, GITHUB_REPO

_UPDATE_PREFS_KEY = "app_update_prefs"
_CACHE_TTL_SEC = 60.0  # 1 minute cache so newly published releases surface promptly without hammering GitHub API
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$", re.I)
_ALLOWED_DOWNLOAD_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"

_STATE_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"fetched_at": 0.0, "release": None}
_JOB_STATE: dict[str, Any] = {
    "state": "idle",  # idle | downloading | verifying | installing | restarting | done | error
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

    can_auto_update = install_mode in ("windows_installer", "git_source")
    return {
        "current_version": version,
        "install_mode": install_mode,
        "variant": variant,
        "can_auto_update": can_auto_update,
    }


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

    if not asset_name and version:
        tag = f"v{version}"
        asset_name = f"Slushay-Setup-{version}-{variant}.exe"
        download_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/{asset_name}"
    if not sums_url and version:
        tag = f"v{version}"
        sums_url = f"{_ALLOWED_DOWNLOAD_PREFIX}{tag}/SHA256SUMS.txt"
    return asset_name, download_url, asset_size, sums_url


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
            _CACHE["release"] = dict(release)
            _CACHE["fetched_at"] = now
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

    asset_name = ""
    asset_url = ""
    asset_size = 0
    sums_url = ""
    manual_update_command = ""
    if release and info["install_mode"] == "windows_installer":
        asset_name, asset_url, asset_size, sums_url = _pick_windows_asset(
            release.get("assets") or [],
            latest_ver,
            info["variant"],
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

    return {
        "current_version": current_ver,
        "latest_version": latest_ver,
        "update_available": update_available,
        "ignored": ignored,
        "ignored_version": ignored_ver,
        "install_mode": info["install_mode"],
        "variant": info["variant"],
        "can_auto_update": info["can_auto_update"],
        "manual_update_command": manual_update_command,
        "release_name": release["name"] if release else "",
        "release_notes": release["notes_summary"] if release else "",
        "release_url": release["html_url"] if release else f"https://github.com/{GITHUB_REPO}/releases",
        "published_at": release["published_at"] if release else "",
        "asset_name": asset_name,
        "asset_size": asset_size,
        "checked": release is not None,
        "state": job["state"],
        "progress": job["progress"],
        "target_version": job["target_version"],
        "message": display_message,
        "error": job["error"],
        "_asset_url": asset_url,
        "_sums_url": sums_url,
    }


def public_update_status(*, force: bool = False) -> dict[str, Any]:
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
                            pct = min(84, max(3, int((downloaded / total) * 84)))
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

        _set_job_state("done", 100, message=f"源码已更新至 v{target_ver}，请重启本地服务并刷新页面。")
    except Exception as exc:
        _set_job_state("error", 0, message="", error=str(exc) or "源码自动更新失败")


def start_update(*, force_refresh: bool = False) -> dict[str, Any]:
    """Start one-click update in a background worker thread."""
    with _STATE_LOCK:
        if _JOB_STATE["state"] in ("downloading", "verifying", "installing", "restarting"):
            return public_update_status(force=False)

    status = get_update_status(force=force_refresh)
    if not status["update_available"]:
        raise ValueError("当前已是最新版本，无需更新")
    if not status["can_auto_update"]:
        if status["install_mode"] == "macos_app":
            cmd = status.get("manual_update_command") or _macos_install_command(status.get("variant") or "Full")
            raise ValueError(
                f"macOS 版暂不支持应用内静默覆盖升级，请打开 GitHub Releases（{status['release_url']}），或在终端重新运行一键安装命令无损升级（保留全部学习数据）：{cmd}"
            )
        raise ValueError("当前部署方式不支持应用内自更新，请前往 GitHub Release 页面手动升级")

    # Clear ignored flag if user explicitly chooses to update now
    if status["ignored"]:
        set_ignored_version("")

    target_ver = status["latest_version"]
    _set_job_state("downloading", 1, target_version=target_ver, message=f"准备更新至 v{target_ver}…", error="")

    worker_fn = (
        _run_windows_installer_update
        if status["install_mode"] == "windows_installer"
        else _run_git_source_update
    )
    threading.Thread(target=worker_fn, args=(status,), daemon=True, name="slushay-updater").start()
    return public_update_status(force=False)
