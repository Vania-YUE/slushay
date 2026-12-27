from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import export_backup, init_db, restore_backup
from app.main import app
from app.languages.registry import get_adapter
from app.services.captions import (
    CaptionParseError,
    align_translation_by_interval,
    parse_captions,
    resegment_raw_cues,
)
from app.services.russian_nlp import analyze_word, detect_colloquial_expressions
from app.services.russian_stress import LEXICON as RU_STRESS_LEXICON
from app.services.translation import translate_text

_SKIP_NO_STRESS_LEXICON = pytest.mark.skipif(
    not RU_STRESS_LEXICON.exists(),
    reason="Requires offline Russian stress lexicon (data/ru_stress_lexicon.db)",
)


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setattr("app.routers.videos.enqueue", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.youtube.enqueue", lambda *args, **kwargs: None)
    init_db(db_file)
    return db_file


def test_unknown_api_route_returns_404():
    client = TestClient(app)
    res = client.get("/api/nonexistent")
    assert res.status_code == 404
    assert res.json()["detail"].lower() == "not found"


def test_srt_vtt_and_error_handling():
    srt = (
        "1\n00:00:01,000 --> 00:00:04,500\nЯ познакомился с интересным человеком.\n\n"
        "2\n00:00:04,000 --> 00:00:08,000\nВ Москве живёт много людей.\n"
    )
    fmt, cues = parse_captions(srt, "auto")
    assert fmt == "srt"
    assert len(cues) == 2
    assert cues[0].start_ms == 1000 and cues[0].end_ms == 4500

    vtt = "WEBVTT\n\n00:00:01.250 --> 00:00:03.500\nОна хорошо говорит по-русски.\n"
    fmt2, cues2 = parse_captions(vtt, "auto")
    assert fmt2 == "vtt"
    assert cues2[0].start_ms == 1250

    with pytest.raises(CaptionParseError):
        parse_captions("broken subtitle without timestamps", "srt")

    with pytest.raises(CaptionParseError):
        parse_captions("invalid subtitle text", "auto")


def test_interval_alignment_different_line_counts():
    sentences = [
        {"id": 1, "start_ms": 1000, "end_ms": 5000},
        {"id": 2, "start_ms": 6000, "end_ms": 10000},
    ]
    _, zh_cues = parse_captions(
        "1\n00:00:01,000 --> 00:00:02,800\n第一前半句\n\n"
        "2\n00:00:02,900 --> 00:00:04,800\n第一后半句\n\n"
        "3\n00:00:06,200 --> 00:00:09,500\n第二句\n",
        "srt",
    )
    aligned = align_translation_by_interval(sentences, zh_cues)
    assert aligned[1] == "第一前半句 第一后半句"
    assert aligned[2] == "第二句"


@_SKIP_NO_STRESS_LEXICON
def test_poc3_russian_morphology_and_homographs():
    r1 = analyze_word("человеком", "Я познакомился с интересным человеком.")
    assert r1["primary"]["lemma"] == "человек"
    assert r1["primary"]["case"] == "ablt"
    assert len(r1["paradigm"]) > 5

    r2 = analyze_word("людей", "В Москве живёт много людей.")
    assert r2["primary"]["lemma"] == "человек"
    assert r2["primary"]["case"] == "gent"

    r3 = analyze_word("познакомился", "Я познакомился с интересным человеком.")
    assert r3["primary"]["lemma"] == "познакомиться"
    assert r3["primary"]["aspect"] == "perf"
    assert r3["primary"]["reflexive"] is True

    r4 = analyze_word("оказались", "Мы оказались в сложной ситуации.")
    assert r4["primary"]["lemma"] == "оказаться"
    assert r4["primary"]["aspect"] == "perf"

    # Homograph плачу without context -> ambiguous with all candidates preserved
    r_amb = analyze_word("плачу", "")
    cand_lemmas = {c["lemma"] for c in r_amb["candidates"]}
    assert {"платить", "плакать"}.issubset(cand_lemmas)
    assert r_amb["is_ambiguous"] is True

    # With context disambiguation
    r_pay = analyze_word("плачу", "Я плачу за квартиру.")
    assert r_pay["primary"]["lemma"] == "платить"
    assert r_pay["stressed_form"] == "плачу́"

    r_cry = analyze_word("плачу", "Я плачу от счастья.")
    assert r_cry["primary"]["lemma"] == "плакать"
    assert r_cry["stressed_form"] == "пла́чу"


def test_poc4_translation_cache_and_dedup(temp_db: Path):
    res1 = asyncio.run(
        translate_text(
            text="Мы оказались в сложной ситуации.",
            translation_type="sentence",
            allow_mock=True,
        )
    )
    assert res1["cache_hit"] is False
    assert res1["is_mock"] is True

    res2 = asyncio.run(
        translate_text(
            text="Мы оказались в сложной ситуации.",
            translation_type="sentence",
            allow_mock=True,
        )
    )
    assert res2["cache_hit"] is True


def test_api_end_to_end_lemma_search_and_backup(temp_db: Path):
    client = TestClient(app)

    r = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "测试俄语视频"})
    assert r.status_code == 200
    vid = r.json()["id"]

    srt = (
        "1\n00:00:01,000 --> 00:00:04,500\nМы оказались в сложной ситуации.\n\n"
        "2\n00:00:05,000 --> 00:00:08,000\nЯ познакомился с интересным человеком.\n"
    )
    imp = client.post(f"/api/videos/{vid}/captions/import", json={"content": srt, "format": "srt", "track_lang": "ru"})
    assert imp.status_code == 200
    assert imp.json()["sentences"] == 2

    # Cross-video lemma search: searching infinitive 'оказаться' finds inflected 'оказались'
    srch = client.get("/api/corpus/search", params={"q": "оказаться"})
    assert srch.status_code == 200
    matches = srch.json()["matches"]
    assert len(matches) == 1
    assert matches[0]["matched_form"] == "оказались"
    assert matches[0]["matched_lemma"] == "оказаться"

    # Backup export -> delete -> restore
    backup = client.get("/api/backup/export").json()
    assert len(backup["tables"]["videos"]) == 1

    del_res = client.delete(f"/api/videos/{vid}")
    assert del_res.status_code == 200
    assert len(client.get("/api/videos").json()) == 0

    rest = client.post("/api/backup/restore", json=backup)
    assert rest.status_code == 200
    assert len(client.get("/api/videos").json()) == 1


