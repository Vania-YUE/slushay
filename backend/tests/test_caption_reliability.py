from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import youtube as yt
from app.services.captions import ParsedCue, TimedWord


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "reliability.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    return db_file


def test_timeout_transitions_to_failed_never_stuck_at_15(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, caption_job, pipeline_stage, pipeline_progress, created_at, updated_at)
               VALUES ('abc12345678', 'https://www.youtube.com/watch?v=abc12345678', 'Timeout Test', 'ru', 'fetching', 'job1', 'fetching_captions', 15, ?, ?)""",
            (now, now),
        ).lastrowid

    def boom(*args, **kwargs):
        raise yt.CaptionTimeout("字幕获取超出时间预算")

    monkeypatch.setattr(yt, "retrieve", boom)
    yt.process({"id": vid, "youtube_id": "abc12345678", "language_code": "ru"}, "job1", action="full")

    with get_conn() as conn:
        row = conn.execute("SELECT caption_state, pipeline_stage, caption_job, caption_error_code, caption_diagnostics_json FROM videos WHERE id=?", (vid,)).fetchone()
    assert row["caption_state"] == "failed"
    assert row["pipeline_stage"] == "FAILED"
    assert row["caption_job"] == ""
    assert row["caption_error_code"] == "NETWORK_TIMEOUT"
    assert "NETWORK_TIMEOUT" in row["caption_diagnostics_json"]


def test_cancel_endpoint_transitions_to_cancelled(isolated_db: Path):
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, caption_job, pipeline_stage, pipeline_progress, created_at, updated_at)
               VALUES ('abc12345679', 'https://www.youtube.com/watch?v=abc12345679', 'Cancel Test', 'ru', 'fetching', 'job_cancel_1', 'FETCHING_TRACKS', 18, ?, ?)""",
            (now, now),
        ).lastrowid

    client = TestClient(app)
    resp = client.post(f"/api/videos/{vid}/captions/cancel")
    assert resp.status_code == 200
    assert resp.json()["cancelled"] is True
    assert yt.is_cancelled("job_cancel_1") is True

    st = client.get(f"/api/videos/{vid}/captions/status").json()
    assert st["state"] == "cancelled"
    assert st["error_code"] == "TASK_INTERRUPTED"


