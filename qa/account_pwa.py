"""Run after vite build. Real Chrome + isolated multi-user server, no external data."""
import os
import secrets
import socket
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = secrets.token_urlsafe(18)
INVITE = secrets.token_urlsafe(16)
SIZES = [(390, 844), (1024, 768), (1366, 768), (1440, 900), (1920, 1080)]


def audit(p, name):
    for width, height in SIZES:
        p.set_viewport_size({"width": width, "height": height})
        assert p.evaluate("""() => [document.documentElement, ...document.querySelectorAll(
            '.access-box, .account, .studio-tabs, .quota-item')].every(el => el.scrollWidth <= el.clientWidth + 1)"""), (name, width)
        if os.getenv("SLUSHAY_QA_SCREENSHOTS") and width in (390, 1440):
            p.screenshot(animations="disabled", path=str(Path(os.environ["SLUSHAY_QA_SCREENSHOTS"]) / f"{name}-{width}.png"))
    print(name, "5 widths OK")


def check(base, profile, db, stop, start):
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(profile, channel="chrome", headless=True)
        p = ctx.new_page()
        p.set_default_timeout(8000)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto(base)
        p.locator(".access-box").wait_for()
        audit(p, "login")
        p.wait_for_function("navigator.serviceWorker.controller !== null")
        cdp = ctx.new_cdp_session(p)
        assert not cdp.send("Page.getAppManifest")["errors"]
        problems = cdp.send("Page.getInstallabilityErrors")["installabilityErrors"]
        assert not problems, problems

        def fill(username):
            p.locator('[name="username"]').fill(username)
            p.locator('[name="password"]').fill(PASSWORD)

        def submit():
            p.locator(".access-submit").click()

        def settings():
            p.locator('button[aria-label="设置"]:visible').first.click()
            p.get_by_text("AI 精翻", exact=True).wait_for()

        p.get_by_role("button", name="注册", exact=True).click()
        audit(p, "register")
        fill("listener")
        p.locator('[name="invite"]').fill("incorrect")
        submit()
        p.get_by_text("邀请码无效").wait_for()
        p.locator('[name="invite"]').fill(INVITE)
        submit()
        p.locator(".shelf").wait_for()
        p.reload()
        p.locator(".shelf").wait_for()
        settings()
        assert p.get_by_text("listener", exact=True).is_visible()
        assert p.locator(".account").get_by_text("50,000", exact=True).is_visible()
        assert p.get_by_text("30 分", exact=True).is_visible()
        assert not p.get_by_role("button", name="字幕代理与逐词").count()
        # Charge only the temporary test account. Check reserved units and a non-round duration.
        with closing(sqlite3.connect(db)) as conn:
            conn.executemany("""INSERT INTO user_quotas(user_id, usage_date, service, used, reserved)
                SELECT id, date('now','+8 hours'), ?, ?, ? FROM users WHERE username='listener'""",
                [("translation", 12000, 250), ("asr", 61, 0)])
            conn.commit()
        p.get_by_role("button", name="刷新额度").click()
        p.get_by_text("37,750", exact=True).wait_for()
        assert p.get_by_text("28 分 59 秒", exact=True).is_visible()
        assert p.get_by_role("progressbar", name="AI 精翻剩余额度").get_attribute("value") == "37750"
        audit(p, "quota")
        p.set_viewport_size({"width": 390, "height": 844})
        with p.expect_response("**/api/quota/me") as result:
            p.get_by_role("button", name="刷新额度").click()
        assert result.value.status == 200
        p.get_by_role("button", name="关闭", exact=True).click()
        p.get_by_role("button", name="切换深浅色主题").click()
        p.wait_for_function("!document.documentElement.classList.contains('dark')")
        settings()
        p.get_by_text("退出登录").click()
        p.locator(".access-box").wait_for()
        assert p.evaluate("sessionStorage.getItem('slushay.access')") is None
        fill("admin")
        p.locator('[name="password"]').fill("invalid-password")
        submit()
        p.get_by_text("用户名或密码错误").wait_for()
        fill("admin")
        submit()
        p.locator(".shelf").wait_for()
        p.wait_for_function("document.documentElement.classList.contains('dark')")
        settings()
        assert p.get_by_role("button", name="字幕代理与逐词").is_visible()
        assert p.locator(".account").get_by_text("50,000", exact=True).is_visible()
        audit(p, "admin")
        paths = p.evaluate("""async () => (await Promise.all((await caches.keys()).map(async k =>
            (await (await caches.open(k)).keys()).map(r=>new URL(r.url).pathname)))).flat()""")
        assert "/" in paths and not any(path.startswith("/api") for path in paths), paths
        fonts = {f"/assets/{f.name}" for f in (ROOT / "frontend/dist/assets").glob("*.woff2")}
        assert fonts and fonts.issubset(paths), "Font files missing from offline shell"
        reconnect = p.get_by_role("button", name="重新连接")

        # Chromium can report navigator.onLine=true after a service worker reload
        # even while Playwright is blocking requests. Drive both states explicitly.
        def network_state(offline):
            cdp.send("Network.overrideNetworkState", {
                "offline": offline, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1,
            })
            p.wait_for_function("offline => navigator.onLine !== offline", arg=offline)

        def open_offline():
            stop()
            ctx.set_offline(True)
            with p.expect_event("requestfailed", predicate=lambda r: r.url == base + "api/auth/me", timeout=15000):
                response = p.reload()
            assert response and response.from_service_worker, "Navigation must use the cached app shell"
            network_state(True)
            reconnect.wait_for(timeout=15000)
            assert not p.locator(".shelf,.account").count()

        # Online event with a healthy backend must restore the session without a click.
        open_offline()
        start()
        with p.expect_response("**/api/auth/me") as online:
            ctx.set_offline(False)
            network_state(False)
        assert online.value.ok
        reconnect.wait_for(state="hidden")
        p.locator(".shelf").wait_for()

        # If the network returns before the backend, wait for the failed automatic
        # request before exercising the manual retry. An old button can still be visible.
        open_offline()
        with p.expect_event("requestfailed", predicate=lambda r: r.url == base + "api/auth/me", timeout=15000):
            ctx.set_offline(False)
            network_state(False)
        reconnect.wait_for(timeout=15000)
        start()
        with p.expect_response("**/api/auth/me") as retry:
            reconnect.click()
        assert retry.value.ok
        p.locator(".shelf").wait_for()
        p.evaluate("sessionStorage.setItem('slushay.access','expired')")
        p.reload()
        p.locator(".access-box").wait_for()
        assert p.evaluate("sessionStorage.getItem('slushay.access')") is None
        assert not errors, errors
        print("Auth, account isolation, installation checks, automatic and manual reconnect, cache scope and 401 OK")
        ctx.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="slushay-account-") as tmp:
        env = {**os.environ, "SLUSHAY_DB_PATH": str(Path(tmp) / "test.db"),
               "SLUSHAY_AUTH_MODE": "multi", "SLUSHAY_ADMIN_PASSWORD": PASSWORD,
               "SLUSHAY_REGISTRATION": "invite", "SLUSHAY_INVITE_CODE": INVITE,
               "SLUSHAY_JWT_SECRET": secrets.token_urlsafe(40),
               "SLUSHAY_AI_API_KEY": "", "SLUSHAY_ASR_API_KEY": "",
               "SLUSHAY_AI_DAILY_TOKENS": "50000", "SLUSHAY_ASR_DAILY_SECONDS": "1800"}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}/"
        proc = None

        def stop_server():
            if proc is not None and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)

        def start_server():
            global proc
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                     "--port", str(port), "--log-level", "error"], cwd=ROOT / "backend", env=env)
            for _ in range(80):
                if proc.poll() is not None:
                    raise RuntimeError("Test server exited")
                try:
                    with urlopen(base + "api/health", timeout=0.3):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("Test server unavailable")

        try:
            start_server()
            check(base, str(Path(tmp) / "profile"), env["SLUSHAY_DB_PATH"], stop_server, start_server)
        finally:
            stop_server()