@_SKIP_NO_STRESS_LEXICON
def test_m4_stress_lexicon_yo_and_colloquial_detection():
    # Expanded stress lexicon
    r_stress = analyze_word("человеком", "Я познакомился с интересным человеком.")
    assert r_stress["stressed_form"] == "челове́ком"
    assert r_stress["stress_confidence"] == "high"

    # Unambiguous 'ё' word is always high-confidence stressed
    r_yo = analyze_word("живёт", "В Москве живёт много людей.")
    assert r_yo["stressed_form"] == "живёт"
    assert r_yo["stress_confidence"] == "high"

    # Ambiguous homograph without context remains unknown stress
    r_amb = analyze_word("плачу", "")
    assert r_amb["is_ambiguous"] is True
    assert r_amb["stressed_form"] == ""
    assert r_amb["stress_confidence"] == "unknown"

    # Colloquial expressions
    exprs = detect_colloquial_expressions("Ну, короче, если честно, она прям хорошо говорит.")
    names = {e["expression"] for e in exprs}
    assert {"ну, короче", "если честно", "прям"}.issubset(names)


def test_m4_resegment_difficulty_expressions_and_compare(temp_db: Path):
    # Unit test resegment_raw_cues
    raw = [
        {"id": 10, "cue_index": 0, "start_ms": 1000, "end_ms": 2500, "raw_text": "Ну, короче,"},
        {"id": 11, "cue_index": 1, "start_ms": 2700, "end_ms": 4500, "raw_text": "если честно, всё получилось."},
        {"id": 12, "cue_index": 2, "start_ms": 5000, "end_ms": 8000, "raw_text": "Она прям как носитель!"},
    ]
    segs = resegment_raw_cues(raw)
    assert len(segs) == 2
    assert segs[0]["raw_cue_ids"] == [10, 11]
    assert segs[0]["text_ru"] == "Ну, короче, если честно, всё получилось."
    assert segs[1]["raw_cue_ids"] == [12]

    client = TestClient(app)
    v = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "M4 测试"}).json()
    vid = v["id"]

    frag_srt = (
        "1\n00:00:01,000 --> 00:00:02,500\nНу, короче,\n\n"
        "2\n00:00:02,700 --> 00:00:04,500\nесли честно, мы оказались в сложной ситуации.\n\n"
        "3\n00:00:05,000 --> 00:00:08,000\nОна прям хорошо говорит по-русски!\n"
    )
    client.post(f"/api/videos/{vid}/captions/import", json={"content": frag_srt, "format": "srt", "track_lang": "ru"})

    # Smart resegment merges 3 cues -> 2 sentences
    reseg = client.post(f"/api/videos/{vid}/resegment")
    assert reseg.status_code == 200
    assert reseg.json()["raw_cues"] == 3
    assert reseg.json()["sentences"] == 2

    # Restore RawCue brings back 3 sentences
    rest = client.post(f"/api/videos/{vid}/restore-raw-cues")
    assert rest.status_code == 200
    assert rest.json()["restored_sentences"] == 3

    # Reanalyze
    rean = client.post(f"/api/videos/{vid}/reanalyze")
    assert rean.status_code == 200
    assert rean.json()["reanalyzed_sentences"] == 3

    # Difficulty analysis
    diff = client.get(f"/api/videos/{vid}/difficulty")
    assert diff.status_code == 200
    d_json = diff.json()
    assert d_json["total_tokens"] > 0
    assert d_json["unique_lemmas"] > 0
    assert "estimated_level" in d_json

    # Expressions extraction
    expr_res = client.post(f"/api/videos/{vid}/expressions")
    assert expr_res.status_code == 200
    found_exprs = {e["expression"] for e in expr_res.json()["expressions"]}
    assert "ну, короче" in found_exprs
    assert "если честно" in found_exprs
    assert "прям" in found_exprs

    # Multi-mode compare + cache hit on repeat
    cmp1 = client.post("/api/translate/compare", json={"text": "человек"})
    assert cmp1.status_code == 200
    assert len(cmp1.json()["comparisons"]) == 3
    cmp2 = client.post("/api/translate/compare", json={"text": "человек"})
    assert cmp2.status_code == 200
    assert all(item["cache_hit"] is True for item in cmp2.json()["comparisons"])


