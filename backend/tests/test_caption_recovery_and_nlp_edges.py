from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import russian_stress, youtube


@pytest.fixture()
def isolated_no_lexicon_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "recovery_nlp.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    monkeypatch.setattr(russian_stress, "LEXICON", tmp_path / "missing_stress_lexicon.db")
    init_db(db_file)
    return db_file


def test_uppercase_russian_yo_words_trigger_rule_yo_and_lowercase_lemma(
    isolated_no_lexicon_db: Path,
):
    """Uppercase Russian words containing 'ё' (2..5 chars) must NOT hit the all-caps acronym guard;
    they must resolve normal lowercased lemma + rule:yo high-confidence stress even without offline lexicon."""
    client = TestClient(app)

    for surface, expected_norm, expected_lemma in [
        ("ЖИВЁТ", "живёт", "жить"),
        ("ВСЁ", "всё", "всё"),
        ("ЕЩЁ", "ещё", "ещё"),
    ]:
        res = client.post(
            "/api/nlp/analyze",
            json={"word": surface, "sentence": f"Он {surface} здесь.", "language_code": "ru"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["normalized"] == expected_norm
        assert body["primary"] is not None
        assert body["primary"]["lemma"] == expected_lemma
        assert body["stressed_form"] == surface
        assert body["stress_confidence"] == "high"
        assert body["stress_detail"]["confidence"] == "VERIFIED"
        assert body["stress_detail"]["sourceReference"] == "rule:yo"

    # Sanity: genuine all-caps acronym (no 'ё') remains protected
    res_acro = client.post(
        "/api/nlp/analyze",
        json={"word": "СМИ", "sentence": "СМИ сообщили новость.", "language_code": "ru"},
    )
    assert res_acro.status_code == 200
    assert res_acro.json()["primary"]["lemma"] == "СМИ"


def test_english_lemmatizer_preserves_silent_e_and_regular_ing_boundaries(
    isolated_no_lexicon_db: Path,
):
    """POST /api/nlp/analyze for English 'amazing?' must not over-truncate to 'amaz'."""
    client = TestClient(app)

    cases = [
        ("amazing?", "Isn't this amazing?", "amaze"),
        ("creating", "We are creating a new course.", "create"),
        ("living", "They are living abroad.", "live"),
        ("noticing", "She is noticing the pattern.", "notice"),
        ("running", "He is running fast.", "run"),
        ("working", "She is working today.", "work"),
        ("listening", "We are listening carefully.", "listen"),
        ("morning", "Good morning everyone.", "morning"),
    ]
    for word, sentence, expected_lemma in cases:
        res = client.post(
            "/api/nlp/analyze",
            json={"word": word, "sentence": sentence, "language_code": "en"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["primary"] is not None
        assert body["primary"]["lemma"] == expected_lemma, f"{word} -> {body['primary']['lemma']}"


def test_russian_homograph_plachu_context_heuristics_without_offline_lexicon(
    isolated_no_lexicon_db: Path,
):
    """Without offline ru_stress_lexicon.db, preposition+noun collocations must disambiguate
    'плачу' between платить (за квартиру / за кофе) and плакать (от счастья / из-за него)."""
    client = TestClient(app)

    cases = [
        ("Я плачу за квартиру.", "платить"),
        ("За квартиру я плачу вовремя.", "платить"),
        ("Я плачу за кофе картой.", "платить"),
        ("Я плачу от счастья.", "плакать"),
        ("Я плачу из-за него.", "плакать"),
    ]
    for sentence, expected_lemma in cases:
        res = client.post(
            "/api/nlp/analyze",
            json={"word": "плачу", "sentence": sentence, "language_code": "ru"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["primary"] is not None
        assert body["primary"]["lemma"] == expected_lemma, (
            f"sentence={sentence!r} got lemma={body['primary']['lemma']!r}"
        )


def test_ytdlp_retries_alt_player_client_on_block_and_fast_fails_unavailable(
    isolated_no_lexicon_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """_retrieve_via_ytdlp retries with alternate player clients on 403/bot-block,
    but fast-fails without alt retry on VIDEO_UNAVAILABLE."""
    calls: list[dict] = []

    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts
            calls.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            if len(calls) == 1:
                raise RuntimeError("HTTP Error 403: Sign in to confirm you're not a bot")
            return {
                "title": "Sample Russian Talk",
                "uploader": "TestChannel",
                "duration": 120,
                "subtitles": {},
                "automatic_captions": {},
            }

    fake_mod = types.ModuleType("yt_dlp")
    fake_mod.YoutubeDL = FakeYoutubeDL  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_mod)

    tracer = youtube._JobTracer("job-alt", "dQw4w9WgXcQ", "ru")
    bundle = youtube._retrieve_via_ytdlp("dQw4w9WgXcQ", "ru", "job-alt", None, tracer=tracer)
    assert len(calls) == 2
    assert "extractor_args" not in calls[0]
    assert calls[1]["extractor_args"]["youtube"]["player_client"] == ["tv", "android", "web"]
    assert bundle is not None
    assert bundle.title == "Sample Russian Talk"
    assert any(ev.get("status") == "retry" for ev in tracer.events)

    # Fast-fail case: VIDEO_UNAVAILABLE must NOT waste a second client attempt
    calls.clear()

    class UnavailableYoutubeDL(FakeYoutubeDL):
        def extract_info(self, url, download=False):
            raise RuntimeError("Video unavailable")

    fake_mod.YoutubeDL = UnavailableYoutubeDL  # type: ignore[attr-defined]
    tracer2 = youtube._JobTracer("job-unavail", "dQw4w9WgXcQ", "ru")
    with pytest.raises(youtube.CaptionFetchError) as exc_info:
        youtube._retrieve_via_ytdlp("dQw4w9WgXcQ", "ru", "job-unavail", None, tracer=tracer2)
    assert exc_info.value.error_code == "VIDEO_UNAVAILABLE"
    assert len(calls) == 1
    diag = json.loads(tracer2.to_json())
    assert diag["fallback_reason"]
    assert isinstance(diag["asr_available"], bool)


def test_caption_failure_preserves_oembed_title_cover_and_sets_diagnostics(
    isolated_no_lexicon_db: Path, monkeypatch: pytest.MonkeyPatch
):
    """When background caption fetch hits REQUEST_BLOCKED, existing oEmbed title & cover
    must NOT be cleared, and caption_diagnostics must include fallback_reason & asr_available."""
    now = utc_now()
    job_id = "job-preserve-1"
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO videos (
                youtube_id, url, title, channel, thumbnail_url, duration_ms,
                language_code, caption_state, caption_job, source_platform, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "abc123XYZ90",
                "https://www.youtube.com/watch?v=abc123XYZ90",
                "Preserved oEmbed Title",
                "Test Author",
                "https://i.ytimg.com/vi/abc123XYZ90/hqdefault.jpg",
                0,
                "ru",
                "fetching",
                job_id,
                "youtube",
                now,
                now,
            ),
        )
        video_id = int(cur.lastrowid)
        video_dict = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone())

    def _raise_blocked(*args, **kwargs):
        raise youtube.CaptionFetchError(
            "REQUEST_BLOCKED",
            "当前网络被 YouTube 临时拦截（人机验证）",
        )

    monkeypatch.setattr(youtube, "_retrieve_with_recovery", _raise_blocked)
    youtube.process(video_dict, job_id)

    with get_conn() as conn:
        row = conn.execute(
            "SELECT title, thumbnail_url, caption_state, caption_error_code, caption_diagnostics_json FROM videos WHERE id = ?",
            (video_id,),
        ).fetchone()
    assert row is not None
    assert row["title"] == "Preserved oEmbed Title"
    assert row["thumbnail_url"] == "https://i.ytimg.com/vi/abc123XYZ90/hqdefault.jpg"
    assert row["caption_state"] == "failed"
    assert row["caption_error_code"] == "REQUEST_BLOCKED"
    diag = json.loads(row["caption_diagnostics_json"])
    assert diag["fallback_reason"]
    assert isinstance(diag["asr_available"], bool)
