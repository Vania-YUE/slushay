"""Regressions for fresh links and incremental translation without external calls."""
import asyncio
from types import SimpleNamespace as Obj

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import translation, youtube as yt
from app.services.captions import ParsedCue


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    path = tmp_path / "fresh.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)
    with get_conn() as conn:
        return conn.execute(
            """INSERT INTO videos(youtube_id,url,title,language_code,created_at,updated_at)
               VALUES('fresh123456','https://youtu.be/fresh123456','Lesson','ru',?,?)""",
            (utc_now(), utc_now()),
        ).lastrowid


@pytest.mark.parametrize(("fmt", "content"), [
    ("srt", "1\n00:00:00,000 --> 00:00:03,000\nДобрый день!\n"),
    ("vtt", "WEBVTT\n\n00:00:00.000 --> 00:00:03.000\nДобрый день!\n"),
])
def test_file_auto_fills_both_and_preserves_auxiliary(lesson, monkeypatch, fmt, content):
    calls = []

    async def batch(texts, lang, target):
        calls.append(target)
        return ["你好！" if target == "zh-CN" else "Good afternoon!" for _ in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", batch)
    monkeypatch.setattr(translation, "get_active_provider", lambda *_: pytest.fail("automatic paid provider"))
    client = TestClient(app)
    url = f"/api/videos/{lesson}"
    for language in ("source", "en"):
        payload = {"content": content.replace("Добрый день!", "Custom greeting!") if language == "en" else content,
                   "track_lang": language, "format": fmt}
        client.post(url + "/captions/import", json=payload).raise_for_status()
        status = client.get(url + "/captions/status").json()
        assert status["state"] == "ready" and status["translated_count"] == 1
        row = client.get(url).json()["sentences"][0]
        assert row["text_zh"] == "你好！"
        assert row["text_en"] == ("Good afternoon!" if language == "source" else "Custom greeting!")
    assert sorted(calls) == ["en", "zh-CN"]


def test_bad_manual_can_yield_to_valid_regional_auto(monkeypatch):
    def missing(*args):
        raise ValueError("no panel")

    tracks = [Obj(language_code="ru-RU", is_generated=True), Obj(language_code="ru", is_generated=False)]
    calls = []

    def fetch(session, track, video_id, **kwargs):
        calls.append(track.language_code)
        if not track.is_generated:
            raise yt.InvalidTrack("broken timestamps")
        return [ParsedCue(0, 0, 2000, "Здравствуйте, друзья!")], [], "json3"

    monkeypatch.setattr(yt.youtube_panel, "read_panel", missing)
    monkeypatch.setattr(yt, "YouTubeTranscriptApi", lambda **_: Obj(list=lambda _: tracks))
    monkeypatch.setattr(yt, "_fetch_yta_track", fetch)
    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda _: {"title": "Тест", "channel": "Test"})
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", lambda *a, **kw: pytest.fail("unexpected third provider"))
    bundle = yt.retrieve("fresh123456", "ru")
    assert calls == ["ru", "ru-RU"]
    assert bundle.language_code == "ru-RU" and bundle.is_generated


def test_stale_or_repeated_translation_job_not_duplicated(lesson):
    with get_conn() as conn:
        conn.execute("UPDATE videos SET caption_job='active', pipeline_stage='TRANSLATING',caption_state='ready' WHERE id=?", (lesson,))
        row = conn.execute("SELECT * FROM videos WHERE id=?", (lesson,)).fetchone()
        yt.enqueue(conn, Obj(add_task=lambda *args: pytest.fail("duplicate job")), row, action="auto_repair")
        assert conn.execute("SELECT caption_job FROM videos WHERE id=?", (lesson,)).fetchone()[0] == "active"

def test_real_rate_limit_distinct_from_generic_block():
    assert yt.classify_caption_error(yt.RequestBlocked("fresh123456"))[0] == "REQUEST_BLOCKED"
    assert yt.classify_caption_error(yt.IpBlocked("fresh123456"))[0] == "RATE_LIMITED"


