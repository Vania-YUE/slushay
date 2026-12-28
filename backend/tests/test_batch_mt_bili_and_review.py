from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import translation
from app.services.media_sources.bilibili_provider import (
    BilibiliProvider,
    get_effective_bilibili_sessdata,
)


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "batch_bili_review.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    monkeypatch.delenv("SLUSHAY_BILIBILI_SESSDATA", raising=False)
    init_db(db_file)
    return db_file


def test_is_valid_translation_rejects_mymemory_garbage_and_truncation():
    # Crowdsourced MyMemory garbage must be rejected for unrelated Russian source
    assert translation.is_valid_translation(
        "Погода сегодня очень хорошая.",
        "sorry my speling in english isnt very well",
        "ru",
        "en",
    ) is False
    # Legitimate apology sentence still passes
    assert translation.is_valid_translation(
        "Извините за мою ошибку.",
        "Sorry for my mistake.",
        "ru",
        "en",
    ) is True
    # Severe truncation on a full 5+ word sentence is rejected by free-MT validator
    assert translation.is_valid_free_mt(
        "Я люблю пить горячий кофе каждое утро.",
        "Coffee",
        "ru",
        "en",
    ) is False
    # Clean full translation passes
    assert translation.is_valid_free_mt(
        "Я люблю пить кофе утром.",
        "I love drinking coffee in the morning.",
        "ru",
        "en",
    ) is True


def test_free_batch_uses_per_sentence_youdao_when_gtx_has_network_error(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """When Yandex fails and GTX hits a network error (not 429), Youdao per-sentence fallback MUST run
    for every sentence without newline-merging or dropping clauses."""
    sentences = [
        "Погода сегодня очень хорошая.",
        "Я люблю пить кофе утром.",
        "Мы изучаем русский язык каждый день.",
    ]
    ru_to_zh = {
        sentences[0]: "今天天气非常好。",
        sentences[1]: "我喜欢早上喝咖啡。",
        sentences[2]: "我们每天学习俄语。",
    }
    zh_to_en = {
        "今天天气非常好。": "The weather is very nice today.",
        "我喜欢早上喝咖啡。": "I love drinking coffee in the morning.",
        "我们每天学习俄语。": "We study Russian every day.",
    }
    youdao_queries: list[str] = []

    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)

        def json(self):
            return self._payload

    async def yandex_down(*args, **kwargs):
        raise httpx.ConnectError("yandex unreachable")

    async def fake_post(self, url, params=None, data=None, **kwargs):
        url_s = str(url)
        if "translate.googleapis.com" in url_s:
            raise httpx.ConnectError("gtx network blocked")
        if "dict.youdao.com" in url_s:
            q = str((data or {}).get("q", ""))
            le = str((data or {}).get("le", ""))
            youdao_queries.append(q)
            assert "\n" not in q, "Youdao fallback must translate each sentence independently!"
            if le == "ru":
                return FakeResp(200, {"fanyi": {"tran": ru_to_zh[q]}})
            if le == "en":
                return FakeResp(200, {"fanyi": {"tran": zh_to_en[q]}})
        raise AssertionError(f"Unexpected POST url: {url_s}")

    async def fail_get(self, url, **kwargs):
        raise AssertionError("Should not fall through to MyMemory when Youdao succeeded")

    monkeypatch.setattr(translation, "translate_free_yandex_batch", yandex_down)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "get", fail_get)

    en_out = asyncio.run(translation.translate_free_gtx_batch(sentences, "ru", "en"))
    assert en_out == [
        "The weather is very nice today.",
        "I love drinking coffee in the morning.",
        "We study Russian every day.",
    ]
    assert len(youdao_queries) == 6  # 3 independent RU->ZH + 3 independent ZH->EN