def test_stale_heartbeat_auto_recovered_on_status_poll(isolated_db: Path):
    old_ts = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, caption_job, pipeline_stage, pipeline_progress, caption_heartbeat_at, created_at, updated_at)
               VALUES ('abc12345680', 'https://www.youtube.com/watch?v=abc12345680', 'Stale Test', 'ru', 'fetching', 'zombie_job', 'FETCHING_TRACKS', 15, ?, ?, ?)""",
            (old_ts, old_ts, old_ts),
        ).lastrowid

    client = TestClient(app)
    st = client.get(f"/api/videos/{vid}/captions/status").json()
    assert st["state"] == "failed"
    assert st["error_code"] == "TASK_INTERRUPTED"


def test_json3_word_mismatch_does_not_crash_youtube_import():
    # Reproduces 0KAuCejXqE0 bug: extra word in JSON3 stream vs cleaned cue text
    cues = [
        ParsedCue(0, 0, 3000, "Привет мир!"),
        ParsedCue(1, 3100, 6200, "Сегодня отличная погода."),
    ]
    words = [
        TimedWord("Привет", 0, 900, "caption", 0.9),
        TimedWord("[музыка]", 950, 1200, "caption", 0.9),  # stray token removed from cue text
        TimedWord("мир", 1300, 2900, "caption", 0.9),
        TimedWord("Сегодня", 3100, 4000, "caption", 0.9),
        TimedWord("отличная", 4100, 5000, "caption", 0.9),
        TimedWord("погода", 5100, 6100, "caption", 0.9),
    ]
    bundle = yt._build_bundle_from_tracks(
        yt_id="0KAuCejXqE0",
        course_lang="ru",
        track_lang="ru",
        is_generated=True,
        extractor_level="L2_auto",
        raw_cues=cues,
        words=words,
        companion_asr_words=[],
        aux_zh=[],
        aux_en=[],
        title="Test",
        channel="Ch",
        duration_ms=7000,
        job_id="j1",
    )
    assert len(bundle.sentences) == 2
    assert bundle.sentences[0].text == "Привет мир!"
    assert bundle.word_timing_coverage > 0.8


def test_error_classification_taxonomy():
    assert yt.classify_caption_error(yt.CaptionTimeout("timeout"))[0] == "NETWORK_TIMEOUT"
    assert yt.classify_caption_error(RuntimeError("Using SOCKS proxy failed"))[0] == "PROXY_ERROR"
    assert yt.classify_caption_error(RuntimeError("Sign in to confirm you're not a bot"))[0] == "REQUEST_BLOCKED"
    assert yt.classify_caption_error(RuntimeError("Private video"))[0] == "PRIVATE_VIDEO"
    assert yt.classify_caption_error(yt.InvalidTrack("mismatch"))[0] == "VALIDATION_FAILED"


@pytest.mark.parametrize(
    ("raw_url", "expected_id"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?app=desktop&list=PL123&v=dQw4w9WgXcQ&t=125s&si=xyz", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=share123&t=45&list=PL999", "dQw4w9WgXcQ"),
        ("youtu.be/dQw4w9WgXcQ?t=12", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&feature=youtu.be", "dQw4w9WgXcQ"),
        ("https://music.youtube.com/watch?v=dQw4w9WgXcQ&si=abc", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ?feature=share", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/live/dQw4w9WgXcQ?si=live1", "dQw4w9WgXcQ"),
        ("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?start=10", "dQw4w9WgXcQ"),
        ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("推荐精听播客：https://youtu.be/dQw4w9WgXcQ?si=abc&t=30。", "dQw4w9WgXcQ"),
    ],
)
def test_extract_youtube_id_all_variants(raw_url: str, expected_id: str):
    assert yt.extract_youtube_id(raw_url) == expected_id


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=PL1234567890",
        "not-a-youtube-url",
    ],
)
def test_extract_youtube_id_rejects_invalid(bad_url: str):
    with pytest.raises(ValueError):
        yt.extract_youtube_id(bad_url)


def test_auto_lang_disambiguates_multilingual_auto_dubbed_asr():
    from types import SimpleNamespace as Obj
    from app.services import youtube_panel as yp

    # Auto-dubbed Russian podcast exposes both en(asr) and ru(asr)
    tracks_meta = [["en", True, False], ["ru", True, False]]
    assert yp._detect_auto_lang(tracks_meta, title="Масштаб катастрофы в индустрии ИИ") == "ru"
    assert yp._detect_auto_lang(tracks_meta, title="Podcast Episode 42", sample_text="К 2030 году ИИ изменит мир.") == "ru"
    assert yp._detect_auto_lang(tracks_meta, title="The Future of AI Systems") == "en"

    yta_tracks = [Obj(language_code="en", is_generated=True), Obj(language_code="ru", is_generated=True)]
    assert yt._detect_auto_lang_from_yta(yta_tracks, title="Интервью о будущем технологий") == "ru"


def test_panel_cues_tolerates_bidi_and_isolated_empty_rows_in_long_transcript():
    from app.services.youtube_panel import panel_cues

    rows = [
        ["\u200e0:00", "The following is a conversation about modern technology and engineering."],
        ["0:05", "We will discuss systems, history, and how people build reliable tools."],
        ["0:10", "   "],  # isolated blank separator in a multi-row transcript
        ["0:15", "That is why careful testing matters so much for every team."],
        ["0:20", "Let us start with the first chapter of the story today."],
        ["0:25", "Everything begins with understanding the real root cause."],
        ["0:30", "Once you measure it directly, the solution becomes clear."],
        ["0:35", "Many engineers overlook edge cases in long-running jobs."],
        ["0:40", "Caching and clean fallback strategies keep systems fast."],
        ["0:45", "Thank you for listening to this episode &amp;#39;s discussion."],
    ]
    cues = panel_cues(rows, 0, "en")  # duration=0 (e.g. LOGIN_REQUIRED watch page)
    assert len(cues) == 9
    assert cues[-1].text.endswith("episode 's discussion.")
    assert all(c.start_ms < c.end_ms and c.inferred_end for c in cues)


def test_persistent_caption_cache_reused_without_network_after_delete(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services import translation

    async def fake_tr(texts, src, tgt):
        return ["测试译文" for _ in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", fake_tr)
    fetch_calls = []

    def fake_retrieve(yt_id: str, lang: str):
        fetch_calls.append((yt_id, lang))
        cues = [
            ParsedCue(0, 0, 2500, "Hello everyone, welcome to the podcast today."),
            ParsedCue(1, 2600, 5200, "We are talking about reliable systems."),
        ]
        return yt._build_bundle_from_tracks(
            yt_id=yt_id,
            course_lang="en",
            track_lang="en",
            is_generated=True,
            extractor_level="youtube_panel",
            raw_cues=cues,
            words=[],
            companion_asr_words=[],
            aux_zh=[],
            aux_en=[],
            title="Cached Podcast",
            channel="Podcast Channel",
            duration_ms=6000,
            job_id="j_cache_1",
        )

    monkeypatch.setattr(yt, "retrieve", fake_retrieve)
    client = TestClient(app)

    r1 = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=cacheTest11&t=15", "language_code": "auto"})
    assert r1.status_code == 200
    vid1 = r1.json()["id"]
    assert len(fetch_calls) == 1

    # Delete lesson and re-add via a complex youtu.be short link
    assert client.delete(f"/api/videos/{vid1}").status_code == 200
    monkeypatch.setattr(yt, "retrieve", lambda *a, **kw: pytest.fail("should have hit persistent caption_cache"))
    r2 = client.post("/api/videos", json={"url": "https://youtu.be/cacheTest11?si=abc&t=45&list=PL1", "language_code": "auto"})
    assert r2.status_code == 200
    vid2 = r2.json()["id"]
    detail = client.get(f"/api/videos/{vid2}").json()
    assert detail["video"]["caption_state"] == "ready"
    assert detail["video"]["language_code"] == "en"
    assert len(detail["sentences"]) >= 1
    assert "caption_cache" in str((detail["video"].get("caption_diagnostics") or {}).get("final_source") or "")


def test_p1_request_blocked_falls_back_to_ytdlp(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(yt.youtube_panel, "read_panel", lambda *a: (_ for _ in ()).throw(yt.youtube_panel.PanelInvalid("no panel")))
    monkeypatch.setattr(
        yt,
        "YouTubeTranscriptApi",
        lambda **kw: type("Api", (), {"list": lambda self, vid: (_ for _ in ()).throw(yt.RequestBlocked(vid))})(),
    )
    cues = [ParsedCue(0, 0, 3000, "This is a clean fallback transcript from yt-dlp.")]
    fallback_bundle = yt._build_bundle_from_tracks(
        yt_id="fb123456789",
        course_lang="en",
        track_lang="en",
        is_generated=True,
        extractor_level="L3_ytdlp_auto",
        raw_cues=cues,
        words=[],
        companion_asr_words=[],
        aux_zh=[],
        aux_en=[],
        title="Fallback OK",
        channel="Ch",
        duration_ms=4000,
        job_id="j_fb",
    )
    ytdlp_called = []

    def fake_ytdlp(*args, **kwargs):
        ytdlp_called.append(True)
        return fallback_bundle

    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", fake_ytdlp)
    res = yt.retrieve("fb123456789", "en")
    assert ytdlp_called == [True]
    assert res.extractor_level == "L3_ytdlp_auto"


def test_clean_caption_text_decodes_double_entities_and_strips_bidi():
    from app.services.captions import clean_caption_text

    assert clean_caption_text("It&amp;#39;s\u200b &amp;quot;great&amp;quot;\u200e\xa0today!") == 'It\'s "great" today!'


def test_language_mismatch_never_triggers_wrong_language_local_asr(monkeypatch: pytest.MonkeyPatch):
    from types import SimpleNamespace as Obj

    monkeypatch.setenv("SLUSHAY_ALLOW_TEST_ASR", "1")
    monkeypatch.delenv("SLUSHAY_DISABLE_ASR", raising=False)
    monkeypatch.setattr(yt.youtube_panel, "read_panel", lambda *a: (_ for _ in ()).throw(yt.youtube_panel.PanelInvalid("mismatch")))
    monkeypatch.setattr(
        yt,
        "YouTubeTranscriptApi",
        lambda **kw: Obj(list=lambda _vid: [Obj(language_code="en", is_generated=True, _url="")]),
    )
    monkeypatch.setattr(
        yt,
        "_retrieve_via_ytdlp",
        lambda *a, **kw: yt.TrackBundle(
            video_id="mismatch123",
            course_lang="ru",
            language_code="ru",
            is_generated=True,
            extractor_level="NO_CAPTIONS_META",
            title="English Podcast Episode",
            channel="Host",
            duration_ms=2400_000,
            detected_language="en",
        ),
    )
    monkeypatch.setattr(yt.asr, "download_youtube_audio", lambda *a, **kw: pytest.fail("must not download audio on language mismatch"))
    monkeypatch.setattr(yt.asr, "transcribe_audio_with_whisper", lambda *a, **kw: pytest.fail("must not run ASR on language mismatch"))

    tracer = yt._JobTracer("job_mm", "mismatch123", "ru")
    tok = yt._ACTIVE_JOB_CTX.set({"job_id": "job_mm", "update_cb": None, "tracer": tracer})
    try:
        with pytest.raises(yt.CaptionFetchError) as exc_info:
            yt.retrieve("mismatch123", "ru")
    finally:
        yt._ACTIVE_JOB_CTX.reset(tok)

    assert exc_info.value.error_code == "LANGUAGE_NOT_FOUND"
    assert "英语" in exc_info.value.user_message
    assert tracer.detected_language == "en"


def test_long_captionless_video_skips_auto_cpu_asr_instead_of_hanging(monkeypatch: pytest.MonkeyPatch):
    from types import SimpleNamespace as Obj

    monkeypatch.setenv("SLUSHAY_ALLOW_TEST_ASR", "1")
    monkeypatch.setenv("SLUSHAY_ASR_MAX_CPU_DURATION_SEC", "1200")
    monkeypatch.delenv("SLUSHAY_DISABLE_ASR", raising=False)
    monkeypatch.setattr(yt.asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(yt.youtube_panel, "read_panel", lambda *a: (_ for _ in ()).throw(yt.youtube_panel.PanelInvalid("no panel")))
    monkeypatch.setattr(
        yt,
        "YouTubeTranscriptApi",
        lambda **kw: Obj(list=lambda _vid: (_ for _ in ()).throw(yt.TranscriptsDisabled(_vid))),
    )
    monkeypatch.setattr(
        yt,
        "_retrieve_via_ytdlp",
        lambda *a, **kw: yt.TrackBundle(
            video_id="longnocap11",
            course_lang="ru",
            language_code="ru",
            is_generated=True,
            extractor_level="NO_CAPTIONS_META",
            title="Long Russian Lecture",
            channel="Host",
            duration_ms=2500_000,
        ),
    )
    monkeypatch.setattr(yt.asr, "download_youtube_audio", lambda *a, **kw: pytest.fail("must not download 40m audio for CPU auto-ASR"))

    with pytest.raises(yt.CaptionFetchError) as exc_info:
        yt.retrieve("longnocap11", "ru")
    assert exc_info.value.error_code == "NO_CAPTIONS"
    assert "CPU 自动转写上限" in exc_info.value.user_message


def test_detect_auto_lang_from_ytdlp_prefers_orig_key_over_translated_bare_keys():
    info = {
        "title": "General Podcast Title",
        "language": "",
        "automatic_captions": {"ru": [], "es": [], "en-orig": [], "en": []},
        "subtitles": {},
    }
    assert yt._detect_auto_lang_from_ytdlp(info) == "en"


def test_readding_empty_mismatched_video_with_auto_resets_language(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    from app.services import translation

    async def fake_tr(texts, src, tgt):
        return ["测试中文译文" for _ in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", fake_tr)
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, caption_error_code, created_at, updated_at)
               VALUES ('readd123456', 'https://www.youtube.com/watch?v=readd123456', 'YouTube 俄语学习单元 (readd123456)', 'ru', 'failed', 'LANGUAGE_NOT_FOUND', ?, ?)""",
            (now, now),
        ).lastrowid

    seen_langs: list[str] = []

    def fake_retrieve(yt_id: str, lang: str):
        seen_langs.append(lang)
        cues = [ParsedCue(0, 0, 2600, "Welcome back to our weekly English conversation.")]
        return yt._build_bundle_from_tracks(
            yt_id=yt_id,
            course_lang="en",
            track_lang="en",
            is_generated=True,
            extractor_level="youtube_panel",
            raw_cues=cues,
            words=[],
            companion_asr_words=[],
            aux_zh=[],
            aux_en=[],
            title="Weekly English Conversation",
            channel="Show",
            duration_ms=3000,
            job_id=(yt._ACTIVE_JOB_CTX.get() or {}).get("job_id", ""),
        )

    monkeypatch.setattr(yt, "retrieve", fake_retrieve)
    client = TestClient(app)
    resp = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=readd123456", "language_code": "auto"})
    assert resp.status_code == 200
    assert resp.json()["id"] == vid
    assert seen_langs == ["auto"]

    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["video"]["language_code"] == "en"
    assert detail["video"]["caption_state"] == "ready"
    assert len(detail["sentences"]) == 1


