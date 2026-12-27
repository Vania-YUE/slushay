from __future__ import annotations

import asyncio
import gzip
from pathlib import Path

import pytest

from app.db import get_conn, init_db, utc_now
from app.services import local_dicts, translation
from app.services.russian_nlp import _GLOSS_DB_PATH


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "slushay_test.db"
    dicts_folder = tmp_path / "dicts"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_DICTS_DIR", str(dicts_folder))
    init_db(db_file)
    return tmp_path, dicts_folder


def test_bkrs_dsl_compile_lookup_ref_and_toggle(isolated_env):
    tmp_path, dicts_folder = isolated_env
    dsl_content = "\n".join(
        [
            '#NAME "БРуКС Test"',
            '#INDEX_LANGUAGE "Russian"',
            "",
            "пошлина",
            " [m1][p]сущ.[/p] 1) 关税; 税款[/m][m1]2) 手续费[/m][m2][*][ex]таможенная пошлина - 关税[/ex][/*][/m]",
            "",
            "встать на дыбы",
            " [m1]1) ([i]о лошади[/i]) 前足腾起[/m][m1]2) [c][i]перен.[/i][/c] 顽强地反对; 执意不肯[/m][m2][*][ex]я настаивал на этом, а он на дыбы - 我坚决主张这样, 而他则执意不肯[/ex][/*][/m]",
            "",
            "один конец",
            " [m1][p]см.[/p] [ref]всё равно один конец[/ref][/m]",
            "",
            "всё равно один конец",
            " [m1]横竖都是一样; 反正都一样[/m]",
            "",
        ]
    )
    gz_path = tmp_path / "dabruks_test.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fp:
        fp.write(dsl_content)

    final_db = local_dicts.pack_db_path("dabruks")
    count = local_dicts._compile_bkrs_dsl_stream(
        gz_path, final_db.with_suffix(".db.tmp"), final_db, "daily-test", "https://example.test/dabruks.gz", "dabruks"
    )
    assert count == 4

    # Single word lookup (combines 大BKRS zh + built-in OpenRussian en if available)
    hit = local_dicts.lookup_local_dictionaries("по́шлины", "ru", lemma="пошлина")
    assert hit is not None
    assert "关税" in hit["zh"]
    assert hit["examples"] and "таможенная пошлина" in hit["examples"][0]
    assert "大BKRS 俄汉" in hit["sources"]
    assert hit["has_downloaded_pack"] is True

    # Multi-word Russian idiom lookup
    idiom = local_dicts.lookup_local_dictionaries("встать на дыбы", "ru")
    assert idiom is not None
    assert "顽强地反对" in idiom["zh"]
    assert idiom["examples"]

    # Cross-reference 1-hop resolution ("см. всё равно один конец")
    ref_hit = local_dicts.lookup_local_dictionaries("один конец", "ru")
    assert ref_hit is not None
    assert "横竖都是一样" in ref_hit["zh"]

    # ё->е fallback works when exact ё is omitted
    yo_fallback = local_dicts.lookup_local_dictionaries("все равно один конец", "ru")
    assert yo_fallback is not None
    assert "横竖都是一样" in yo_fallback["zh"]

    # Disable pack -> no longer returned from dabruks
    st = local_dicts.set_pack_enabled("dabruks", False)
    assert st["enabled"] is False
    assert local_dicts.lookup_local_dictionaries("встать на дыбы", "ru") is None

    # Re-enable and verify pack status & delete
    st2 = local_dicts.set_pack_enabled("dabruks", True)
    assert st2["enabled"] is True and st2["entry_count"] == 4
    deleted = local_dicts.delete_pack("dabruks")
    assert deleted["installed"] is False


