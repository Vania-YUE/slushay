"""Generalized multilingual & English podcast regression tests (isolated temp DB, zero live network)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.db import init_db
from app.languages.registry import get_adapter, list_languages
from app.main import app
from app.services import translation as tr_svc
from app.services import youtube as yt_svc
from app.services.captions import ParsedCue, TimedWord, parse_vtt_with_words
from app.services.segmenter import SemanticSentenceSegmenter


def _setup_client(tmp_path: Path, monkeypatch) -> TestClient:
    db_file = tmp_path / "slushay_en_test.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    init_db(db_file)
    return TestClient(app)


def test_english_adapter_tokenization_and_morphology():
    adapter = get_adapter("en")
    assert adapter.language_code == "en"
    assert adapter.capabilities.supportsStressAnnotation is False

    sentence = "Honestly, I don't think it's a well-known fact that we've gone through this."
    toks = [t["surface"] for t in adapter.tokenize(sentence) if not t["is_punctuation"]]
    assert "don't" in toks
    assert "it's" in toks
    assert "well-known" in toks
    assert "we've" in toks

    # Curly apostrophe contractions also stay intact as single tokens
    curly_toks = [t["surface"] for t in adapter.tokenize("She’s won’t stop.") if not t["is_punctuation"]]
    assert curly_toks == ["She’s", "won’t", "stop"]

    # Contraction analysis & irregular verb lemmatization
    a_dont = adapter.analyze_word("don't", sentence)
    assert a_dont["primary"]["lemma"] == "do"
    assert "do not" in a_dont.get("disambiguation_note", "") or "do not" in a_dont["primary"].get("gloss_en", "")

    a_gone = adapter.analyze_word("gone", sentence)
    assert a_gone["primary"]["lemma"] == "go"

    a_well = adapter.analyze_word("well-known", sentence)
    assert a_well["primary"]["lemma"] == "well-known"

    # Colloquial / phrasal detection
    colloq = adapter.detect_expressions("At the end of the day, it's kind of hard to figure out.")
    exprs = {c["expression"] for c in colloq}
    assert "at the end of the day" in exprs
    assert any("kind of" in e for e in exprs)
    assert "figure out" in exprs


def test_english_vtt_word_alignment_keeps_contractions_monotonic():
    vtt = """WEBVTT

00:00:01.000 --> 00:00:05.000
I <00:00:01.200><c>don't</c> <00:00:01.700><c>think</c> <00:00:02.100><c>it's</c> <00:00:02.600><c>well-known</c> <00:00:03.400><c>yet.</c>
"""
    cues, words = parse_vtt_with_words(vtt)
    assert len(cues) == 1
    assert [w.text for w in words] == ["I", "don't", "think", "it's", "well-known", "yet."]

    sents = SemanticSentenceSegmenter("en").segment(cues, words, strict_words=False)
    assert len(sents) == 1
    assert len(sents[0].words) == 6
    assert [w.text for w in sents[0].words] == ["I", "don't", "think", "it's", "well-known", "yet."]
    # Strictly monotonic & non-overlapping
    for a, b in zip(sents[0].words, sents[0].words[1:]):
        assert a.start_ms < a.end_ms <= b.start_ms


def test_english_srt_import_primary_track_and_dictionaries(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)

    # Languages & English dictionaries seeded cleanly
    langs = {item["language_code"] for item in client.get("/api/languages").json()}
    assert {"ru", "en", "es"}.issubset(langs)

    en_dicts = client.get("/api/dictionaries", params={"language_code": "en"}).json()
    assert len(en_dicts) >= 5
    assert any("Cambridge" in d["name"] for d in en_dicts)

    # Seed built-in English sample lesson
    seeded = client.post("/api/videos/seed-sample", params={"language_code": "en"})
    assert seeded.status_code == 200
    vid = seeded.json()["id"]
    assert seeded.json()["language_code"] == "en"

    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["video"]["language_code"] == "en"
    assert len(detail["sentences"]) == 5
    # Verify contractions & hyphenated words stayed intact in persisted tokens
    all_surfaces = {t["surface"] for s in detail["sentences"] for t in s["tokens"] if not t["is_punctuation"]}
    assert "didn't" in all_surfaces
    assert "well-known" in all_surfaces
    assert "Don't" in all_surfaces
    # Verify English translated_count uses text_zh only (no text_en required)
    vlist = client.get("/api/videos", params={"language_code": "en"}).json()
    assert len(vlist) == 1
    assert vlist[0]["translated_count"] == 5

    # Re-importing English primary SRT with track_lang="en" MUST be treated as primary, NOT auxiliary!
    srt = """1
00:00:00,000 --> 00:00:03,000
You've got to figure out what's next.

