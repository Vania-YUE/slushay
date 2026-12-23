from fastapi.testclient import TestClient
from app.db import get_conn, init_db, utc_now
from app.main import app
from app.services import translation
from app.services.study_rows import reading_rows


def test_mixed_source_preserves_names_repetitions_and_original():
    rows = [dict(id=i, text_ru=t, text_en="", text_zh="", start_ms=i*1000, end_ms=i*1000+1000)
            for i,t in enumerate(["Привет, друзья.", "Hi, friends.", "朋友们好。", "Я люблю YouTube.",
                                  "Я люблю YouTube.", "This is the Это русское вино.", "Москва. Moscow."])]
    visible = reading_rows(rows, "ru")
    assert [s["text_ru"] for s in visible] == ["Привет, друзья.", "Я люблю YouTube.", "Я люблю YouTube.",
                                              "Это русское вино.", "Москва."]
    assert not visible[0]["text_zh"] and not visible[0]["text_en"]
    assert visible[0]["follow_end_ms"] == 3000 and visible[0]["end_ms"] == 1000
    assert not rows[0]["text_zh"] and rows[-1]["text_ru"] == "Москва. Moscow."
    assert reading_rows(rows, "es") == rows
    assert reading_rows(rows[1:3], "ru") == rows[1:3]


def test_multilingual_import_one_row_per_russian_sentence(tmp_path, monkeypatch):
    path = tmp_path / "reading.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)
    with get_conn() as db:
        vid = db.execute("""INSERT INTO videos(youtube_id,url,title,language_code,created_at,updated_at)
                       VALUES ('abc12345678','local://test','Test','ru',?,?)""", (utc_now(),utc_now())).lastrowid
    calls = []
    async def translate(texts, lang, target):
        calls.append(texts)
        return ["你好，朋友们。", "我在莫斯科。"] if target == "zh-CN" else ["Hello, friends.", "I am in Moscow."]
    monkeypatch.setattr(translation, "translate_free_gtx_batch", translate)
    client = TestClient(app)
    url = f"/api/videos/{vid}"
    raw = ["Привет, друзья.", "Hi, friends.", "你好，朋友们。", "Я нахожусь в Москве.", "I in Moscov."]
    content = "\n\n".join(f"{i+1}\n00:00:0{i},000 --> 00:00:0{i+1},000\n{t}" for i,t in enumerate(raw))
    client.post(url+"/captions/import",json={"content":content,"format":"srt","track_lang":"source"}).raise_for_status()
    assert calls == [[raw[0],raw[3]]]*2
    full = client.get(url).json()["sentences"]
    assert [r["text_ru"] for r in full] == raw
    view = client.get(url+"?study=true").json()["sentences"]
    assert len(view) == 2
    assert view[0]["text_en"] == "Hello, friends." and view[0]["text_zh"] == "你好，朋友们。"
    assert view[1]["id"] == full[3]["id"] and view[1]["text_en"] == "I am in Moscow."
    assert view[0]["follow_end_ms"] == 3000
    status = client.get(url+"/captions/status?study=true").json()
    assert status["pipeline_stage"] == "completed"
    for d in (status, client.get('/api/videos?study=true').json()[0]):
        assert d["sentence_count"] == d["translated_count"] == 2



def test_no_foreign_intro_promoted_to_english_translation():
    lines = ["Hi.", "Привет, друзья.", "Welcome back to our channel.", "Меня зовут Анна.", "My name is Анна.", "Я работаю в Apple."]
    rows = [dict(id=i,text_ru=text, start_ms=i*1000,end_ms=(i+1)*1000,text_en="",text_zh="") for i,text in enumerate(lines)]
    view = reading_rows(rows, "ru")
    assert [r["id"] for r in view] == [1,3,5]
    assert not view[0]["text_en"]