def test_v21_spanish_adapter_diacritics_enclitics_and_lemmatization():
    es = get_adapter("es")

    # Diacritic-sensitive homographs MUST NEVER be merged
    assert es.analyze_word("si", "Él no sabe si tú quieres venir.", False)["primary"]["lemma"] == "si"
    assert es.analyze_word("sí", "", False)["primary"]["lemma"] == "sí"
    assert es.analyze_word("el", "", False)["primary"]["lemma"] == "el"
    assert es.analyze_word("él", "Él no sabe si tú quieres venir.", False)["primary"]["lemma"] == "él"
    assert es.analyze_word("tu", "", False)["primary"]["lemma"] == "tu"
    assert es.analyze_word("tú", "Él no sabe si tú quieres venir.", False)["primary"]["lemma"] == "tú"
    assert es.analyze_word("años", "Mi hermano tiene veinte años.", False)["primary"]["lemma"] == "año"
    assert es.analyze_word("ano", "", False)["primary"]["lemma"] == "ano"

    # hablar & tener conjugation lemmatization
    for form in ("hablo", "hablas", "hablamos", "hablé", "hablando", "hablado"):
        assert es.analyze_word(form, "", False)["primary"]["lemma"] == "hablar"

    for form in ("tengo", "tuve", "tendría", "tuviera", "tenido"):
        assert es.analyze_word(form, "", False)["primary"]["lemma"] == "tener"

    # Subjunctive, compound tenses, & enclitic pronouns
    r_sea = es.analyze_word("sea", "No creo que sea una buena idea.", False)
    assert r_sea["primary"]["lemma"] == "ser"
    assert r_sea["grammar_features"]["mood"] == "Subjuntivo"

    r_exp = es.analyze_word("explicármelo", "¿Podrías explicármelo otra vez?", False)
    assert r_exp["primary"]["lemma"] == "explicar"
    assert r_exp["grammar_features"]["enclitic_pronouns"] == ["me", "lo"]


