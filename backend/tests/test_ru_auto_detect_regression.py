from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services import updater, youtube as yt, youtube_panel
from app.services.captions import ParsedCue, TimedWord
from app.services.media_sources.base import MediaSourceRef
from app.services.media_sources.bilibili_provider import BilibiliProvider


def test_infer_spoken_lang_handles_bilingual_cyrillic_and_chinese_tags():
    assert (
        youtube_panel._infer_spoken_lang_from_meta(
            "A Day in Moscow | Один день в Москве (English Subtitles)",
            channel="Russian Vlog",
            available_langs={"ru", "en"},
        )
        == "ru"
    )
    assert (
        youtube_panel._infer_spoken_lang_from_meta(
            "【俄语精听】莫斯科街头随机采访",
            channel="Language Study",
            available_langs={"ru", "en"},
        )
        == "ru"
    )
    assert (
        youtube_panel._infer_spoken_lang_from_meta(
            "【西语听力】日常对话练习",
            channel="Spanish Channel",
            available_langs={"es", "en"},
        )
        == "es"
    )


def test_panel_auto_lang_respects_cyrillic_title_and_preferred_language():
    # Bilingual video with both en and ru tracks should never silently pick English when Russian cues exist
    tracks_dual = [
        ("en", False, False),
        ("ru", False, False),
    ]
    assert (
        youtube_panel._detect_auto_lang(
            tracks_dual,
            title="Walk in St. Petersburg | Прогулка по Петербургу",
            channel="Vlog",
            preferred_lang="",
        )
        == "ru"
    )
    assert (
        youtube_panel._detect_auto_lang(
            tracks_dual,
            title="Street Interview #12",
            channel="City Stories",
            preferred_lang="ru",
        )
        == "ru"
    )
    assert (
        youtube_panel._resolve_panel_auto_lang(
            [("en", True, False), ("ru", True, False)],
            current_lang="en",
            title="Street Interview #12",
            channel="City Stories",
            preferred_lang="ru",
        )
        == "ru"
    )


def test_youtube_yta_and_ytdlp_auto_lang_prefer_russian_over_blind_english():
    class _Track:
        def __init__(self, code: str, generated: bool = False):
            self.language_code = code
            self.is_generated = generated

    dual_tracks = [_Track("en", generated=False), _Track("ru", generated=False)]
    assert (
        yt._detect_auto_lang_from_yta(
            dual_tracks,
            title="Moscow vlog | Жизнь в Москве",
            channel="Creator",
            preferred_lang="",
        )
        == "ru"
    )
    assert (
        yt._detect_auto_lang_from_yta(
            dual_tracks,
            title="Interview Episode 4",
            channel="Creator",
            preferred_lang="ru",
        )
        == "ru"
    )

    ytdlp_info = {
        "title": "Interview Episode 4",
        "channel": "Creator",
        "subtitles": {"en": [{"ext": "json3"}], "ru": [{"ext": "json3"}]},
        "automatic_captions": {},
    }
    assert yt._detect_auto_lang_from_ytdlp(ytdlp_info, preferred_lang="ru") == "ru"

    ytdlp_bilingual = {
        "title": "Moscow Autumn | Осень в Москве",
        "channel": "Creator",
        "subtitles": {"en": [{"ext": "json3"}], "ru": [{"ext": "json3"}]},
        "automatic_captions": {},
    }
    assert yt._detect_auto_lang_from_ytdlp(ytdlp_bilingual, preferred_lang="") == "ru"


