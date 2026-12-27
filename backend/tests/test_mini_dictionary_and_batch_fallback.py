from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.db import get_conn, init_db, utc_now
from app.services import translation
from app.services.russian_nlp import _GLOSS_DB_PATH, analyze_word

_SKIP_NO_GLOSS_DB = pytest.mark.skipif(
    not _GLOSS_DB_PATH.exists(),
    reason="Requires offline OpenRussian gloss lexicon (data/ru_gloss_lexicon.db)",
)


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "test_mini_dict.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    return db_file


def test_word_and_phrase_lookup_fallback_on_ai_429(temp_db: Path, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO ai_providers (name, base_url, api_key, model, is_default, created_at)
               VALUES ('MockAI', 'https://api.example.com/v1', 'fake-key', 'fake-model', 1, ?)""",
            (now,),
        )

    async def fail_ai(*args, **kwargs):
        raise translation.TranslationError("模型服务已限流，请检查额度或稍后重试。")

    async def fake_web(text: str, source_lang: str, lemma: str = "", timeout: float = 10.0):
        assert "\u0301" not in text
        return {
            "zh": "谢天谢地",
            "en": "Thank goodness",
            "senses": [{"pos": "感叹词", "meanings": ["谢天谢地", "托福", "幸好"]}],
        }

    monkeypatch.setattr(translation, "_call_openai_compatible", fail_ai)
    monkeypatch.setattr(translation, "_translate_dictionary_web", fake_web)

    res = asyncio.run(
        translation.translate_text(
            text="Сла\u0301ва бо\u0301гу",
            source_lang="ru",
            translation_type="phrase",
            allow_web_fallback=True,
        )
    )
    assert res["zh"] == "谢天谢地"
    assert res["en"] == "Thank goodness"
    assert res["senses"][0]["pos"] == "感叹词"
    assert res["source"] == "builtin_web_translate"
    assert res["is_mock"] is False


def test_batch_video_translation_falls_back_to_gtx_after_ai_429(temp_db: Path, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO ai_providers (name, base_url, api_key, model, max_concurrency, is_default, created_at)
               VALUES ('MockAI', 'https://api.example.com/v1', 'fake-key', 'fake-model', 2, 1, ?)""",
            (now,),
        )
        vid = conn.execute(
            """INSERT INTO videos (youtube_id, url, title, language_code, created_at, updated_at)
               VALUES ('vid12345678', 'https://www.youtube.com/watch?v=vid12345678', 'Test', 'ru', ?, ?)""",
            (now, now),
        ).lastrowid
        for i in range(6):
            conn.execute(
                """INSERT INTO sentences (video_id, seq_index, start_ms, end_ms, text_ru, original_text_ru, original_start_ms, original_end_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (vid, i, i * 2000, i * 2000 + 1800, f"Предложение номер {i}.", f"Предложение номер {i}.", i * 2000, i * 2000 + 1800),
            )

    calls = {"n": 0}

    async def flaky_ai(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            return {"zh": f"AI中文{calls['n']}", "en": f"AI EN {calls['n']}"}, {"total_tokens": 10}
        raise translation.TranslationError("429 rate limited")

    async def fake_gtx(texts: list[str], source_lang: str, target_lang: str, timeout: float = 15.0):
        prefix = "免费中:" if target_lang.startswith("zh") else "FreeEN:"
        return [prefix + t.rsplit(" ", 1)[-1] for t in texts]

    monkeypatch.setattr(translation, "_call_openai_compatible", flaky_ai)
    monkeypatch.setattr(translation, "translate_free_gtx_batch", fake_gtx)

    asyncio.run(translation.translate_video_sentences(video_id=vid))

    with get_conn() as conn:
        rows = conn.execute("SELECT text_zh, text_en FROM sentences WHERE video_id=? ORDER BY seq_index", (vid,)).fetchall()
    assert len(rows) == 6
    assert [row["text_en"] for row in rows] == ["AI EN 1", "AI EN 2", "FreeEN:2.", "FreeEN:3.", "FreeEN:4.", "FreeEN:5."]
    assert all(r["text_zh"] and r["text_en"] for r in rows), [dict(r) for r in rows]


def test_mini_dictionary_paradigm_table_for_noun_and_verb():
    noun = analyze_word("компанию", "добро пожаловать в нашу дружную компанию!")
    pt = noun["paradigm_table"]
    assert len(pt) == 6
    assert pt[0]["label"] == "主格 И."
    assert pt[0]["sg"] and pt[0]["pl"]

    verb = analyze_word("видеть", "я снова рада вас видеть!")
    vpt = verb["paradigm_table"]
    labels = [r["label"] for r in vpt]
    assert "я" in labels and "мы" in labels and "过去时" in labels


@_SKIP_NO_GLOSS_DB
def test_russian_acronym_protection_and_openrussian_gloss(temp_db: Path):
    from app.services.russian_nlp import lookup_openrussian_gloss

    # ИИ must NEVER be mis-lemmatized as feminine proper noun "ия" or translated as "和"!
    res = analyze_word("ИИ", "К 2030 году ИИ будет умнее всего человечества.")
    assert res["primary"]["lemma"] == "ИИ"
    assert "人工智能" in res["primary"]["gloss_zh"]
    assert "artificial intelligence" in res["primary"]["gloss_en"]
    assert res["is_ambiguous"] is False
    assert res["paradigm_table"] == []

    tr = asyncio.run(
        translation.translate_text(
            text="ИИ",
            source_lang="ru",
            translation_type="word",
            sentence_text="К 2030 году ИИ будет умнее всего человечества.",
            allow_web_fallback=True,
        )
    )
    assert "人工智能" in tr["zh"]
    assert "artificial intelligence" in tr["en"]
    assert tr["zh"] != "和"

    # OpenRussian 45k local gloss DB
    en_gloss = lookup_openrussian_gloss("человечество", "NOUN")
    assert "humanity" in en_gloss.lower() or "mankind" in en_gloss.lower()


def test_translation_quality_validator_rejects_corrupted_outputs():
    assert translation.is_valid_translation("Простите, что лишил вас сна.", "很抱歉打扰你了", "ru", "en") is False
    assert translation.is_valid_translation("Это немного, но лучше, чем ничего.", "Это немного, но лучше, чем ничего.", "ru", "zh-CN") is False
    assert translation.is_valid_translation("К 2030 году ИИ будет умнее всего человечества.", "到2030年，人工智能将比全人类更聪明。", "ru", "zh-CN") is True
    assert translation.is_valid_translation("К 2030 году ИИ будет умнее всего человечества.", "By 2030, AI will be smarter than all of humanity.", "ru", "en") is True


@_SKIP_NO_GLOSS_DB
def test_hover_builtin_only_skips_paid_ai_and_merges_zh_en(temp_db: Path, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO ai_providers (name, base_url, api_key, model, is_default, created_at)
               VALUES ('PaidAI', 'https://api.example.com/v1', 'fake-key', 'fake-model', 1, ?)""",
            (now,),
        )

    async def forbid_ai(*args, **kwargs):
        raise AssertionError("builtin_only hover lookup must never call paid AI provider")

    web_calls = {"n": 0}

    async def fake_web(text: str, source_lang: str, lemma: str = "", timeout: float = 10.0):
        web_calls["n"] += 1
        assert text == "пошлина"
        assert lemma == "пошлина"
        assert timeout <= 4.0
        return {"zh": "关税", "en": "tariff", "senses": [{"pos": "名词", "meanings": ["关税"]}]}

    monkeypatch.setattr(translation, "_call_openai_compatible", forbid_ai)
    monkeypatch.setattr(translation, "_translate_dictionary_web", fake_web)

    res1 = asyncio.run(
        translation.translate_text(
            text="по\u0301шлина",
            source_lang="ru",
            translation_type="word",
            lemma="пошлина",
            sentence_text="Sentence one.",
            allow_mock=True,
            allow_web_fallback=True,
            builtin_only=True,
        )
    )
    assert res1["zh"] == "关税"
    # Preserves authoritative local OpenRussian English gloss when available
    assert "duty" in res1["en"].lower()
    assert res1["is_mock"] is False
    assert web_calls["n"] == 1

    # Second hover from a different sentence hits the same context-free cache entry
    res2 = asyncio.run(
        translation.translate_text(
            text="пошлина",
            source_lang="ru",
            translation_type="word",
            lemma="пошлина",
            sentence_text="Completely different sentence.",
            allow_mock=True,
            allow_web_fallback=True,
            builtin_only=True,
        )
    )
    assert res2["zh"] == "关税"
    assert web_calls["n"] == 1