def test_mymemory_filters_crowdsourced_garbage_and_prefers_mt_match(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    async def yandex_down(*args, **kwargs):
        return []

    async def post_down(self, url, **kwargs):
        raise httpx.ConnectError("all post endpoints unavailable")

    async def fake_mymemory_get(self, url, params=None, **kwargs):
        assert "mymemory" in str(url)
        return FakeResp(
            200,
            {
                "responseData": {
                    "translatedText": "sorry my speling in english isnt very well",
                    "match": 0.42,
                },
                "matches": [
                    {
                        "translation": "sorry my speling in english isnt very well",
                        "created-by": "Anonymous",
                        "match": 0.42,
                        "quality": 30,
                    },
                    {
                        "translation": "The weather is very good today.",
                        "created-by": "MT!",
                        "match": 0.85,
                        "quality": 70,
                    },
                ],
            },
        )

    monkeypatch.setattr(translation, "translate_free_yandex_batch", yandex_down)
    monkeypatch.setattr(httpx.AsyncClient, "post", post_down)
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_mymemory_get)

    out = asyncio.run(translation.translate_free_gtx_batch(["Погода сегодня очень хорошая."], "ru", "en"))
    assert out == ["The weather is very good today."]


def test_bilibili_sessdata_settings_api_masks_and_clears(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    with TestClient(app) as client:
        # Initially unconfigured
        r0 = client.get("/api/system/bilibili-settings")
        assert r0.status_code == 200
        d0 = r0.json()
        assert d0["configured"] is False
        assert d0["masked"] == ""

        # Save with accidental SESSDATA= prefix -> stripped, masked, never echoes plaintext!
        secret = "abc123456789xyz9"
        r1 = client.put("/api/system/bilibili-settings", json={"sessdata": f"SESSDATA={secret}; Path=/"})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["configured"] is True
        assert d1["saved_in_db"] is True
        assert d1["masked"] == "****xyz9"
        assert secret not in r1.text
        assert get_effective_bilibili_sessdata() == secret

        # Provider picks up DB-saved SESSDATA
        class FakeCookieJar:
            def __init__(self):
                self.cookies = []

            def set_cookie(self, c):
                self.cookies.append(c)

        class FakeYdl:
            cookiejar = FakeCookieJar()

        ydl = FakeYdl()
        BilibiliProvider()._configure(ydl)
        assert any(c.name == "SESSDATA" and c.value == secret for c in ydl.cookiejar.cookies)

        # Clear saved SESSDATA -> falls back cleanly
        r2 = client.put("/api/system/bilibili-settings", json={"sessdata": ""})
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["configured"] is False
        assert d2["saved_in_db"] is False
        assert get_effective_bilibili_sessdata() == ""

        # Env fallback works when DB value is cleared
        monkeypatch.setenv("SLUSHAY_BILIBILI_SESSDATA", "env_secret_9876")
        r3 = client.get("/api/system/bilibili-settings")
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["configured"] is True
        assert d3["using_env_fallback"] is True
        assert d3["masked"] == "****9876"
        assert "env_secret_9876" not in r3.text


def test_corpus_review_accepts_string_ratings_and_rejects_invalid_clearly(isolated_db: Path):
    with TestClient(app) as client:
        item = client.post(
            "/api/corpus/items",
            json={"text": "кофе", "language_code": "ru", "translation_zh": "咖啡"},
        ).json()
        iid = item["id"]

        # JSON string rating "good" -> mapped to 2 (1 day)
        r_good = client.post(f"/api/corpus/review/{iid}", json={"rating": "good"})
        assert r_good.status_code == 200, r_good.text
        assert r_good.json()["interval_days"] == 1

        # Query string rating "easy" -> mapped to 3 (7 days)
        r_easy = client.post(f"/api/corpus/review/{iid}?rating=easy")
        assert r_easy.status_code == 200, r_easy.text
        assert r_easy.json()["interval_days"] == 7

        # JSON string rating "again" -> mapped to 1 (10 min)
        r_again = client.post(f"/api/corpus/review/{iid}", json={"rating": "again"})
        assert r_again.status_code == 200, r_again.text
        assert r_again.json()["interval_days"] == pytest.approx(10 / 1440)

        # Invalid string rating -> clear 422 with valid range hint
        r_bad_q = client.post(f"/api/corpus/review/{iid}?rating=unknown")
        assert r_bad_q.status_code == 422
        assert "1-3" in r_bad_q.text

        r_bad_body = client.post(f"/api/corpus/review/{iid}", json={"rating": "unknown"})
        assert r_bad_body.status_code == 422
        assert "1-3" in r_bad_body.text
