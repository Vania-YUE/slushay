"""Comprehensive regression tests for Slushay subtitle acquisition reliability upgrade (Scenarios A-E + Transcript Paste + Provider 0 Cache)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as Obj

import pytest
from fastapi.testclient import TestClient
from youtube_transcript_api._errors import IpBlocked, PoTokenRequired, RequestBlocked

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import translation as tr_svc
from app.services import youtube as yt
from app.services.captions import (
    ParsedCue,
    detect_format,
    parse_youtube_transcript,
    preview_pasted_captions,
)


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def no_panel(*args):
        raise ValueError("no panel")
    monkeypatch.setattr(yt.youtube_panel, "read_panel", no_panel)
    db_file = tmp_path / "upgrade_qa.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    return db_file


def _insert_video(yt_id: str, lang: str = "ru", title: str = "Test Video", job: str = "job_test") -> int:
    now = utc_now()
    with get_conn() as conn:
        return conn.execute(
            """
            INSERT INTO videos (youtube_id, url, title, language_code, caption_state, caption_job, pipeline_stage, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'fetching', ?, 'FETCHING_METADATA', ?, ?)
            """,
            (yt_id, f"https://www.youtube.com/watch?v={yt_id}", title, lang, job, now, now),
        ).lastrowid


class _FakeTrack:
    def __init__(self, video_id: str, lang: str, is_generated: bool, url: str, snippets=None, fetch_exc=None):
        self.video_id = video_id
        self.language_code = lang
        self.is_generated = is_generated
        self._url = url
        self._snippets = snippets or []
        self._fetch_exc = fetch_exc

    def fetch(self):
        if self._fetch_exc:
            raise self._fetch_exc
        return Obj(
            video_id=self.video_id,
            language_code=self.language_code,
            is_generated=self.is_generated,
            snippets=self._snippets,
        )


def test_scenario_a_yta_auto_succeeds_without_calling_ytdlp(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Scenario A: youtube-transcript-api discovers & fetches auto captions; yt-dlp is unavailable.
    Expected: course succeeds, basic captions saved, yt-dlp is NEVER called.
    """
    yt_id = "W-3ZOqm-Ozk"
    vid = _insert_video(yt_id, "ru", job="job_scen_a")

    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda _id: {"title": "Роман Ямпольский", "channel": "Podcast", "duration_ms": 60000})

    fake_auto = _FakeTrack(
        yt_id,
        "ru",
        True,
        f"https://www.youtube.com/api/timedtext?v={yt_id}&lang=ru&kind=asr",
        snippets=[
            Obj(start=0.5, duration=2.4, text="Всем привет, сегодня важная тема."),
            Obj(start=3.0, duration=3.0, text="Мы обсудим будущее технологий в мире."),
        ],
    )
    fake_en = _FakeTrack(yt_id, "en", True, f"https://www.youtube.com/api/timedtext?v={yt_id}&lang=en&kind=asr")

    class FakeApi:
        def __init__(self, http_client=None):
            self.http_client = http_client

        def list(self, _vid):
            return [fake_en, fake_auto]

    class FakeSession:
        duration = 60000
        actual_id = yt_id
        title = "Роман Ямпольский"
        channel = "Podcast"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url, **kwargs):
            # Simulate json3 empty -> fallback to official track.fetch() XML
            return Obj(status_code=200, ok=True, text="")

    ytdlp_called = {"count": 0}

    def ytdlp_boom(*args, **kwargs):
        ytdlp_called["count"] += 1
        raise AssertionError("yt-dlp must NOT be called when youtube-transcript-api succeeds!")

    async def fake_translate(*args, **kwargs):
        return {"translated": 0}

    monkeypatch.setattr(yt, "YouTubeTranscriptApi", FakeApi)
    monkeypatch.setattr(yt, "TimedSession", FakeSession)
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", ytdlp_boom)
    monkeypatch.setattr(tr_svc, "translate_video_sentences", fake_translate)

    yt.process({"id": vid, "youtube_id": yt_id, "language_code": "ru"}, "job_scen_a", action="full")

    assert ytdlp_called["count"] == 0
    with get_conn() as conn:
        v = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
        sents = conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index", (vid,)).fetchall()
    assert v["caption_state"] == "ready"
    assert len(sents) >= 1
    assert "Всем привет" in " ".join(s["text_ru"] for s in sents)
    diag = json.loads(v["caption_diagnostics_json"])
    stages = [e["stage"] for e in diag["events"]]
    assert "LISTING_TRACKS" in stages
    assert "SELECTING_TRACK" in stages
    assert "FETCHING_CAPTION_BODY" in stages
    assert "VALIDATING_CAPTIONS" in stages
    assert "READY" in stages
    assert "youtube-transcript-api" in diag["final_source"]


