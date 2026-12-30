from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db as db_mod
from app.languages.spanish import tokenize_es
from app.services import asr as asr_svc
from app.services import youtube as yt_svc
from app.services.captions import (
    PreparedSentence,
    TimedWord,
    _count_phonetic_syllables,
    _partition_tokens_by_sub_cues,
    _token_speech_weight,
    align_words_to_sentences,
    fill_estimated_token_timings,
)


def test_spanish_phonetic_syllables_and_clitic_weights():
    # Silent u in qu/gu + diphthongs must not be overcounted
    assert _count_phonetic_syllables("que") == 1
    assert _count_phonetic_syllables("quiere") == 2
    assert _count_phonetic_syllables("aquí") == 2
    assert _count_phonetic_syllables("porque") == 2
    assert _count_phonetic_syllables("siguiente") == 3
    assert _count_phonetic_syllables("bienvenidos") == 4
    assert _count_phonetic_syllables("recuerden") == 3
    assert _count_phonetic_syllables("hoy") == 1
    # Hiatus (accented weak vowel or two strong vowels) stays distinct
    assert _count_phonetic_syllables("país") == 2
    assert _count_phonetic_syllables("increíble") == 4
    assert _count_phonetic_syllables("leer") == 2

    # Unstressed Spanish clitics should weigh materially less than content words
    assert _token_speech_weight("que") < _token_speech_weight("casa") * 0.6
    assert _token_speech_weight("a") < _token_speech_weight("todas") * 0.4
    assert _token_speech_weight("y") < _token_speech_weight("bienvenidos") * 0.25


def test_fill_estimated_token_timings_preserves_bracketed_spanish_stage_tags():
    text = "[risas] Es un buen perfume y también puedo oler el tuyo."
    tokens = tokenize_es(text)
    out = fill_estimated_token_timings(30000, 36000, tokens)
    words = [t for t in out if not t["is_punctuation"]]
    risas = words[0]
    es_word = words[1]
    assert risas["surface"] == "risas"
    # Stage tag [risas] should absorb realistic interlude duration (>1.2s) rather than a 350ms word
    assert (risas["end_ms"] - risas["start_ms"]) >= 1200
    assert es_word["start_ms"] >= risas["end_ms"]
    # Monotonic non-overlapping bounds
    for prev_w, cur_w in zip(words, words[1:]):
        assert prev_w["start_ms"] < prev_w["end_ms"] <= cur_w["start_ms"]


def test_partition_tokens_by_sub_cues_ignores_repeated_spanish_clitics_in_prefix():
    # Sentence starts mid-cue C0 ("a todos nos gusta") and continues into C1 ("porque es muy fácil"),
    # while C0's earlier dropped sentence ALSO contained "a todos".
    sub_cues = [
        {"start_ms": 0, "end_ms": 9000, "raw_text": "Hola a todos y a todas. Hoy a todos nos gusta"},
        {"start_ms": 9000, "end_ms": 15000, "raw_text": "porque es muy fácil estudiar español cada día."},
    ]
    sentence = "Hoy a todos nos gusta porque es muy fácil estudiar español."
    tokens = tokenize_es(sentence)
    non_punct = [t for t in tokens if not t["is_punctuation"]]
    spans = _partition_tokens_by_sub_cues(non_punct, sub_cues)
    assert len(spans) == 2
    # "porque" (index 5) must anchor right at C1's start (9000ms)
    assert spans[1][0] == 5
    assert spans[1][2] == 9000

    out = fill_estimated_token_timings(5800, 13800, tokens, sub_cues=sub_cues)
    words = [t for t in out if not t["is_punctuation"]]
    porque = next(w for w in words if w["surface"] == "porque")
    assert porque["start_ms"] == 9000


def test_align_words_to_sentences_handles_coarse_spanish_panel_drift():
    # Simulate an 8-second panel sentence whose estimated start drifted by ~2.7s from actual speech
    sents = [
        PreparedSentence(
            start_ms=10000,
            end_ms=16500,
            text="¿Por qué quieres estudiar español todos los días?",
        )
    ]
    ref_words = [
        TimedWord("por", 12700, 12900, "asr"),
        TimedWord("qué", 12920, 13150, "asr"),
        TimedWord("quieres", 13180, 13600, "asr"),
        TimedWord("estudiar", 13620, 14180, "asr"),
        TimedWord("español", 14200, 14800, "asr"),
        TimedWord("todos", 14820, 15200, "asr"),
        TimedWord("los", 15220, 15420, "asr"),
        TimedWord("días", 15450, 15950, "asr"),
    ]
    cov = align_words_to_sentences(sents, ref_words, lang="es", source_tag="asr")
    assert cov == 1.0
    assert sents[0].start_ms == 12700
    assert sents[0].words[0].start_ms == 12700
    assert sents[0].words[-1].end_ms == 15950


