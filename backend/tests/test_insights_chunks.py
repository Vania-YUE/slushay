"""Generalized regression tests for value-ranked core vocabulary, lexical chunks, and deduplicated expressions."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services import insights as insights_svc


def _setup_client(tmp_path: Path, monkeypatch) -> TestClient:
    db_file = tmp_path / "test_insights.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    monkeypatch.setattr("app.routers.videos.enqueue", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.youtube.enqueue", lambda *args, **kwargs: None)
    init_db(db_file)
    return TestClient(app)


def test_russian_difficulty_filters_stopwords_and_extracts_lexical_chunks(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)
    v = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "俄语科技访谈", "language_code": "ru"},
    ).json()
    vid = v["id"]

    # Heavy repetition of Russian function words / pronouns / fillers alongside real content words & chunks
    srt = """1
00:00:01,000 --> 00:00:05,000
И мы и они, я и ты, это и этот, но что мы не можем, потому что нужно и возможно!

2
00:00:05,500 --> 00:00:10,000
На самом деле искусственный интеллект и нейронная сеть меняют безопасность.

3
00:00:10,500 --> 00:00:15,000
Но новая модель и искусственный интеллект могут выйти за пределы контроля.

4
00:00:15,500 --> 00:00:20,000
Вы даже не представляете, с чем мы столкнёмся, когда новая модель примет решение.

5
00:00:20,500 --> 00:00:25,000
На самом деле безопасность и искусственный интеллект требуют принять решение заранее.

6
00:00:25,500 --> 00:00:30,000
Вообще, у нас вообще нет времени, и вообще ситуация выходит за кулисами.
"""
    imp = client.post(
        f"/api/videos/{vid}/captions/import",
        json={"content": srt, "format": "srt", "track_lang": "ru"},
    )
    assert imp.status_code == 200

    diff = client.get(f"/api/videos/{vid}/difficulty")
    assert diff.status_code == 200
    data = diff.json()

    # Stopwords / function words MUST NEVER pollute top_unknown_lemmas
    banned = {"и", "мы", "они", "я", "ты", "это", "этот", "но", "что", "не", "мочь", "в", "с", "нужный", "возможный"}
    top_lemmas = [item["lemma"].lower() for item in data["top_unknown_lemmas"]]
    assert top_lemmas, "Expected meaningful content words in top_unknown_lemmas"
    assert not (set(top_lemmas) & banned), f"Function words leaked into top_unknown_lemmas: {top_lemmas}"
    assert any(w in top_lemmas for w in ("интеллект", "искусственный", "безопасность", "модель"))

    # Each core unknown word carries real in-video collocations and jump timestamp
    intel = next((u for u in data["top_unknown_lemmas"] if u["lemma"].lower() == "интеллект"), None)
    assert intel is not None
    assert intel["count"] >= 3
    assert isinstance(intel.get("sample_chunks"), list) and len(intel["sample_chunks"]) >= 1
    assert intel.get("first_start_ms", 0) > 0

    # Key lexical chunks extracted cleanly with grammatical Russian gender agreement ("новая модель", not "новый модель")
    chunk_texts = [c["chunk"].lower() for c in data.get("key_chunks", [])]
    assert "искусственный интеллект" in chunk_texts
    assert "новая модель" in chunk_texts
    assert "новый модель" not in chunk_texts
    assert "потому что" not in chunk_texts


def test_spoken_expressions_deduplicated_and_substantive_chunks_prioritized(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)
    v = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "去重与分类回归", "language_code": "ru"},
    ).json()
    vid = v["id"]

    # Repeat 'вообще' 4 times and 'на самом деле' 2 times across distinct sentences
    srt = """1
00:00:01,000 --> 00:00:04,000
Вообще, это вообще странная история.

2
00:00:05,000 --> 00:00:09,000
Что такое вообще технологическая сингулярность?

3
00:00:10,000 --> 00:00:14,000
Вы даже не представляете, что происходит за кулисами.

4
00:00:15,000 --> 00:00:19,000
На самом деле, нам придётся столкнуться с новыми рисками и принять решение.

