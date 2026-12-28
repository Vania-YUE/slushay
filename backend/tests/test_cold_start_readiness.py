from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import local_dicts, translation, youtube as yt


@pytest.fixture()
def cold_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "cold_start.db"
    dicts_dir = tmp_path / "dicts"
    missing_stress = tmp_path / "missing_ru_stress_lexicon.db"
    missing_gloss = tmp_path / "missing_ru_gloss_lexicon.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_DICTS_DIR", str(dicts_dir))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    monkeypatch.setattr(local_dicts, "get_stress_lexicon_path", lambda: missing_stress)
    monkeypatch.setattr(local_dicts, "get_gloss_db_path", lambda: missing_gloss)
    init_db(db_file)
    return tmp_path, db_file


def test_readiness_detects_missing_lexicons_and_free_translate_toggle(cold_env):
    with TestClient(app) as client:
        r = client.get("/api/system/readiness")
        assert r.status_code == 200
        data = r.json()
        assert data["ru_stress_lexicon"]["installed"] is False
        assert data["offline_dicts"]["openrussian"]["installed"] is False
        assert data["offline_dicts"]["dabruks"]["installed"] is False
        assert data["offline_dicts"]["any_zh_by_lang"]["ru"] is False
        assert data["translation"]["has_ai_provider"] is False
        assert data["translation"]["mode"] == "builtin_free"
        assert data["translation"]["builtin_free_enabled"] is True
        assert data["bilibili"]["configured"] is False
        assert data["needs_attention"] is True

        # Saving Bilibili SESSDATA updates readiness status cleanly without echoing plaintext
        r_bili = client.put("/api/system/bilibili-settings", json={"sessdata": "demo_cookie_value_9999"})
        assert r_bili.status_code == 200
        r_after = client.get("/api/system/readiness").json()
        assert r_after["bilibili"]["configured"] is True
        assert r_after["bilibili"]["masked"] == "****9999"
        assert "demo_cookie_value_9999" not in str(r_after)

        # Toggle free fallback off -> mode becomes disabled
        r_off = client.put("/api/system/readiness/free-translate", json={"enabled": False})
        assert r_off.status_code == 200
        off_data = r_off.json()
        assert off_data["translation"]["mode"] == "disabled"
        assert off_data["translation"]["builtin_free_enabled"] is False

        # Toggle back on -> mode returns to builtin_free
        r_on = client.put("/api/system/readiness/free-translate", json={"enabled": True})
        assert r_on.status_code == 200
        assert r_on.json()["translation"]["mode"] == "builtin_free"


def test_youtube_oembed_autofill_and_srt_duration_backfill(cold_env, monkeypatch: pytest.MonkeyPatch):
    from app.routers import videos as videos_router

    monkeypatch.setattr(
        yt,
        "fetch_youtube_metadata",
        lambda yt_id: {
            "title": "Интервью в Москве",
            "channel": "Moscow Talks",
            "duration_ms": 0,
            "thumbnail_url": f"https://i.ytimg.com/vi/{yt_id}/hqdefault.jpg",
        },
    )
    # Prevent background caption fetch from doing network during create_video / import_captions
    monkeypatch.setattr(videos_router, "enqueue", lambda *a, **kw: None)
    monkeypatch.setattr(yt, "enqueue", lambda *a, **kw: None)

    with TestClient(app) as client:
        meta_res = client.get("/api/videos/resolve-meta", params={"url": "https://www.youtube.com/watch?v=ColdTest123"})
        assert meta_res.status_code == 200
        meta = meta_res.json()
        assert meta["title"] == "Интервью в Москве"
        assert meta["channel"] == "Moscow Talks"
        assert "ColdTest123" in meta["thumbnail_url"]

        create_res = client.post(
            "/api/videos",
            json={"url": "https://www.youtube.com/watch?v=ColdTest123", "language_code": "auto"},
        )
        assert create_res.status_code == 200
        vid = create_res.json()
        assert vid["title"] == "Интервью в Москве"
        assert vid["channel"] == "Moscow Talks"
        assert vid["duration_ms"] == 0
        assert "ColdTest123" in vid["thumbnail_url"]

        # Import SRT with duration_ms still 0 -> must backfill duration_ms from last subtitle end_ms
        srt_text = (
            "1\n00:00:01,000 --> 00:00:04,200\nПривет, как дела?\n\n"
            "2\n00:00:05,000 --> 00:01:23,500\nСегодня отличная погода.\n"
        )
        imp = client.post(
            f"/api/videos/{vid['id']}/captions/import",
            json={"content": srt_text, "format": "srt", "track_lang": "ru", "replace_existing": True},
        )
        assert imp.status_code == 200
        imp_data = imp.json()
        assert imp_data["sentences"] == 2
        assert imp_data["duration_ms"] == 83500

        got = client.get(f"/api/videos/{vid['id']}").json()
        assert got["video"]["duration_ms"] == 83500
        assert got["video"]["language_code"] == "ru"