def test_v21_spanish_api_isolation_cache_search_and_dicts(temp_db: Path):
    client = TestClient(app)

    # Seed both RU and ES samples
    ru_vid = client.post("/api/videos/seed-sample?language_code=ru").json()
    es_vid = client.post("/api/videos/seed-sample?language_code=es").json()
    assert ru_vid["language_code"] == "ru"
    assert es_vid["language_code"] == "es"

    # Video list filtering by language_code
    assert len(client.get("/api/videos?language_code=ru").json()) == 1
    assert len(client.get("/api/videos?language_code=es").json()) == 1
    assert len(client.get("/api/videos?language_code=all").json()) == 2

    # Special Spanish characters preserved in sentences
    es_detail = client.get(f"/api/videos/{es_vid['id']}").json()
    texts = [s["text_ru"] for s in es_detail["sentences"]]
    assert "¿Podrías explicármelo otra vez?" in texts
    assert "Él no sabe si tú quieres venir." in texts

    # Spanish expressions extracted
    exprs = client.post(f"/api/videos/{es_vid['id']}/expressions").json()
    names = {e["expression"] for e in exprs["expressions"]}
    assert "tener que + 不定式" in names
    assert "darse cuenta de" in names
    assert "no creo que + 虚拟式" in names

    # Cross-video Spanish lemma search: 'tener' finds 'tuve' and 'tiene' strictly in ES videos
    srch = client.get("/api/corpus/search", params={"q": "tener", "language_code": "es"}).json()
    matched_forms = {m["matched_form"] for m in srch["matches"]}
    assert {"tuve", "tiene"}.issubset(matched_forms)
    assert all(m["language_code"] == "es" for m in srch["matches"])

    # Dictionaries isolated by language_code
    es_dicts = {d["name"] for d in client.get("/api/dictionaries?language_code=es").json()}
    ru_dicts = {d["name"] for d in client.get("/api/dictionaries?language_code=ru").json()}
    assert "RAE / DLE" in es_dicts
    assert "Грамота.ру" in ru_dicts
    assert "RAE / DLE" not in ru_dicts

    # Translation cache isolation between RU and ES
    c_ru = client.post("/api/translate", json={"text": "idea", "source_lang": "ru"}).json()
    c_es = client.post("/api/translate", json={"text": "idea", "source_lang": "es"}).json()
    assert c_ru["cache_hit"] is False
    assert c_es["cache_hit"] is False
    c_es_hit = client.post("/api/translate", json={"text": "idea", "source_lang": "es"}).json()
    assert c_es_hit["cache_hit"] is True

    # Vocab stats isolation
    ru_stats = client.get("/api/corpus/stats", params={"language_code": "ru"}).json()
    es_stats = client.get("/api/corpus/stats", params={"language_code": "es"}).json()
    assert ru_stats["unique_lemmas"] > 0
    assert es_stats["unique_lemmas"] > 0
    assert ru_stats["unique_lemmas"] != es_stats["unique_lemmas"]


def test_russian_yo_stress_and_homograph_fallback_without_offline_lexicon(tmp_path: Path):
    from app.services.russian_stress import RussianStressResolver

    missing_lexicon = tmp_path / "nonexistent_stress.db"
    no_dict_resolver = RussianStressResolver(lexicon_path=missing_lexicon)

    # 1. Words containing 'ё' always have deterministic stress even without ru_stress_lexicon.db
    r_yo = analyze_word("живёт", "В Москве живёт много людей.", resolver=no_dict_resolver)
    assert r_yo["stressed_form"] == "живёт"
    assert r_yo["stress_confidence"] == "high"
    assert r_yo["stress_detail"]["confidence"] == "VERIFIED"
    assert r_yo["stress_detail"]["stressPositions"] == [3]

    # 2. High-frequency homograph 'плачу' prefers verbs over obscure dative noun 'плач'
    r_pay = analyze_word("плачу", "Я плачу за квартиру.", resolver=no_dict_resolver)
    assert r_pay["primary"]["lemma"] == "платить"

    r_cry = analyze_word("плачу", "Я плачу от счастья.", resolver=no_dict_resolver)
    assert r_cry["primary"]["lemma"] == "плакать"

    r_bare = analyze_word("плачу", "", resolver=no_dict_resolver)
    assert r_bare["primary"]["lemma"] in {"платить", "плакать"}
    assert r_bare["is_ambiguous"] is True


