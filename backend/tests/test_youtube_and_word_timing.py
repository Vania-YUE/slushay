from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services.captions import (
    ParsedCue,
    PreparedSentence,
    TimedWord,
    align_words_to_sentences,
    deduplicate_rolling_cues,
    fill_estimated_token_timings,
    parse_json3_payload,
    parse_srv3_payload,
    parse_vtt_with_words,
    segment_words_into_sentences,
)
from app.services.translation import translate_free_gtx_batch
from app.services.youtube import _is_valid_source_track, _lang_rank, extract_youtube_id


def test_youtube_url_variants_and_rejection():
    expected = "4IdB6b7ERc4"
    urls = [
        f"https://www.youtube.com/watch?v={expected}",
        f"https://youtube.com/watch?v={expected}&t=42s&list=PLxyz123",
        f"https://m.youtube.com/watch?v={expected}&feature=share",
        f"https://music.youtube.com/watch?v={expected}",
        f"https://youtu.be/{expected}?si=abcDEF123_xyz&t=18",
        f"https://www.youtube.com/shorts/{expected}?feature=share",
        f"https://www.youtube.com/live/{expected}?si=live123",
        f"https://www.youtube.com/embed/{expected}",
        f"https://www.youtube.com/v/{expected}",
        expected,
        f"看看这个视频 https://youtu.be/{expected}?si=share99 对俄语听力很有帮助",
    ]
    for raw in urls:
        assert extract_youtube_id(raw) == expected, f"Failed on URL: {raw}"

    with pytest.raises(ValueError):
        extract_youtube_id("https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf")
    with pytest.raises(ValueError):
        extract_youtube_id("not-a-video-link")


def test_language_ranking_and_tlang_rejection():
    assert _lang_rank("ru", "ru") == 0
    assert _lang_rank("ru-RU", "ru") == 1
    assert _lang_rank("es", "es") == 0
    assert _lang_rank("es-419", "es") == 1
    assert _lang_rank("es_ES", "es") == 1
    assert _lang_rank("en", "ru") == -1

    assert _is_valid_source_track("https://www.youtube.com/api/timedtext?v=4IdB6b7ERc4&lang=ru", "4IdB6b7ERc4", "ru") is True
    assert _is_valid_source_track("https://www.youtube.com/api/timedtext?v=4IdB6b7ERc4&lang=ru&tlang=en", "4IdB6b7ERc4", "ru") is False
    assert _is_valid_source_track("https://www.youtube.com/api/timedtext?v=OTHER123456&lang=ru", "4IdB6b7ERc4", "ru") is False


def test_json3_word_timestamps_rolling_cleanup_and_segmentation():
    json3 = {
        "events": [
            {
                "tStartMs": 1000,
                "dDurationMs": 5000,  # rolling display window, NOT speech duration of individual words!
                "segs": [
                    {"utf8": "Я"},
                    {"utf8": " сегодня", "tOffsetMs": 300},
                    {"utf8": " встретил", "tOffsetMs": 820},
                ],
            },
            {"tStartMs": 2400, "dDurationMs": 2000, "aAppend": 1, "segs": [{"utf8": "\n"}]},
            {
                "tStartMs": 2420,
                "dDurationMs": 3500,
                "segs": [
                    {"utf8": "старого", "tOffsetMs": 0},
                    {"utf8": " друга.", "tOffsetMs": 580},
                    {"utf8": " Он", "tOffsetMs": 1400},
                    {"utf8": " рад.", "tOffsetMs": 1800},
                ],
            },
        ]
    }
    raw_cues, words = parse_json3_payload(json3)
    assert len(raw_cues) == 2
    assert len(words) == 7
    assert [w.text for w in words] == ["Я", "сегодня", "встретил", "старого", "друга.", "Он", "рад."]
    assert [w.start_ms for w in words] == [1000, 1300, 1820, 2420, 3000, 3820, 4220]
    assert all(w.timing_source == "caption" for w in words)
    # Word end_ms uses next word start / bounded estimate, NOT 6000ms display window
    assert words[0].end_ms <= 1300
    assert words[4].end_ms < 3820

    sentences = segment_words_into_sentences(words, raw_cues)
    assert len(sentences) == 2
    assert sentences[0].text == "Я сегодня встретил старого друга."
    assert len(sentences[0].words) == 5
    assert sentences[1].text == "Он рад."
    assert len(sentences[1].words) == 2