def test_timed_compounds_keep_single_offsets_and_exact_text():
    from app.services.captions import TimedWord
    from app.routers.captions import _timed_tokens_for_text, get_adapter
    text = ">> Поезд в 7:30, билет 3,5 рубля."
    words = [TimedWord(t,i*500,i*500+420,"caption",.95) for i,t in enumerate(text.split())]
    parts, mapping = _timed_tokens_for_text(get_adapter("ru"),text,words)
    assert list(mapping.values()) == words
    assert all(text[t["start_char"]:t["end_char"]] == t["surface"] for t in parts)
    assert [parts[i]["surface"] for i in mapping] == [">>","Поезд","в","7:30","билет","3,5","рубля"]


def test_guest_ambiguous_origin_never_invents_manual_track():
    from app.services.youtube_panel import _unlabelled_track, PanelInvalid
    import pytest
    metadata = [["ru",False,False],["ru",True,False],["en",False,False]]
    assert _unlabelled_track(metadata,"ru") == ["ru",None,False]
    for bad in (["uk",False,False],["ru",True,True]):
        with pytest.raises(PanelInvalid):
            _unlabelled_track([*metadata,bad],"ru")


def test_one_browser_context_per_language_and_closes_pages(monkeypatch):
    import threading
    from types import SimpleNamespace
    from app.services import youtube_panel as panel
    calls = []
    closed = threading.Event()
    def context(locale):
        calls.append(locale)
        return SimpleNamespace(new_page=lambda: SimpleNamespace(close=lambda: calls.append("close")))
    browser = SimpleNamespace(is_connected=lambda: True, new_context=context, close=lambda: None)
    monkeypatch.setattr(panel,"_open_guest",lambda: (SimpleNamespace(stop=closed.set),browser))
    monkeypatch.setattr(panel,"_read_page",lambda page,vid,*_: vid)
    try:
        for lang in ("ru","ru","es"):
            assert panel.read_panel("abc12345678",lang,lambda: False)=="abc12345678"
    finally:
        panel.close_guest()
    assert closed.wait(2)
    assert calls == ["ru-RU", "close", "close", "es-ES", "close"]


def test_transport_retry_never_retries_denials(monkeypatch):
    import pytest
    from app.services import youtube as yt
    monkeypatch.setattr(yt.time, "sleep", lambda _: None)
    for code in ("NETWORK_TIMEOUT", "REQUEST_BLOCKED", "RATE_LIMITED", "LOGIN_REQUIRED"):
        trace = yt._JobTracer("job", "abc12345678", "ru")
        calls = []
        def simulate(*_):
            calls.append(code)
            if len(calls) == 1:
                raise yt.CaptionFetchError(code, "test")
            return "ok"
        monkeypatch.setattr(yt, "retrieve", simulate)
        if code == "NETWORK_TIMEOUT":
            assert yt._retrieve_with_recovery("abc12345678", "ru", "job", trace, lambda *_: None) == "ok"
            assert len(calls) == 2
        else:
            with pytest.raises(yt.CaptionFetchError):
                yt._retrieve_with_recovery("abc12345678", "ru", "job", trace, lambda *_: None)
            assert len(calls) == 1