def test_whisper_asr_fallback_in_auto_mode_never_hardcodes_english(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_ALLOW_TEST_ASR", "1")
    monkeypatch.delenv("SLUSHAY_DISABLE_ASR", raising=False)

    # Make earlier caption providers yield no tracks so retrieve() enters Whisper ASR fallback
    monkeypatch.setattr(yt.youtube_panel, "read_panel", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("no panel")))
    monkeypatch.setattr(
        yt,
        "fetch_youtube_metadata",
        lambda *a, **kw: {"title": "Neutral Vlog Title", "channel": "Creator", "duration_ms": 12000},
    )
    monkeypatch.setattr(yt, "_probe_auto_lang_from_yta", lambda *a, **kw: ("", {}))

    class _EmptyYta:
        def __init__(self, *a, **kw):
            pass

        def list(self, vid):
            raise yt.TranscriptsDisabled(vid)

    monkeypatch.setattr(yt, "YouTubeTranscriptApi", _EmptyYta)
    monkeypatch.setattr(yt, "_retrieve_via_ytdlp", lambda *a, **kw: None)

    fake_audio = tmp_path / "sample.m4a"
    fake_audio.write_bytes(b"fake-audio")
    monkeypatch.setattr(yt.asr, "download_youtube_audio", lambda *a, **kw: (fake_audio, {"title": "Neutral Vlog Title", "channel": "Creator", "duration_ms": 12000}))

    captured_lang: list[str] = []

    def _fake_whisper(audio_path, lang, **kwargs):
        captured_lang.append(lang)
        lang_res = kwargs.get("language_result")
        if isinstance(lang_res, dict):
            lang_res["detected_language"] = "ru"
        cues = [
            ParsedCue(cue_index=0, start_ms=0, end_ms=3500, text="Привет, сегодня мы гуляем по Москве."),
            ParsedCue(cue_index=1, start_ms=3600, end_ms=7500, text="Погода отличная и очень свежий воздух."),
        ]
        words = [
            TimedWord(text="Привет", start_ms=0, end_ms=700, timing_source="asr", confidence=0.95),
            TimedWord(text="сегодня", start_ms=750, end_ms=1400, timing_source="asr", confidence=0.95),
            TimedWord(text="мы", start_ms=1450, end_ms=1700, timing_source="asr", confidence=0.95),
            TimedWord(text="гуляем", start_ms=1750, end_ms=2300, timing_source="asr", confidence=0.95),
            TimedWord(text="по", start_ms=2350, end_ms=2600, timing_source="asr", confidence=0.95),
            TimedWord(text="Москве", start_ms=2650, end_ms=3450, timing_source="asr", confidence=0.95),
            TimedWord(text="Погода", start_ms=3600, end_ms=4300, timing_source="asr", confidence=0.95),
            TimedWord(text="отличная", start_ms=4350, end_ms=5200, timing_source="asr", confidence=0.95),
            TimedWord(text="и", start_ms=5250, end_ms=5400, timing_source="asr", confidence=0.95),
            TimedWord(text="очень", start_ms=5450, end_ms=6000, timing_source="asr", confidence=0.95),
            TimedWord(text="свежий", start_ms=6050, end_ms=6700, timing_source="asr", confidence=0.95),
            TimedWord(text="воздух", start_ms=6750, end_ms=7450, timing_source="asr", confidence=0.95),
        ]
        return cues, words, 12000, 0.95

    monkeypatch.setattr(yt.asr, "transcribe_audio_with_whisper", _fake_whisper)
    monkeypatch.setattr(yt.asr, "_detect_asr_device", lambda: ("cpu", "int8"))

    bundle = yt.retrieve("b1234567890", "auto")
    assert captured_lang == ["auto"]
    assert bundle.course_lang == "ru"
    assert bundle.language_code == "ru"
    assert bundle.extractor_level == "L4_local_asr"


def test_bilibili_auto_caption_selects_russian_over_english_when_indicated(monkeypatch):
    provider = BilibiliProvider()

    def _fake_request_json(self, url: str, params: dict, proxy: str) -> dict:
        if "x/web-interface/view" in url:
            return {
                "code": 0,
                "data": {
                    "aid": 12345,
                    "cid": 67890,
                    "title": "【俄语原声】圣彼得堡冬日散步",
                    "owner": {"name": "RussianNotes"},
                    "desc": "",
                    "duration": 180,
                    "pages": [{"cid": 67890, "duration": 180}],
                },
            }
        if "x/player/wbi/v2" in url:
            return {
                "code": 0,
                "data": {
                    "subtitle": {
                        "subtitles": [
                            {"lan": "en-US", "subtitle_url": "//aisubtitle.hdslb.com/en.json"},
                            {"lan": "ru", "subtitle_url": "//aisubtitle.hdslb.com/ru.json"},
                        ]
                    }
                },
            }
        if "ru.json" in url:
            return {
                "body": [
                    {"from": 0.0, "to": 3.0, "content": "Доброе утро, друзья!"},
                    {"from": 3.1, "to": 6.5, "content": "Сегодня идём на прогулку."},
                ]
            }
        raise AssertionError(f"Unexpected subtitle track requested: {url}")

    monkeypatch.setattr(BilibiliProvider, "_request_json", _fake_request_json)
    monkeypatch.setattr(BilibiliProvider, "_wbi_mixin_key", lambda self, proxy: "0123456789abcdef0123456789abcdef")
    ref = MediaSourceRef(
        platform="bilibili",
        source_id="BV1xx411c7mD",
        canonical_url="https://www.bilibili.com/video/BV1xx411c7mD",
        meta={"preferred_language": "ru"},
    )
    res = provider.fetch_captions(ref, "auto")
    assert res is not None
    cues, _words, selected_lang = res
    assert selected_lang == "ru"
    assert any("Доброе утро" in c.text for c in cues)


def test_create_video_persists_preferred_language_and_updater_ttl(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "data" / "slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    init_db(db_file)
    monkeypatch.setattr(
        yt,
        "fetch_youtube_metadata",
        lambda *a, **kw: {"title": "Russian Interview", "channel": "Channel", "duration_ms": 60000},
    )
    monkeypatch.setattr(yt, "process", lambda *a, **kw: None)

    client = TestClient(app)
    res = client.post(
        "/api/videos",
        json={
            "url": "https://www.youtube.com/watch?v=c1234567890",
            "language_code": "auto",
            "preferred_language": "ru",
        },
    )
    assert res.status_code == 200
    vid = res.json()["id"]

    from app.db import get_conn

    with get_conn() as conn:
        row = conn.execute("SELECT source_meta_json FROM videos WHERE id = ?", (vid,)).fetchone()
    meta = json.loads(row["source_meta_json"])
    assert meta.get("preferred_language") == "ru"
    assert updater._CACHE_TTL_SEC <= 300.0