def test_rolling_vtt_dedup_keeps_natural_fillers():
    cues = [
        ParsedCue(0, 1000, 3000, "Ну короче привет"),
        ParsedCue(1, 2800, 4600, "короче привет как дела"),
        ParsedCue(2, 5000, 6200, "Да, да, всё хорошо."),
    ]
    cleaned = deduplicate_rolling_cues(cues)
    assert len(cleaned) == 3
    assert cleaned[1].text == "как дела"
    assert cleaned[2].text == "Да, да, всё хорошо."


def test_cross_align_manual_sentences_to_asr_words_and_estimated_fallback():
    sentences = [
        PreparedSentence(start_ms=12000, end_ms=15500, text="Я сегодня встретил старого друга."),
    ]
    asr_words = [
        TimedWord("Я", 12100, 12340, "caption", 0.95),
        TimedWord("сегодня", 12380, 12900, "caption", 0.94),
        TimedWord("встретил", 12960, 13450, "caption", 0.93),
        # Notice missing 'старого' in ASR -> should be interpolated cleanly between 13450 and 14630
        TimedWord("друга", 14630, 15100, "caption", 0.96),
    ]
    cov = align_words_to_sentences(sentences, asr_words, lang="ru", source_tag="caption")
    assert cov == pytest.approx(0.8, rel=0.05)
    words = sentences[0].words
    assert len(words) == 5
    assert words[2].start_ms == 12960 and words[2].timing_source == "caption"
    assert words[3].timing_source == "estimated"
    assert 13450 <= words[3].start_ms < words[3].end_ms <= 14630
    assert words[4].start_ms == 14630 and words[4].timing_source == "caption"

    # Historical tokens without DB timestamps receive bounded 'estimated' timings at read time
    raw_toks = [
        {"id": 1, "surface": "Hola", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 2, "surface": "mundo", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
    ]
    filled = fill_estimated_token_timings(2000, 4000, raw_toks)
    assert filled[0]["timing_source"] == "estimated"
    assert filled[0]["start_ms"] == 2000
    assert filled[1]["end_ms"] == 4000


def test_free_batch_translation_alignment_guard(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    class FakeResp:
        def __init__(self, status_code: int, text: str):
            self.status_code = status_code
            self._text = text

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)

        def json(self):
            return [[[self._text, "src", None, None, 1]]]

    async def fake_post(self, url, params=None, data=None, **kwargs):
        q = str((data or {}).get("q", ""))
        calls.append(q)
        # Simulate batch newline collapse mismatch on multi-line payload -> force per-line fallback!
        if "\n" in q:
            return FakeResp(200, "合并成了一行")
        return FakeResp(200, {"Привет": "你好", "Пока": "再见"}[q])

    async def unavailable(*args, **kwargs):
        return []

    monkeypatch.setattr("app.services.translation.translate_free_yandex_batch", unavailable)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    out = asyncio.run(translate_free_gtx_batch(["Привет", "Пока"], "ru", "zh-CN"))
    assert out == ["你好", "再见"]
    assert len(calls) == 3  # 1 failed aligned batch + 2 safe individual calls


def test_api_token_timings_and_pipeline_status_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "wt.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    with TestClient(app) as client:
        v = client.post("/api/videos/seed-sample?language_code=ru").json()
        detail = client.get(f"/api/videos/{v['id']}").json()
        toks = [t for t in detail["sentences"][0]["tokens"] if not t["is_punctuation"]]
        assert len(toks) > 0
        assert all(t["start_ms"] is not None and t["timing_source"] == "estimated" for t in toks)

        st = client.get(f"/api/videos/{v['id']}/captions/status")
        assert st.status_code == 200
        assert st.json()["sentence_count"] == len(detail["sentences"])


def test_parse_vtt_inline_word_timestamps_and_srv3_native_offsets():
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.200\n"
        "Привет<00:00:01.450><c> друзья</c><00:00:02.100><c> сегодня</c>\n\n"
        "00:00:03.200 --> 00:00:05.000\n"
        "Привет друзья сегодня\n"
        "мы<00:00:03.600><c> учим</c><00:00:04.250><c> русский</c>\n"
    )
    cues, words = parse_vtt_with_words(vtt)
    assert len(cues) == 2
    assert [w.text for w in words] == ["Привет", "друзья", "сегодня", "мы", "учим", "русский"]
    assert [w.start_ms for w in words] == [1000, 1450, 2100, 3200, 3600, 4250]
    assert all(w.timing_source == "caption" for w in words)
    assert all(w.start_ms < w.end_ms for w in words)
    assert words[0].end_ms <= 1450 and words[2].end_ms <= 3200

    srv3 = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<timedtext format="3"><body>'
        '<p t="2000" d="2800">'
        '<s t="0">Доброе</s><s t="550"> утро</s><s t="1200"> Москва</s>'
        '</p></body></timedtext>'
    )
    s_cues, s_words = parse_srv3_payload(srv3)
    assert len(s_cues) == 1
    assert [w.text for w in s_words] == ["Доброе", "утро", "Москва"]
    assert [w.start_ms for w in s_words] == [2000, 2550, 3200]
    assert all(w.timing_source == "caption" for w in s_words)
    assert s_words[0].end_ms <= 2550 and s_words[1].end_ms <= 3200


