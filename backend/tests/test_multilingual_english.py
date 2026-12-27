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


def test_en_es_curated_acronyms_case_safety_and_free_mt_prep(tmp_path: Path, monkeypatch):
    _setup_client(tmp_path, monkeypatch)
    en_adapter = get_adapter("en")
    es_adapter = get_adapter("es")

    # LLM / LLMs / lowercased llm resolve to 大语言模型, never garbled SI-unit strings
    for form in ("LLM", "LLMs", "llm"):
        an = en_adapter.analyze_word(form, "Each LLM can help with coding.")
        assert an["primary"]["lemma"] == "LLM"
        assert "大语言模型" in an["primary"]["gloss_zh"]

        tr = asyncio.run(
            tr_svc.translate_text(
                text=form,
                source_lang="en",
                translation_type="word",
                lemma=an["primary"]["lemma"],
                allow_mock=True,
                allow_web_fallback=True,
                builtin_only=True,
            )
        )
        assert "大语言模型" in tr["zh"]
        assert "兆" not in tr["zh"]
        assert tr["is_mock"] is False

    # Case-sensitive guard: uppercase US / IT are acronyms, lowercase us / it stay ordinary words
    assert "美国" in en_adapter.analyze_word("US")["primary"]["gloss_zh"]
    assert en_adapter.analyze_word("us")["primary"]["gloss_zh"] == ""
    assert "信息技术" in en_adapter.analyze_word("IT")["primary"]["gloss_zh"]
    assert en_adapter.analyze_word("it")["primary"]["gloss_zh"] == ""
    # Unknown uppercase acronyms keep uppercase stem lemma
    assert en_adapter.analyze_word("TPUs")["primary"]["lemma"] == "TPU"

    # Spanish acronyms & diacritic isolation
    assert "人工智能" in es_adapter.analyze_word("IA")["primary"]["gloss_zh"]
    assert "大语言模型" in es_adapter.analyze_word("LLM")["primary"]["gloss_zh"]
    assert es_adapter.analyze_word("si")["primary"]["lemma"] == "si"
    assert es_adapter.analyze_word("sí")["primary"]["lemma"] == "sí"

    # Suspicious Youdao junk filter & free-MT acronym disambiguation
    assert tr_svc._is_suspicious_youdao_gloss("LLM", "兆；模；毫；米") is True
    assert tr_svc._is_suspicious_youdao_gloss("llm", "拉丁字母表中的一个字母，叫做ash") is True
    assert tr_svc._is_suspicious_youdao_gloss("table", "桌子") is False
    assert "large language models" in tr_svc._prepare_en_for_free_mt("We use LLMs for coding.")
    assert "large language model" in tr_svc._prepare_en_for_free_mt("Each LLM can help.")
    assert "large language model" not in tr_svc._prepare_en_for_free_mt("She earned her LLM at Harvard Law School.")
    assert "artificial general intelligence" in tr_svc._prepare_en_for_free_mt("When will AGI arrive?")


