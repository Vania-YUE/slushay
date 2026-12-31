"""Offline Chrome regression for the built home posters and film perforations."""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


def serve(route):
    url = urlsplit(route.request.url)
    if url.hostname != "127.0.0.1":
        return route.abort()
    if url.path.startswith("/api/"):
        fixtures = {
            "/api/auth/me": {"id": 1, "username": "demo", "role": "admin"},
            "/api/system/readiness": {
                "ru_stress_lexicon": {"installed": True},
                "offline_dicts": {"dabruks": {"installed": True}, "openrussian": {"installed": True}},
                "translation": {"has_ai_provider": True},
                "bilibili": {"configured": False},
            },
        }
        return route.fulfill(json=fixtures.get(url.path, []))
    return route.fulfill(path=DIST / (url.path.lstrip("/") or "index.html"))


def check():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(service_workers="block")
        page.route("**/*", serve)
        page.clock.install()
        page.add_init_script("""Object.assign(localStorage, {
            studio_edition: 'print', slushay_welcome_notice_dismissed_v1: '1',
            slushay_onboarding_tour_v1: 'done', slushay_home_tab: 'shelf'
        })""")
        page.goto("http://127.0.0.1:18768/")
        poster = page.locator(".poster-rotation button")
        for title in ("红楔飞行", "冰场接力", "航空编队"):
            expect(poster).to_have_accessible_name("播放构成主义海报动效：" + title)
            page.clock.fast_forward(15_000)
            poster.click()
            stage = page.locator(".poster-sheet:is([data-layer=first],[data-layer=incoming]) .poster-stage")
            expect(stage).to_have_attribute("data-play", "true")
            page.clock.fast_forward(15_000)
        expect(poster).to_have_accessible_name("播放构成主义海报动效：红楔飞行")
        page.get_by_role("button", name="外观与封面").click()
        page.get_by_label("界面主题").select_option("film")
        page.keyboard.press("Escape")
        expect(poster).to_have_count(0)
        strip = page.locator(".edition-track > div").first
        expect(strip).to_be_visible()
        assert strip.evaluate("""row => ['::before', '::after'].every(edge => {
            const style = getComputedStyle(row, edge);
            const pitch = parseFloat(style.backgroundSize);
            return style.backgroundImage !== 'none' && parseFloat(style.height) > 0 &&
                Math.abs(pitch * row.children.length * 4 - 100) < 0.01;
        })""")
        browser.close()


if __name__ == "__main__":
    check()