def test_new_video_path_reusable_for_multiple_links(tmp_path, monkeypatch):
    from app.services import youtube as yt
    from app.services.captions import TimedWord, ParsedCue, PreparedSentence
    from app.routers.captions import timed_tokens, time_signature, raw_words, raw_rows
    path = tmp_path / "links.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)
    source = "Поезд в 7:30, билет 3,5 рубля."
    translated = "Train at 7:30."
    words = [TimedWord(t,i*500,i*500+420,"caption",.95) for i,t in enumerate(source.split())]
    def retrieve(video_id, lang):
        return yt.TrackBundle(video_id, lang, lang, True, "test", title="Test", duration_ms=6000,
            raw_cues=[ParsedCue(0,0,3000,source),ParsedCue(1,3000,6000,translated)],
            sentences=[PreparedSentence(0,3000,source,[0],words,"caption"),
                       PreparedSentence(3000,6000,translated,[1],[],"estimated")],
            job_id=yt._ACTIVE_JOB_CTX.get()["job_id"],word_timing_source="caption")
    async def translate(texts, lang, target):
        assert texts == [source]
        return ["火车七点半出发。" if target=="zh-CN" else translated]
    monkeypatch.setattr(yt,"retrieve",retrieve)
    monkeypatch.setattr(translation,"translate_free_gtx_batch",translate)
    client=TestClient(app)
    for url in ("https://youtu.be/abc12345678","https://www.youtube.com/watch?v=zyx98765432"):
        new=client.post("/api/videos",json={"url":url,"language_code":"ru"})
        new.raise_for_status()
        vid=new.json()["id"]
        detail=client.get(f"/api/videos/{vid}?study=true").json()
        assert detail["video"]["pipeline_stage"] == "completed", detail["video"]["caption_message"]
        assert len(detail["sentences"])==1
        row=detail["sentences"][0]
        assert row["text_ru"]==source and row["text_zh"] and row["text_en"]==translated
        with get_conn() as conn:
            assert time_signature([w for _,w in timed_tokens(conn,vid)])==time_signature(words)
            assert time_signature(raw_words(raw_rows(conn,vid)))==time_signature(words)


def test_parallel_captions_can_have_longer_english_lines():
    from app.services.youtube_panel import panel_cues, PanelInvalid
    import pytest
    rows = [["0:00", "Добрый день! Good afternoon, everybody!"],
            ["0:08", "Как дела? How are you doing today?"],
            ["0:16", "Я дома. I am at home right now."]]
    assert len(panel_cues(rows, 19000, "ru")) == 3
    with pytest.raises(PanelInvalid):
        panel_cues([["0:00","We visited Москва with Алексей, Елена and Александр."]], 4000, "ru")


def test_timed_adjacent_punct_words_coexist_with_merged_numbers_and_repeats():
    from app.services.captions import TimedWord
    from app.routers.captions import _timed_tokens_for_text, get_adapter
    adapter = get_adapter("ru")

    # Separate and same-span adjacent punctuation words coexisting with merged numeric units & repeats.
    text = "В 7:30,билет 3,5 рубля, да,нет, и в 7:30,да,нет."
    raw = ["В", "7:30", "билет", "3,5", "рубля", "да", "нет", "и", "в", "7:30", "да", "нет"]
    words = [TimedWord(t, i * 300, i * 300 + 240, "caption", 0.95) for i, t in enumerate(raw)]
    parts, mapping = _timed_tokens_for_text(adapter, text, words)
    assert list(mapping.values()) == words
    assert list(mapping) == sorted(mapping)
    assert [parts[i]["surface"] for i in mapping] == raw
    assert all(text[t["start_char"]:t["end_char"]] == t["surface"] for t in parts)
    assert [t["token_index"] for t in parts] == list(range(len(parts)))

    # Parentheses, slash, em-dash without spaces alongside decimal compounds and loanword diacritics.
    text2 = "Цена(3,5/4,5)—café,да!"
    raw2 = ["Цена", "3,5", "4,5", "café", "да"]
    words2 = [TimedWord(t, i * 300, i * 300 + 240, "caption", 0.94) for i, t in enumerate(raw2)]
    parts2, mapping2 = _timed_tokens_for_text(adapter, text2, words2)
    assert list(mapping2.values()) == words2
    assert [parts2[i]["surface"] for i in mapping2] == raw2
    assert all(text2[t["start_char"]:t["end_char"]] == t["surface"] for t in parts2)