def test_en_es_natural_semantic_segmentation_splits_long_runons():
    from app.services.captions import clean_caption_text
    from app.services.segmenter import SentenceIntegrityValidator

    en_raw = (
        "So um coding is obviously dead center call centers parts of sales marketing "
        "it's actually we find that the most useful way to do it is look at tasks "
        "as opposed to entire occupations so every job is a bundle of tasks "
        "like um you know Jeff Hinton the famous uh uh deep learning"
    )
    en_clean = clean_caption_text(en_raw)
    assert " um " not in f" {en_clean.lower()} "
    assert " uh " not in f" {en_clean.lower()} "

    en_tokens = en_clean.split()
    en_words = [
        TimedWord(w, i * 350, i * 350 + 310, "caption", 0.95)
        for i, w in enumerate(en_tokens)
    ]
    en_cues = [ParsedCue(0, 0, len(en_tokens) * 350, en_clean)]
    en_segs = SemanticSentenceSegmenter("en").segment(en_cues, en_words)
    assert len(en_segs) >= 3
    assert all(len(s.text.split()) <= 24 for s in en_segs)
    check_en = SentenceIntegrityValidator().validate(en_cues, en_segs, en_words)
    assert check_en["ok"] is True, check_en

    es_raw = (
        "Bueno emm hoy vamos a hablar sobre cómo funciona la inteligencia artificial en la educación "
        "porque muchas escuelas están cambiando sus métodos pero todavía hay profesores que prefieren "
        "las clases tradicionales aunque los estudiantes usan herramientas digitales todos los días "
        "entonces tenemos que encontrar un equilibrio"
    )
    es_clean = clean_caption_text(es_raw)
    assert " emm " not in f" {es_clean.lower()} "
    es_tokens = es_clean.split()
    es_words = [
        TimedWord(w, i * 360, i * 360 + 320, "caption", 0.94)
        for i, w in enumerate(es_tokens)
    ]
    es_cues = [ParsedCue(0, 0, len(es_tokens) * 360, es_clean)]
    es_segs = SemanticSentenceSegmenter("es").segment(es_cues, es_words)
    assert len(es_segs) >= 3
    assert all(len(s.text.split()) <= 24 for s in es_segs)
    check_es = SentenceIntegrityValidator().validate(es_cues, es_segs, es_words)
    assert check_es["ok"] is True, check_es

    # Hybrid video: global punctuation >= 3% (is_punctuated=True) still splits local unpunctuated run at clause starters
    hybrid_cues = [
        ParsedCue(0, 0, 2000, "Hello everyone."),
        ParsedCue(1, 2200, 4200, "Welcome back."),
        ParsedCue(2, 4400, 6400, "Let us begin."),
        ParsedCue(3, 6600, 24000, en_clean),
    ]
    hybrid_segs = SemanticSentenceSegmenter("en").segment(hybrid_cues)
    # First 3 punctuated sentences stay intact, and the unpunctuated 4th run splits cleanly into >= 3 clauses (<= 20 words each)
    assert [s.text for s in hybrid_segs[:3]] == ["Hello everyone.", "Welcome back.", "Let us begin."]
    tail_segs = hybrid_segs[3:]
    assert len(tail_segs) >= 3
    assert all(len(s.text.split()) <= 20 for s in tail_segs)
    assert tail_segs[1].text.startswith("it's actually")
    assert SentenceIntegrityValidator().validate(hybrid_cues, hybrid_segs)["ok"] is True


def test_filler_words_stripped_across_json3_vtt_and_reading_rows():
    from app.services.captions import clean_caption_text, parse_json3_payload, parse_srv3_payload
    from app.services.segmenter import SentenceIntegrityValidator
    from app.services.study_rows import reading_rows

    # Protected expressions never stripped: uh-huh, uh-oh, measurements (5 um / 5 mm), all-caps UM/UH, Spanish ¿eh?, Russian ум
    assert clean_caption_text("Uh-huh, I saw 5 um and 5 mm samples at UM and UH.") == "Uh-huh, I saw 5 um and 5 mm samples at UM and UH."
    assert clean_caption_text("Bueno, emm, ¿eh? creo que ehh vamos.") == "Bueno, ¿eh? creo que vamos."
    assert clean_caption_text("Ум человека и эээ ммм решение.") == "Ум человека и решение."
    assert clean_caption_text("Um, coding is, uh, really useful.") == "Coding is, really useful."

    # json3 word stream drops filler segments cleanly while keeping exact remaining timestamps monotonic
    payload = {
        "events": [
            {
                "tStartMs": 1000,
                "dDurationMs": 3000,
                "segs": [
                    {"utf8": "So", "tOffsetMs": 0},
                    {"utf8": " um", "tOffsetMs": 300},
                    {"utf8": " coding", "tOffsetMs": 700},
                    {"utf8": " uh", "tOffsetMs": 1200},
                    {"utf8": " works", "tOffsetMs": 1600},
                ],
            }
        ]
    }
    cues, words = parse_json3_payload(payload)
    assert [c.text for c in cues] == ["So coding works"]
    assert [w.text for w in words] == ["So", "coding", "works"]
    assert [w.start_ms for w in words] == [1000, 1700, 2600]
    segs = SemanticSentenceSegmenter("en").segment(cues, words)
    assert SentenceIntegrityValidator().validate(cues, segs, words)["ok"] is True

    # srv3 drops filler segments identically
    srv3 = '<transcript><p t="1000" d="2500"><s t="0">We</s><s t="400"> um</s><s t="900"> build</s></p></transcript>'
    s_cues, s_words = parse_srv3_payload(srv3)
    assert [c.text for c in s_cues] == ["We build"]
    assert [w.text for w in s_words] == ["We", "build"]

    # Non-destructive reading_rows hides legacy stored um/uh tokens and leaked um in zh cleanly
    legacy_row = {
        "id": 1,
        "start_ms": 1000,
        "end_ms": 4000,
        "text_ru": "So, um, coding works.",
        "text_zh": "所以um编码有效。",
        "text_en": "",
        "tokens": [
            {"id": 1, "surface": "So", "start_char": 0, "end_char": 2, "is_punctuation": False, "start_ms": 1000, "end_ms": 1300},
            {"id": 2, "surface": ",", "start_char": 2, "end_char": 3, "is_punctuation": True, "start_ms": None, "end_ms": None},
            {"id": 3, "surface": "um", "start_char": 4, "end_char": 6, "is_punctuation": False, "start_ms": 1350, "end_ms": 1600},
            {"id": 4, "surface": ",", "start_char": 6, "end_char": 7, "is_punctuation": True, "start_ms": None, "end_ms": None},
            {"id": 5, "surface": "coding", "start_char": 8, "end_char": 14, "is_punctuation": False, "start_ms": 1700, "end_ms": 2200},
            {"id": 6, "surface": "works", "start_char": 15, "end_char": 20, "is_punctuation": False, "start_ms": 2250, "end_ms": 2800},
            {"id": 7, "surface": ".", "start_char": 20, "end_char": 21, "is_punctuation": True, "start_ms": None, "end_ms": None},
        ],
    }
    view = reading_rows([legacy_row], "en")
    assert len(view) == 1
    assert view[0]["text_ru"] == "So, coding works."
    assert view[0]["text_zh"] == "所以编码有效。"
    assert [t["surface"] for t in view[0]["tokens"]] == ["So", ",", "coding", "works", "."]


