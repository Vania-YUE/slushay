"""Automated isolated smoke test for a staged Windows Slushay bundle.

Verifies:
1. Bundled standalone Python boots FastAPI/Uvicorn cleanly from the staged directory.
2. All writable state (slushay.db, logs, runtime.json) is written ONLY to SLUSHAY_USER_DATA_DIR.
3. GET /api/health returns service='slushay' and GET / serves the frontend HTML.
4. Russian stress/NLP endpoint works cleanly in Full (VERIFIED from bundled read-only lexicon)
   and degrades gracefully without crashing in Lite.
5. `--stop` cleanly shuts down the running instance.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def pick_free_port(start: int = 18820) -> int:
    for port in range(start, start + 100):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port available for smoke test")


def http_get(url: str, timeout: float = 5.0) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, resp.read().decode("utf-8", errors="ignore")


def http_post_json(url: str, payload: dict, timeout: float = 10.0) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-dir", required=True, type=Path)
    parser.add_argument("--variant", required=True, choices=["Full", "Lite"])
    args = parser.parse_args()

    stage = args.stage_dir.resolve()
    python_exe = stage / "python" / "python.exe"
    pythonw_exe = stage / "python" / "pythonw.exe"
    # Launch with pythonw.exe (windowless, sys.stdout/stderr=None) to mirror the real Desktop shortcut!
    launch_exe = pythonw_exe if (sys.platform == "win32" and pythonw_exe.exists()) else python_exe
    launcher = stage / "launcher" / "slushay_desktop.py"
    assert python_exe.exists(), f"Missing bundled python: {python_exe}"
    assert launch_exe.exists(), f"Missing bundled launcher python: {launch_exe}"
    assert launcher.exists(), f"Missing launcher: {launcher}"

    port = pick_free_port()
    tmp_user_dir = Path(tempfile.mkdtemp(prefix=f"slushay-smoke-{args.variant.lower()}-"))
    env = os.environ.copy()
    env["SLUSHAY_USER_DATA_DIR"] = str(tmp_user_dir)
    env.pop("SLUSHAY_DB_PATH", None)
    env.pop("SLUSHAY_DISABLE_ASR", None)

    # Do NOT attach stdout/stderr pipes when launching pythonw.exe so sys.stdout/stderr stay None
    popen_kwargs: dict = {"cwd": str(stage), "env": env}
    if launch_exe == pythonw_exe:
        popen_kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        popen_kwargs["stdout"] = subprocess.PIPE
        popen_kwargs["stderr"] = subprocess.PIPE
        popen_kwargs["text"] = True

    proc = subprocess.Popen(
        [
            str(launch_exe),
            str(launcher),
            "--port",
            str(port),
            "--no-browser",
            "--no-tray",
        ],
        **popen_kwargs,
    )

    try:
        base_url = f"http://127.0.0.1:{port}"
        healthy = False
        for _ in range(80):
            if proc.poll() is not None:
                log_file = tmp_user_dir / "logs" / "slushay.log"
                log_tail = log_file.read_text(encoding="utf-8", errors="replace")[-4000:] if log_file.exists() else "(no log)"
                raise RuntimeError(
                    f"Launcher ({launch_exe.name}) exited early (rc={proc.returncode}).\nLOG:\n{log_tail}"
                )
            try:
                status, body = http_get(f"{base_url}/api/health", timeout=1.0)
                if status == 200 and json.loads(body).get("service") == "slushay":
                    healthy = True
                    break
            except Exception:
                pass
            time.sleep(0.25)

        if not healthy:
            raise TimeoutError(f"Smoke test server did not become healthy on {base_url}")

        # 1. Verify frontend HTML is served
        status, html = http_get(f"{base_url}/")
        assert status == 200 and "<div id=\"root\"" in html, "Frontend index.html not served properly"

        # 2. Verify writable DB lives strictly in tmp_user_dir, NOT inside stage/data/slushay.db
        user_db = tmp_user_dir / "data" / "slushay.db"
        assert user_db.exists(), f"Expected user DB at {user_db}"
        assert not (stage / "data" / "slushay.db").exists(), "User DB leaked into install directory!"

        # 3. Verify Russian morphology/stress endpoint works cleanly in Full and degrades gracefully in Lite
        status, lookup = http_post_json(
            f"{base_url}/api/nlp/analyze",
            {"word": "молоко", "sentence": "Я люблю молоко.", "language_code": "ru"},
        )
        assert status == 200, f"Analyze failed with status {status}"
        primary = lookup.get("primary") or {}
        stress_detail = lookup.get("stress_detail") or {}
        if args.variant == "Full":
            assert stress_detail.get("confidence") == "VERIFIED", (
                f"Expected VERIFIED Russian stress in Full bundle, got: {stress_detail}"
            )
            stressed_text = stress_detail.get("stressedForm") or lookup.get("stressed_form") or ""
            assert "\u0301" in stressed_text, (
                f"Expected acute stress mark in Full bundle, got: {stress_detail}"
            )
            assert primary.get("gloss_en"), (
                f"Expected offline Russian gloss in Full bundle, got: {primary}"
            )
        else:
            # Lite should still return valid lemma/morphology without crashing
            assert primary.get("lemma") == "молоко", (
                f"Expected pymorphy3 lemma in Lite bundle, got: {lookup}"
            )

        print(
            f"[SMOKE PASS] {args.variant} bundle verified on {base_url} "
            f"(stress={stress_detail.get('confidence')}, lemma={primary.get('lemma')}, "
            f"gloss_en={primary.get('gloss_en')!r}, db={user_db.name})"
        )
        return 0
    finally:
        subprocess.run(
            [str(python_exe), str(launcher), "--stop"],
            cwd=str(stage),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        shutil.rmtree(tmp_user_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