def test_zero_key_word_lookup_fallback_hints_and_no_poisoned_cache(cold_env, monkeypatch: pytest.MonkeyPatch):
    # 1) When free fallback is disabled and no offline dict is installed -> returns free_disabled hint
    translation.set_builtin_free_translate_enabled(False)
    res_disabled = asyncio.run(
        translation.translate_text(
            text="неизвестноеслово",
            source_lang="ru",
            translation_type="word",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert res_disabled["zh"] == ""
    assert res_disabled["fallback_status"] == "free_disabled"
    assert res_disabled["offline_zh_dict_installed"] is False

    # 2) Enable free fallback, simulate network failure -> returns web_failed and does NOT cache empty zh
    translation.set_builtin_free_translate_enabled(True)

    async def fail_web(*args, **kwargs):
        return None

    monkeypatch.setattr(translation, "_translate_dictionary_web", fail_web)
    res_failed = asyncio.run(
        translation.translate_text(
            text="неизвестноеслово",
            source_lang="ru",
            translation_type="word",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert res_failed["zh"] == ""
    assert res_failed["fallback_status"] == "web_failed"
    assert res_failed["offline_zh_dict_installed"] is False

    # 3) Network recovers -> MUST NOT be stuck on a poisoned empty cache entry
    async def ok_web(*args, **kwargs):
        return {"zh": "未知词", "en": "unknown word", "senses": []}

    monkeypatch.setattr(translation, "_translate_dictionary_web", ok_web)
    res_ok = asyncio.run(
        translation.translate_text(
            text="неизвестноеслово",
            source_lang="ru",
            translation_type="word",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert res_ok["zh"] == "未知词"
    assert res_ok["source"] == "builtin_web_translate"
    assert res_ok["fallback_status"] == "ok"


def test_batch_translation_respects_free_toggle_and_reports_network_unavailable(cold_env, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, created_at, updated_at)
               VALUES ('abc12345678', 'https://www.youtube.com/watch?v=abc12345678', 'Cold Start', 'ru', ?, ?)""",
            (now, now),
        ).lastrowid
        conn.execute(
            """INSERT INTO sentences (video_id, seq_index, start_ms, end_ms, text_ru, original_text_ru, original_start_ms, original_end_ms)
               VALUES (?, 0, 0, 3000, 'Доброе утро, друзья.', 'Доброе утро, друзья.', 0, 3000)""",
            (vid,),
        )

    # Disabled free fallback -> engine == 'disabled'
    translation.set_builtin_free_translate_enabled(False)
    r_dis = asyncio.run(translation.translate_video_sentences(video_id=vid))
    assert r_dis["translated"] == 0
    assert r_dis["engine"] == "disabled"

    # Enabled free fallback, network down -> explicit fallback error message
    translation.set_builtin_free_translate_enabled(True)

    async def fail_gtx(*args, **kwargs):
        raise translation.TranslationError("网络不可用")

    monkeypatch.setattr(translation, "translate_free_gtx_batch", fail_gtx)
    r_fail = asyncio.run(translation.translate_video_sentences(video_id=vid))
    assert r_fail["translated"] == 0
    assert "请配置翻译模型，或导入中英文字幕" in r_fail["partial_error"]