def test_scenario_b_yta_body_fails_records_reason_and_falls_back_to_ytdlp(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Scenario B: youtube-transcript-api finds track, body fetch fails -> records FETCHING_CAPTION_BODY error and falls back cleanly to yt-dlp."""
    yt_id = "ScenB123456"
    vid = _insert_video(yt_id, "es", job="job_scen_b")

    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda _id: {"title": "Podcast Español", "channel": "Canal", "duration_ms": 30000})

    fake_es = _FakeTrack(
        yt_id,
        "es-419",
        True,
        f"https://www.youtube.com/api/timedtext?v={yt_id}&lang=es-419&kind=asr",
        fetch_exc=ValueError("bad xml"),
    )

    class FakeApi:
        def __init__(self, http_client=None):
            pass

        def list(self, _vid):
            return [fake_es]

    class FakeSession:
        duration = 30000
        actual_id = yt_id
        title = "Podcast Español"
        channel = "Canal"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url, **kwargs):
            return Obj(status_code=503, ok=False, text="")

    ytdlp_calls = {"count": 0}

    def fake_ytdlp(yt_arg, lang_arg, job_id, update_cb, *, deadline=None, tracer=None, fallback_reason=""):
        ytdlp_calls["count"] += 1
        assert "ValueError" in fallback_reason
        return yt._build_bundle_from_tracks(
            yt_id=yt_arg,
            course_lang=lang_arg,
            track_lang="es",
            is_generated=True,
            extractor_level="L3_ytdlp_auto",
            raw_cues=[
                ParsedCue(0, 0, 2800, "¡Hola a todos! Hoy hablamos sobre español."),
                ParsedCue(1, 3000, 6200, "¿Cómo estás tú hoy?"),
            ],
            words=[],
            companion_asr_words=[],
            aux_zh=[],
            aux_en=[],
            title="Podcast Español",
            channel="Canal",
            duration_ms=30000,
            job_id=job_id,
            tracer=tracer,
        )

    async def fake_translate(*args, **kwargs):
        return {"translated": 0}

    monkeypatch.setattr(yt, "YouTubeTranscriptApi", FakeApi)
    monkeypatch.setattr(yt, "TimedSession", FakeSession)
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", fake_ytdlp)
    monkeypatch.setattr(tr_svc, "translate_video_sentences", fake_translate)

    yt.process({"id": vid, "youtube_id": yt_id, "language_code": "es"}, "job_scen_b", action="full")

    assert ytdlp_calls["count"] == 1
    with get_conn() as conn:
        v = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
        sents = conn.execute("SELECT * FROM sentences WHERE video_id = ?", (vid,)).fetchall()
    assert v["caption_state"] == "ready"
    assert len(sents) >= 1
    diag = json.loads(v["caption_diagnostics_json"])
    body_events = [e for e in diag["events"] if e["stage"] == "FETCHING_CAPTION_BODY"]
    assert any(e["status"] == "error" and e.get("exception_type") == "ValueError" and e.get("body_requested") is True for e in body_events)
    assert diag["final_source"].startswith("yt-dlp")


def test_scenario_c_existing_captions_preserved_on_refetch_failure_and_provider0_cache(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Scenario C + Provider 0: Existing valid captions hit local cache when force=False; on force=True failure, existing sentences/notes/bookmarks are preserved 100%."""
    client = TestClient(app)
    with get_conn() as conn:
        now = utc_now()
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, created_at, updated_at)
               VALUES ('CacheVid123', 'https://www.youtube.com/watch?v=CacheVid123', 'Cached Lesson', 'ru', 'ready', ?, ?)""",
            (now, now),
        ).lastrowid
    async def offline(*args, **kwargs):
        return {"translated": 0}

    monkeypatch.setattr(tr_svc, "translate_video_sentences", offline)
    srt = "1\n00:00:01,000 --> 00:00:04,000\nПривет, это сохранённая фраза.\n"
    r = client.post(f"/api/videos/{vid}/captions/import", json={"content": srt, "format": "srt", "track_lang": "ru"})
    assert r.status_code == 200
    before = client.get(f"/api/videos/{vid}").json()["sentences"]
    # Add bookmark & note to verify preservation
    client.patch(f"/api/sentences/{before[0]['id']}", json={"bookmarked": True, "note": "重要笔记"})

    # 1) Provider 0 cache: action="full", force=False must NOT call retrieve()!
    remote_called = {"n": 0}

    def fail_if_called(*args, **kwargs):
        remote_called["n"] += 1
        raise yt.CaptionFetchError("REQUEST_BLOCKED", "YouTube blocked")

    monkeypatch.setattr(yt, "retrieve", fail_if_called)
    with get_conn() as conn:
        conn.execute("UPDATE videos SET caption_job='job_p0', caption_state='fetching' WHERE id=?", (vid,))
    yt.process({"id": vid, "youtube_id": "CacheVid123", "language_code": "ru"}, "job_p0", action="full", force=False)
    assert remote_called["n"] == 0
    st0 = client.get(f"/api/videos/{vid}/captions/status").json()
    assert st0["state"] == "ready"
    assert st0["diagnostics"]["final_source"] == "local_cache"

    # 2) Explicit force refetch failure preserves all sentences, bookmarks & notes!
    with get_conn() as conn:
        conn.execute("UPDATE videos SET caption_job='job_force', caption_state='fetching' WHERE id=?", (vid,))
    yt.process({"id": vid, "youtube_id": "CacheVid123", "language_code": "ru"}, "job_force", action="full", force=True)
    assert remote_called["n"] == 1
    after = client.get(f"/api/videos/{vid}").json()["sentences"]
    assert len(after) == 1
    assert after[0]["text_ru"] == before[0]["text_ru"]
    assert after[0]["bookmarked"] == 1
    assert after[0]["note"] == "重要笔记"


def test_scenario_d_enhancement_translation_failure_keeps_basic_captions_ready(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Scenario D: Basic captions succeed, translation throws RuntimeError -> course stays 'ready' with all basic sentences intact!"""
    yt_id = "ScenD123456"
    vid = _insert_video(yt_id, "ru", job="job_scen_d")

    def ok_retrieve(_yt, _lang):
        return yt._build_bundle_from_tracks(
            yt_id=yt_id,
            course_lang="ru",
            track_lang="ru",
            is_generated=True,
            extractor_level="L2_auto",
            raw_cues=[
                ParsedCue(0, 0, 3000, "Сегодня мы изучаем русский язык."),
                ParsedCue(1, 3200, 6400, "Базовые субтитры должны работать всегда."),
            ],
            words=[],
            companion_asr_words=[],
            aux_zh=[],
            aux_en=[],
            title="Isolation Test",
            channel="QA",
            duration_ms=10000,
            job_id="job_scen_d",
        )

    async def boom_translate(*args, **kwargs):
        raise RuntimeError("Translation API 503 down")

    monkeypatch.setattr(yt, "retrieve", ok_retrieve)
    monkeypatch.setattr(tr_svc, "translate_video_sentences", boom_translate)

    yt.process({"id": vid, "youtube_id": yt_id, "language_code": "ru"}, "job_scen_d", action="full")

    with get_conn() as conn:
        v = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
        sents = conn.execute("SELECT * FROM sentences WHERE video_id = ?", (vid,)).fetchall()
    assert v["caption_state"] == "ready"
    assert v["pipeline_stage"] == "partial"
    assert v["caption_error_code"] == ""
    assert len(sents) == 2
    assert "翻译暂未就绪" in v["caption_message"]


