"""Regression tests for dedicated YouTube proxy, multi-tier word alignment,
background gentle self-healing queue, caption_cache word upgrade, and offline local audio alignment."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import get_conn, init_db
from app.main import app
from app.routers.captions import ingest_sentences_for_video
from app.services import asr, youtube as yt_svc, youtube_panel
from app.services.captions import ParsedCue, TimedWord


def _setup_isolated_db(tmp_path: Path, monkeypatch) -> Path:
    db_path = tmp_path / "resilience.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.delenv("SLUSHAY_YOUTUBE_PROXY", raising=False)
    init_db(db_path)
    return db_path


def _seed_estimated_course(yt_id: str = "AbCdEfGhIjK", lang: str = "en") -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO videos (
                youtube_id, url, title, channel, duration_ms, language_code,
                caption_state, pipeline_stage, word_timing_source, word_timing_coverage,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'ready', 'completed', 'estimated', 0.0, '2026-12-18T00:00:00Z', '2026-12-18T00:00:00Z')
            """,
            (yt_id, f"https://www.youtube.com/watch?v={yt_id}", "Sample Podcast", "Test Channel", 12000, lang),
        )
        vid = int(cur.lastrowid)
    srt = (
        "1\n00:00:00,500 --> 00:00:03,500\n"
        "Hello everyone welcome back today.\n\n"
        "2\n00:00:04,000 --> 00:00:07,500\n"
        "We talk about clear audio timing.\n"
    )
    ingest_sentences_for_video(vid, srt, fmt="srt", track_lang=lang)
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE sentences
            SET text_zh = CASE seq_index WHEN 0 THEN '大家好欢迎回来' ELSE '我们讨论清晰的音频同步' END,
                bookmarked = CASE seq_index WHEN 0 THEN 1 ELSE 0 END,
                note = CASE seq_index WHEN 0 THEN 'keep-my-note' ELSE '' END
            WHERE video_id = ?
            """,
            (vid,),
        )
        conn.execute(
            """
            UPDATE videos
            SET word_timing_source = 'estimated', word_timing_coverage = 0.0, caption_state = 'ready', caption_job = ''
            WHERE id = ?
            """,
            (vid,),
        )
        conn.execute(
            """
            INSERT INTO caption_cache (
                youtube_id, language_code, track_lang, is_generated, extractor_level,
                title, channel, duration_ms, raw_cues_json, words_json,
                aux_zh_json, aux_en_json, created_at, updated_at
            ) VALUES (?, ?, ?, 1, 'youtube_panel', 'Sample Podcast', 'Test Channel', 12000, '[]', '[]', '[]', '[]', '2026-12-18T00:00:00Z', '2026-12-18T00:00:00Z')
            """,
            (yt_id, lang, lang),
        )
    return vid


def test_dedicated_youtube_proxy_settings_validation_and_session(tmp_path: Path, monkeypatch):
    _setup_isolated_db(tmp_path, monkeypatch)
    client = TestClient(app)

    # Reject invalid schemes / whitespace
    r_bad = client.put("/api/system/youtube-settings", json={"youtube_proxy": "ftp://127.0.0.1:21"})
    assert r_bad.status_code == 400

    r_space = client.put("/api/system/youtube-settings", json={"youtube_proxy": "http://127.0.0.1:7891 bad"})
    assert r_space.status_code == 400

    # Save valid authenticated proxy & verify masking + TimedSession isolation
    r_ok = client.put(
        "/api/system/youtube-settings",
        json={"youtube_proxy": "socks5://alice:supersecret@127.0.0.1:7891", "auto_heal_enabled": True},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["auto_heal_enabled"] is True
    assert "supersecret" not in body["effective_proxy"]
    assert "***@127.0.0.1:7891" in body["effective_proxy"]

    sess = yt_svc.TimedSession()
    assert sess.trust_env is False
    assert sess.proxies["https"] == "socks5://alice:supersecret@127.0.0.1:7891"

    pw_proxy = youtube_panel._parse_playwright_proxy("socks5://alice:supersecret@127.0.0.1:7891")
    assert pw_proxy == {"server": "socks5://127.0.0.1:7891", "username": "alice", "password": "supersecret"}

    # Clear back to system default
    r_clear = client.put("/api/system/youtube-settings", json={"youtube_proxy": ""})
    assert r_clear.status_code == 200
    assert r_clear.json()["youtube_proxy"] == ""


def test_word_stream_falls_back_only_when_unrestricted(tmp_path: Path, monkeypatch):
    _setup_isolated_db(tmp_path, monkeypatch)
    ytdlp_calls = []

    class FakeTrack:
        language_code = "en"
        is_generated = True

    class FakeApi:
        def __init__(self, http_client=None):
            pass

        def list(self, yt_id):
            return [FakeTrack()]

    monkeypatch.setattr(yt_svc, "YouTubeTranscriptApi", FakeApi)

    # An explicit verification challenge stops optional enrichment.
    def fake_fetch_potoken(*args, **kwargs):
        raise yt_svc.PoTokenRequired("AbCdEfGhIjK")

    def fake_ytdlp_words(yt_id, lang, *, proxy="", status_out=None):
        ytdlp_calls.append((yt_id, lang, proxy))
        return [TimedWord(text="hello", start_ms=500, end_ms=900, timing_source="caption")]

    monkeypatch.setattr(yt_svc, "_fetch_yta_track", fake_fetch_potoken)
    monkeypatch.setattr(yt_svc, "_fetch_ytdlp_word_stream", fake_ytdlp_words)

    st1: dict = {}
    words = yt_svc.retrieve_asr_word_stream("AbCdEfGhIjK", "en", status_out=st1, allow_in_pytest=True)
    assert words == []
    assert st1["error_code"] == "REQUEST_BLOCKED"
    assert not ytdlp_calls

    # A successful public listing without matching word timings can still fall back.
    words = yt_svc.retrieve_asr_word_stream("AbCdEfGhIjK", "ru", allow_in_pytest=True)
    assert len(words) == 1
    assert len(ytdlp_calls) == 1

    # Case 2: IpBlocked (429) -> stops immediately without calling yt-dlp
    ytdlp_calls.clear()

    def fake_fetch_429(*args, **kwargs):
        raise yt_svc.IpBlocked("AbCdEfGhIjK")

    monkeypatch.setattr(yt_svc, "_fetch_yta_track", fake_fetch_429)
    st2: dict = {}
    words2 = yt_svc.retrieve_asr_word_stream("AbCdEfGhIjK", "en", status_out=st2, allow_in_pytest=True)
    assert words2 == []
    assert st2.get("error_code") == "RATE_LIMITED"
    assert len(ytdlp_calls) == 0


def test_healer_backoff_then_batch_upgrade_preserves_notes_and_updates_cache(tmp_path: Path, monkeypatch):
    _setup_isolated_db(tmp_path, monkeypatch)
    vid = _seed_estimated_course("ZxCvBnMlKjH", "en")
    healer = yt_svc.WordTimingHealer()
    monkeypatch.setattr(yt_svc, "word_timing_healer", healer)

    # Step 1: 429 triggers exponential backoff cooldown
    def fake_429(yt_id, lang, *, proxy=None, status_out=None, allow_in_pytest=False):
        if status_out is not None:
            status_out["error_code"] = "RATE_LIMITED"
        return []

    monkeypatch.setattr(yt_svc, "retrieve_asr_word_stream", fake_429)
    res1 = healer.heal_once(allow_in_pytest=True)
    assert res1["action"] == "rate_limited"
    assert healer.get_status()["cooldown_remaining_sec"] > 0

    # Immediate second call respects cooldown without hammering YouTube
    res2 = healer.heal_once(allow_in_pytest=True)
    assert res2["action"] == "cooldown"

    # Step 2: Proxy recovered -> reset cooldown & heal
    healer.wake(force=True, video_ids=[vid])
    sample_words = [
        TimedWord("Hello", 500, 900, "caption"),
        TimedWord("everyone", 920, 1450, "caption"),
        TimedWord("welcome", 1480, 1950, "caption"),
        TimedWord("back", 1980, 2350, "caption"),
        TimedWord("today", 2400, 3100, "caption"),
        TimedWord("We", 4050, 4250, "caption"),
        TimedWord("talk", 4280, 4700, "caption"),
        TimedWord("about", 4750, 5200, "caption"),
        TimedWord("clear", 5250, 5750, "caption"),
        TimedWord("audio", 5800, 6350, "caption"),
        TimedWord("timing", 6400, 7200, "caption"),
    ]
    monkeypatch.setattr(
        yt_svc,
        "retrieve_asr_word_stream",
        lambda yt_id, lang, *, proxy=None, status_out=None, allow_in_pytest=False: sample_words,
    )
    res3 = healer.heal_once(allow_in_pytest=True)
    assert res3["action"] == "upgraded"
    assert res3["coverage"] >= 0.95

    # Verify DB upgraded, user notes/bookmarks/translations preserved, and caption_cache words updated
    with get_conn() as conn:
        v = conn.execute("SELECT word_timing_source, word_timing_coverage FROM videos WHERE id = ?", (vid,)).fetchone()
        assert v["word_timing_source"] == "caption"
        assert v["word_timing_coverage"] >= 0.95

        s0 = conn.execute("SELECT text_ru, text_zh, bookmarked, note FROM sentences WHERE video_id = ? AND seq_index = 0", (vid,)).fetchone()
        assert s0["text_zh"] == "大家好欢迎回来"
        assert s0["bookmarked"] == 1
        assert s0["note"] == "keep-my-note"

        cache_row = conn.execute("SELECT words_json FROM caption_cache WHERE youtube_id = ?", ("ZxCvBnMlKjH",)).fetchone()
        cached_words = json.loads(cache_row["words_json"])
        assert len(cached_words) == len(sample_words)


def test_local_audio_align_preserves_existing_captions_and_upgrades_to_asr(tmp_path: Path, monkeypatch):
    _setup_isolated_db(tmp_path, monkeypatch)
    vid = _seed_estimated_course("QwErTyUiOpA", "en")
    client = TestClient(app)

    monkeypatch.setattr(
        asr,
        "get_asr_capabilities",
        lambda: {
            "installed": True,
            "faster_whisper": True,
            "pyav": True,
            "ffmpeg": False,
            "device": "cpu",
            "compute_type": "int8",
            "model_size": "base",
            "model_cached": True,
            "cpu_count": 4,
        },
    )
    fake_cues = [
        ParsedCue(0, 500, 3500, "Hello everyone welcome back today"),
        ParsedCue(1, 4000, 7500, "We talk about clear audio timing"),
    ]
    fake_words = [
        TimedWord("Hello", 510, 880, "asr", 0.96),
        TimedWord("everyone", 900, 1420, "asr", 0.95),
        TimedWord("welcome", 1450, 1920, "asr", 0.95),
        TimedWord("back", 1950, 2320, "asr", 0.94),
        TimedWord("today", 2360, 3080, "asr", 0.97),
        TimedWord("We", 4020, 4220, "asr", 0.96),
        TimedWord("talk", 4260, 4680, "asr", 0.95),
        TimedWord("about", 4720, 5180, "asr", 0.95),
        TimedWord("clear", 5220, 5720, "asr", 0.95),
        TimedWord("audio", 5760, 6320, "asr", 0.95),
        TimedWord("timing", 6360, 7180, "asr", 0.96),
    ]
    monkeypatch.setattr(
        asr,
        "transcribe_audio_with_whisper",
        lambda audio_path, lang, duration_ms=0, progress_cb=None, cancel_check=None: (fake_cues, fake_words, 8000, 0.95),
    )

    resp = client.post(
        f"/api/videos/{vid}/captions/align-local-audio",
        files={"file": ("lesson.mp3", b"fake-mp3-bytes", "audio/mpeg")},
    )
    assert resp.status_code == 200
    assert resp.json()["pipeline_stage"] == "ALIGNING"

    with get_conn() as conn:
        v = conn.execute("SELECT caption_state, word_timing_source, word_timing_coverage FROM videos WHERE id = ?", (vid,)).fetchone()
        assert v["caption_state"] == "ready"
        assert v["word_timing_source"] == "asr"
        assert v["word_timing_coverage"] >= 0.95

        s0 = conn.execute("SELECT text_ru, text_zh, bookmarked, note FROM sentences WHERE video_id = ? AND seq_index = 0", (vid,)).fetchone()
        assert s0["text_ru"] == "Hello everyone welcome back today."
        assert s0["text_zh"] == "大家好欢迎回来"
        assert s0["bookmarked"] == 1
        assert s0["note"] == "keep-my-note"

        real_toks = conn.execute(
            "SELECT COUNT(*) FROM token_occurrences WHERE video_id = ? AND timing_source = 'asr'",
            (vid,),
        ).fetchone()[0]
        assert real_toks >= 10


def test_cross_sentence_boundary_rebalance_prevents_clipped_final_word():
    from app.services.captions import (
        PreparedSentence,
        TimedWord,
        align_words_to_sentences,
        rebalance_sentence_dicts,
    )

    # Reproduces coarse whole-second boundary (4000ms) clipping a 5-syllable final word to 215ms
    # while the next sentence's short opening word steals 920ms before the next real anchor.
    sents = [
        PreparedSentence(start_ms=0, end_ms=4000, text="К 2030 году ИИ будет умнее всего человечества."),
        PreparedSentence(start_ms=4000, end_ms=8500, text="Прямо сейчас мы понимаем происходящее."),
    ]
    ref_words = [
        TimedWord("К", 0, 80, "caption"),
        TimedWord("2030", 80, 420, "caption"),
        TimedWord("году", 420, 1200, "caption"),
        TimedWord("ИИ", 1200, 1800, "caption"),
        TimedWord("будет", 1800, 2900, "caption"),
        TimedWord("умнее", 2920, 3345, "caption"),
        TimedWord("всего", 3360, 3785, "caption"),
        # Suppose ASR missed the boundary words and resumes cleanly at "сейчас" (4920ms)
        TimedWord("сейчас", 4920, 5280, "caption"),
        TimedWord("мы", 5300, 5600, "caption"),
        TimedWord("понимаем", 5620, 6800, "caption"),
        TimedWord("происходящее", 6850, 8400, "caption"),
    ]
    align_words_to_sentences(sents, ref_words, lang="ru", source_tag="caption")

    # Final 5-syllable word must no longer be clipped at coarse 4000ms!
    last_w = sents[0].words[-1]
    first_next = sents[1].words[0]
    assert last_w.text == "человечества"
    assert last_w.end_ms - last_w.start_ms >= 550
    assert sents[0].end_ms == last_w.end_ms
    assert sents[0].end_ms <= sents[1].start_ms <= first_next.start_ms
    # Real anchors remain untouched
    assert sents[0].words[-2].start_ms == 3360 and sents[0].words[-2].end_ms == 3785
    assert sents[1].words[1].start_ms == 4920 and sents[1].words[1].end_ms == 5280

    # Existing serialized DB sentences also get rebalanced non-destructively (unless is_edited=1)
    db_rows = [
        {
            "id": 1,
            "start_ms": 0,
            "end_ms": 4000,
            "is_edited": 0,
            "tokens": [
                {"surface": "всего", "is_punctuation": 0, "start_ms": 3360, "end_ms": 3785, "timing_source": "caption"},
                {"surface": "человечества", "is_punctuation": 0, "start_ms": 3785, "end_ms": 4000, "timing_source": "estimated"},
            ],
        },
        {
            "id": 2,
            "start_ms": 4000,
            "end_ms": 8465,
            "is_edited": 0,
            "tokens": [
                {"surface": "Прямо", "is_punctuation": 0, "start_ms": 4000, "end_ms": 4920, "timing_source": "estimated"},
                {"surface": "сейчас", "is_punctuation": 0, "start_ms": 4920, "end_ms": 5280, "timing_source": "caption"},
            ],
        },
    ]
    rebalance_sentence_dicts(db_rows)
    assert db_rows[0]["end_ms"] > 4450
    assert db_rows[0]["end_ms"] <= db_rows[1]["start_ms"]
    assert db_rows[0]["tokens"][1]["end_ms"] == db_rows[0]["end_ms"]
    assert db_rows[1]["tokens"][0]["end_ms"] <= 4920

    # Manual edits must never be moved
    edited_rows = [
        {**db_rows[0], "end_ms": 4000, "is_edited": 1},
        {**db_rows[1], "start_ms": 4000, "is_edited": 0},
    ]
    rebalance_sentence_dicts(edited_rows)
    assert edited_rows[0]["end_ms"] == 4000

    # Flush sentence-final caption word absorbing trailing silence right up to next sentence's first word
    # (e.g. "подписчики" stretched to 921ms flush against "В" at 2760ms) gets trimmed cleanly using speaker pace.
    flush_rows = [
        {
            "id": 10,
            "start_ms": 399,
            "end_ms": 2760,
            "is_edited": 0,
            "tokens": [
                {"surface": "Здравствуйте", "is_punctuation": 0, "start_ms": 399, "end_ms": 919, "timing_source": "caption"},
                {"surface": "мои", "is_punctuation": 0, "start_ms": 919, "end_ms": 1079, "timing_source": "caption"},
                {"surface": "дорогие", "is_punctuation": 0, "start_ms": 1079, "end_ms": 1400, "timing_source": "caption"},
                {"surface": "зрители", "is_punctuation": 0, "start_ms": 1400, "end_ms": 1719, "timing_source": "caption"},
                {"surface": "и", "is_punctuation": 0, "start_ms": 1719, "end_ms": 1839, "timing_source": "caption"},
                {"surface": "подписчики", "is_punctuation": 0, "start_ms": 1839, "end_ms": 2760, "timing_source": "caption"},
            ],
        },
        {
            "id": 11,
            "start_ms": 2760,
            "end_ms": 5625,
            "is_edited": 0,
            "tokens": [
                {"surface": "В", "is_punctuation": 0, "start_ms": 2760, "end_ms": 2879, "timing_source": "caption"},
                {"surface": "этом", "is_punctuation": 0, "start_ms": 2879, "end_ms": 3120, "timing_source": "caption"},
            ],
        },
    ]
    rebalance_sentence_dicts(flush_rows)
    # Preserves generous duration (>= 520ms) for "подписчики", while creating clean >= 200ms silence guard before "В"
    assert 2360 <= flush_rows[0]["end_ms"] <= 2560
    assert flush_rows[0]["tokens"][-1]["end_ms"] == flush_rows[0]["end_ms"]
    assert flush_rows[1]["start_ms"] == 2760
