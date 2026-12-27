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


def test_find_browser_executable_and_no_browser_error(tmp_path, monkeypatch):
    from app.services import youtube_panel as yp

    fake_bin = tmp_path / "chrome.exe"
    fake_bin.write_bytes(b"")
    monkeypatch.setenv("SLUSHAY_BROWSER_PATH", str(fake_bin))
    assert yp.find_browser_executable() == str(fake_bin)

    monkeypatch.delenv("SLUSHAY_BROWSER_PATH", raising=False)
    monkeypatch.setattr(yp, "find_browser_executable", lambda: None)
    with pytest.raises(yp.PanelNoBrowser):
        yp._open_guest()


def test_cdp_read_page_handles_eu_consent_and_login_gate_public_transcript():
    from app.services import youtube_panel as yp

    class FakeCdpPage:
        def __init__(self, start_url: str, redirect_on_consent: bool = True):
            self.url = start_url
            self.main_doc_status = 200
            self.redirect_on_consent = redirect_on_consent
            self.consent_clicked = False
            self.btn_clicked = False
            self.panel_json_payloads: list[dict] = []

        def navigate(self, url: str, cancelled, timeout: float = 20.0):
            pass

        def drain(self, seconds: float = 0.25):
            pass

        def send(self, method: str, params=None, timeout: float = 15.0):
            return {}

        def eval_js(self, expr: str, timeout: float = 10.0):
            if expr == "location.href":
                return self.url
            if expr == "document.readyState":
                return "complete"
            if "reject\\s*all" in expr:
                self.consent_clicked = True
                if self.redirect_on_consent:
                    self.url = "https://www.youtube.com/watch?v=b1234567890&hl=ru"
                return "reject"
            if "playabilityStatus?.status" in expr and expr.startswith("Boolean("):
                return True
            if "ytInitialPlayerResponse" in expr:
                return {
                    "id": None,
                    "title": "Подкаст о науке",
                    "channel": "Наука",
                    "seconds": "10",
                    "isoDur": "PT10S",
                    "status": "LOGIN_REQUIRED",
                    "tracks": [],
                }
            if "document.querySelector('video')?.pause()" in expr:
                return None
            if "clicked_btn" in expr:
                self.btn_clicked = True
                self.panel_json_payloads.append({
                    "segments": [
                        {
                            "transcriptSegmentRenderer": {
                                "startMs": "350",
                                "endMs": "4100",
                                "snippet": {"runs": [{"text": "Добро пожаловать на наш подкаст."}]},
                            }
                        },
                        {
                            "transcriptSegmentRenderer": {
                                "startMs": "4200",
                                "endMs": "9100",
                                "snippet": {"runs": [{"text": "Сегодня обсудим важные открытия."}]},
                            }
                        },
                    ]
                })
                return "clicked_btn"
            if ".filter(isVis).length" in expr:
                return 2 if self.btn_clicked else 0
            if "transcript-footer-view-model" in expr:
                return None
            return None

    # 1. EU consent redirect -> auto-rejects non-essential cookies -> reads exact ms transcript
    #    even when guest player playabilityStatus is LOGIN_REQUIRED!
    eu_page = FakeCdpPage("https://consent.youtube.com/m?continue=https://www.youtube.com/watch?v=b1234567890")
    cues, title, channel, dur, track = yp._read_page(eu_page, "b1234567890", "ru", lambda: False)
    assert eu_page.consent_clicked is True
    assert len(cues) == 2
    assert cues[0].start_ms == 350 and cues[0].end_ms == 4100 and cues[0].inferred_end is False
    assert title == "Подкаст о науке" and channel == "Наука" and dur == 10000
    assert track[0] == "ru"

    # 2. Hard redirect to accounts.google.com still raises PanelRestricted (never bypasses auth)
    auth_page = FakeCdpPage("https://accounts.google.com/ServiceLogin", redirect_on_consent=False)
    with pytest.raises(yp.PanelRestricted):
        yp._read_page(auth_page, "b1234567890", "ru", lambda: False)