def test_stress_cache_rules_version_bypasses_stale_unknown_row(temp_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json
    from app.db import get_conn, utc_now
    from app.services import russian_stress
    from app.services.russian_stress import RussianStressResolver, digest

    missing_lexicon = tmp_path / "nonexistent_stress.db"
    surface = "живёт"
    sentence = "В Москве живёт много людей."
    ctx = digest(sentence)
    stale_payload = json.dumps(
        {
            "surface": surface,
            "lemma": "",
            "stressedForm": "",
            "stressPositions": [],
            "source": "",
            "sourceReference": "",
            "confidence": "UNKNOWN",
            "ambiguous": False,
            "alternatives": [],
            "conflict": None,
            "yoRestored": False,
        },
        ensure_ascii=False,
    )
    # Legacy cache key before RULES_VERSION existed, plus an older rules version key
    legacy_key = digest(json.dumps([surface, "", ctx, "", 1]))
    old_ver_key = digest(json.dumps([surface, "", ctx, "", "legacy-v0", 1]))
    with get_conn(temp_db) as conn:
        for k in (legacy_key, old_ver_key):
            conn.execute(
                "INSERT OR REPLACE INTO main.stress_cache (cache_key,surface,lemma,context_hash,lexicon_version,result_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (k, surface, "", ctx, "", stale_payload, utc_now()),
            )
        resolver = RussianStressResolver(conn, lexicon_path=missing_lexicon)
        res = analyze_word(surface, sentence, resolver=resolver)
        assert res["stressed_form"] == "живёт"
        assert res["stress_confidence"] == "high"
        assert res["stress_detail"]["sourceReference"] == "rule:yo"

        # Simulate a future rule bump bypassing the currently cached RULES_VERSION row
        cur_key = digest(json.dumps([surface, "", ctx, "", russian_stress.RULES_VERSION, 1]))
        conn.execute(
            "UPDATE main.stress_cache SET result_json=? WHERE cache_key=?",
            (stale_payload, cur_key),
        )
        monkeypatch.setattr(russian_stress, "RULES_VERSION", "yo-v2")
        res_upgraded = analyze_word(surface, sentence, resolver=RussianStressResolver(conn, lexicon_path=missing_lexicon))
        assert res_upgraded["stressed_form"] == "живёт"
        assert res_upgraded["stress_confidence"] == "high"
        assert res_upgraded["stress_detail"]["sourceReference"] == "rule:yo"


def test_nlp_analyze_strips_edge_punctuation_across_three_languages(temp_db: Path):
    client = TestClient(app)

    en_run = client.post("/api/nlp/analyze", json={"word": "running!", "language_code": "en"}).json()
    assert en_run["normalized"] == "running"
    assert en_run["primary"]["lemma"] == "run"

    en_dont = client.post("/api/nlp/analyze", json={"word": "'don't'", "language_code": "en"}).json()
    assert en_dont["normalized"] == "don't"

    es_como = client.post("/api/nlp/analyze", json={"word": "¿Cómo?", "language_code": "es"}).json()
    assert es_como["normalized"] == "cómo"
    assert es_como["primary"]["lemma"] == "cómo"

    ru_quote = client.post("/api/nlp/analyze", json={"word": "«привет»,", "language_code": "ru"}).json()
    assert ru_quote["normalized"] == "привет"
    assert ru_quote["primary"]["lemma"] == "привет"

    ru_airport = client.post("/api/nlp/analyze", json={"word": "аэропорту!", "language_code": "ru"}).json()
    assert ru_airport["normalized"] == "аэропорту"
    assert ru_airport["primary"]["lemma"] == "аэропорт"

    ru_hyphen = client.post("/api/nlp/analyze", json={"word": "всё-таки,", "language_code": "ru"}).json()
    assert ru_hyphen["normalized"] == "всё-таки"

    ru_kto = client.post("/api/nlp/analyze", json={"word": "кто-то", "language_code": "ru"}).json()
    assert ru_kto["normalized"] == "кто-то"


def test_srt_invalid_timestamp_and_non_increasing_range_rejected():
    with pytest.raises(CaptionParseError):
        parse_captions("1\n99:99:99,000 --> 99:99:99,500\nBroken timestamp\n", "srt")
    with pytest.raises(CaptionParseError):
        parse_captions("1\n00:00:05,000 --> 00:00:02,000\nReversed range\n", "srt")
    with pytest.raises(CaptionParseError):
        parse_captions("1\n00:00:05,000 --> 00:00:05,000\nZero length range\n", "srt")


def test_offline_homograph_ambiguity_markers_for_stoit_doroga_and_muka(tmp_path: Path):
    from app.services.russian_stress import RussianStressResolver

    no_dict = RussianStressResolver(lexicon_path=tmp_path / "missing_stress.db")
    for w in ("стоит", "дорога", "мука"):
        bare = analyze_word(w, "", resolver=no_dict)
        assert bare["is_ambiguous"] is True, w
        assert bare["stress_detail"]["ambiguous"] is True, w

    assert analyze_word("стоит", "Сколько стоит эта книга?", resolver=no_dict)["primary"]["lemma"] == "стоить"
    assert analyze_word("дорога", "Эта книга мне дорога.", resolver=no_dict)["primary"]["lemma"] == "дорогой"