def test_timed_repeats_subtokens_and_punct_tokens_never_misalign_or_merge_spaces():
    from app.services.captions import TimedWord
    from app.routers.captions import _timed_tokens_for_text, get_adapter
    adapter = get_adapter("ru")

    # Sub-tokens ('30', '7') appear standalone and inside '7:30' in the same sentence.
    text = "Через 30 минут, в 7:30, и ещё 7 и 30."
    raw = ["Через", "30", "минут", "в", "7:30", "и", "ещё", "7", "и", "30"]
    words = [TimedWord(t, i * 250, i * 250 + 200, "caption", 0.95) for i, t in enumerate(raw)]
    parts, mapping = _timed_tokens_for_text(adapter, text, words)
    assert list(mapping.values()) == words
    assert [parts[i]["surface"] for i in mapping] == raw

    # Repeated word with one untimed occurrence prefers the occurrence contiguous with 'в 7:30'.
    text_rep = "да, да,в 7:30."
    words_rep = [
        TimedWord("да", 200, 380, "caption", 0.95),
        TimedWord("в", 400, 480, "caption", 0.95),
        TimedWord("7:30", 500, 860, "caption", 0.95),
    ]
    parts_rep, map_rep = _timed_tokens_for_text(adapter, text_rep, words_rep)
    assert list(map_rep.values()) == words_rep
    assert [parts_rep[i]["start_char"] for i in map_rep] == [4, 7, 9]

    # Punctuation-only TimedWord matches exact surface and never steals a different punctuation span.
    text_p = "— >> Поезд в 7:30,билет."
    raw_p = ["—", "Поезд", "в", "7:30", "билет"]
    words_p = [TimedWord(t, i * 250, i * 250 + 200, "caption", 0.95) for i, t in enumerate(raw_p)]
    parts_p, map_p = _timed_tokens_for_text(adapter, text_p, words_p)
    assert list(map_p.values()) == words_p
    assert [parts_p[i]["surface"] for i in map_p] == raw_p
    assert parts_p[next(iter(map_p))]["start_char"] == 0

    # Integrity guard: never merge across spaces to satisfy a compound TimedWord, and never substitute wrong punct.
    text_space = "Поезд в 7 30."
    words_space = [
        TimedWord("Поезд", 0, 200, "caption", 0.95),
        TimedWord("в", 220, 320, "caption", 0.95),
        TimedWord("7:30", 350, 750, "caption", 0.95),
    ]
    _, map_space = _timed_tokens_for_text(adapter, text_space, words_space)
    assert len(map_space) < len(words_space)

    text_wrong_p = ">> Поезд в 7:30."
    words_wrong_p = [
        TimedWord("—", 0, 100, "caption", 0.95),
        TimedWord("Поезд", 120, 320, "caption", 0.95),
        TimedWord("в", 340, 440, "caption", 0.95),
        TimedWord("7:30", 460, 860, "caption", 0.95),
    ]
    _, map_wrong_p = _timed_tokens_for_text(adapter, text_wrong_p, words_wrong_p)
    assert len(map_wrong_p) < len(words_wrong_p)