def test_bkrs_glosses_never_show_pinyin(isolated_env):
    raw = "в знач. сказ. 远 yuǎn, 遥远 yáoyuǎn；в знач. сказ. безл. ... 和... 比, 相差的远... hé... bǐ, xiāngchā hěn yuǎn"
    out = local_dicts.strip_pinyin(raw)
    assert out == "в знач. сказ. 远, 遥远；в знач. сказ. безл. ... 和... 比, 相差的远..."
    assert local_dicts.strip_pinyin("税 shuì, 关税 guānshuì") == "税, 关税"
    assert local_dicts.strip_pinyin("特种[的] tèzhǒng") == "特种[的]"
    # Russian, plain Chinese and English stay untouched
    assert local_dicts.strip_pinyin("далёкий 远的") == "далёкий 远的"
    assert local_dicts.strip_pinyin("far off") == "far off"

    tmp_path, _ = isolated_env
    gz_path = tmp_path / "dabruks_py.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fp:
        fp.write("далеко\n [m1]远 yuǎn, 遥远 yáoyuǎn[/m][m2][*][ex]далеко от дома - 离家很远 lí jiā hěn yuǎn[/ex][/*][/m]\n")
    final_db = local_dicts.pack_db_path("dabruks")
    local_dicts._compile_bkrs_dsl_stream(gz_path, final_db.with_suffix(".db.tmp"), final_db, "t", "https://example.test", "dabruks")
    hit = local_dicts.lookup_local_dictionaries("далеко", "ru")
    assert hit is not None
    blob = hit["zh"] + str(hit["senses"]) + str(hit["examples"])
    assert not any(ch in blob for ch in "āáǎàēéěèīíǐìōóǒòūúǔù")
    assert hit["zh"] == "远, 遥远"
    assert hit["examples"] == ["далеко от дома - 离家很远"]


def test_ecdict_and_freedict_spanish_diacritic_isolation(isolated_env):
    tmp_path, _ = isolated_env
    csv_path = tmp_path / "ecdict.csv"
    csv_path.write_text(
        "word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio\n"
        'tariff,ˈtærɪf,"a tax on imports","n. 关税；价目表\\nv. 征收关税",n:90/v:10,3,1,cet6,1200,1400,,,\n',
        encoding="utf-8",
    )
    ec_db = local_dicts.pack_db_path("ecdict")
    cnt = local_dicts._compile_ecdict_csv(csv_path, ec_db.with_suffix(".db.tmp"), ec_db, "master", "https://example.test", "ecdict")
    assert cnt == 1

    en_hit = local_dicts.lookup_local_dictionaries("tariff", "en")
    assert en_hit is not None
    assert "关税" in en_hit["zh"]
    assert en_hit["phonetic"] == "/ˈtærɪf/"
    assert "ECDICT 英汉" in en_hit["sources"]

    # Spanish diacritics must remain strictly separated (si != sí, ano != año)
    tei = b"""<?xml version="1.0" encoding="UTF-8"?>
    <TEI><text><body>
      <entry><form><orth>si</orth></form><sense><cit type="trans"><quote>if</quote></cit></sense></entry>
      <entry><form><orth>s\xc3\xad</orth></form><sense><cit type="trans"><quote>yes</quote></cit></sense></entry>
      <entry><form><orth>a\xc3\xb1o</orth></form><sense><cit type="trans"><quote>year</quote></cit></sense></entry>
    </body></text></TEI>"""
    items = local_dicts.parse_freedict_tei_bytes(tei, "es")
    by_norm = {it["norm"]: it["en"] for it in items}
    assert by_norm["si"] == "if"
    assert by_norm["sí"] == "yes"
    assert by_norm["año"] == "year"
    assert "ano" not in by_norm


