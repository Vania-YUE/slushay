import pytest

from app.services import youtube as yt
from app.services.youtube_panel import PanelRestricted, panel_cues


def test_panel_preserves_repetitions_and_marks_inferred_ends(monkeypatch):
    rows = [["0:00", "Да, точно."], ["0:00", "Да, точно."], ["0:03", "Идём домой."]]
    cues = panel_cues(rows, 6000, "ru")
    assert all(c.inferred_end and c.start_ms < c.end_ms for c in cues)
    assert [c.start_ms for c in cues] == [0, 0, 3000]
    monkeypatch.setattr(yt.youtube_panel, "read_panel", lambda *_: (
        cues, "Разговор", "Test", 6000, ["ru-RU", True, False]))
    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda *_: pytest.fail("duplicate network request"))
    bundle = yt.retrieve("a1234567890", "ru")
    assert bundle.extractor_level == "youtube_panel"
    assert [cue.text for cue in bundle.raw_cues] == [text for _, text in rows]
    assert bundle.word_timing_source == "estimated"
    assert bundle.word_timing_coverage == 0


@pytest.mark.parametrize("rows", [
    [], [["0:03", "Привет."]], [["3:10", "Нет."], ["3:00", "Да."]],
    [["3:10", "Hello!"]], [["3:10", " "]], [["3:60", "Да."]], [["4:05", "Да."]],
])
def test_reject_partial_wrong_language_or_malformed_panel(rows):
    with pytest.raises(ValueError):
        panel_cues(rows, 200000, "ru")


def test_restricted_panel_stops_without_fallback(monkeypatch):
    def denied(*_):
        raise PanelRestricted("HTTP 403")

    monkeypatch.setattr(yt.youtube_panel, "read_panel", denied)
    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda *_: pytest.fail("unexpected request"))
    with pytest.raises(yt.CaptionFetchError) as exc:
        yt.retrieve("a1234567890", "es")
    assert exc.value.error_code == "REQUEST_BLOCKED"

def test_unrelated_url_is_not_a_course():
    with pytest.raises(ValueError):
        yt.extract_youtube_id("https://example.com/watch?v=abcdefghijk")


def test_extract_panel_segments_from_modern_and_legacy_json_preserves_milliseconds():
    from app.services.youtube_panel import extract_panel_segments_from_json, panel_cues_from_ms

    modern_payload = {
        "contents": [
            # Chapter marker without transcriptSegmentViewModel must be ignored
            {
                "macroMarkersPanelItemViewModel": {
                    "onTap": {"innertubeCommand": {"watchEndpoint": {"startTimeSeconds": 0.0}}},
                    "item": {"timelineItemViewModel": {"contentItems": [{"timelineChapterViewModel": {"title": "Intro"}}]}},
                }
            },
            {
                "macroMarkersPanelItemViewModel": {
                    "onTap": {"innertubeCommand": {"watchEndpoint": {"startTimeSeconds": 0.28}}},
                    "item": {
                        "timelineItemViewModel": {
                            "timestamp": "0:00",
                            "contentItems": [{"transcriptSegmentViewModel": {"simpleText": "Hello everyone, welcome back to our show."}}],
                        }
                    },
                }
            },
            {
                "macroMarkersPanelItemViewModel": {
                    "onTap": {"innertubeCommand": {"watchEndpoint": {"startTimeSeconds": 6.839}}},
                    "item": {
                        "timelineItemViewModel": {
                            "timestamp": "0:06",
                            "contentItems": [{"transcriptSegmentViewModel": {"simpleText": "Today we look at exact millisecond anchors."}}],
                        }
                    },
                }
            },
        ]
    }
    segs = extract_panel_segments_from_json(modern_payload)
    assert len(segs) == 2
    assert segs[0] == (280, None, "Hello everyone, welcome back to our show.")
    assert segs[1] == (6839, None, "Today we look at exact millisecond anchors.")
    cues = panel_cues_from_ms(segs, 14000, "en")
    assert cues[0].start_ms == 280 and cues[0].end_ms == 6839 and cues[0].inferred_end is True
    assert cues[1].start_ms == 6839 and cues[1].end_ms == 14000

    legacy_payload = {
        "segments": [
            {
                "transcriptSegmentRenderer": {
                    "startMs": "1240",
                    "endMs": "4890",
                    "snippet": {"runs": [{"text": "Добрый вечер, друзья!"}]},
                }
            },
            {
                "transcriptSegmentRenderer": {
                    "startMs": "5120",
                    "endMs": "8450",
                    "snippet": {"runs": [{"text": "Начинаем новый выпуск."}]},
                }
            },
        ]
    }
    l_segs = extract_panel_segments_from_json(legacy_payload)
    l_cues = panel_cues_from_ms(l_segs, 10000, "ru")
    assert l_cues[0].start_ms == 1240 and l_cues[0].end_ms == 4890 and l_cues[0].inferred_end is False
    assert l_cues[1].start_ms == 5120 and l_cues[1].end_ms == 8450 and l_cues[1].inferred_end is False


def test_stage_tag_weight_gives_realistic_interlude_duration():
    from app.services.captions import _token_speech_weight

    assert _token_speech_weight("[music]") > _token_speech_weight("music") * 2
    assert _token_speech_weight("[музыка]") > _token_speech_weight("слово") * 2