def test_ingest_preserves_adjacent_punct_compounds_and_keeps_strict_422_gate(tmp_path, monkeypatch):
    from app.services import youtube as yt
    from app.services.captions import TimedWord, ParsedCue, PreparedSentence
    from app.routers.captions import timed_tokens, time_signature, raw_words, raw_rows

    path = tmp_path / "adjacent_compounds.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)

    sent1 = "В 7:30,билет рубля."
    sent2 = "Да,нет, 3,5 рубля."
    w1 = [
        TimedWord("В", 100, 260, "caption", 0.95),
        TimedWord("7:30", 1600, 1950, "caption", 0.95),
        TimedWord("билет", 2000, 2350, "caption", 0.95),
        TimedWord("рубля", 2400, 2850, "caption", 0.95),
    ]
    w2 = [
        TimedWord("Да", 3100, 3350, "caption", 0.95),
        TimedWord("нет", 3400, 3680, "caption", 0.95),
        TimedWord("3,5", 3750, 4150, "caption", 0.95),
        TimedWord("рубля", 4200, 4700, "caption", 0.95),
    ]
    all_words = w1 + w2

    def retrieve_ok(video_id, lang):
        return yt.TrackBundle(
            video_id, lang, lang, True, "L2_auto", title="Adjacent Test", duration_ms=5000,
            raw_cues=[ParsedCue(0, 0, 3000, sent1), ParsedCue(1, 3000, 5000, sent2)],
            sentences=[
                PreparedSentence(0, 3000, sent1, [0], w1, "caption"),
                PreparedSentence(3000, 5000, sent2, [1], w2, "caption"),
            ],
            job_id=yt._ACTIVE_JOB_CTX.get()["job_id"], word_timing_source="caption",
        )

    async def translate(texts, lang, target):
        assert texts == [sent1, sent2]
        return (["七点半，车票卢布。", "是，不是，3.5 卢布。"] if target == "zh-CN"
                else ["At 7:30, ticket rubles.", "Yes, no, 3.5 rubles."])

    monkeypatch.setattr(yt, "retrieve", retrieve_ok)
    monkeypatch.setattr(translation, "translate_free_gtx_batch", translate)
    client = TestClient(app)

    res = client.post("/api/videos", json={"url": "https://youtu.be/adj12345678", "language_code": "ru"})
    res.raise_for_status()
    vid = res.json()["id"]
    detail = client.get(f"/api/videos/{vid}?study=true").json()
    assert detail["video"]["pipeline_stage"] == "completed", detail["video"]["caption_message"]
    assert len(detail["sentences"]) == 2
    with get_conn() as conn:
        assert time_signature([w for _, w in timed_tokens(conn, vid)]) == time_signature(all_words)
        assert time_signature(raw_words(raw_rows(conn, vid))) == time_signature(all_words)

    # Validation gate must still reject genuine timing/text mismatch (space-split '7 30' vs '7:30').
    def retrieve_bad(video_id, lang):
        bad_text = "Поезд в 7 30."
        bad_words = [
            TimedWord("Поезд", 0, 250, "caption", 0.95),
            TimedWord("в", 300, 420, "caption", 0.95),
            TimedWord("7:30", 500, 900, "caption", 0.95),
        ]
        return yt.TrackBundle(
            video_id, lang, lang, True, "L2_auto", title="Bad Split", duration_ms=1500,
            raw_cues=[ParsedCue(0, 0, 1500, bad_text)],
            sentences=[PreparedSentence(0, 1500, bad_text, [0], bad_words, "caption")],
            job_id=yt._ACTIVE_JOB_CTX.get()["job_id"], word_timing_source="caption",
        )

    monkeypatch.setattr(yt, "retrieve", retrieve_bad)
    res_bad = client.post("/api/videos", json={"url": "https://youtu.be/bad12345678", "language_code": "ru"})
    res_bad.raise_for_status()
    vid_bad = res_bad.json()["id"]
    detail_bad = client.get(f"/api/videos/{vid_bad}?study=true").json()
    assert detail_bad["video"]["caption_state"] == "failed"
    assert detail_bad["video"]["caption_error_code"] == "VALIDATION_FAILED"
    assert detail_bad["sentences"] == []


def test_segmenter_preserves_compounds_with_adjacent_punct_and_rejects_space_split():
    import pytest
    from app.services.captions import ParsedCue, TimedWord
    from app.services.segmenter import SemanticSentenceSegmenter, SentenceIntegrityValidator

    cues = [
        ParsedCue(0, 0, 2600, "В 7:30,билет 3,5 рубля."),
        ParsedCue(1, 2700, 5200, "Цена(3,5/4,5)—café,да!"),
    ]
    raw = ["В", "7:30", "билет", "3,5", "рубля", "Цена", "3,5", "4,5", "café", "да"]
    words = [TimedWord(t, i * 480, i * 480 + 380, "caption", 0.95) for i, t in enumerate(raw)]
    seg = SemanticSentenceSegmenter("ru")
    out = seg.segment(cues, words, strict_words=True)
    assert [w for s in out for w in s.words] == words
    assert SentenceIntegrityValidator().validate(cues, out, words)["ok"]

    bad_cues = [ParsedCue(0, 0, 1500, "Поезд в 7 30.")]
    bad_words = [
        TimedWord("Поезд", 0, 250, "caption", 0.95),
        TimedWord("в", 300, 420, "caption", 0.95),
        TimedWord("7:30", 500, 900, "caption", 0.95),
    ]
    with pytest.raises(ValueError):
        seg.segment(bad_cues, bad_words, strict_words=True)