@pytest.mark.skipif(
    not _GLOSS_DB_PATH.exists(),
    reason="Requires offline OpenRussian gloss lexicon (data/ru_gloss_lexicon.db)",
)
def test_translate_text_local_pack_bypasses_slow_remote_and_ai(isolated_env, monkeypatch: pytest.MonkeyPatch):
    tmp_path, _ = isolated_env
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO ai_providers (name, base_url, api_key, model, is_default, created_at)
               VALUES ('SlowAI', 'https://api.example.com/v1', 'fake-key', 'fake-model', 1, ?)""",
            (now,),
        )

    gz_path = tmp_path / "dabruks_fast.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fp:
        fp.write(
            "пошлина\n [m1]关税; 税费[/m]\n\n"
            "при этом\n [m1]并且; 同时[/m]\n\n"
            "встать на дыбы\n [m1]执意不肯; 强烈反对[/m]\n"
        )
    final_db = local_dicts.pack_db_path("dabruks")
    local_dicts._compile_bkrs_dsl_stream(gz_path, final_db.with_suffix(".db.tmp"), final_db, "test", "https://example.test", "dabruks")

    async def forbid_remote(*args, **kwargs):
        raise AssertionError("Must not call slow AI or remote dictionary when local pack hits")

    en_fill_calls = {"count": 0}

    async def fake_en_batch(texts, sl, tl, **kwargs):
        assert tl == "en"
        en_fill_calls["count"] += 1
        return ["dig one's heels in" for _ in texts]

    monkeypatch.setattr(translation, "_call_openai_compatible", forbid_remote)
    monkeypatch.setattr(translation, "_translate_dictionary_web", forbid_remote)
    monkeypatch.setattr(translation, "translate_free_yandex_batch", fake_en_batch)

    res = asyncio.run(
        translation.translate_text(
            text="пошлины",
            source_lang="ru",
            translation_type="word",
            lemma="пошлина",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert "关税" in res["zh"]
    assert res["source"].startswith("local_dict:")
    assert res["is_mock"] is False

    # Curated Russian phrase in BKRS (zh-only) gets 0ms offline English gloss (zero network!)
    curated_phrase = asyncio.run(
        translation.translate_text(
            text="При этом",
            source_lang="ru",
            translation_type="phrase",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert "同时" in curated_phrase["zh"]
    assert "at the same time" in curated_phrase["en"].lower()
    assert curated_phrase["source"].startswith("local_dict:")
    assert en_fill_calls["count"] == 0

    # Non-curated Russian phrase in BKRS (zh-only) supplements English fast & caches it, without calling slow AI
    phrase_res = asyncio.run(
        translation.translate_text(
            text="встать на дыбы",
            source_lang="ru",
            translation_type="phrase",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert "执意不肯" in phrase_res["zh"]
    assert phrase_res["en"] == "dig one's heels in"
    assert phrase_res["source"].startswith("local_dict:")
    assert en_fill_calls["count"] == 1

    # Second lookup hits SQLite EN cache (zero extra network calls)
    phrase_res2 = asyncio.run(
        translation.translate_text(
            text="встать на дыбы",
            source_lang="ru",
            translation_type="phrase",
            allow_mock=True,
            allow_web_fallback=True,
        )
    )
    assert phrase_res2["en"] == "dig one's heels in"
    assert en_fill_calls["count"] == 1


def test_deepl_provider_native_translation(isolated_env, monkeypatch: pytest.MonkeyPatch):
    now = utc_now()
    with get_conn() as conn:
        pid = conn.execute(
            """INSERT INTO ai_providers (name, base_url, api_key, model, is_default, created_at)
               VALUES ('DeepL Free', 'https://api-free.deepl.com/v2/translate', 'fake-deepl-key:fx', 'deepl-v2', 1, ?)""",
            (now,),
        ).lastrowid

    async def fake_deepl_batch(provider, texts, source_lang, target_lang):
        assert provider["api_key"] == "fake-deepl-key:fx"
        return ["你好" if target_lang.startswith("zh") else "Hello" for _ in texts]

    monkeypatch.setattr(translation, "_call_deepl_batch_lang", fake_deepl_batch)

    assert translation._is_deepl_provider({"base_url": "https://api-free.deepl.com/v2/translate"}) is True
    assert translation._is_deepl_provider({"base_url": "https://api.openai.com/v1"}) is False

    tr = asyncio.run(
        translation.translate_text(
            text="Привет",
            source_lang="ru",
            translation_type="sentence",
            provider_id=pid,
            allow_mock=False,
        )
    )
    assert tr["zh"] == "你好"
    assert tr["en"] == "Hello"
    assert tr["source"] == "ai:DeepL Free"

    test_res = asyncio.run(translation.test_provider_connection(pid))
    assert test_res["ok"] is True
    assert test_res["sample"] == {"zh": "你好", "en": "Hello"}


def test_new_en_es_offline_packs_yomitan_oewn_and_freedict_zh(isolated_env):
    import json
    import zipfile

    tmp_path, _ = isolated_env

    # Verify EN (>= 4 packs) and ES (>= 3 packs) catalog specs
    en_ids = [p["id"] for p in local_dicts.list_packs("en")]
    es_ids = [p["id"] for p in local_dicts.list_packs("es")]
    assert {"ecdict", "wiktionary_en_zh", "oewn_en", "freedict_eng_zho"}.issubset(en_ids)
    assert {"wiktionary_es_zh", "wiktionary_es_en", "freedict_spa_eng"}.issubset(es_ids)

    # 1. Yomitan Wiktionary EN->ZH compile & lookup (modern words + wiki-markup stripping)
    kty_en_zip = tmp_path / "kty_en_zh.zip"
    with zipfile.ZipFile(kty_en_zip, "w") as zf:
        zf.writestr("index.json", json.dumps({"revision": "2026.03.04"}))
        zf.writestr(
            "term_bank_1.json",
            json.dumps(
                [
                    [
                        "podcast",
                        "",
                        "",
                        "n",
                        0,
                        [
                            {
                                "type": "structured-content",
                                "content": [
                                    {
                                        "tag": "ol",
                                        "data": {"content": "glosses"},
                                        "content": [{"tag": "li", "content": [{"tag": "div", "content": ["播客"]}]}],
                                    },
                                    {"tag": "div", "data": {"content": "backlink"}, "content": ["Wiktionary"]},
                                ],
                            }
                        ],
                    ],
                    [
                        "hallucinate",
                        "",
                        "",
                        "v",
                        0,
                        [
                            {
                                "type": "structured-content",
                                "content": [
                                    {
                                        "tag": "ol",
                                        "data": {"content": "glosses"},
                                        "content": [{"tag": "li", "content": [{"tag": "div", "content": ["产生幻觉；使产生幻觉"]}]}],
                                    }
                                ],
                            }
                        ],
                    ],
                ],
                ensure_ascii=False,
            ),
        )
    en_zh_db = local_dicts.pack_db_path("wiktionary_en_zh")
    cnt_en_zh = local_dicts._compile_yomitan_zip(
        kty_en_zip, "en", "zh", en_zh_db.with_suffix(".db.tmp"), en_zh_db, "v1", "https://example.test/kty-en-zh.zip", "wiktionary_en_zh"
    )
    assert cnt_en_zh == 2

    # 2. Open English WordNet 2026 compile & combined lookup with wiktionary_en_zh
    oewn_zip = tmp_path / "oewn_2026.zip"
    with zipfile.ZipFile(oewn_zip, "w") as zf:
        zf.writestr(
            "src/yaml/entries-p.json",
            json.dumps({"podcast": {"n": {"pronunciation": [{"value": "ˈpɒdkɑːst"}]}}}),
        )
        zf.writestr(
            "src/yaml/noun.communication.json",
            json.dumps(
                {
                    "00001-n": {
                        "partOfSpeech": "n",
                        "members": ["podcast"],
                        "definition": ["a digital audio file made available on the Internet"],
                        "example": [{"text": "She hosts a weekly podcast."}],
                    },
                    "00002-n": {
                        "partOfSpeech": "n",
                        "members": ["LLM", "large language model"],
                        "definition": ["a language model trained on extremely large amounts of data"],
                    },
                }
            ),
        )
    oewn_db = local_dicts.pack_db_path("oewn_en")
    cnt_oewn = local_dicts._compile_oewn_zip(
        oewn_zip, oewn_db.with_suffix(".db.tmp"), oewn_db, "2026-edition", "https://example.test/oewn.zip", "oewn_en"
    )
    assert cnt_oewn == 3

    pod_hit = local_dicts.lookup_local_dictionaries("podcast", "en")
    assert pod_hit is not None
    assert "播客" in pod_hit["zh"]
    assert "digital audio file" in pod_hit["en"]
    assert pod_hit["phonetic"] == "/ˈpɒdkɑːst/"
    assert pod_hit["examples"] == ["She hosts a weekly podcast."]
    assert "Wiktionary 英汉" in pod_hit["sources"]
    assert "WordNet 2026" in pod_hit["sources"]

    # 3. Spanish Wiktionary ES->ZH + ES->EN dual offline lookup with diacritic isolation
    kty_es_zh_zip = tmp_path / "kty_es_zh.zip"
    with zipfile.ZipFile(kty_es_zh_zip, "w") as zf:
        zf.writestr("index.json", json.dumps({"revision": "2026.03.04"}))
        zf.writestr(
            "term_bank_1.json",
            json.dumps(
                [
                    [
                        "hospital",
                        "",
                        "",
                        "n",
                        0,
                        [
                            {
                                "type": "structured-content",
                                "content": [
                                    {
                                        "tag": "ol",
                                        "data": {"content": "glosses"},
                                        "content": [{"tag": "li", "content": [{"tag": "div", "content": ["*名詞\n*#醫院"]}]}],
                                    }
                                ],
                            }
                        ],
                    ],
                    [
                        "año",
                        "",
                        "",
                        "n",
                        0,
                        [
                            {
                                "type": "structured-content",
                                "content": [
                                    {
                                        "tag": "ol",
                                        "data": {"content": "glosses"},
                                        "content": [{"tag": "li", "content": [{"tag": "div", "content": ["年；岁"]}]}],
                                    }
                                ],
                            }
                        ],
                    ],
                ],
                ensure_ascii=False,
            ),
        )
    kty_es_en_zip = tmp_path / "kty_es_en.zip"
    with zipfile.ZipFile(kty_es_en_zip, "w") as zf:
        zf.writestr("index.json", json.dumps({"revision": "2026.03.04"}))
        zf.writestr(
            "term_bank_1.json",
            json.dumps(
                [
                    [
                        "año",
                        "",
                        "",
                        "n",
                        0,
                        [
                            {
                                "type": "structured-content",
                                "content": [
                                    {
                                        "tag": "ol",
                                        "data": {"content": "glosses"},
                                        "content": [{"tag": "li", "content": [{"tag": "div", "content": ["year"]}]}],
                                    }
                                ],
                            }
                        ],
                    ]
                ],
                ensure_ascii=False,
            ),
        )
    es_zh_db = local_dicts.pack_db_path("wiktionary_es_zh")
    es_en_db = local_dicts.pack_db_path("wiktionary_es_en")
    assert local_dicts._compile_yomitan_zip(kty_es_zh_zip, "es", "zh", es_zh_db.with_suffix(".db.tmp"), es_zh_db, "v1", "u", "wiktionary_es_zh") == 2
    assert local_dicts._compile_yomitan_zip(kty_es_en_zip, "es", "en", es_en_db.with_suffix(".db.tmp"), es_en_db, "v1", "u", "wiktionary_es_en") == 1

    hosp_hit = local_dicts.lookup_local_dictionaries("hospital", "es")
    assert hosp_hit is not None and hosp_hit["zh"] == "醫院" and "*名詞" not in hosp_hit["zh"]
    ano_tilde_hit = local_dicts.lookup_local_dictionaries("año", "es")
    assert ano_tilde_hit is not None and "年" in ano_tilde_hit["zh"] and ano_tilde_hit["en"] == "year"
    assert local_dicts.lookup_local_dictionaries("ano", "es") is None

    # 4. FreeDict eng-zho writes into zh field
    tei_en_zh = b"""<?xml version="1.0" encoding="UTF-8"?>
    <TEI><text><body>
      <entry><form><orth>algorithm</orth></form><sense><cit type="trans"><quote>\xe7\xae\x97\xe6\xb3\x95</quote></cit></sense></entry>
    </body></text></TEI>"""
    fd_items = local_dicts.parse_freedict_tei_bytes(tei_en_zh, "en", target_field="zh")
    assert fd_items[0]["zh"] == "算法" and fd_items[0]["en"] == ""

    # 5. Free ZH punctuation & modern EN->ZH MT polish
    assert "AI intelligent agents" in translation._prepare_en_for_free_mt("AI agents are changing work.")
    assert "ChatGPT" in translation._prepare_en_for_free_mt("Chat GPT versus Wikipedia")
    polished = translation._polish_free_zh_punctuation("所以um我们发现最有用的方法是看任务而不是整个职业杰夫*辛顿着名")
    assert "um" not in polished and "着名" not in polished and "著名" in polished and "杰夫·辛顿" in polished
    assert "，而不是" in polished


def test_openrussian_pack_status_consistency(isolated_env, monkeypatch: pytest.MonkeyPatch):
    tmp_path, _ = isolated_env
    missing_gloss = tmp_path / "missing_ru_gloss_lexicon.db"
    monkeypatch.setattr(local_dicts, "get_gloss_db_path", lambda: missing_gloss)

    # When ru_gloss_lexicon.db is missing: never report builtin=True alongside installed=False
    st_missing = local_dicts.get_pack_status("openrussian")
    assert st_missing["installed"] is False
    assert st_missing["builtin"] is False
    assert st_missing["enabled"] is False
    assert st_missing["entry_count"] == 0
    assert st_missing["state"] == "not_installed"
    assert st_missing["message"]

    # When ru_gloss_lexicon.db exists: builtin=True, installed=True, entry_count > 0
    import sqlite3 as _sqlite3

    present_gloss = tmp_path / "ru_gloss_lexicon.db"
    conn = _sqlite3.connect(str(present_gloss))
    conn.execute("CREATE TABLE lexicon_glosses(normalized TEXT, lemma TEXT, accented TEXT, pos TEXT, translations_en TEXT)")
    conn.execute("INSERT INTO lexicon_glosses VALUES ('мир', 'мир', 'мир', 'nouns', 'world; peace')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(local_dicts, "get_gloss_db_path", lambda: present_gloss)

    st_ready = local_dicts.get_pack_status("openrussian")
    assert st_ready["installed"] is True
    assert st_ready["builtin"] is True
    assert st_ready["enabled"] is True
    assert st_ready["entry_count"] == 1
    assert st_ready["state"] == "ready"