5
00:00:20,000 --> 00:00:24,000
На самом деле, вообще никто не знает точного ответа.

6
00:00:25,000 --> 00:00:29,000
Вообще говоря, дело не в том, что мы боимся.
"""
    client.post(f"/api/videos/{vid}/captions/import", json={"content": srt, "format": "srt", "track_lang": "ru"})

    res = client.post(f"/api/videos/{vid}/expressions")
    assert res.status_code == 200
    payload = res.json()
    exprs = payload["expressions"]

    # Zero duplicate expression cards!
    names = [e["expression"] for e in exprs]
    assert len(names) == len(set(names)), f"Duplicate expressions returned: {names}"

    # 'вообще' merged into ONE card with occurrence_count == 4 and multiple jump timestamps
    voobshe = next(e for e in exprs if e["expression"] == "вообще")
    assert voobshe["occurrence_count"] == 4
    assert len(voobshe["occurrences"]) == 4

    # 'на самом деле' merged into ONE card with occurrence_count == 2
    nsd = next(e for e in exprs if e["expression"] == "на самом деле")
    assert nsd["occurrence_count"] == 2

    # Substantive sentence frames & verb collocations sort BEFORE filler words ('口语语气')
    idx_frame = next(i for i, e in enumerate(exprs) if e["category"] == "句型框架")
    idx_verb = next(i for i, e in enumerate(exprs) if e["category"] == "动词搭配")
    idx_filler = next(i for i, e in enumerate(exprs) if e["expression"] == "вообще")
    assert idx_frame < idx_filler
    assert idx_verb < idx_filler

    # Dynamic categories summary accurately sums to total expression count
    assert sum(c["count"] for c in payload["categories"]) == len(exprs)


def test_multilingual_english_and_spanish_stopword_filtering_and_dedup(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)

    # English video
    ve = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "title": "EN Podcast", "language_code": "en"},
    ).json()
    en_srt = """1
00:00:01,000 --> 00:00:04,500
You know, we can figure out the industrial revolution, and something is changing.

2
00:00:05,000 --> 00:00:09,000
You know, at the end of the day, we must figure out the industrial revolution together.
"""
    client.post(f"/api/videos/{ve['id']}/captions/import", json={"content": en_srt, "format": "srt", "track_lang": "en"})
    en_diff = client.get(f"/api/videos/{ve['id']}/difficulty").json()
    en_top = {u["lemma"].lower() for u in en_diff["top_unknown_lemmas"]}
    assert not (en_top & {"the", "and", "you", "we", "can", "is", "something", "someth"})
    assert any("industrial revolution" == c["chunk"].lower() for c in en_diff["key_chunks"])

    en_expr = client.post(f"/api/videos/{ve['id']}/expressions").json()["expressions"]
    assert len([e for e in en_expr if e["expression"] == "figure out"]) == 1
    assert next(e for e in en_expr if e["expression"] == "figure out")["occurrence_count"] == 2
    assert len([e for e in en_expr if e["expression"] == "you know"]) == 1

    # Spanish video
    vs = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ", "title": "ES Podcast", "language_code": "es"},
    ).json()
    es_srt = """1
00:00:01,000 --> 00:00:04,500
En realidad, tuve que explicar el algoritmo complejo en la universidad.

2
00:00:05,000 --> 00:00:09,000
En realidad, me di cuenta de que el algoritmo complejo funciona bien.
"""
    client.post(f"/api/videos/{vs['id']}/captions/import", json={"content": es_srt, "format": "srt", "track_lang": "es"})
    es_diff = client.get(f"/api/videos/{vs['id']}/difficulty").json()
    es_top = {u["lemma"].lower() for u in es_diff["top_unknown_lemmas"]}
    assert not (es_top & {"el", "la", "en", "que", "de", "tener"})
    es_expr = client.post(f"/api/videos/{vs['id']}/expressions").json()["expressions"]
    assert len([e for e in es_expr if e["expression"] == "en realidad / de hecho"]) == 1
    assert next(e for e in es_expr if e["expression"] == "en realidad / de hecho")["occurrence_count"] == 2


def test_ai_video_expressions_grounds_sentences_drops_hallucinations_and_caches(tmp_path: Path, monkeypatch):
    client = _setup_client(tmp_path, monkeypatch)
    v = client.post(
        "/api/videos",
        json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "AI 拆解缓存测试", "language_code": "ru"},
    ).json()
    vid = v["id"]
    srt = """1