def test_scenario_e_rate_limit_stops_without_second_request(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    """Scenario E: P1 finds auto track then gets 429 on body, do not retry via another tool."""
    yt_id = "W-3ZOqm-Ozk"
    vid = _insert_video(yt_id, "ru", job="job_scen_e")

    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda _id: {"title": "Масштаб катастрофы", "channel": "Ch", "duration_ms": 3280000})

    fake_auto = _FakeTrack(
        yt_id,
        "ru",
        True,
        f"https://www.youtube.com/api/timedtext?v={yt_id}&lang=ru&kind=asr",
        fetch_exc=IpBlocked(yt_id),
    )

    class FakeApi:
        def __init__(self, http_client=None):
            pass

        def list(self, _vid):
            return [fake_auto]

    class FakeSession:
        duration = 3280000
        actual_id = yt_id
        title = "Масштаб катастрофы"
        channel = "Ch"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url, **kwargs):
            return Obj(status_code=429, ok=False, text="<html><title>Sorry...</title></html>")

    def fake_ytdlp_blocked(*args, tracer=None, **kwargs):
        if tracer:
            tracer.record("LISTING_TRACKS", provider="yt-dlp", status="error", error_code="REQUEST_BLOCKED", detail="Sign in to confirm you're not a bot")
        raise yt.CaptionFetchError("REQUEST_BLOCKED", "Sign in to confirm you're not a bot")

    monkeypatch.setattr(yt, "YouTubeTranscriptApi", FakeApi)
    monkeypatch.setattr(yt, "TimedSession", FakeSession)
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", fake_ytdlp_blocked)

    yt.process({"id": vid, "youtube_id": yt_id, "language_code": "ru"}, "job_scen_e", action="full")

    with get_conn() as conn:
        v = conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()
    assert v["caption_state"] == "failed"
    assert v["pipeline_stage"] == "FAILED"
    assert v["caption_job"] == ""
    assert v["caption_error_code"] == "RATE_LIMITED"
    assert "429" in v["caption_message"]
    assert "稍后重试" in v["caption_message"]
    diag = json.loads(v["caption_diagnostics_json"])
    assert "timedtext" not in json.dumps(diag) or "http://" not in json.dumps(diag)
    assert any(e["stage"] == "FETCHING_CAPTION_BODY" and e.get("http_status") == 429 for e in diag["events"])
    assert not any(e["provider"] == "yt-dlp" for e in diag["events"])


