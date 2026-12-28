"""After frontend build, run with backend/.venv/Scripts/python.exe qa/word_seek.py.
Offline Chrome regression for the actual transcript click -> media seek -> lookup path.
"""
import io
import os
import sys
import tempfile
import wave
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def check():
    from app.db import init_db
    from app.routers.videos import get_video, seed_sample_video

    init_db()
    lesson = get_video(seed_sample_video("ru")["id"], study=True)
    audio = io.BytesIO()
    with wave.open(audio, "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", ""))
        stream.writeframes(bytes(16000 * 60))

    def serve(route):
        url = urlsplit(route.request.url)
        if url.hostname != "127.0.0.1":
            return route.fulfill(content_type="application/javascript", body="")
        if url.path.startswith("/api/"):
            fixtures = {
                "/api/auth/me": {"id": 1, "username": "admin", "role": "admin"},
                "/api/system/readiness": {
                    "ru_stress_lexicon": {"installed": True},
                    "offline_dicts": {"dabruks": {"installed": True}, "openrussian": {"installed": True}},
                    "translation": {"has_ai_provider": True},
                    "bilibili": {"configured": False},
                },
                "/api/videos": [lesson["video"]],
                f"/api/videos/{lesson['video']['id']}": lesson,
                "/api/nlp/analyze": {"candidates": [], "dictionaries": [], "paradigm": []},
                "/api/translate": {"zh": "测试", "en": "test"},
            }
            return route.fulfill(json=fixtures.get(url.path, []))
        return route.fulfill(path=ROOT / "frontend/dist" / (url.path.lstrip("/") or "index.html"))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--mute-audio"])
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.goto(f"http://127.0.0.1:18768/#study/{lesson['video']['id']}")
        appearance = page.get_by_role("button", name="外观与封面")
        for edition in ("print", "film", "classic"):
            appearance.click()
            page.get_by_label("界面主题").select_option(edition)
            page.keyboard.press("Escape")
            assert page.locator(".rail").count() == 0
            assert page.locator("button.theme-toggle").count() == int(edition != "film")
            assert page.locator(".edition-band").count() == int(edition != "classic")
            if edition != "classic":
                page.locator(".edition-logo").hover()
                page.mouse.move(500, 500)
                logo = page.locator(".edition-logo")
                animations = "el => el.getAnimations({subtree:true}).length"
                assert logo.evaluate(animations) >= 1
                if edition == "print":
                    poster = page.get_by_role("button", name="切换构成主义海报构图")
                    assert poster.locator(".paper-letters img").evaluate_all(
                        "els => els.length === 6 && els.every(el => el.naturalWidth > 0)")
                    poster.click()
                    assert poster.get_attribute("aria-pressed") == "true"
                    poster.press("Enter")
                    assert poster.get_attribute("aria-pressed") == "false"
                else:
                    assert page.locator(".study-cue").first.evaluate("el => getComputedStyle(el).borderTopWidth === '0px'")
                    assert page.evaluate("getComputedStyle(document.body, '::after').animationName === 'exposure'")
                page.emulate_media(reduced_motion="reduce")
                assert page.evaluate("getComputedStyle(document.body, '::after').display === 'none'")
                page.wait_for_function("!document.querySelector('.edition-logo').getAnimations({subtree:true}).length")
                assert not page.locator(".edition-band").evaluate(animations)
                media = page.get_by_role("region", name="精听播放器").bounding_box()
                reader = page.get_by_role("region", name="字幕阅读区").bounding_box()
                assert (media["x"] > reader["x"]) == (edition == "print")
                handle = page.get_by_title("拖动调整左右分栏比例")
                handle.hover()
                page.mouse.down()
                page.mouse.move(900 if edition == "print" else 600, 450)
                page.mouse.up()
                page.wait_for_function("width => Math.abs(document.querySelector('.study-media').clientWidth - width) < 4",
                                       arg=540 if edition == "print" else 600)
                if edition == "film":
                    frames = page.locator(".edition-track > div").first.locator("button")
                    assert len(set(frames.evaluate_all("els => els.map(el => getComputedStyle(el).backgroundImage)"))) == 12
                    for frame in frames.all():
                        width = frame.bounding_box()["width"]
                        frame.click()
                        page.wait_for_function("""() => {
                          const player = document.querySelector('.edition-track video')
                          return player?.muted && player.currentTime > 0 && player.videoWidth > 0 && player.duration >= 14
                        }""")
                        assert frame.bounding_box()["width"] > width * 1.5
                        page.mouse.move(400, 450)
                        assert frame.bounding_box()["width"] == width
                        assert page.locator(".edition-track video").count() == 0
                page.emulate_media(reduced_motion="no-preference")
        for width, height in [(1920,1080), (1440,900), (1366,768), (1024,768), (390,844), (360,740)]:
            page.set_viewport_size({"width": width, "height": height})
            bar = page.get_by_role("navigation", name="移动端精听控制")
            page.get_by_role("button", name="智能断句预览", exact=True).wait_for()
            assert bar.is_visible() == (width < 600)
            play = page.get_by_role("button", name="播放/暂停", exact=True)
            assert play.count() == 1
            if width < 600:
                tools = page.get_by_role("group", name="字幕工具")
                page.wait_for_function("tools => tools.offsetHeight < 60", arg=tools.element_handle())
                transcript = page.locator(".study-transcript").bounding_box()
                assert transcript["height"] >= height * .42, transcript
                assert transcript["y"] + transcript["height"] <= bar.bounding_box()["y"] + 1
                bar.get_by_role("button", name="下一句").wait_for()
                bar.get_by_role("button", name="练习与播放设置").click()
                page.get_by_role("button", name="快进 5 秒").wait_for()
                page.keyboard.press("Escape")
                page.get_by_role("button", name="句子笔记").first.click()
                sheet = page.get_by_role("dialog", name="句子笔记")
                save = sheet.get_by_role("button", name="保存笔记").bounding_box()
                assert save["y"] + save["height"] <= height
                sheet.get_by_role("button", name="取消").click()
            print("layout OK", width, height)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.locator("#study-file").set_input_files({
            "name": "silent.wav", "mimeType": "audio/wav", "buffer": audio.getvalue()
        })
        page.wait_for_function("document.querySelector('video')?.readyState >= 2")
        media = page.locator("video")
        media.evaluate("""v => {v.currentTime = 25; v.play()}""")
        page.wait_for_function("document.querySelector('video').currentTime > 25.05")
        words = page.locator(".study-cue").nth(1).locator(".word-token")
        for index in (2, 0, 0):
            word = words.nth(index)
            target = max(0, int(word.get_attribute("data-start-ms")) - 140)
            media.evaluate("""v => {window.seekEvent = null;
                v.addEventListener('seeking', () => window.seekEvent = v.currentTime * 1000, {once:true})}""")
            word.click()
            page.wait_for_timeout(320)
            seek, paused = media.evaluate("v => [window.seekEvent, v.paused]")
            print(f"word {index}, expected {target}ms, observed {seek}ms, paused={paused}")
            assert seek is not None and abs(seek-target) < 120 and not paused
            page.locator(".word-drill-bar").first.wait_for()
            page.get_by_role("button", name="关闭词卡", exact=True).first.wait_for()
        close = page.get_by_role("button", name="关闭词卡", exact=True).first
        close.click()
        media.evaluate("""v => {window.didSeek = false;
            v.addEventListener('seeking', () => window.didSeek = true, {once:true})}""")
        words.evaluate_all("""tokens => {
            const range = document.createRange();
            range.setStartBefore(tokens[0]);
            range.setEndAfter(tokens[2]);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            tokens[2].dispatchEvent(new MouseEvent('mouseup', {bubbles:true}));
        }""")
        close.wait_for()
        page.wait_for_function("document.querySelector('video').paused")
        assert not page.evaluate("window.didSeek")
        close.click()
        page.wait_for_function("!document.querySelector('video').paused")
        print("Phrase selection paused without seeking and resumed on close")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SLUSHAY_DB_PATH"] = str(Path(tmp) / "word-seek.db")
        check()
