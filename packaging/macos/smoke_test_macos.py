"""Comprehensive isolated macOS E2E smoke test for Слушай.app.

Verifies:
1. Bundled standalone Python + slushay_server.py boots cleanly inside a Chinese + space
   user data directory, verifies fallback-port CORS, all core first-load endpoints,
   Russian VERIFIED stress/gloss (Full) or pymorphy3 lemma (Lite), Spanish analysis,
   single-instance detection, and graceful --stop shutdown.
2. Native compiled Swift binary (Слушай.app/Contents/MacOS/Slushay) launches cleanly
   without dyld/codesign errors, spawns the bundled Python backend, serves /api/health,
   and terminates its Python child cleanly on SIGTERM (zero orphan processes).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def pick_free_port(start: int = 18840) -> int:
    for port in range(start, start + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port available for macOS smoke test")


def http_get(url: str, headers: dict[str, str] | None = None, timeout: float = 5.0) -> tuple[int, str, dict]:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", errors="ignore"), dict(resp.headers.items())


def http_post_json(url: str, payload: dict, timeout: float = 10.0) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def wait_healthy(port: int, proc: subprocess.Popen, log_file: Path, timeout_sec: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            tail = log_file.read_text("utf-8", errors="replace")[-4000:] if log_file.exists() else "(no log)"
            raise RuntimeError(f"Process exited early (rc={proc.returncode}).\nLOG:\n{tail}")
        try:
            st, body, _ = http_get(f"http://127.0.0.1:{port}/api/health", timeout=1.0)
            if st == 200 and json.loads(body).get("service") == "slushay":
                return
        except Exception:
            pass
        time.sleep(0.25)
    tail = log_file.read_text("utf-8", errors="replace")[-4000:] if log_file.exists() else "(no log)"
    raise TimeoutError(f"Server on port {port} did not become healthy.\nLOG:\n{tail}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-bundle", required=True, type=Path)
    parser.add_argument("--variant", required=True, choices=["Full", "Lite"])
    args = parser.parse_args()

    app_bundle = args.app_bundle.resolve()
    swift_bin = app_bundle / "Contents" / "MacOS" / "Slushay"
    app_root = app_bundle / "Contents" / "Resources" / "app"
    python_bin = app_root / "python" / "bin" / "python3"
    server_script = app_root / "launcher" / "slushay_server.py"

    assert swift_bin.exists(), f"Missing Swift binary: {swift_bin}"
    assert python_bin.exists(), f"Missing bundled python3: {python_bin}"
    assert server_script.exists(), f"Missing server script: {server_script}"

    # --- Phase A: Direct Python backend runner check on non-default port + Chinese+space user dir ---
    port = pick_free_port()
    tmp_user_dir = Path(tempfile.mkdtemp(prefix=f"slushay-测试 用户-{args.variant.lower()}-"))
    env = os.environ.copy()
    env["SLUSHAY_USER_DATA_DIR"] = str(tmp_user_dir)
    env["PYTHONUTF8"] = "1"
    env.pop("SLUSHAY_DB_PATH", None)
    env.pop("SLUSHAY_DISABLE_ASR", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)

    proc = subprocess.Popen(
        [str(python_bin), str(server_script), "--port", str(port)],
        cwd=str(app_root),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        log_file = tmp_user_dir / "logs" / "slushay.log"
        wait_healthy(port, proc, log_file)
        base = f"http://127.0.0.1:{port}"

        # 1. Frontend HTML + fallback port CORS
        st, html, _ = http_get(f"{base}/")
        assert st == 200 and '<div id="root"' in html, "Frontend index.html not served properly"

        st, _, headers = http_get(f"{base}/api/languages", headers={"Origin": f"http://127.0.0.1:{port}"})
        assert st == 200
        acao = {k.lower(): v for k, v in headers.items()}.get("access-control-allow-origin")
        assert acao == f"http://127.0.0.1:{port}", f"Fallback port CORS mismatch: {acao}"

        # 2. Writable DB strictly inside tmp_user_dir, NOT inside read-only .app bundle
        user_db = tmp_user_dir / "data" / "slushay.db"
        assert user_db.exists(), f"Missing user DB: {user_db}"
        assert not (app_root / "data" / "slushay.db").exists(), "User DB leaked inside .app bundle!"

        # 3. Core first-load GET endpoints
        for ep in ("/api/videos", "/api/corpus/stats", "/api/backup/export"):
            st, _, _ = http_get(f"{base}{ep}")
            assert st == 200, f"GET {ep} returned {st}"

        # 4. RU + ES analysis
        st, ru = http_post_json(
            f"{base}/api/nlp/analyze",
            {"word": "молоко", "sentence": "Я люблю молоко.", "language_code": "ru"},
        )
        assert st == 200
        primary = ru.get("primary") or {}
        stress_detail = ru.get("stress_detail") or {}
        if args.variant == "Full":
            assert stress_detail.get("confidence") == "VERIFIED", f"Unexpected stress: {stress_detail}"
            stressed = stress_detail.get("stressedForm") or ru.get("stressed_form") or ""
            assert "\u0301" in stressed, f"Missing acute stress mark: {stress_detail}"
            assert primary.get("gloss_en"), f"Missing offline RU gloss: {primary}"
            if (app_root / "data" / "dicts" / "dabruks.db").exists():
                st_r, body_r, _ = http_get(f"{base}/api/system/readiness")
                assert st_r == 200, f"GET /api/system/readiness returned {st_r}"
                readiness = json.loads(body_r)
                assert readiness["offline_dicts"]["dabruks"]["installed"] is True, (
                    f"Expected bundled dabruks.db detected, got: {readiness}"
                )
                assert primary.get("gloss_zh"), f"Expected offline Chinese gloss from dabruks.db, got: {primary}"
        else:
            assert primary.get("lemma") == "молоко", f"Unexpected Lite lemma: {ru}"

        st, _ = http_post_json(
            f"{base}/api/nlp/analyze",
            {"word": "hablando", "sentence": "Estamos hablando español.", "language_code": "es"},
        )
        assert st == 200

        # 5. Single-instance check
        second = subprocess.run(
            [str(python_bin), str(server_script), "--port", str(port)],
            cwd=str(app_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert second.returncode == 0 and "ALREADY_RUNNING" in second.stdout, (
            f"Second launch failed: rc={second.returncode} out={second.stdout!r}"
        )

        # 6. Graceful --stop
        subprocess.run(
            [str(python_bin), str(server_script), "--stop"],
            cwd=str(app_root),
            env=env,
            timeout=15,
            check=True,
        )
        proc.wait(timeout=8)
        print(
            f"[MACOS SMOKE PASS - PHASE A] {args.variant} backend verified "
            f"(stress={stress_detail.get('confidence')}, lemma={primary.get('lemma')}, gloss={primary.get('gloss_en')!r})"
        )
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(tmp_user_dir, ignore_errors=True)

    # --- Phase B: Real compiled Swift Menu Bar executable launch & clean SIGTERM shutdown ---
    tmp_swift_dir = Path(tempfile.mkdtemp(prefix=f"slushay-swift-{args.variant.lower()}-"))
    swift_env = os.environ.copy()
    swift_env["SLUSHAY_USER_DATA_DIR"] = str(tmp_swift_dir)
    swift_env["SLUSHAY_NO_BROWSER"] = "1"
    swift_env.pop("SLUSHAY_DB_PATH", None)

    swift_proc = subprocess.Popen(
        [str(swift_bin)],
        cwd=str(app_bundle),
        env=swift_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        swift_log = tmp_swift_dir / "logs" / "slushay.log"
        # Wait for Swift host to boot bundled backend on default port 8765 (or runtime.json port)
        deadline = time.monotonic() + 45.0
        live_port = None
        while time.monotonic() < deadline:
            if swift_proc.poll() is not None:
                tail = swift_log.read_text("utf-8", errors="replace")[-4000:] if swift_log.exists() else "(no log)"
                raise RuntimeError(f"Swift host exited early (rc={swift_proc.returncode}).\nLOG:\n{tail}")
            rt = tmp_swift_dir / "runtime.json"
            cand = 8765
            if rt.exists():
                try:
                    cand = int(json.loads(rt.read_text("utf-8")).get("port", 8765))
                except Exception:
                    pass
            try:
                st, body, _ = http_get(f"http://127.0.0.1:{cand}/api/health", timeout=1.0)
                if st == 200 and json.loads(body).get("service") == "slushay":
                    live_port = cand
                    break
            except Exception:
                pass
            time.sleep(0.25)

        assert live_port is not None, "Swift host did not bring backend healthy within 45s"
        time.sleep(1.5)
        assert swift_proc.poll() is None, f"Swift host crashed after backend became healthy (rc={swift_proc.returncode})"

        # Send SIGTERM to Swift host and verify both Swift host AND backend stop cleanly
        swift_proc.send_signal(signal.SIGTERM)
        swift_proc.wait(timeout=10)
        time.sleep(0.6)
        still_up = False
        try:
            st, _, _ = http_get(f"http://127.0.0.1:{live_port}/api/health", timeout=0.5)
            still_up = st == 200
        except Exception:
            still_up = False
        assert not still_up, f"Backend orphaned on port {live_port} after Swift host exited!"
        print(f"[MACOS SMOKE PASS - PHASE B] Native Swift Menu Bar host verified on port {live_port} + clean SIGTERM exit!")
    finally:
        if swift_proc.poll() is None:
            swift_proc.kill()
            swift_proc.wait(timeout=5)
        subprocess.run(
            [str(python_bin), str(server_script), "--stop"],
            cwd=str(app_root),
            env=swift_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        shutil.rmtree(tmp_swift_dir, ignore_errors=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
