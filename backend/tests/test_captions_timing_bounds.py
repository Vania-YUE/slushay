"""Regression tests for sentence-bounded, non-overlapping token timings (P1 S01)."""

from __future__ import annotations

from app.services.captions import fill_estimated_token_timings


def _assert_bounded_and_monotonic(sent_start: int, sent_end: int, tokens: list[dict]) -> None:
    words = [t for t in tokens if not t.get("is_punctuation")]
    prev_end = sent_start
    for w in words:
        s = w["start_ms"]
        e = w["end_ms"]
        assert s is not None and e is not None
        assert sent_start <= s <= e <= sent_end, f"out of bounds: {w} vs [{sent_start}, {sent_end}]"
        assert s >= prev_end, f"overlap/backwards: {w} after prev_end={prev_end}"
        prev_end = e


def test_reproduces_b01_pre_sentence_asr_tokens_and_preserves_valid_anchors():
    """Exact pattern from BV1mbiPB1EiF sentence 11 (54380..57400) where leading ASR words drifted to 48560."""
    tokens = [
        {"surface": "12-1", "is_punctuation": 0, "start_ms": 48560, "end_ms": 49380, "timing_source": "asr"},
        {"surface": "12-ings", "is_punctuation": 0, "start_ms": 49380, "end_ms": 51020, "timing_source": "asr"},
        {"surface": "новым", "is_punctuation": 0, "start_ms": 51240, "end_ms": 51940, "timing_source": "asr"},
        {"surface": "годом", "is_punctuation": 0, "start_ms": 51940, "end_ms": 52380, "timing_source": "asr"},
        {"surface": "11-1", "is_punctuation": 0, "start_ms": 52380, "end_ms": 53640, "timing_source": "asr"},
        {"surface": "и", "is_punctuation": 0, "start_ms": 53640, "end_ms": 54460, "timing_source": "asr"},
        {"surface": "счастья", "is_punctuation": 0, "start_ms": 55600, "end_ms": 56400, "timing_source": "asr"},
        {"surface": "всем", "is_punctuation": 0, "start_ms": 56500, "end_ms": 57200, "timing_source": "asr"},
    ]
    out = fill_estimated_token_timings(54380, 57400, tokens)
    _assert_bounded_and_monotonic(54380, 57400, out)
    # Valid in-bounds ASR anchors remain untouched.
    assert (out[6]["start_ms"], out[6]["end_ms"], out[6]["timing_source"]) == (55600, 56400, "asr")
    assert (out[7]["start_ms"], out[7]["end_ms"], out[7]["timing_source"]) == (56500, 57200, "asr")
    # Corrupted leading tokens are interpolated smoothly inside [54380, 55600] instead of jumping to 48560.
    assert out[0]["start_ms"] == 54380
    assert out[5]["end_ms"] <= 55600


def test_all_tokens_outside_sentence_reinterpolate_inside_bounds():
    """Exact pattern from BV1mbiPB1EiF sentence 9 (48560..49380) where all 4 tokens were 46500..46880."""
    tokens = [
        {"surface": "и", "is_punctuation": 0, "start_ms": 46500, "end_ms": 46580, "timing_source": "asr"},
        {"surface": "12-1", "is_punctuation": 0, "start_ms": 46580, "end_ms": 46610, "timing_source": "asr"},
        {"surface": "и", "is_punctuation": 0, "start_ms": 46610, "end_ms": 46680, "timing_source": "asr"},
        {"surface": "12-1", "is_punctuation": 0, "start_ms": 46680, "end_ms": 46880, "timing_source": "asr"},
    ]
    out = fill_estimated_token_timings(48560, 49380, tokens)
    _assert_bounded_and_monotonic(48560, 49380, out)
    assert out[0]["start_ms"] == 48560
    assert out[-1]["end_ms"] == 49380


def test_valid_in_bounds_monotonic_tokens_are_unchanged():
    tokens = [
        {"surface": "Привет", "is_punctuation": 0, "start_ms": 1000, "end_ms": 1450, "timing_source": "asr"},
        {"surface": ",", "is_punctuation": 1, "start_ms": None, "end_ms": None, "timing_source": ""},
        {"surface": "мир", "is_punctuation": 0, "start_ms": 1520, "end_ms": 1950, "timing_source": "asr"},
    ]
    out = fill_estimated_token_timings(1000, 2000, tokens)
    _assert_bounded_and_monotonic(1000, 2000, out)
    assert (out[0]["start_ms"], out[0]["end_ms"], out[0]["timing_source"]) == (1000, 1450, "asr")
    assert (out[2]["start_ms"], out[2]["end_ms"], out[2]["timing_source"]) == (1520, 1950, "asr")
