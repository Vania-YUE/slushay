from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.languages.registry import get_adapter
from app.main import app
from app.routers.captions import (
    _timed_tokens_for_text,
    ingest_sentences_for_video,
    raw_rows,
    raw_words,
    time_signature,
    timed_tokens,
)
from app.services import translation, youtube as yt
from app.services.asr import _coalesce_whisper_segment_words
from app.services.captions import ParsedCue, PreparedSentence, TimedWord
from app.services.segmenter import SemanticSentenceSegmenter, SentenceIntegrityValidator


def _w(word: str, start: float, end: float, prob: float = 0.92):
    return SimpleNamespace(word=word, start=start, end=end, probability=prob)


def test_coalesce_whisper_segment_words_merges_subwords_without_crossing_spaces():
    seg_words = [
        _w(" It", 0.00, 0.12, 0.90),
        _w("'s", 0.12, 0.25, 0.86),
        _w(" a", 0.26, 0.35, 0.98),
        _w(" well", 0.36, 0.60, 0.95),
        _w("-known", 0.60, 0.90, 0.91),
        _w(" 30", 0.92, 1.15, 0.93),
        _w("-year", 1.15, 1.40, 0.89),
        _w("-old", 1.40, 1.65, 0.94),
        _w(" method,", 1.68, 2.10, 0.96),
        _w(" don", 2.12, 2.30, 0.88),
        _w("'t", 2.30, 2.45, 0.92),
        _w(" save", 2.48, 2.80, 0.95),
        _w(" 50", 2.82, 3.10, 0.94),
        _w("%.", 3.10, 3.30, 0.90),
    ]
    coalesced = _coalesce_whisper_segment_words(seg_words)
    assert [t for t, _, _, _ in coalesced] == [
        "It's",
        "a",
        "well-known",
        "30-year-old",
        "method,",
        "don't",
        "save",
        "50%.",
    ]
    assert coalesced[0][1] == 0 and coalesced[0][2] == 250
    assert coalesced[2][1] == 360 and coalesced[2][2] == 900
    assert coalesced[3][1] == 920 and coalesced[3][2] == 1650
    assert coalesced[-1][1] == 2820 and coalesced[-1][2] == 3300

    # Russian hyphenated words + trailing whitespace boundary + music tag cleanup
    ru_words = [
        _w("Это ", 0.0, 0.3, 0.95),
        _w("по", 0.32, 0.5, 0.92),
        _w("-русски", 0.5, 0.9, 0.94),
        _w(" [музыка]", 0.95, 1.1, 0.50),
        _w(" 50", 1.15, 1.4, 0.91),
        _w(" %", 1.45, 1.6, 0.88),
    ]
    ru_out = _coalesce_whisper_segment_words(ru_words)
    assert [t for t, _, _, _ in ru_out] == ["Это", "по-русски", "50", "%"]


def test_align_split_timed_words_for_en_ru_es_compounds_and_symbols():
    # English: contractions, multi-hyphens, BPE sub-atom ('30'+'s'), repeated standalone 'It',
    # punctuation-split contraction ("don"+"'"+"t"), em-dash without space, and number+symbol.
    en_text = "It's a well-known 30-year-old 30s method; don't—won't, It saves 50% at 7:30."
    en_raw = [
        "It", "'s", "a", "well", "-known", "30", "-year", "-old", "30", "s",
        "method;", "don", "'", "t", "won", "'t", "It", "saves", "50", "%", "at", "7:30",
    ]
    en_words = [TimedWord(t, i * 200, i * 200 + 180, "asr", 0.9) for i, t in enumerate(en_raw)]
    parts, mapping = _timed_tokens_for_text(get_adapter("en"), en_text, en_words)
    assert [parts[i]["surface"] for i in sorted(mapping)] == [
        "It's", "a", "well-known", "30-year-old", "30s", "method",
        "don't", "won't", "It", "saves", "50", "%", "at", "7:30",
    ]
    # Verify merged span bounds cover first-piece start through last-piece end monotonically
    vals = [mapping[i] for i in sorted(mapping)]
    assert vals[0].start_ms == 0 and vals[0].end_ms == 380  # It + 's
    assert vals[3].start_ms == 1000 and vals[3].end_ms == 1580  # 30 + -year + -old
    assert vals[4].start_ms == 1600 and vals[4].end_ms == 1980  # 30 + s
    assert all(a.start_ms < a.end_ms <= b.start_ms for a, b in zip(vals, vals[1:]))
    assert all(en_text[t["start_char"]:t["end_char"]] == t["surface"] for t in parts)

    # Russian: hyphenated compounds (по-русски, что-нибудь) + % + decimal
    ru_text = "Он говорит по-русски и что-нибудь о 50%."
    ru_raw = ["Он", "говорит", "по", "-русски", "и", "что", "-", "нибудь", "о", "50", "%."]
    ru_words = [TimedWord(t, i * 220, i * 220 + 200, "asr", 0.91) for i, t in enumerate(ru_raw)]
    ru_parts, ru_map = _timed_tokens_for_text(get_adapter("ru"), ru_text, ru_words)
    assert [ru_parts[i]["surface"] for i in sorted(ru_map)] == [
        "Он", "говорит", "по-русски", "и", "что-нибудь", "о", "50", "%.",
    ]
    assert all(ru_text[t["start_char"]:t["end_char"]] == t["surface"] for t in ru_parts)

    # Spanish: hyphenated word + inverted punct + percentage
    es_text = "¿Es un método anti-estrés al 50%?"
    es_raw = ["Es", "un", "método", "anti", "-estrés", "al", "50", "%"]
    es_words = [TimedWord(t, i * 220, i * 220 + 200, "asr", 0.93) for i, t in enumerate(es_raw)]
    es_parts, es_map = _timed_tokens_for_text(get_adapter("es"), es_text, es_words)
    assert [es_parts[i]["surface"] for i in sorted(es_map)] == [
        "Es", "un", "método", "anti", "estrés", "al", "50", "%",
    ]


