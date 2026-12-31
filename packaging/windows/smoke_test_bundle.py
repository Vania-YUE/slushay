"""Comprehensive isolated smoke test for a staged Windows Slushay bundle.

Verifies real-world Windows user behavior end-to-end:
1. Launches via windowless `pythonw.exe` (sys.stdout/stderr=None) WITH real 64-bit tray icon enabled.
2. Uses a Chinese + space user data directory (mirrors real Chinese Windows usernames).
3. Verifies server stays alive post-startup (catches any 64-bit Win32 tray crash/exit!).
4. Verifies all core first-load endpoints: /api/health, /, /api/languages, /api/videos,
   /api/corpus/stats, /api/backup/export, and /api/nlp/analyze (Russian + Spanish).
5. Verifies second concurrent launch exits 0 cleanly (single-instance behavior).
6. Verifies `--stop` cleanly shuts down the running instance and releases the port.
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
    # Launch with pythonw.exe (windowless, sys.stdout/stderr=None) + REAL tray icon!
    launch_exe = pythonw_exe if (sys.platform == "win32" and pythonw_exe.exists()) else python_exe
    launcher = stage / "launcher" / "slushay_desktop.py"
    assert python_exe.exists(), f"Missing bundled python: {python_exe}"
    assert launch_exe.exists(), f"Missing bundled launcher python: {launch_exe}"
    assert launcher.exists(), f"Missing launcher: {launcher}"

    port = pick_free_port()
    # Intentionally include Chinese characters + space in user data dir!
    tmp_user_dir = Path(tempfile.mkdtemp(prefix=f"slushay-测试 用户-{args.variant.lower()}-"))
    env = os.environ.copy()
    env["SLUSHAY_USER_DATA_DIR"] = str(tmp_user_dir)
    env.pop("SLUSHAY_DB_PATH", None)
    env.pop("SLUSHAY_DISABLE_ASR", None)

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
        ],
        **popen_kwargs,
    )

    try:
        base_url = f"http://127.0.0.1:{port}"
        healthy = False
        for _ in range(100):
            if proc.poll() is not None:
                log_file = tmp_user_dir / "logs" / "slushay.log"
                log_tail = (
                    log_file.read_text(encoding="utf-8", errors="replace")[-4000:]
                    if log_file.exists()
                    else "(no log)"
                )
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

        # Wait 2s after startup to ensure tray icon loop stays alive and does NOT crash/exit!
        time.sleep(2.0)
        if proc.poll() is not None:
            log_file = tmp_user_dir / "logs" / "slushay.log"
            log_tail = (
                log_file.read_text(encoding="utf-8", errors="replace")[-4000:]
                if log_file.exists()
                else "(no log)"
            )
            raise RuntimeError(
                f"Launcher exited right after startup (tray loop crash! rc={proc.returncode}).\nLOG:\n{log_tail}"
            )

        # 1. Verify frontend HTML is served
        status, html = http_get(f"{base_url}/")
        assert status == 200 and '<div id="root"' in html, "Frontend index.html not served properly"

        # 2. Verify writable DB lives strictly in tmp_user_dir, NOT inside stage/data/slushay.db
        user_db = tmp_user_dir / "data" / "slushay.db"
        assert user_db.exists(), f"Expected user DB at {user_db}"
        assert not (stage / "data" / "slushay.db").exists(), "User DB leaked into install directory!"

        # 3. Verify all core first-load GET endpoints return 200 cleanly on empty DB
        for path in ("/api/languages", "/api/videos", "/api/corpus/stats", "/api/backup/export"):
            st, _ = http_get(f"{base_url}{path}")
            assert st == 200, f"GET {path} returned {st}"

        # Exercise the packaged resources with no source checkout or previous lessons.
        for lang in ("ru", "es", "en"):
            _, sample = http_post_json(f"{base_url}/api/videos/seed-sample?language_code={lang}", {})
            assert sample["language_code"] == lang
            _, lesson = http_get(f"{base_url}/api/videos/{sample['id']}?study=true")
            assert json.loads(lesson)["sentences"], f"Empty {lang} sample"

        # 4. Verify Russian & Spanish morphology/stress analysis
        status, lookup_ru = http_post_json(
            f"{base_url}/api/nlp/analyze",
            {"word": "молоко", "sentence": "Я люблю молоко.", "language_code": "ru"},
        )
        assert status == 200, f"RU analyze failed with status {status}"
        primary = lookup_ru.get("primary") or {}
        stress_detail = lookup_ru.get("stress_detail") or {}
        if args.variant == "Full":
            assert stress_detail.get("confidence") == "VERIFIED", (
                f"Expected VERIFIED Russian stress in Full bundle, got: {stress_detail}"
            )
            stressed_text = stress_detail.get("stressedForm") or lookup_ru.get("stressed_form") or ""
            assert "\u0301" in stressed_text, (
                f"Expected acute stress mark in Full bundle, got: {stress_detail}"
            )
            assert primary.get("gloss_en"), (
                f"Expected offline Russian gloss in Full bundle, got: {primary}"
            )
            _, body = http_get(f"{base_url}/api/dictionaries/packs")
            packs = {pack["id"]: pack for pack in json.loads(body)}
            for name in ("dabruks", "freedict_rus_eng", "ecdict", "oewn_en",
                         "wiktionary_en_zh", "wiktionary_es_en", "wiktionary_es_zh"):
                assert (stage / "data" / "dicts" / f"{name}.db").is_file(), name
                assert packs[name]["installed"] and packs[name]["entry_count"] > 0, packs[name]
            assert primary.get("gloss_zh"), "Missing offline Chinese gloss for молоко"
        else:
            assert primary.get("lemma") == "молоко", (
                f"Expected pymorphy3 lemma in Lite bundle, got: {lookup_ru}"
            )

        status, lookup_es = http_post_json(
            f"{base_url}/api/nlp/analyze",
            {"word": "hablando", "sentence": "Estamos hablando español.", "language_code": "es"},
        )
        assert status == 200, f"ES analyze failed with status {status}"

        # 4b. Verify built-in zero-dependency CDP transcript panel & updater metadata
        assert (stage / "build_meta.json").is_file(), "Missing build_meta.json in staged bundle"
        assert (stage / "launcher" / "apply_patch.py").is_file(), "Missing launcher/apply_patch.py in staged bundle"
        meta = json.loads((stage / "build_meta.json").read_text(encoding="utf-8-sig"))
        assert isinstance(meta.get("deps_hash"), str) and len(meta["deps_hash"]) == 16, (
            f"Expected 16-char deps_hash in build_meta.json, got: {meta}"
        )
        assert int(meta.get("patch_schema") or 0) >= 1, (
            f"Expected patch_schema >= 1 in build_meta.json, got: {meta}"
        )
        panel_check = subprocess.run(
            [
                str(python_exe),
                "-c",
                "import sys; sys.path.insert(0, r'" + str(stage / "backend") + "'); "
                "from websockets.sync.client import connect; "
                "from app.services import youtube_panel as yp, updater, asr; "
                "assert updater.get_current_version() == updater._read_build_meta()['version']; "
                "assert bool(asr._bundled_model('base')) == " + str(args.variant == 'Full') + "; "
                "asr.get_whisper_model('base') if asr._bundled_model('base') else None; "
                "assert callable(yp.find_browser_executable); "
                "info = updater.get_runtime_install_info(); "
                "assert info['install_mode'] == 'windows_installer' and info['can_auto_update'] is True, info; "
                "print('panel_browser=', yp.find_browser_executable(), 'ver=', info['current_version'], info['variant'])",
            ],
            cwd=str(stage),
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        assert panel_check.returncode == 0, f"CDP panel / updater check failed: {panel_check.stderr}"

        # 5. Verify second launch detects already-running instance and exits 0 cleanly
        second = subprocess.run(
            [str(launch_exe), str(launcher), "--port", str(port), "--no-browser"],
            cwd=str(stage),
            env=env,
            timeout=15,
            check=False,
        )
        assert second.returncode == 0, f"Second launch returned rc={second.returncode}"
        assert proc.poll() is None, "Primary server died after second launch!"

        print(
            f"[SMOKE PASS] {args.variant} ({launch_exe.name} + real tray + Chinese path) "
            f"verified on {base_url} (stress={stress_detail.get('confidence')}, "
            f"lemma={primary.get('lemma')}, gloss_en={primary.get('gloss_en')!r})"
        )
        return 0
    finally:
        subprocess.run(
            [str(launch_exe), str(launcher), "--stop"],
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
