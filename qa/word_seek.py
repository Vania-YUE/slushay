"""After frontend build, run with backend/.venv/Scripts/python.exe qa/word_seek.py.
Offline Chrome regression for the actual transcript click -> media seek -> lookup path.
"""
import io
import json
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
    from fastapi import BackgroundTasks
    from app.db import init_db
    from app.routers.videos import get_video, seed_sample_video

    init_db()
    lesson = json.loads(get_video(seed_sample_video("ru")["id"], BackgroundTasks(), study=True).body)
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
            assert page.locator("button.theme-toggle").count() == int(edition == "classic")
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
                    band = page.locator(".edition-band")
                    frames = page.locator(".edition-track > div").first.locator("button")
                    assert len(set(frames.evaluate_all("els => els.map(el => getComputedStyle(el).backgroundImage)"))) == 12
                    # No hover play-triangle overlay should remain.
                    frames.first.hover()
                    assert frames.first.evaluate("el => getComputedStyle(el, '::after').content === 'none'")
                    page.mouse.move(400, 450)
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 0")

                    # Rapid sweep (< 100ms) across frames must not falsely trigger playback.
                    for idx in (0, 1, 2):
                        box = frames.nth(idx).bounding_box()
                        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                        page.wait_for_timeout(30)
                    page.mouse.move(400, 450)
                    page.wait_for_timeout(240)
                    assert page.locator(".edition-track video").count() == 0

                    # Pure mouse hover (no click) across all 12 frames (all 3 films):
                    # expands in place without clipping edges, plays muted looping video, and recovers on leave.
                    band_box = band.bounding_box()
                    for frame in frames.all():
                        width = frame.bounding_box()["width"]
                        frame.hover()
                        page.wait_for_function("""() => {
                          const players = document.querySelectorAll('.edition-track video')
                          const player = players[0]
                          return players.length === 1 && player?.muted && player.loop && player.currentTime > 0 && player.videoWidth > 0 && player.duration >= 14
                        }""")
                        expanded = frame.bounding_box()
                        assert expanded["width"] > width * 1.5
                        assert expanded["x"] >= band_box["x"] - 2
                        assert expanded["x"] + expanded["width"] <= band_box["x"] + band_box["width"] + 2
                        page.mouse.move(400, 450)
                        page.wait_for_function("document.querySelectorAll('.edition-track video').length === 0")
                        assert abs(frame.bounding_box()["width"] - width) < 1

                    # Direct frame-to-frame hover handoff switches cleanly with at most 1 video playing.
                    frames.nth(0).hover()
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 1")
                    src0 = page.locator(".edition-track video").get_attribute("src")
                    box1 = frames.nth(1).bounding_box()
                    page.mouse.move(box1["x"] + box1["width"] / 2, box1["y"] + box1["height"] / 2)
                    page.wait_for_function(
                        "prev => { const v = document.querySelector('.edition-track video'); return v && v.getAttribute('src') !== prev && v.currentTime > 0; }",
                        arg=src0,
                    )
                    assert page.locator(".edition-track video").count() == 1
                    page.mouse.move(400, 450)
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 0")

                    # Keyboard activation & Escape remain accessible.
                    frames.first.focus()
                    frames.first.press("Enter")
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 1")
                    page.keyboard.press("Escape")
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 0")
                    frames.first.evaluate("el => el.blur()")
                page.emulate_media(reduced_motion="no-preference")
                if edition == "film":
                    # Animated (non-reduced-motion) hover pauses track, plays on hover, and resumes scrolling on leave.
                    page.wait_for_function("""() => {
                      const s = getComputedStyle(document.querySelector('.edition-track > div'))
                      return s.animationName === 'feed' && s.animationPlayState === 'running'
                    }""")
                    band_box = page.locator(".edition-band").bounding_box()
                    page.mouse.move(band_box["x"] + band_box["width"] * 0.5, band_box["y"] + band_box["height"] * 0.5)
                    page.wait_for_function("getComputedStyle(document.querySelector('.edition-track > div')).animationPlayState === 'paused'")
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 1")
                    page.mouse.move(400, 450)
                    page.wait_for_function("document.querySelectorAll('.edition-track video').length === 0")
                    page.wait_for_function("getComputedStyle(document.querySelector('.edition-track > div')).animationPlayState === 'running'")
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
        cue = lesson["sentences"][1]
        sent_start = int(cue["start_ms"])
        cue_word_sources = [t.get("timing_source") for t in (cue.get("tokens") or []) if not t.get("is_punctuation")]
        words = page.locator(".study-cue").nth(1).locator(".word-token")
        for index in (2, 0, 0):
            word = words.nth(index)
            raw_start = int(word.get_attribute("data-start-ms"))
            src = cue_word_sources[index] if index < len(cue_word_sources) else ""
            lead = 80 if src == "estimated" else 140
            target = max(0, raw_start - lead)
            if raw_start >= sent_start:
                target = max(sent_start, target)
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
        # Pause -> scroll transcript away -> click Play -> transcript auto-recenters on active cue
        page.set_viewport_size({"width": 1440, "height": 480})
        play_btn = page.get_by_role("button", name="播放/暂停", exact=True)
        play_btn.click()
        page.wait_for_function("document.querySelector('video').paused")
        scrolled_away = page.evaluate("""() => {
            const list = document.querySelector('.study-transcript');
            if (!list || list.scrollHeight <= list.clientHeight + 40) return false;
            list.dispatchEvent(new WheelEvent('wheel', {deltaY: 400, bubbles: true}));
            list.scrollTop = list.scrollHeight;
            return list.scrollTop > 40;
        }""")
        assert scrolled_away, "Transcript list did not scroll away as expected"
        page.wait_for_timeout(150)
        play_btn.click()
        page.wait_for_function("!document.querySelector('video').paused")
        page.wait_for_function("""() => {
            const list = document.querySelector('.study-transcript');
            const active = document.querySelector('.study-cue[aria-current="true"]');
            if (!list || !active) return false;
            const lr = list.getBoundingClientRect();
            const ar = active.getBoundingClientRect();
            return ar.top >= lr.top - 4 && ar.bottom <= lr.bottom + 4;
        }""", timeout=3000)
        print("Play resume auto-recentered transcript OK")
        browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SLUSHAY_DB_PATH"] = str(Path(tmp) / "word-seek.db")
        check()