def test_strict_422_guard_rejects_genuine_mismatches_with_split_words(tmp_path, monkeypatch):
    db_path = tmp_path / "strict_guard.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    init_db(db_path)

    bad_cases = [
        # Wrong lexical content ("It" + "is" != "It's")
        (
            "en",
            "It's good.",
            [
                TimedWord("It", 0, 120, "asr", 0.9),
                TimedWord("is", 120, 240, "asr", 0.9),
                TimedWord("good", 260, 480, "asr", 0.9),
            ],
        ),
        # Missing contraction suffix ("It" != "It's")
        (
            "en",
            "It's good.",
            [
                TimedWord("It", 0, 120, "asr", 0.9),
                TimedWord("good", 260, 480, "asr", 0.9),
            ],
        ),
        # Mixed timing sources cannot be merged into one token
        (
            "en",
            "It's good.",
            [
                TimedWord("It", 0, 120, "asr", 0.9),
                TimedWord("'s", 120, 240, "caption", 0.9),
                TimedWord("good", 260, 480, "asr", 0.9),
            ],
        ),
        # Cross-space merge still forbidden
        (
            "ru",
            "Поезд в 7 30.",
            [
                TimedWord("Поезд", 0, 200, "asr", 0.9),
                TimedWord("в", 220, 320, "asr", 0.9),
                TimedWord("7:30", 350, 700, "asr", 0.9),
            ],
        ),
    ]

    for idx, (lang, text, words) in enumerate(bad_cases):
        with get_conn() as conn:
            now = utc_now()
            vid = conn.execute(
                """
                INSERT INTO main.videos(youtube_id, url, title, language_code, caption_job, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (f"badcase000{idx}", f"https://example.com/{idx}", f"Bad {idx}", lang, f"job-{idx}", now, now),
            ).lastrowid
        bundle = yt.TrackBundle(
            video_id=f"badcase000{idx}",
            course_lang=lang,
            language_code=lang,
            is_generated=True,
            extractor_level="bilibili_local_asr",
            duration_ms=2000,
            raw_cues=[ParsedCue(0, 0, 1000, text)],
            sentences=[PreparedSentence(0, 1000, text, [0], words, "asr")],
            job_id=f"job-{idx}",
            word_timing_source="asr",
        )
        with pytest.raises(Exception) as exc_info:
            ingest_sentences_for_video(vid, "", track_lang=lang, bundle=bundle)
        assert getattr(exc_info.value, "status_code", None) == 422


def test_end_to_end_asr_split_words_ingest_and_resegment_en_ru(tmp_path, monkeypatch):
    """End-to-end isolated DB regression: split ASR TimedWords across EN and RU pass
    SemanticSentenceSegmenter, strict 422 import gate, token persistence, and semantic upgrade."""
    db_path = tmp_path / "asr_e2e.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    init_db(db_path)

    async def fake_translate(texts, lang, target):
        return [f"[{target}] {t}" for t in texts]

    monkeypatch.setattr(translation, "translate_free_gtx_batch", fake_translate)
    client = TestClient(app)

    scenarios = [
        (
            "en",
            "en_asr_demo_01",
            [
                ParsedCue(0, 0, 2600, "It's a well-known 30-year-old method."),
                ParsedCue(1, 2700, 5200, "Don't you think it saves 50%?"),
            ],
            [
                TimedWord("It", 0, 140, "asr", 0.91),
                TimedWord("'s", 140, 280, "asr", 0.89),
                TimedWord("a", 300, 420, "asr", 0.98),
                TimedWord("well", 440, 720, "asr", 0.94),
                TimedWord("-known", 720, 1050, "asr", 0.92),
                TimedWord("30", 1080, 1300, "asr", 0.93),
                TimedWord("-year", 1300, 1550, "asr", 0.90),
                TimedWord("-old", 1550, 1800, "asr", 0.95),
                TimedWord("method.", 1850, 2500, "asr", 0.97),
                TimedWord("Don", 2750, 2950, "asr", 0.91),
                TimedWord("'t", 2950, 3120, "asr", 0.89),
                TimedWord("you", 3150, 3350, "asr", 0.96),
                TimedWord("think", 3380, 3700, "asr", 0.95),
                TimedWord("it", 3740, 3900, "asr", 0.97),
                TimedWord("saves", 3920, 4350, "asr", 0.96),
                TimedWord("50", 4380, 4700, "asr", 0.95),
                TimedWord("%?", 4700, 5100, "asr", 0.91),
            ],
            {"It's", "well-known", "30-year-old", "Don't"},
        ),
        (
            "ru",
            "ru_asr_demo_01",
            [
                ParsedCue(0, 0, 2600, "Он говорит по-русски и что-нибудь ещё."),
                ParsedCue(1, 2700, 4800, "Это стоит 50%."),
            ],
            [
                TimedWord("Он", 0, 180, "asr", 0.95),
                TimedWord("говорит", 200, 620, "asr", 0.96),
                TimedWord("по", 650, 820, "asr", 0.92),
                TimedWord("-русски", 820, 1320, "asr", 0.94),
                TimedWord("и", 1350, 1480, "asr", 0.98),
                TimedWord("что", 1500, 1750, "asr", 0.93),
                TimedWord("-нибудь", 1750, 2150, "asr", 0.91),
                TimedWord("ещё.", 2180, 2550, "asr", 0.95),
                TimedWord("Это", 2750, 3050, "asr", 0.96),
                TimedWord("стоит", 3080, 3550, "asr", 0.95),
                TimedWord("50", 3600, 4100, "asr", 0.94),
                TimedWord("%.", 4100, 4600, "asr", 0.90),
            ],
            {"по-русски", "что-нибудь"},
        ),
    ]

    for lang, ytid, cues, words, expected_compounds in scenarios:
        sentences = SemanticSentenceSegmenter(lang).segment(cues, words, strict_words=True)
        assert SentenceIntegrityValidator().validate(cues, sentences, words)["ok"]

        with get_conn() as conn:
            now = utc_now()
            vid = conn.execute(
                """
                INSERT INTO main.videos(youtube_id, url, title, language_code, caption_job, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ytid, f"https://www.bilibili.com/video/{ytid}", f"ASR {lang}", lang, f"job-{ytid}", now, now),
            ).lastrowid

        bundle = yt.TrackBundle(
            video_id=ytid,
            course_lang=lang,
            language_code=lang,
            is_generated=True,
            extractor_level="bilibili_local_asr",
            title=f"ASR {lang}",
            duration_ms=5500,
            raw_cues=cues,
            sentences=sentences,
            verification_summary="bilibili · ASR",
            word_timing_source="asr",
            word_timing_coverage=1.0,
            job_id=f"job-{ytid}",
        )
        res = ingest_sentences_for_video(vid, "", track_lang=lang, bundle=bundle)
        assert res["sentences"] == len(sentences)

        with get_conn() as conn:
            stored = [w for _, w in timed_tokens(conn, vid)]
            backup = raw_words(raw_rows(conn, vid))
            assert time_signature(stored) == time_signature(backup)
            stored_surfaces = {w.text for w in stored}
            assert expected_compounds.issubset(stored_surfaces)
            assert all(a.start_ms < a.end_ms <= b.start_ms for a, b in zip(stored, stored[1:]))

        # Re-segmentation preview & semantic upgrade must remain 100% consistent
        preview = client.post(f"/api/videos/{vid}/upgrade-preview").json()
        assert preview["integrity_ok"] is True, preview["integrity_issues"]
        upgrade = client.post(f"/api/videos/{vid}/resegment-semantic", json={})
        assert upgrade.status_code == 200, upgrade.text
