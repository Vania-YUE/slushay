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
        return FakeResp(200, f"TR({q})")

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    out = asyncio.run(translate_free_gtx_batch(["Привет", "Пока"], "ru", "zh-CN"))
    assert out == ["TR(Привет)", "TR(Пока)"]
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