2
00:00:03,200 --> 00:00:06,500
It's a well-known London podcast.
"""
    imp = client.post(
        f"/api/videos/{vid}/captions/import",
        json={"content": srt, "format": "srt", "track_lang": "en", "replace_existing": True},
    )
    assert imp.status_code == 200
    assert imp.json()["is_primary"] is True
    assert imp.json()["sentences"] == 2

    # Resegment & restore-raw-cues must find primary English raw_cues!
    restored = client.post(f"/api/videos/{vid}/restore-raw-cues")
    assert restored.status_code == 200
    assert restored.json()["restored_sentences"] == 2


def test_auto_language_detection_resolves_english_and_isolates_corpus(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)

    # Mock YouTube retrieval to return an auto-detected en-GB podcast bundle
    def _fake_retrieve(yt_id: str, lang: str):
        assert lang == "auto"
        cues = [
            ParsedCue(0, 0, 3200, "Honestly, I don't think it's too late."),
            ParsedCue(1, 3400, 6800, "We're recording a well-known show in London."),
        ]
        words = [
            TimedWord("Honestly,", 0, 600, "caption", 0.95),
            TimedWord("I", 650, 800, "caption", 0.95),
            TimedWord("don't", 850, 1200, "caption", 0.95),
            TimedWord("think", 1250, 1650, "caption", 0.95),
            TimedWord("it's", 1700, 2000, "caption", 0.95),
            TimedWord("too", 2050, 2400, "caption", 0.95),
            TimedWord("late.", 2450, 3100, "caption", 0.95),
        ]
        sents = SemanticSentenceSegmenter("en").segment(cues, words, strict_words=False)
        ctx = yt_svc._ACTIVE_JOB_CTX.get() or {}
        return yt_svc.TrackBundle(
            video_id=yt_id,
            course_lang="en",
            language_code="en-GB",
            is_generated=False,
            extractor_level="L1_manual",
            title="London Podcast Interview",
            channel="UK Podcast",
            duration_ms=7000,
            raw_cues=cues,
            sentences=sents,
            verification_summary="YouTube 人工字幕 (en-GB)",
            word_timing_source="caption",
            word_timing_coverage=0.5,
            job_id=str(ctx.get("job_id") or ""),
        )

    async def _fake_tr_batch(texts: list[str], source_lang: str, target_lang: str, **kwargs):
        # Verify English videos NEVER invoke redundant en->en translation!
        assert source_lang == "en"
        assert target_lang == "zh-CN"
        return [f"中文译文：{t[:12]}" for t in texts]

    monkeypatch.setattr(yt_svc, "retrieve", _fake_retrieve)
    monkeypatch.setattr(tr_svc, "translate_free_gtx_batch", _fake_tr_batch)

    resp = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "language_code": "auto"},
    )
    assert resp.status_code == 200
    vid = resp.json()["id"]

    # FastAPI TestClient executes BackgroundTasks synchronously before returning
    status = client.get(f"/api/videos/{vid}/captions/status").json()
    assert status["language_code"] == "en"
    assert status["state"] == "ready"
    assert status["sentence_count"] == 2
    assert status["translated_count"] == 2

    detail = client.get(f"/api/videos/{vid}").json()
    assert detail["video"]["language_code"] == "en"
    assert detail["sentences"][0]["text_zh"].startswith("中文译文：")
    assert detail["sentences"][0]["text_en"] == ""

    # Corpus isolation: add one English item and one Russian item, filter cleanly
    c_en = client.post(
        "/api/corpus/items",
        json={"language_code": "en", "item_type": "word", "text_ru": "well-known", "meaning_zh": "知名的"},
    )
    c_ru = client.post(
        "/api/corpus/items",
        json={"language_code": "ru", "item_type": "word", "text_ru": "привет", "meaning_zh": "你好"},
    )
    assert c_en.status_code == 200 and c_ru.status_code == 200

    only_en = client.get("/api/corpus/items", params={"language_code": "en"}).json()
    only_ru = client.get("/api/corpus/items", params={"language_code": "ru"}).json()
    assert [i["text_ru"] for i in only_en] == ["well-known"]
    assert [i["text_ru"] for i in only_ru] == ["привет"]


def test_detect_auto_lang_helpers():
    # ASR track takes precedence as spoken language ground truth over manual translation tracks
    tracks = [
        SimpleNamespace(language_code="zh-Hans", is_generated=False),
        SimpleNamespace(language_code="en-GB", is_generated=True),
        SimpleNamespace(language_code="ru", is_generated=False),
    ]
    assert yt_svc._detect_auto_lang_from_yta(tracks) == "en"

    info = {
        "language": "en-US",
        "automatic_captions": {"en-orig": [], "zh-Hans": []},
        "subtitles": {"ru": []},
    }
    assert yt_svc._detect_auto_lang_from_ytdlp(info) == "en"


def test_english_translation_validation_and_no_en_to_en():
    assert tr_svc.is_valid_translation("Honestly, I don't think so.", "Honestly, I don't think so.", "en", "zh-CN") is False
    assert tr_svc.is_valid_translation("Honestly, I don't think so.", "老实说，我不这么认为。", "en", "zh-CN") is True
    # en -> en short-circuits without network
    res = asyncio.run(tr_svc.translate_free_gtx_batch(["Hello world"], "en", "en"))
    assert res == [""]