def test_empty_lesson_auto_reconciles_mismatched_language_without_ytdlp_or_asr(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    from app.services import translation

    async def fake_tr(texts, src, tgt):
        return ["测试中文译文" for _ in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", fake_tr)
    panel_calls: list[str] = []

    def fake_panel(vid_id: str, lang: str, _cancelled):
        panel_calls.append(lang)
        if lang == "ru":
            raise yt.youtube_panel.PanelLanguageMismatch("en")
        cues = [
            ParsedCue(0, 0, 3200, "Hello everyone, today we talk about modern literature.", inferred_end=True),
            ParsedCue(1, 3200, 6500, "It is a fascinating conversation with a renowned author.", inferred_end=True),
        ]
        return cues, "Author Interview", "Book Channel", 7000, ["en", True, False]

    monkeypatch.setattr(yt.youtube_panel, "read_panel", fake_panel)
    monkeypatch.setattr(yt, "retrieve_asr_word_stream", lambda *a, **kw: [])
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", lambda *a, **kw: pytest.fail("must not invoke yt-dlp"))
    monkeypatch.setattr(yt.asr, "download_youtube_audio", lambda *a, **kw: pytest.fail("must not invoke ASR"))

    client = TestClient(app)
    resp = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=autoRec1234", "language_code": "ru"})
    assert resp.status_code == 200
    vid = resp.json()["id"]

    assert panel_calls == ["ru", "en"]
    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["video"]["language_code"] == "en"
    assert detail["video"]["caption_state"] == "ready"
    assert detail["video"]["title"] == "Author Interview"
    assert len(detail["sentences"]) >= 1
    assert detail["sentences"][0]["text_zh"] == "测试中文译文"


def test_nonempty_lesson_never_silently_switches_language_on_mismatch(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_state, created_at, updated_at)
               VALUES ('keepLang123', 'https://www.youtube.com/watch?v=keepLang123', 'Existing RU', 'ru', 'ready', ?, ?)""",
            (now, now),
        ).lastrowid
        conn.execute(
            """INSERT INTO sentences (video_id, seq_index, start_ms, end_ms, text_ru, original_text_ru, original_start_ms, original_end_ms)
               VALUES (?, 0, 0, 2000, 'Привет мир.', 'Привет мир.', 0, 2000)""",
            (vid,),
        )

    def fake_panel(_vid_id: str, lang: str, _cancelled):
        assert lang == "ru"
        raise yt.youtube_panel.PanelLanguageMismatch("en")

    monkeypatch.setattr(yt.youtube_panel, "read_panel", fake_panel)
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", lambda *a, **kw: pytest.fail("must not invoke yt-dlp"))

    client = TestClient(app)
    r = client.post(f"/api/videos/{vid}/pipeline/run", json={"action": "refetch_captions", "force": True})
    assert r.status_code == 200
    detail = client.get(f"/api/videos/{vid}").json()
    # Existing Russian lesson & its sentence are strictly preserved, not silently overwritten with English
    assert detail["video"]["language_code"] == "ru"
    assert len(detail["sentences"]) == 1
    assert detail["sentences"][0]["text_ru"] == "Привет мир."


def test_panel_auto_lang_never_overridden_by_hl_en_translated_manual_track():
    from app.services import youtube_panel as yp

    # Russian video with single ASR track (ru) plus creator-uploaded en-US/fr/ru/es manual tracks.
    raw_tracks = [
        ["en-US", False, False],
        ["fr", False, False],
        ["ru", False, False],
        ["es", False, False],
        ["ru", True, False],
    ]
    resolved = yp._resolve_panel_auto_lang(
        raw_tracks,
        current_lang="ru",
        title="Пересадка в Пекине: два отдельных билета",
        sample_text="My first flight departs from Moscow in the morning.",
    )
    assert resolved == "ru"

    # Multi-ASR auto-dubbed video with Russian title must also keep Russian over hl=en panel sample.
    dubbed_tracks = [["en", True, False], ["ru", True, False]]
    assert yp._resolve_panel_auto_lang(
        dubbed_tracks,
        current_lang="ru",
        title="Как устроены пересадки в Азии",
        sample_text="Hello everyone, welcome to today's episode about flights.",
    ) == "ru"


def test_retrieve_auto_preprobes_spoken_lang_before_watch_panel(monkeypatch: pytest.MonkeyPatch):
    from types import SimpleNamespace as Obj

    seen_panel_langs: list[str] = []

    class FakeYtaApi:
        def __init__(self, http_client=None):
            self.http_client = http_client

        def list(self, vid: str):
            if self.http_client is not None:
                self.http_client.title = "Путешествие через два аэропорта"
                self.http_client.channel = "Travel Vlog"
                self.http_client.duration = 120000
                self.http_client.actual_id = vid
            return [
                Obj(language_code="en-US", is_generated=False),
                Obj(language_code="ru", is_generated=False),
                Obj(language_code="ru", is_generated=True),
            ]

    def fake_panel(vid: str, lang: str, _cancelled):
        seen_panel_langs.append(lang)
        cues = [
            ParsedCue(0, 400, 4000, "Здравствуйте, дорогие зрители и подписчики.", inferred_end=True),
            ParsedCue(1, 4000, 8200, "Сегодня мы летим через Пекин с пересадкой.", inferred_end=True),
        ]
        # Simulate LOGIN_REQUIRED watch page returning empty title/channel/duration
        return cues, "", "", 0, ["ru", None, False]

    monkeypatch.setattr(yt, "YouTubeTranscriptApi", FakeYtaApi)
    monkeypatch.setattr(yt.youtube_panel, "read_panel", fake_panel)
    monkeypatch.setattr(yt, "retrieve_asr_word_stream", lambda *a, **kw: [])

    bundle = yt.retrieve("multiSub123", "auto")
    assert seen_panel_langs == ["ru"]
    assert bundle.course_lang == "ru"
    assert bundle.title == "Путешествие через два аэропорта"
    assert bundle.channel == "Travel Vlog"
    assert bundle.duration_ms == 120000


def test_auto_caption_cache_skips_poisoned_english_row_for_russian_title(isolated_db: Path):
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO main.caption_cache (
                   youtube_id, language_code, track_lang, is_generated, extractor_level,
                   title, channel, duration_ms, raw_cues_json, words_json,
                   aux_zh_json, aux_en_json, created_at, updated_at
               ) VALUES (?, 'en', 'en-US', 0, 'youtube_panel', ?, 'Ch', 10000, ?, '[]', '[]', '[]', ?, ?)""",
            (
                "ruPoison123",
                "Полёт в Сеул через Пекин: два билета",
                '[[0, 0, 3000, "My first flight departs from Moscow.", 1]]',
                now,
                now,
            ),
        )
        # In auto mode, suspect Russian-titled English cache must be bypassed.
        assert yt.load_caption_cache(conn, "ruPoison123", "auto", "job1") is None
        # Explicit language_code='en' still honors explicit English cache lookup.
        explicit = yt.load_caption_cache(conn, "ruPoison123", "en", "job2")
        assert explicit is not None and explicit.course_lang == "en"


def test_delete_video_has_fk_indexes_and_cancels_active_job(isolated_db: Path):
    with get_conn() as conn:
        idx_names = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        assert "idx_tokens_sentence_fk" in idx_names
        assert "idx_tokens_video_fk" in idx_names
        assert "idx_sentences_video_fk" in idx_names
        assert "idx_raw_cues_video_fk" in idx_names

        now = utc_now()
        vid = conn.execute(
            """INSERT INTO main.videos (youtube_id, url, title, language_code, caption_state, caption_job, created_at, updated_at)
               VALUES ('delFast1234', 'https://www.youtube.com/watch?v=delFast1234', 'Test Delete', 'ru', 'fetching', 'job_del_1', ?, ?)""",
            (now, now),
        ).lastrowid
        sid = conn.execute(
            """INSERT INTO main.sentences (video_id, seq_index, start_ms, end_ms, text_ru, original_text_ru, original_start_ms, original_end_ms)
               VALUES (?, 0, 0, 2000, 'Привет мир.', 'Привет мир.', 0, 2000)""",
            (vid,),
        ).lastrowid
        conn.execute(
            """INSERT INTO main.token_occurrences (sentence_id, video_id, token_index, surface, normalized, start_char, end_char)
               VALUES (?, ?, 0, 'Привет', 'привет', 0, 6)""",
            (sid, vid),
        )

    client = TestClient(app)
    resp = client.delete(f"/api/videos/{vid}")
    assert resp.status_code == 200
    assert resp.json()["deleted"] is True
    assert yt.is_cancelled("job_del_1") is True

    with get_conn() as conn:
        assert conn.execute("SELECT 1 FROM videos WHERE id = ?", (vid,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM sentences WHERE video_id = ?", (vid,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM token_occurrences WHERE video_id = ?", (vid,)).fetchone() is None


def test_panel_auto_lang_detects_english_titled_russian_and_spanish_learning_videos():
    from app.services import youtube_panel as yp

    multi_manual = [["en", False, False], ["ru", False, False], ["es", False, False]]

    # English-titled Russian conversation with Russian description & Russian channel must resolve to 'ru'
    # even when hl=en defaulted the transcript panel to English translated captions.
    assert yp._resolve_panel_auto_lang(
        multi_manual,
        current_lang="",
        title="B2-C1 | Real Russian Conversation. Winter Festival | Ep. 42",
        channel="Russian Radio Show",
        description="#russianlanguage #русскийязык Слушай живую русскую речь и запоминай выражения.",
        sample_text="Hello everyone, we are at the winter festival today.",
    ) == "ru"

    # Even without description, Russian learning title + channel disambiguates multi-track manual subs.
    assert yp._resolve_panel_auto_lang(
        multi_manual,
        current_lang="",
        title="B1 Real Russian Dialogue at a Cafe",
        channel="Russian With Hosts",
        sample_text="Today we ordered coffee in Moscow.",
    ) == "ru"

    # Spanish-learning video with English title & Spanish channel/description resolves to 'es'.
    assert yp._resolve_panel_auto_lang(
        [["en", False, False], ["es", False, False]],
        current_lang="",
        title="Intermediate Spanish Podcast: Everyday Morning Routine",
        channel="Easy Spanish",
        description="Escucha español real cada día con subtítulos.",
        sample_text="Good morning everyone, welcome back to the show.",
    ) == "es"

    # Genuine English documentary about Russian history must NOT be misclassified as Russian.
    assert yp._resolve_panel_auto_lang(
        [["en", False, False], ["ru", False, False]],
        current_lang="",
        title="Why Russian History Changed Europe Forever",
        channel="World History Explained",
        description="In this documentary we examine centuries of European diplomacy and trade.",
        sample_text="In the nineteenth century, European powers reshaped the continent.",
    ) == "en"

    # Authoritative YouTube audio_lang overrides English default transcript sample.
    assert yp._resolve_panel_auto_lang(
        [["en", False, False], ["ru", False, False]],
        current_lang="",
        title="Evening Walk Downtown",
        channel="City Walks",
        audio_lang="ru-RU",
        sample_text="Look at the lights along the river tonight.",
    ) == "ru"


def test_extract_panel_tracks_from_modern_transcript_settings_json():
    from app.services import youtube_panel as yp

    payload = {
        "content": {
            "engagementPanelSectionListRenderer": {
                "header": {
                    "engagementPanelTitleHeaderRenderer": {
                        "actionButton": {
                            "buttonRenderer": {
                                "command": {
                                    "showSheetCommand": {
                                        "panelLoadingStrategy": {
                                            "inlineContent": {
                                                "sheetViewModel": {
                                                    "content": {
                                                        "transcriptSettingsViewModel": {
                                                            "settingsItems": [
                                                                {
                                                                    "listItemViewModel": {
                                                                        "selectionText": {"content": "English"},
                                                                        "rendererContext": {
                                                                            "commandContext": {
                                                                                "onTap": {
                                                                                    "innertubeCommand": {
                                                                                        "showSheetCommand": {
                                                                                            "panelLoadingStrategy": {
                                                                                                "inlineContent": {
                                                                                                    "sheetViewModel": {
                                                                                                        "content": {
                                                                                                            "listViewModel": {
                                                                                                                "listItems": [
                                                                                                                    {"listItemViewModel": {"title": {"content": "Arabic"}}},
                                                                                                                    {"listItemViewModel": {"title": {"content": "English"}, "isSelected": True}},
                                                                                                                    {"listItemViewModel": {"title": {"content": "Russian"}}},
                                                                                                                    {"listItemViewModel": {"title": {"content": "Spanish (auto-generated)"}}},
                                                                                                                ]
                                                                                                            }
                                                                                                        }
                                                                                                    }
                                                                                                }
                                                                                            }
                                                                                        }
                                                                                    }
                                                                                }
                                                                            }
                                                                        },
                                                                    }
                                                                }
                                                            ]
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    tracks, selected = yp.extract_panel_tracks_from_json(payload)
    assert selected == "English"
    assert tracks == [
        ["en", False, False],
        ["ru", False, False],
        ["es", True, False],
    ]


def test_caption_cache_auto_self_heals_english_titled_russian_poison(isolated_db: Path):
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO main.caption_cache (
                   youtube_id, language_code, track_lang, is_generated, extractor_level,
                   title, channel, duration_ms, raw_cues_json, words_json,
                   aux_zh_json, aux_en_json, created_at, updated_at
               ) VALUES (?, 'en', 'en', 0, 'youtube_panel', ?, ?, 60000, ?, '[]', '[]', '[]', ?, ?)""",
            (
                "ruEngTitle1",
                "B2-C1 | Real Russian Conversation. City Walk | Ep. 10",
                "Russian Radio Show",
                '[[0, 0, 5000, "We are walking in the city center.", 1]]',
                now,
                now,
            ),
        )
        assert yt.load_caption_cache(conn, "ruEngTitle1", "auto", "job_heal") is None
        explicit = yt.load_caption_cache(conn, "ruEngTitle1", "en", "job_explicit")
        assert explicit is not None and explicit.course_lang == "en"


def test_unlabelled_panel_uses_body_over_localized_title():
    resolve = yt.youtube_panel._resolve_panel_auto_lang
    assert resolve([], "", title="Что попробовать во время поездки",
                   sample_text="We spent the day walking through this city.", preferred_lang="ru") == "en"
    assert resolve([], "", title="A Day in the City",
                   sample_text="Сегодня мы гуляем по улицам города.", preferred_lang="en") == "ru"
    assert resolve([["ru", False, False], ["en", False, False]], "en", title="Travel diary",
                   sample_text="Сегодня мы гуляем по улицам города.") == "ru"


def test_original_asr_beats_dubbed_metadata():
    info = {"language": "en", "automatic_captions": {"en": [], "ru-orig": []}}
    assert yt._detect_auto_lang_from_ytdlp(info) == "ru"
    assert yt._detect_any_spoken_lang_from_ytdlp(info) == "ru"