def test_anti_rush_estimated_timings_sub_cues_pauses_and_partial_anchors():
    # 1) Merged sentence with 3 raw sub-cues: slow 4s opening must NOT rush into cue 2 at 1.5s!
    toks = [
        {"id": 1, "surface": "Привет", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 2, "surface": ",", "is_punctuation": 1, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 3, "surface": "друзья", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 4, "surface": ".", "is_punctuation": 1, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 5, "surface": "Сегодня", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 6, "surface": "мы", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 7, "surface": "говорим", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 8, "surface": "о", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 9, "surface": "книгах", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 10, "surface": "и", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 11, "surface": "деталях", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
    ]
    sub_cues = [
        {"start_ms": 0, "end_ms": 4000, "raw_text": "Привет, друзья."},
        {"start_ms": 4000, "end_ms": 7000, "raw_text": "Сегодня мы говорим о книгах"},
        {"start_ms": 7000, "end_ms": 10000, "raw_text": "и деталях"},
    ]
    filled = fill_estimated_token_timings(0, 10000, toks, sub_cues=sub_cues)
    non_punct = [t for t in filled if not t["is_punctuation"]]
    # 'Сегодня' starts at sub-cue 2 boundary (>= 4000ms), never rushing at 1500ms!
    assert non_punct[2]["surface"] == "Сегодня"
    assert non_punct[2]["start_ms"] >= 4000
    # Comma creates real pause gap between 'Привет' and 'друзья'
    assert non_punct[1]["start_ms"] - non_punct[0]["end_ms"] >= 200
    # 'и' starts at sub-cue 3 boundary (>= 7000ms) and ends strictly at 10000ms
    assert non_punct[7]["surface"] == "и" and non_punct[7]["start_ms"] >= 7000
    assert non_punct[-1]["end_ms"] == 10000
    assert all(0 <= t["start_ms"] < t["end_ms"] <= 10000 for t in non_punct)
    assert all(non_punct[i]["end_ms"] <= non_punct[i + 1]["start_ms"] for i in range(len(non_punct) - 1))

    # 2) Partial anchors preserved strictly and missing gaps filled inside neighbor bounds
    partial = [
        {"id": 1, "surface": "Я", "is_punctuation": 0, "start_ms": 1000, "end_ms": 1200, "timing_source": "caption"},
        {"id": 2, "surface": "учу", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"id": 3, "surface": "русский", "is_punctuation": 0, "start_ms": 2200, "end_ms": 2800, "timing_source": "caption"},
    ]
    out_p = fill_estimated_token_timings(1000, 3000, partial)
    assert out_p[0]["start_ms"] == 1000 and out_p[0]["timing_source"] == "caption"
    assert out_p[1]["timing_source"] == "estimated" and 1200 <= out_p[1]["start_ms"] < out_p[1]["end_ms"] <= 2200
    assert out_p[2]["start_ms"] == 2200 and out_p[2]["timing_source"] == "caption"

    # 3) Dense short sentence NEVER overflows sentence end_ms
    dense = [{"id": i, "surface": f"слово{i}", "is_punctuation": 0, "start_ms": None, "end_ms": None, "timing_source": ""} for i in range(10)]
    out_d = fill_estimated_token_timings(5000, 5400, dense)
    assert out_d[0]["start_ms"] == 5000 and out_d[-1]["end_ms"] == 5400
    assert all(5000 <= t["start_ms"] < t["end_ms"] <= 5400 for t in out_d)


def test_segmenter_uses_syllable_and_pause_weights_and_align_words_refines_bounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.db import get_conn, utc_now
    from app.services import youtube as yt
    from app.services.segmenter import SemanticSentenceSegmenter

    # 1) Multi-sentence cue with no word timings must account for syllables & terminal pause, not equal word count
    cue = ParsedCue(0, 8000, 16000, "Достопримечательности Москвы? Да, я тут.")
    segs = SemanticSentenceSegmenter("ru").segment([cue], strict_words=False)
    assert len(segs) == 2
    # Equal word count would split at 8000 + 8000*(2/5) = 11200ms; syllable+pause weights give > 11800ms before 'Да'
    assert segs[1].start_ms >= 11800
    assert segs[0].end_ms <= segs[1].start_ms

    # 2) Background align_words action must persist refined millisecond sentence bounds onto unedited sentences
    db_file = tmp_path / "align_bounds.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            "INSERT INTO videos(youtube_id,url,title,language_code,caption_state,caption_job,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("align123456", "https://youtu.be/align123456", "Align Test", "ru", "ready", "job1", now, now),
        ).lastrowid
        conn.execute(
            "INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,original_start_ms,original_end_ms,is_edited) VALUES (?,?,?,?,?,?,?,?,0)",
            (vid, 0, 8000, 9300, "Чем это отличается?", "Чем это отличается?", 8000, 9300),
        )
        conn.execute(
            "INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,original_start_ms,original_end_ms,is_edited) VALUES (?,?,?,?,?,?,?,?,0)",
            (vid, 1, 9300, 13000, "Что раньше было.", "Что раньше было.", 9300, 13000),
        )
        video_row = dict(conn.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone())

    fake_words = [
        TimedWord("Чем", 8500, 8800, "caption", 0.95),
        TimedWord("это", 8840, 8960, "caption", 0.95),
        TimedWord("отличается?", 8960, 9600, "caption", 0.95),
        TimedWord("Что", 10520, 10720, "caption", 0.95),
        TimedWord("раньше", 10720, 11310, "caption", 0.95),
        TimedWord("было.", 11400, 11850, "caption", 0.95),
    ]
    monkeypatch.setattr(yt, "retrieve_asr_word_stream", lambda *_: fake_words)
    yt.process(video_row, "job1", action="align_words", force=True)

    with get_conn() as conn:
        rows = conn.execute("SELECT start_ms, end_ms, timing_source FROM sentences WHERE video_id=? ORDER BY seq_index", (vid,)).fetchall()
    assert rows[0]["start_ms"] == 8500 and rows[0]["end_ms"] == 9600 and rows[0]["timing_source"] == "caption"
    assert rows[1]["start_ms"] == 10520 and rows[1]["end_ms"] == 11850 and rows[1]["timing_source"] == "caption"