def test_fetch_ytdlp_word_stream_parses_json3_dict(monkeypatch):
    json3_body = {
        "events": [
            {
                "tStartMs": 1000,
                "dDurationMs": 2200,
                "segs": [
                    {"utf8": "Hola"},
                    {"utf8": " amigos", "tOffsetMs": 450},
                    {"utf8": " buenos", "tOffsetMs": 950},
                    {"utf8": " días", "tOffsetMs": 1500},
                ],
            }
        ]
    }

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            return {
                "automatic_captions": {
                    "es": [
                        {
                            "ext": "json3",
                            "url": "https://www.youtube.com/api/timedtext?v=AbCdEfGhIjK&lang=es&fmt=json3",
                        }
                    ]
                }
            }

    class _FakeResp:
        status_code = 200
        text = json.dumps(json3_body)

        def json(self):
            return json3_body

    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", _FakeYDL)
    monkeypatch.setattr(yt_svc, "_httpx_get_youtube", lambda *a, **kw: _FakeResp())

    words = yt_svc._fetch_ytdlp_word_stream("AbCdEfGhIjK", "es")
    assert len(words) == 4
    assert [w.text for w in words] == ["Hola", "amigos", "buenos", "días"]
    assert words[1].start_ms == 1450
    assert words[3].start_ms == 2500


def test_word_timing_healer_falls_back_to_local_asr_when_timedtext_rate_limited(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "healer_es.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.delenv("SLUSHAY_YOUTUBE_PROXY", raising=False)
    db_mod.init_db(db_file)
    monkeypatch.delenv("SLUSHAY_DISABLE_ASR", raising=False)

    now = db_mod.utc_now()
    with db_mod.get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO videos (
                youtube_id, url, title, channel, duration_ms, language_code,
                source_platform, caption_state, word_timing_source, word_timing_coverage,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'es', 'youtube', 'ready', 'estimated', 0.0, ?, ?)
            """,
            ("EsTest12345", "https://www.youtube.com/watch?v=EsTest12345", "Podcast ES", "TestCh", 120000, now, now),
        )
        vid = int(cur.lastrowid)
        s_cur = conn.execute(
            """
            INSERT INTO sentences (
                video_id, seq_index, start_ms, end_ms, text_ru, text_zh,
                timing_source, is_edited, original_text_ru, original_start_ms, original_end_ms
            ) VALUES (?, 0, 1000, 5000, 'Hola a todos bienvenidos', '大家好欢迎', 'estimated', 0, 'Hola a todos bienvenidos', 1000, 5000)
            """,
            (vid,),
        )
        sid = int(s_cur.lastrowid)
        for idx, surf in enumerate(["Hola", "a", "todos", "bienvenidos"]):
            conn.execute(
                """
                INSERT INTO token_occurrences (
                    sentence_id, video_id, token_index, surface, normalized,
                    start_char, end_char, is_punctuation, timing_source
                ) VALUES (?, ?, ?, ?, ?, 0, 1, 0, '')
                """,
                (sid, vid, idx, surf, surf.lower()),
            )

    def fake_429(yt_id, lang, *, proxy=None, status_out=None, allow_in_pytest=False):
        if status_out is not None:
            status_out["error_code"] = "RATE_LIMITED"
        return []

    fake_audio = tmp_path / "fake.m4a"
    fake_audio.write_bytes(b"audio")
    asr_words = [
        TimedWord("Hola", 1200, 1650, "asr", 0.95),
        TimedWord("a", 1660, 1780, "asr", 0.93),
        TimedWord("todos", 1800, 2300, "asr", 0.96),
        TimedWord("bienvenidos", 2350, 3400, "asr", 0.94),
    ]

    monkeypatch.setattr(yt_svc, "retrieve_asr_word_stream", fake_429)
    monkeypatch.setattr(asr_svc, "get_asr_capabilities", lambda: {"available": True})
    monkeypatch.setattr(asr_svc, "_resolve_model_size", lambda *a, **kw: "base")
    monkeypatch.setattr(asr_svc, "_is_model_cached", lambda size: True)
    monkeypatch.setattr(asr_svc, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr_svc, "download_youtube_audio", lambda *a, **kw: (fake_audio, {"duration_ms": 120000}))
    monkeypatch.setattr(asr_svc, "transcribe_audio_with_whisper", lambda *a, **kw: ([], asr_words, 120000, 0.95))

    healer = yt_svc.WordTimingHealer()
    res = healer.heal_once(allow_in_pytest=True, allow_local_asr=True)
    assert res["action"] == "upgraded"
    assert res["word_source"] == "asr"
    assert res["coverage"] == 1.0

    with db_mod.get_conn() as conn:
        v = conn.execute("SELECT word_timing_source, word_timing_coverage FROM videos WHERE id = ?", (vid,)).fetchone()
        assert v["word_timing_source"] == "asr"
        assert v["word_timing_coverage"] == 1.0
        toks = conn.execute(
            "SELECT surface, start_ms, end_ms, timing_source FROM token_occurrences WHERE sentence_id = ? ORDER BY token_index",
            (sid,),
        ).fetchall()
        assert [(t["surface"], t["start_ms"], t["timing_source"]) for t in toks] == [
            ("Hola", 1200, "asr"),
            ("a", 1660, "asr"),
            ("todos", 1800, "asr"),
            ("bienvenidos", 2350, "asr"),
        ]
