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
