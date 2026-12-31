"""macOS desktop backend runner for Слушай (Slushay).

Launched by the native Swift Menu Bar host inside Слушай.app, or directly for testing.
Stores all writable user data in ~/Library/Application Support/Slushay (preserving data
across app upgrades), enforces UTF-8 stdio & log_config=None, serializes concurrent
starts via flock, sets dynamic fallback-port CORS, and shuts down cleanly on SIGTERM.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import socket
import sys
import time
import urllib.request

DEFAULT_PORT = 8765
PORT_SCAN_LIMIT = 20


def ensure_stdio_streams() -> None:
    """Guard against detached GUI launches where stdout/stderr may be closed or None."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")


def get_app_root() -> Path:
    """Returns .../Слушай.app/Contents/Resources/app"""
    return Path(__file__).resolve().parents[1]


def get_user_data_root() -> Path:
    override = os.environ.get("SLUSHAY_USER_DATA_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / "Library" / "Application Support" / "Slushay"


def setup_logging(log_dir: Path) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "slushay.log"
    handler = RotatingFileHandler(
        log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(handler)
    return log_path


def compute_instance_id(user_root: Path) -> str:
    raw_db = os.environ.get("SLUSHAY_DB_PATH", "").strip()
    db_path = Path(raw_db) if raw_db else (user_root / "data" / "slushay.db")
    db_real = os.path.normcase(os.path.realpath(str(db_path)))
    return hashlib.sha256(db_real.encode("utf-8")).hexdigest()[:16]


def get_slushay_health(port: int, timeout: float = 1.2) -> dict | None:
    url = f"http://127.0.0.1:{port}/api/health"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return data if isinstance(data, dict) and data.get("service") == "slushay" else None
    except Exception:
        return None


def is_slushay_healthy(port: int, timeout: float = 1.2) -> bool:
    return get_slushay_health(port, timeout=timeout) is not None


def is_same_slushay_instance(
    port: int,
    expected_instance_id: str,
    *,
    allow_legacy_unidentified: bool = False,
    timeout: float = 1.2,
) -> bool:
    health = get_slushay_health(port, timeout=timeout)
    if not health:
        return False
    remote_id = str(health.get("instance_id") or "").strip()
    if remote_id:
        return remote_id == expected_instance_id
    return allow_legacy_unidentified


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(preferred: int) -> int:
    for offset in range(PORT_SCAN_LIMIT):
        candidate = preferred + offset
        if is_port_free(candidate):
            return candidate
    raise RuntimeError(
        f"No free localhost port found in range {preferred}-{preferred + PORT_SCAN_LIMIT - 1}."
    )


def ensure_port_allowed_in_cors(port: int) -> None:
    extra = [f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
    existing = [
        item.strip()
        for item in os.environ.get("SLUSHAY_ALLOWED_ORIGINS", "").split(",")
        if item.strip()
    ]
    for origin in extra:
        if origin not in existing:
            existing.append(origin)
    os.environ["SLUSHAY_ALLOWED_ORIGINS"] = ",".join(existing)


def read_runtime_state(user_root: Path) -> dict | None:
    state_file = user_root / "runtime.json"
    if not state_file.exists():
        return None
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_runtime_state(user_root: Path, port: int, instance_id: str = "") -> Path:
    state_file = user_root / "runtime.json"
    payload = {
        "pid": os.getpid(),
        "port": port,
        "url": f"http://127.0.0.1:{port}/",
        "instance_id": instance_id,
    }
    state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return state_file


def remove_runtime_state(user_root: Path) -> None:
    state_file = user_root / "runtime.json"
    try:
        if state_file.exists():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if data.get("pid") == os.getpid():
                state_file.unlink(missing_ok=True)
    except Exception:
        pass


def stop_running_instance(user_root: Path) -> int:
    state = read_runtime_state(user_root)
    if not state:
        return 0
    pid = state.get("pid")
    port = state.get("port")
    if isinstance(pid, int) and pid > 0 and pid != os.getpid():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    if isinstance(port, int) and port > 0:
        for _ in range(25):
            if not is_slushay_healthy(port, timeout=0.25):
                break
            time.sleep(0.2)
    if isinstance(pid, int) and pid > 0 and pid != os.getpid():
        try:
            os.kill(pid, 0)
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
    try:
        (user_root / "runtime.json").unlink(missing_ok=True)
    except Exception:
        pass
    return 0


def main() -> int:
    ensure_stdio_streams()
    parser = argparse.ArgumentParser(description="Slushay macOS Desktop Backend Runner")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()

    app_root = get_app_root()
    user_root = get_user_data_root()
    data_dir = user_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    if args.stop:
        return stop_running_instance(user_root)

    setup_logging(user_root / "logs")
    logger = logging.getLogger("slushay.macos")

    os.environ.setdefault("SLUSHAY_DB_PATH", str(data_dir / "slushay.db"))
    os.environ.setdefault("SLUSHAY_AUTH_MODE", "local")
    os.environ.setdefault("PYTHONUTF8", "1")
    bundled_dicts = app_root / "data" / "dicts"
    if bundled_dicts.is_dir():
        os.environ.setdefault("SLUSHAY_BUNDLED_DICTS_DIR", str(bundled_dicts))
    if (app_root / "lite.marker").exists():
        os.environ.setdefault("SLUSHAY_DISABLE_ASR", "1")

    instance_id = compute_instance_id(user_root)
    lock_file = open(user_root / "startup.lock", "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

        existing = read_runtime_state(user_root)
        if existing and isinstance(existing.get("port"), int):
            if is_same_slushay_instance(existing["port"], instance_id, allow_legacy_unidentified=True):
                live_url = f"http://127.0.0.1:{existing['port']}/"
                logger.info("Slushay already running at %s", live_url)
                print(f"ALREADY_RUNNING {live_url}", flush=True)
                return 0

        if is_same_slushay_instance(args.port, instance_id, allow_legacy_unidentified=False):
            live_url = f"http://127.0.0.1:{args.port}/"
            logger.info("Slushay already running on default port %s", live_url)
            print(f"ALREADY_RUNNING {live_url}", flush=True)
            return 0

        port = pick_port(args.port)
        ensure_port_allowed_in_cors(port)
        url = f"http://127.0.0.1:{port}/"
        write_runtime_state(user_root, port, instance_id=instance_id)
        print(f"STARTING {port} {url}", flush=True)
        logger.info("Starting Slushay macOS backend on %s (data=%s)", url, data_dir)
    finally:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()
        except Exception:
            pass

    try:
        backend_dir = app_root / "backend"
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        os.chdir(backend_dir)

        import uvicorn
        from app.main import app as fastapi_app

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=port,
            log_level="info",
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)

        def _handle_stop(signum, _frame) -> None:
            logger.info("Received signal %s; shutting down Uvicorn...", signum)
            server.should_exit = True

        signal.signal(signal.SIGTERM, _handle_stop)
        signal.signal(signal.SIGINT, _handle_stop)

        server.run()
        return 0
    except Exception:
        logger.exception("Slushay macOS backend crashed")
        return 1
    finally:
        remove_runtime_state(user_root)


if __name__ == "__main__":
    raise SystemExit(main())