def test_youtube_transcript_paste_parser_preview_and_import(isolated_db: Path):
    """Section 09: Direct paste YouTube transcript (separate-line, inline, HH:MM:SS, multi-line, RU/ES, out-of-order, duplicates, plain text warning)."""
    ru_transcript = """
0:00
Всем привет!

0:03
Сегодня мы поговорим о том,
что происходит в современном мире.

0:06
Сегодня мы поговорим о том,
что происходит в современном мире.

1:02:35
Это очень важная тема про ёлку и технологии.
"""
    assert detect_format(ru_transcript) == "youtube_transcript"
    cues, stats = parse_youtube_transcript(ru_transcript)
    assert len(cues) == 4
    assert cues[0].start_ms == 0
    assert cues[0].end_ms == 3000
    assert cues[0].inferred_end is True
    assert cues[3].start_ms == (1 * 3600 + 2 * 60 + 35) * 1000
    assert "ёлку" in cues[3].text
    assert stats["duplicate_count"] == 1

    # Inline + Spanish characters + out-of-order check
    es_transcript = """
00:10 ¿Cómo estás hoy, niño?
00:05 ¡Hola España y Latinoamérica!
01:25 Más información sobre tecnología.
"""
    es_preview = preview_pasted_captions(es_transcript, fmt="auto", language_code="es")
    assert es_preview["has_timestamps"] is True
    assert es_preview["out_of_order_count"] == 1
    assert es_preview["inferred_end_times"] is True
    assert any("顺序异常" in w for w in es_preview["warnings"])
    assert "¡Hola España" in es_preview["sample_cues"][0]["text"]

    # Plain text without timestamps must warn explicitly and never fabricate exact sync!
    plain_preview = preview_pasted_captions("Первая строка без времени.\nВторая строка.", fmt="auto", language_code="ru")
    assert plain_preview["detected_format"] == "plain"
    assert plain_preview["has_timestamps"] is False
    assert any("精确同步" in w or "无法精确同步" in w for w in plain_preview["warnings"])

    # End-to-end API preview + import
    client = TestClient(app)
    with get_conn() as conn:
        now = utc_now()
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, channel, language_code, created_at, updated_at)
               VALUES ('PasteTest01', 'https://www.youtube.com/watch?v=PasteTest01', 'Paste Test', 'Слушай Built-in Fixture', 'ru', ?, ?)""",
            (now, now),
        ).lastrowid

    p_res = client.post(f"/api/videos/{vid}/captions/preview", json={"content": ru_transcript, "format": "auto"})
    assert p_res.status_code == 200
    assert p_res.json()["detected_format"] == "youtube_transcript"
    assert p_res.json()["cue_count"] == 4

    i_res = client.post(
        f"/api/videos/{vid}/captions/import",
        json={"content": ru_transcript, "format": "auto", "track_lang": "ru", "semantic_segment": True},
    )
    assert i_res.status_code == 200
    body = i_res.json()
    assert body["format"] == "youtube_transcript"
    assert body["inferred_end_times"] is True
    assert body["sentences"] >= 2

    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["video"]["caption_state"] == "ready"
    assert len(detail["sentences"]) >= 2
    assert any("ёлку" in s["text_ru"] for s in detail["sentences"])


def test_po_token_and_asr_status_endpoint(isolated_db: Path):
    code, msg = yt.classify_caption_error(PoTokenRequired("W-3ZOqm-Ozk"))
    assert code == "REQUEST_BLOCKED"
    assert "粘贴 YouTube 文字记录" in msg

    client = TestClient(app)
    r = client.get("/api/system/asr-status")
    assert r.status_code == 200
    data = r.json()
    assert "installed" in data
    assert "device" in data
    assert "model_size" in data