def test_music_tags_stripped_in_new_imports_and_existing_study_rows():
    from app.services.captions import ParsedCue, clean_caption_text, sanitize_cues, strip_music_tags
    from app.services.russian_nlp import tokenize_sentence

    # 1) New imports: inline & standalone music markers removed across RU/EN/ES/ZH, spoken words preserved
    assert clean_caption_text("[музыка]") == ""
    assert clean_caption_text("【音乐】") == ""
    assert clean_caption_text("♪ [Music] ♪") == ""
    assert clean_caption_text("но [му\u0301зыка] у ИИ вообще нет воли.") == "но у ИИ вообще нет воли."
    assert strip_music_tags("但[音乐]AI根本没有自己的意志。") == "但AI根本没有自己的意志。"
    assert strip_music_tags("but [music] AI has no will.") == "but AI has no will."
    assert strip_music_tags("hola [Música] mundo") == "hola mundo"
    # Spoken word "музыка" / "music" / "音乐" outside brackets must never be deleted
    assert clean_caption_text("Мне нравится эта музыка.") == "Мне нравится эта музыка."
    assert clean_caption_text("I love music.") == "I love music."
    assert clean_caption_text("我喜欢听音乐。") == "我喜欢听音乐。"

    cues = sanitize_cues(
        [
            ParsedCue(0, 0, 1200, "[музыка]"),
            ParsedCue(1, 1300, 3500, "но [музыка] у ИИ нет воли."),
            ParsedCue(2, 3600, 4500, "【背景音乐】"),
        ]
    )
    assert len(cues) == 1
    assert cues[0].text == "но у ИИ нет воли."

    # 2) Existing stored videos: study reading_rows strips music tags from text_ru, text_zh, text_en AND tokens
    raw_ru = "но [музыка] у ИИ вообще нет воли."
    toks = tokenize_sentence(raw_ru)
    existing_rows = [
        {"id": 1, "start_ms": 0, "end_ms": 1200, "text_ru": "[музыка]", "text_ru_stressed": "[му́зыка]", "text_zh": "【音乐】", "text_en": "[music]", "tokens": tokenize_sentence("[музыка]")},
        {
            "id": 2,
            "start_ms": 1300,
            "end_ms": 4000,
            "text_ru": raw_ru,
            "text_ru_stressed": "но [му́зыка] у ИИ вообще́ нет во́ли.",
            "text_zh": "但[音乐]AI根本没有意志。",
            "text_en": "but [music] AI has no will.",
            "tokens": toks,
        },
    ]
    cleaned_ru = reading_rows(existing_rows, "ru")
    assert len(cleaned_ru) == 1
    assert cleaned_ru[0]["text_ru"] == "но у ИИ вообще нет воли."
    assert cleaned_ru[0]["text_ru_stressed"] == "но у ИИ вообще́ нет во́ли."
    assert cleaned_ru[0]["text_zh"] == "但AI根本没有意志。"
    assert cleaned_ru[0]["text_en"] == "but AI has no will."
    assert [t["surface"] for t in cleaned_ru[0]["tokens"]] == ["но", "у", "ИИ", "вообще", "нет", "воли", "."]

    # Also works for English and Spanish videos
    en_rows = [
        {"id": 10, "start_ms": 0, "end_ms": 1000, "text_ru": "[Music]", "text_zh": "[音乐]", "text_en": ""},
        {"id": 11, "start_ms": 1100, "end_ms": 3000, "text_ru": "Hello [Music] world.", "text_zh": "你好【音乐】世界。", "text_en": ""},
    ]
    cleaned_en = reading_rows(en_rows, "en")
    assert len(cleaned_en) == 1
    assert cleaned_en[0]["text_ru"] == "Hello world."
    assert cleaned_en[0]["text_zh"] == "你好世界。"