00:00:02,000 --> 00:00:06,000
Вы даже не представляете, что происходит за кулисами.

2
00:00:07,000 --> 00:00:11,000
На самом деле, всё сводится к доверию и безопасности.
"""
    client.post(f"/api/videos/{vid}/captions/import", json={"content": srt, "format": "srt", "track_lang": "ru"})
    sents = client.get(f"/api/videos/{vid}").json()["sentences"]
    s1_id, s2_id = sents[0]["id"], sents[1]["id"]

    calls = {"count": 0}
    fake_provider = {
        "id": 99,
        "name": "MockAI",
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-test",
        "model": "mock-chunk-model",
        "timeout_sec": 15,
    }
    monkeypatch.setattr(insights_svc, "get_active_provider", lambda: fake_provider)

    @asynccontextmanager
    async def _fake_post_chat(client_obj, provider, url, headers, body):
        calls["count"] += 1
        content = json.dumps(
            {
                "summary": "本片偏深度访谈风格，适合重点记反转铺垫与抽象动词搭配。",
                "expressions": [
                    {
                        "expression": "вы даже не представляете",
                        "matched_text": "Вы даже не представляете",
                        "sentence_id": s1_id,
                        "category": "高张力铺垫句架",
                        "register": "conversational",
                        "pattern": "Вы даже не представляете, + [что / как ...]",
                        "meaning_zh": "你简直想象不到……",
                        "meaning_en": "you have no idea",
                        "note": "访谈抛出重磅幕后事实前的经典钩子",
                    },
                    {
                        "expression": "вы даже не представляете",
                        "matched_text": "Вы даже не представляете",
                        "sentence_id": s1_id,
                        "category": "重复项应被自动去重",
                        "register": "conversational",
                        "pattern": "",
                        "meaning_zh": "重复",
                        "meaning_en": "",
                        "note": "",
                    },
                    {
                        "expression": "сводиться к",
                        "matched_text": "сводится к",
                        "sentence_id": s2_id,
                        "category": "核心动词搭配",
                        "register": "neutral",
                        "pattern": "всё сводится к + [第三格]",
                        "meaning_zh": "归结为；说到底就是",
                        "meaning_en": "boil down to",
                        "note": "一针见血提炼问题本质",
                    },
                    {
                        "expression": "выдуманная фраза которой нет",
                        "matched_text": "выдуманная фраза",
                        "sentence_id": 999999,
                        "category": "幻觉项",
                        "register": "neutral",
                        "pattern": "",
                        "meaning_zh": "应被过滤掉的幻觉",
                        "meaning_en": "",
                        "note": "",
                    },
                ],
            },
            ensure_ascii=False,
        )
        yield {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 120}}

    monkeypatch.setattr(insights_svc, "post_chat", _fake_post_chat)

    # First AI call invokes LLM, deduplicates, and drops ungrounded hallucination
    r1 = client.post(f"/api/videos/{vid}/expressions", json={"mode": "ai"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert calls["count"] == 1
    assert d1["mode"] == "ai"
    assert d1["cache_hit"] is False
    assert len(d1["expressions"]) == 2
    assert {e["expression"] for e in d1["expressions"]} == {"вы даже не представляете", "сводиться к"}
    assert [c["name"] for c in d1["categories"]] == ["高张力铺垫句架", "核心动词搭配"]

    # Subsequent auto or ai call returns SQLite-cached result with ZERO extra LLM calls
    r2 = client.post(f"/api/videos/{vid}/expressions", json={"mode": "auto"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert calls["count"] == 1
    assert d2["mode"] == "ai"
    assert d2["cache_hit"] is True
    assert len(d2["expressions"]) == 2