def test_resegment_semantic_upgrades_legacy_long_en_video_and_strips_fillers(tmp_path: Path, monkeypatch):
    from app.db import get_conn, utc_now
    from app.routers import captions as cap_router
    from app.services.captions import PreparedSentence

    client = _setup_client(tmp_path, monkeypatch)
    now = utc_now()
    long_text = (
        "So um coding is obviously dead center call centers parts of sales marketing "
        "it's actually we find that the most useful way to do it is look at tasks "
        "as opposed to entire occupations so every job is a bundle of tasks "
        "like um you know Jeff Hinton the famous uh uh deep learning"
    )
    raw_cue_text = long_text + " Uh, please."
    raw_toks = raw_cue_text.split()
    words = [TimedWord(w, i * 320, i * 320 + 280, "caption", 0.95) for i, w in enumerate(raw_toks)]

    with get_conn() as conn:
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, caption_job, created_at, updated_at)
               VALUES ('enlegacy001', 'https://www.youtube.com/watch?v=enlegacy001', 'Legacy EN', 'en', 'job1', ?, ?)""",
            (now, now),
        ).lastrowid
    split_n = len(long_text.split())
    bundle = yt_svc.TrackBundle(
        video_id="enlegacy001",
        course_lang="en",
        language_code="en",
        is_generated=True,
        extractor_level="mock",
        raw_cues=[ParsedCue(0, 0, len(raw_toks) * 320, raw_cue_text)],
        sentences=[
            PreparedSentence(0, split_n * 320, long_text, [0], words[:split_n], "caption"),
            PreparedSentence(split_n * 320, len(raw_toks) * 320, "Uh, please.", [0], words[split_n:], "caption"),
        ],
        job_id="job1",
    )
    cap_router.ingest_sentences_for_video(vid, "", bundle=bundle)

    async def _fake_batch(texts: list[str], source_lang: str, target_lang: str, **kwargs):
        assert source_lang == "en" and target_lang == "zh-CN"
        return [f"新译文{i + 1}" for i, _ in enumerate(texts)]

    monkeypatch.setattr(tr_svc, "translate_free_gtx_batch", _fake_batch)
    up = client.post(f"/api/videos/{vid}/resegment-semantic", json={"retranslate": True})
    assert up.status_code == 200, up.text
    info = up.json()
    assert info["before_sentences"] == 2
    assert info["after_sentences"] >= 4
    assert info["retranslated_count"] == info["after_sentences"]

    detail = client.get(f"/api/videos/{vid}?study=true").json()
    assert len(detail["sentences"]) == info["after_sentences"]
    for s in detail["sentences"]:
        assert " um " not in f" {s['text_ru'].lower()} "
        assert " uh " not in f" {s['text_ru'].lower()} "
        assert len(s["text_ru"].split()) <= 24
        assert s["text_zh"].startswith("新译文")
