"""Atomic, rollback-safe incremental app-patch applier for Slushay Windows installs.

Runs detached outside the old backend process (typically copied to
%LOCALAPPDATA%\\Slushay\\updates\\apply_patch_runner.py so launcher/apply_patch.py
itself can be replaced cleanly). Zero third-party dependencies.
"""
from __future__ import annotations

import argparse
import http.client
import importlib.util
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from typing import Callable

PATCH_SCHEMA_VERSION = 1

ALLOWED_DIR_PREFIXES = (
    "backend/app/",
    "frontend/dist/",
    "launcher/",
)

ALLOWED_EXACT_FILES = frozenset(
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

SWAP_DIRECTORIES = (
    Path("backend") / "app",
    Path("frontend") / "dist",
    Path("launcher"),
)

SWAP_SINGLE_FILES = (
    Path("backend") / "scripts" / "build_ru_stress_lexicon.py",
    Path("LICENSE"),
    Path("COMMERCIAL_LICENSE.md"),
    Path("THIRD_PARTY_LICENSES.md"),
    Path("README.md"),
    Path("README.zh-CN.md"),
)

_SAFE_VER_RE = re.compile(r"[^0-9A-Za-z._-]+")


def ensure_stdio_streams() -> None:
    """Guard against pythonw.exe where sys.stdout / sys.stderr are None."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")


def _setup_logger(log_path: Path | None) -> logging.Logger:
    logger = logging.getLogger("slushay.apply_patch")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    else:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(formatter)
        logger.addHandler(sh)
    return logger


def is_allowed_patch_member(raw_name: str) -> bool:
    """Return True iff a zip member path is safe and within the strict app-patch allowlist."""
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
        # Directory entry inside allowed prefixes
        return any(f"{clean}/".startswith(prefix) or prefix.startswith(f"{clean}/") for prefix in ALLOWED_DIR_PREFIXES) or clean in ("backend", "backend/scripts", "frontend")
    if clean in ALLOWED_EXACT_FILES:
        return True
    return any(clean.startswith(prefix) for prefix in ALLOWED_DIR_PREFIXES)


def validate_patch_zip(zip_path: Path) -> list[zipfile.ZipInfo]:
    """Validate patch archive integrity, symlink safety, and strict allowlist."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Patch archive not found: {zip_path}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            raise ValueError(f"Corrupt zip entry detected: {bad_member}")
        infos = zf.infolist()
        if not infos:
            raise ValueError("Patch archive is empty")
        has_backend = False
        has_frontend = False
        for info in infos:
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise ValueError(f"Symlink entry rejected in patch zip: {info.filename}")
            if not is_allowed_patch_member(info.filename):
                raise ValueError(f"Unsafe or disallowed path in patch zip: {info.filename}")
            norm = info.filename.replace("\\", "/")
            if not info.is_dir():
                if norm.startswith("backend/app/"):
                    has_backend = True
                elif norm.startswith("frontend/dist/"):
                    has_frontend = True
        if not has_backend or not has_frontend:
            raise ValueError("Patch archive is missing required backend/app or frontend/dist files")
        return infos


def _extract_patch_zip(zip_path: Path, staging_dir: Path) -> None:
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = staging_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = PurePosixPath(info.filename.replace("\\", "/"))
            dest = (staging_dir / Path(*rel.parts)).resolve()
            if root_resolved not in dest.parents:
                raise ValueError(f"Zip extraction path escaped staging dir: {info.filename}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=131072)


def _retry_fs(op: Callable[[], None], *, attempts: int = 10, delay_sec: float = 0.3) -> None:
    last_exc: Exception | None = None
    for idx in range(attempts):
        try:
            op()
            return
        except (PermissionError, OSError) as exc:
            last_exc = exc
            if idx + 1 >= attempts:
                break
            time.sleep(delay_sec)
    if last_exc is not None:
        raise last_exc


def _move_with_retry(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)

    def _do() -> None:
        if dst.exists():
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
        shutil.move(str(src), str(dst))

    _retry_fs(_do)


def _write_build_meta_atomic(install_dir: Path, *, version: str, variant: str, deps_hash: str) -> None:
    meta_path = install_dir / "build_meta.json"
    tmp_path = install_dir / "build_meta.json.tmp"
    payload = {
        "version": version,
        "variant": variant,
        "install_mode": "windows_installer",
        "deps_hash": deps_hash,
        "patch_schema": PATCH_SCHEMA_VERSION,
    }
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _retry_fs(lambda: os.replace(str(tmp_path), str(meta_path)))


def _default_stop_instance(install_dir: Path, user_root: Path, logger: logging.Logger) -> int:
    launcher_path = install_dir / "launcher" / "slushay_desktop.py"
    if not launcher_path.is_file():
        logger.warning("slushay_desktop.py not found at %s; skipping stop step.", launcher_path)
        return 0
    spec = importlib.util.spec_from_file_location("slushay_desktop_stopmod", launcher_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load launcher module: {launcher_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rc = int(mod.stop_running_instance(user_root, preserve_port=True))
    return rc


def _default_relaunch_instance(install_dir: Path, logger: logging.Logger) -> subprocess.Popen:
    pythonw = install_dir / "python" / "pythonw.exe"
    python_exe = pythonw if pythonw.is_file() else (install_dir / "python" / "python.exe")
    if not python_exe.is_file():
        python_exe = Path(sys.executable)
    launcher_path = install_dir / "launcher" / "slushay_desktop.py"
    cmd = [str(python_exe), str(launcher_path), "--no-browser"]
    kwargs: dict = {
        "cwd": str(install_dir),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    logger.info("Relaunching updated Slushay: %s", cmd)
    return subprocess.Popen(cmd, **kwargs)


def _confirm_start(proc: subprocess.Popen, port: int, version: str, instance_id: str) -> None:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Updated launcher exited before becoming healthy")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.15)
        try:
            conn.request("GET", "/api/health")
            data = json.loads(conn.getresponse().read())
            if (data.get("status") == "ok" and data.get("service") == "slushay"
                    and data.get("version") == version and data.get("instance_id") == instance_id):
                return
        except (OSError, http.client.HTTPException, ValueError):
            pass
        finally:
            conn.close()
        time.sleep(0.05)
    raise TimeoutError("Updated service did not become healthy")


def apply_patch(
    *,
    install_dir: Path,
    user_root: Path,
    patch_zip: Path,
    target_version: str,
    variant: str,
    deps_hash: str,
    log_path: Path | None = None,
    relaunch: bool = True,
    stop_fn: Callable[[Path, Path, logging.Logger], int] | None = None,
    relaunch_fn: Callable[[Path, logging.Logger], None] | None = None,
    swap_hook: Callable[[Path, Path], None] | None = None,
) -> int:
    """Validate, atomically apply, rollback on error, and relaunch updated Slushay."""
    logger = _setup_logger(log_path)
    install_dir = install_dir.resolve()
    user_root = user_root.resolve()
    patch_zip = patch_zip.resolve()
    safe_ver = _SAFE_VER_RE.sub("_", target_version or "latest")
    staging_dir = install_dir / f".patch-staging-{safe_ver}"
    backup_dir = install_dir / f".patch-backup-{safe_ver}"

    logger.info(
        "Starting incremental patch apply: version=%s variant=%s deps_hash=%s install_dir=%s",
        target_version,
        variant,
        deps_hash,
        install_dir,
    )

    # 1. Validate archive BEFORE touching running server or install directory
    validate_patch_zip(patch_zip)
    logger.info("Patch archive validated cleanly: %s", patch_zip.name)

    # 2. Extract into staging directory first (still zero impact on running server)
    _extract_patch_zip(patch_zip, staging_dir)
    logger.info("Extracted patch to staging dir: %s", staging_dir)

    # Preserve any previous incomplete rollback for manual recovery.
    if backup_dir.exists():
        raise RuntimeError(f"Unresolved update backup: {backup_dir}")

    swapped_paths: list[Path] = []
    meta_backup = backup_dir / "build_meta.json"
    orig_meta = install_dir / "build_meta.json"
    had_orig_meta = orig_meta.is_file()

    runtime = {}
    if relaunch and relaunch_fn is None:
        runtime = json.loads((user_root / "runtime.json").read_text(encoding="utf-8"))
        if not runtime.get("instance_id") or not isinstance(runtime.get("port"), int):
            raise RuntimeError("Cannot verify the running Slushay instance")
    launcher = relaunch_fn or _default_relaunch_instance
    child = None
    # 3. Stop running Slushay instance preserving its active port
    stopper = stop_fn or _default_stop_instance
    backup_dir.mkdir(parents=True)
    try:
        if had_orig_meta:
            shutil.copy2(orig_meta, meta_backup)
        stop_rc = stopper(install_dir, user_root, logger)
        if stop_rc != 0:
            raise RuntimeError(f"Failed to stop running Slushay instance (rc={stop_rc})")
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise
    logger.info("Stopped existing Slushay instance with port preserved.")

    try:
        # 4. Swap directories (backend/app, frontend/dist, launcher)
        for rel_dir in SWAP_DIRECTORIES:
            staged_item = staging_dir / rel_dir
            if not staged_item.is_dir():
                continue
            target_item = install_dir / rel_dir
            backup_item = backup_dir / rel_dir
            if target_item.exists():
                _move_with_retry(target_item, backup_item)
            swapped_paths.append(rel_dir)
            if swap_hook is not None:
                swap_hook(rel_dir, target_item)
            _move_with_retry(staged_item, target_item)
            logger.info("Swapped directory: %s", rel_dir.as_posix())

        # Swap individual files (build_ru_stress_lexicon.py, legal/readme docs)
        for rel_file in SWAP_SINGLE_FILES:
            staged_file = staging_dir / rel_file
            if not staged_file.is_file():
                continue
            target_file = install_dir / rel_file
            backup_file = backup_dir / rel_file
            if target_file.exists():
                _move_with_retry(target_file, backup_file)
            swapped_paths.append(rel_file)
            _move_with_retry(staged_file, target_file)

        # Update build_meta.json atomically last
        _write_build_meta_atomic(
            install_dir,
            version=target_version,
            variant=variant,
            deps_hash=deps_hash,
        )
        logger.info("Updated build_meta.json -> v%s (%s, deps_hash=%s)", target_version, variant, deps_hash)
        if relaunch:
            child = launcher(install_dir, logger)
            if runtime:
                _confirm_start(child, runtime["port"], target_version, runtime["instance_id"])
    except Exception as exc:
        if child is not None and child.poll() is None:
            child.terminate()
            child.wait(timeout=10)
        restored = True
        logger.exception("Patch swap failed (%s); rolling back to previous version...", exc)
        for rel_path in reversed(swapped_paths):
            target_item = install_dir / rel_path
            backup_item = backup_dir / rel_path
            try:
                if target_item.exists():
                    if target_item.is_dir():
                        shutil.rmtree(target_item, ignore_errors=True)
                    else:
                        target_item.unlink(missing_ok=True)
                if backup_item.exists():
                    _move_with_retry(backup_item, target_item)
            except Exception:
                restored = False
                logger.exception("Rollback warning while restoring %s", rel_path)
        if not had_orig_meta:
            orig_meta.unlink(missing_ok=True)
        elif meta_backup.is_file():
            try:
                shutil.copy2(meta_backup, orig_meta)
            except Exception:
                restored = False
                logger.exception("Rollback warning while restoring build_meta.json")
        shutil.rmtree(staging_dir, ignore_errors=True)
        if restored:
            shutil.rmtree(backup_dir, ignore_errors=True)
            if relaunch:
                launcher(install_dir, logger)
        raise

    # 5. Best-effort cleanup of staging & backup directories
    shutil.rmtree(staging_dir, ignore_errors=True)
    shutil.rmtree(backup_dir, ignore_errors=True)

    logger.info("Incremental patch v%s applied successfully.", target_version)
    return 0


def main(argv: list[str] | None = None) -> int:
    ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Slushay Incremental App-Patch Applier")
    parser.add_argument("--install-dir", required=True, type=Path)
    parser.add_argument("--user-root", required=True, type=Path)
    parser.add_argument("--patch-zip", required=True, type=Path)
    parser.add_argument("--target-version", required=True)
    parser.add_argument("--variant", required=True, choices=["Full", "Lite"])
    parser.add_argument("--deps-hash", required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--no-relaunch", action="store_true")
    args = parser.parse_args(argv)

    try:
        return apply_patch(
            install_dir=args.install_dir,
            user_root=args.user_root,
            patch_zip=args.patch_zip,
            target_version=args.target_version,
            variant=args.variant,
            deps_hash=args.deps_hash,
            log_path=args.log,
            relaunch=not args.no_relaunch,
        )
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