def test_panel_multi_track_disambiguation():
    manual, auto = ["ru", False, False], ["ru-RU", True, False]
    choose = yt.youtube_panel.identify_panel_track
    assert choose([manual, auto], "Русский", "ru") == [manual]
    assert choose([auto, manual], "Русский (автоматические субтитры)", "ru") == [auto]
    with pytest.raises(ValueError):
        choose([manual], "English", "ru")


def test_partial_batch_and_progress(lesson, monkeypatch):
    with get_conn() as conn:
        conn.execute("UPDATE videos SET caption_state='ready', pipeline_stage='TRANSLATING' WHERE id=?", (lesson,))
        for i in range(23):
            conn.execute("""INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,
                            original_start_ms,original_end_ms,text_zh) VALUES (?,?,?,?,?,?,?,?,?)""",
                         (lesson, i, i*1000, i*1000+900, f"Вопрос {i}", f"Вопрос {i}", i*1000, i*1000+900,
                          "手动保留" if i == 0 else ""))

    batches = []
    async def partial(texts, source, target):
        batches.append((target, len(texts)))
        if target == "en" and texts[0] == "Вопрос 0":
            raise TimeoutError()
        return [t if t == "Вопрос 8" and target == "en"
                else ("问题" if target == "zh-CN" else "Question ") + t.split()[1] for t in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", partial)
    result = asyncio.run(translation.translate_video_sentences(video_id=lesson, builtin_only=True))
    assert result["partial_error"] and result["translated"] == 18
    # 4/16/3 targets plus adjacent read-only lines at each batch boundary.
    assert [n for lang, n in batches if lang == "en"] == [5,18,4]
    progress = TestClient(app).get(f"/api/videos/{lesson}/captions/status").json()
    assert progress["translated_count"] == 18
    rows = sorted(progress["translations"], key=lambda r:r["id"])
    assert len(rows) == 23 and rows[0]["text_zh"] == "手动保留"
    assert not rows[8]["text_en"] and rows[8]["text_zh"] == "问题8"
    assert rows[-1]["text_en"] == "Question 22"
    assert "tokens" not in rows[0]


def test_interrupted_background_translation_can_be_resumed(lesson):
    with get_conn() as conn:
        conn.execute("""UPDATE videos SET caption_state='ready', caption_job='old', pipeline_stage='TRANSLATING',
                        caption_heartbeat_at='2020-01-01T00:00:00+00:00' WHERE id=?""", (lesson,))
        assert yt.recover_stale_job(conn, lesson) == 1
        assert tuple(conn.execute("SELECT caption_state, pipeline_stage, caption_job FROM videos WHERE id=?", (lesson,)).fetchone()) == ("ready", "partial", "")


def test_foreign_script_echo_not_counted_as_a_translation():
    for target in ("zh-CN", "en"):
        assert not translation.is_valid_translation("เฮ", "เฮ", "ru", target)
    assert translation.is_valid_translation("Hi, friends.", "Hi, friends.", "ru", "en")


def test_translation_repair_keeps_source(lesson, monkeypatch):
    async def batch(texts, lang, target):
        return ["你好" if target == "zh-CN" else "Hello" for _ in texts]
    monkeypatch.setattr(translation, "translate_free_gtx_batch", batch)
    with get_conn() as conn:
        conn.execute("UPDATE videos SET caption_diagnostics_json=? WHERE id=?",
                     ('{"final_source":"youtube_panel (ru)"}', lesson))
        conn.execute("""INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,
                        original_start_ms,original_end_ms) VALUES (?,0,0,1000,'Привет','Привет',0,1000)""", (lesson,))
    client = TestClient(app)
    client.post(f"/api/videos/{lesson}/pipeline/run", json={"action":"retranslate","force":False}).raise_for_status()
    status = client.get(f"/api/videos/{lesson}/captions/status").json()
    assert status["translated_count"] == 1
    assert status["diagnostics"]["final_source"] == "youtube_panel (ru)"
