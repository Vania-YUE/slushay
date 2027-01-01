from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app.main import app
from app.routers import captions, catalog, videos
from app.services import asr, youtube as yt, youtube_panel
from app.services.captions import ParsedCue, PreparedSentence, TimedWord, fill_estimated_token_timings
from app.services.media_sources import bilibili_provider as bili
from app.services.media_sources import registry
from app.services.media_sources.base import MediaMetadata, MediaUnavailableError
from app.services.media_sources.youtube_provider import YouTubeProvider
from app.services.segmenter import SemanticSentenceSegmenter, SentenceIntegrityValidator


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "batch1.db"))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    for key in (
        "ASR_PROVIDER",
        "ASR_API_KEY",
        "DISABLE_ASR",
        "BILIBILI_SESSDATA",
        "YOUTUBE_PROXY",
    ):
        monkeypatch.delenv("SLUSHAY_" + key, raising=False)
    bili._WBI_CACHE.clear()
    bili._BUVID_CACHE.clear()


def test_bilibili_av_url_uses_bvid_or_avid_fnval1_and_validates_mp4_integrity(tmp_path, monkeypatch):
    provider = bili.BilibiliProvider()
    ref = registry.detect_media_source("https://www.bilibili.com/video/av511142458")

    seen_playurl_params: list[dict] = []

    def fake_json(url, params, proxy):
        if url.endswith("/view"):
            # Simulate /view without bvid to exercise avid fallback explicitly
            return {
                "data": {
                    "aid": 511142458,
                    "title": "Old AV Video",
                    "duration": 60,
                    "owner": {"name": "UP"},
                    "pages": [{"cid": 999, "duration": 60}],
                }
            }
        assert url.endswith("/playurl")
        seen_playurl_params.append(dict(params))
        return {
            "data": {
                "durl": [
                    {
                        "url": "https://cdn-bad-html.example/vid.mp4",
                        "backup_url": [
                            "https://cdn-truncated.example/vid.mp4",
                            "https://cdn-good.example/vid.mp4",
                        ],
                    }
                ]
            }
        }

    class _Resp:
        def __init__(self, status_code: int, body: bytes, headers: dict | None = None):
            self.status_code = status_code
            self._body = body
            self.headers = headers or {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield self._body

    good_mp4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 2048

    def fake_get(self, url, **kwargs):
        if "cdn-bad-html" in url:
            return _Resp(200, b"<html>blocked</html>" * 200, {"Content-Length": str(len(b"<html>blocked</html>" * 200))})
        if "cdn-truncated" in url:
            return _Resp(206, good_mp4[:1500], {"Content-Length": str(len(good_mp4))})
        return _Resp(206, good_mp4, {"Content-Length": str(len(good_mp4))})

    monkeypatch.setattr(provider, "_json", fake_json)
    monkeypatch.setattr(bili, "validate_public_url", lambda u: u)
    monkeypatch.setattr(requests.Session, "get", fake_get)

    out, meta = provider.download_video(ref, tmp_path, "job_av")
    assert out.is_file() and out.suffix == ".mp4"
    assert not out.with_name(out.name + ".part").exists()
    assert meta.title == "Old AV Video"
    assert seen_playurl_params
    p0 = seen_playurl_params[0]
    assert "aid" not in p0
    assert p0["avid"] == 511142458
    assert p0["fnval"] == 1


def test_bilibili_no_ffmpeg_fast_fails_video_and_media_api_reports_downgrade(tmp_path, monkeypatch):
    provider = bili.BilibiliProvider()
    monkeypatch.setattr(bili.shutil, "which", lambda name: None)
    monkeypatch.setattr(provider, "_view", lambda ref, proxy="": ({"aid": 1, "bvid": "BV1xx411c7mD", "title": "T", "duration": 10, "owner": {"name": "O"}}, {"cid": 2, "duration": 10}))
    monkeypatch.setattr(provider, "_download_wbi_durl_mp4", lambda *a, **k: None)
    monkeypatch.setattr(
        bili.GenericProvider,
        "download_video",
        Mock(side_effect=AssertionError("must not invoke doomed yt-dlp mux without ffmpeg")),
    )

    ref = registry.detect_media_source("BV1xx411c7mD")
    with pytest.raises(MediaUnavailableError, match="ffmpeg"):
        provider.download_video(ref, tmp_path, "job_no_ff")

    # End-to-end /api/videos/{id}/media?mode=video&resolve=json should downgrade honestly to audio with metadata
    fake_audio = tmp_path / "audio_fallback.m4a"
    fake_audio.write_bytes(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 2048)

    def fake_download_audio(ref_, dest_dir, job_id, *, proxy=""):
        p = Path(dest_dir) / f"{job_id}.m4a"
        p.write_bytes(fake_audio.read_bytes())
        return p, MediaMetadata("T", "O", 10_000, "")

    monkeypatch.setattr(provider, "download_audio", fake_download_audio)
    monkeypatch.setattr(provider, "fetch_captions", lambda *a, **k: None)
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")

    with TestClient(app) as client:
        vid = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"}).json()["id"]
        res = client.get(f"/api/videos/{vid}/media?mode=video&resolve=json")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["mode"] == "audio"
        assert data["downgraded_from"] == "video"
        assert "ffmpeg" in data.get("downgrade_reason", "")


def test_bilibili_expired_sessdata_and_cached_whisper_always_surface_login_required(monkeypatch):
    # 1. Expired SESSDATA (need_login_subtitle=True, login_mid=0) must NOT be swallowed as NO_CC_CAPTIONS
    monkeypatch.setenv("SLUSHAY_BILIBILI_SESSDATA", "expired_token_123")
    provider = bili.BilibiliProvider()

    def api(url, params, proxy):
        if url.endswith("/view"):
            return {"data": {"aid": 123, "bvid": "BV1xx411c7mD", "pages": [{"cid": 46}]}}
        return {"data": {"need_login_subtitle": True, "login_mid": 0, "subtitle": {"subtitles": []}}}

    monkeypatch.setattr(provider, "_json", api)
    ref = registry.detect_media_source("BV1xx411c7mD")
    with pytest.raises(bili.BilibiliLoginRequiredError, match="已失效") as exc_info:
        provider.fetch_captions(ref, "ru")
    assert exc_info.value.expired is True

    # 2. Even when local Whisper model IS cached, BilibiliLoginRequiredError must fast-fail with LOGIN_REQUIRED
    download_mock = Mock(side_effect=AssertionError("must not blindly download audio for LOGIN_REQUIRED"))
    monkeypatch.setattr(provider, "download_audio", download_mock)
    monkeypatch.setattr(asr, "_is_model_cached", lambda _size: True)
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    with TestClient(app) as client:
        vid = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"}).json()["id"]
        detail = client.get(f"/api/videos/{vid}").json()["video"]
        assert detail["caption_state"] == "failed"
        assert detail["caption_error_code"] == "LOGIN_REQUIRED"
        assert "已失效" in detail["caption_message"]
        assert download_mock.call_count == 0


def test_media_cache_source_key_isolation_and_delete_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    bili_provider = Mock()
    bili_provider.fetch_captions.return_value = None

    def fake_bili_video(ref, dest_dir, job_id, *, max_height=720, proxy=""):
        p = Path(dest_dir) / f"{job_id}.mp4"
        p.write_bytes(b"\x00\x00\x00\x18ftypisomBILI" + b"\x00" * 2048)
        return p, MediaMetadata("Bili", "UP", 15_000, "")

    bili_provider.download_video.side_effect = fake_bili_video

    yt_provider = Mock()
    yt_provider.download_video.side_effect = MediaUnavailableError("当前代理 IP 触发了 YouTube 人机验证")
    monkeypatch.setattr(registry, "get_provider", lambda p: bili_provider if p == "bilibili" else yt_provider)
    monkeypatch.setattr(videos, "enqueue", lambda *a, **k: None)

    with TestClient(app) as client:
        vid1 = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"}).json()["id"]
        r1 = client.get(f"/api/videos/{vid1}/media?mode=video&resolve=json")
        assert r1.status_code == 200 and r1.json()["mode"] == "video"

        cache_dir = catalog._media_cache_dir()
        cached_files = list(cache_dir.glob("m_*_video.mp4"))
        assert len(cached_files) == 1

        # Deleting the Bilibili lesson must purge its cache file
        del_res = client.delete(f"/api/videos/{vid1}")
        assert del_res.status_code == 200
        assert not list(cache_dir.glob("m_*_video.mp4"))

        # Even if a stale legacy v{id}_video.mp4 existed, a new YouTube lesson must NEVER serve it
        vid2 = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "language_code": "ru"}).json()["id"]
        (cache_dir / f"v{vid2}_video.mp4").write_bytes(b"stale-bilibili-file" * 200)
        r2 = client.get(f"/api/videos/{vid2}/media?mode=video&resolve=json")
        assert r2.status_code == 502


def test_spanish_interrogative_after_conjunction_preserves_all_captions(monkeypatch):
    # Real-world BBC Mundo pattern: Spanish conjunction right before "¿" or at end of utterance
    cues = [
        ParsedCue(0, 0, 4000, "Hablamos con ellos pero ¿qué pasó realmente en la ciudad?"),
        ParsedCue(1, 4000, 8000, "Nadie sabía por qué y ¿cómo pudieron lograrlo tan rápido?"),
        ParsedCue(2, 8000, 11500, "Eso es exactamente lo que queríamos entender."),
    ]
    segs = SemanticSentenceSegmenter("es").segment(cues)
    report = SentenceIntegrityValidator().validate(cues, segs)
    assert report["ok"], report

    # Even if an unrepairable final utterance literally ends with "y", ingest_sentences_for_video must NOT 422-discard the lesson
    monkeypatch.setattr(videos, "enqueue", lambda *a, **k: None)
    with TestClient(app) as client:
        vid = client.post("/api/videos", json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "language_code": "es"}).json()["id"]
        raw = [ParsedCue(0, 0, 3000, "Hola mundo y")]
        bundle = yt.TrackBundle(
            video_id="M7lc1UVf-VE",
            course_lang="es",
            language_code="es",
            is_generated=False,
            extractor_level="youtube_panel",
            raw_cues=raw,
            sentences=[PreparedSentence(0, 3000, "Hola mundo y", [0])],
        )
        res = captions.ingest_sentences_for_video(vid, "", track_lang="es", bundle=bundle)
        assert res["sentences"] == 1


def test_youtube_panel_proxy_failure_classified_as_proxy_error_not_blocked(monkeypatch):
    page = object.__new__(youtube_panel._CdpPage)
    page.main_doc_status = None
    page.send = Mock(return_value={"frameId": "F1", "errorText": "net::ERR_PROXY_CONNECTION_FAILED"})
    with pytest.raises(youtube_panel.PanelProxyError):
        page.navigate("https://www.youtube.com/watch?v=jNQXAC9IVRw", lambda: False, timeout=2.0)

    monkeypatch.setattr(youtube_panel, "read_panel", Mock(side_effect=youtube_panel.PanelProxyError("ERR_PROXY_CONNECTION_FAILED")))
    with pytest.raises(yt.CaptionFetchError) as exc_info:
        yt.retrieve("jNQXAC9IVRw", "en")
    assert exc_info.value.error_code == "PROXY_ERROR"
    assert "代理" in str(exc_info.value)


def test_ytdlp_unavailable_error_and_live_stream_guards(tmp_path, monkeypatch):
    msg = asr.classify_ytdlp_error("ERROR: [youtube] aaaaaaaaaaa: This video is unavailable", context="playback")
    assert msg == "视频不可用、已删除或已下架。"
    assert catalog._is_fatal_media_fetch_error(msg)

    live_msg = asr.classify_ytdlp_error("ERROR: [youtube] xyz: This live stream recording is not available.")
    assert "直播" in live_msg
    assert catalog._is_fatal_media_fetch_error(live_msg)

    class _FakeLiveYDL:
        def __init__(self, opts):
            self.calls: list[bool] = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            assert download is False, "must inspect is_live before download=True"
            return {"is_live": True, "live_status": "is_live", "title": "24/7 Live"}

    import yt_dlp

    monkeypatch.setattr(yt_dlp, "YoutubeDL", _FakeLiveYDL)
    ref = registry.detect_media_source("https://www.youtube.com/live/gCNeDWCI0vo")
    with pytest.raises(MediaUnavailableError, match="直播"):
        YouTubeProvider().download_video(ref, tmp_path, "job_live")
    with pytest.raises(asr.AudioDownloadError, match="直播"):
        asr.download_youtube_audio("gCNeDWCI0vo", "job_live", dest_dir=tmp_path)


def test_first_video_range_before_download_finishes(tmp_path, monkeypatch):
    import threading
    from contextlib import nullcontext

    provider = bili.BilibiliProvider()
    monkeypatch.setattr(registry, "get_provider", lambda _: provider)
    monkeypatch.setattr(provider, "_view", lambda *_: ({"aid": 42}, {"cid": 71, "duration": 60}))
    monkeypatch.setattr(provider, "_json", lambda *_: {"data": {"durl": [{"url": "https://example.org/file"}]}})
    monkeypatch.setattr(bili, "validate_public_url", lambda url: url)
    monkeypatch.setattr(videos, "enqueue", lambda *_: None)
    payload = b"0000ftypisom" + bytes(range(256)) * 32
    release = threading.Event()
    finished = threading.Event()

    def chunks(chunk_size):
        yield payload[:4096]
        assert release.wait(8)
        yield payload[4096:]
        finished.set()

    upstream = Mock(status_code=206, headers={
        "Content-Length": str(len(payload)), "Content-Range": f"bytes 0-{len(payload)-1}/{len(payload)}"
    })
    upstream.iter_content = chunks
    get = Mock(return_value=nullcontext(upstream))
    monkeypatch.setattr(requests.Session, "get", get)
    with TestClient(app) as client:
        vid = client.post("/api/videos", json={"url": "av12345678", "language_code": "ru"}).json()["id"]
        try:
            resolved = client.get(f"/api/videos/{vid}/media?mode=video&resolve=json").json()
            url = resolved["url"]
            assert resolved["mode"] == "video" and "example.org" not in url
            first = client.get(url, headers={"Range": "bytes=0-2047"})
            assert first.status_code == 206 and first.content == payload[:2048]
            assert first.headers["content-range"] == f"bytes 0-2047/{len(payload)}"
            assert client.get(url, headers={"Range": "bytes=999999-"}).status_code == 416
            assert not finished.is_set()
        finally:
            release.set()
        assert finished.wait(3)
        assert client.get(url, headers={"Range": "bytes=-128"}).content == payload[-128:]
        assert get.call_count == 1


def test_preview_cues_are_immediate_job_scoped_and_cancel_safe(monkeypatch):
    from types import SimpleNamespace

    first = SimpleNamespace(text="Привет", start=0.4, end=1.1, words=[])
    second = SimpleNamespace(text="Как дела?", start=1.3, end=2, words=[])
    job = "preview-regression"

    def generate():
        yield first
        assert yt.asr_preview(job) == [{"start_ms": 400, "end_ms": 1100, "text": "Привет"}]
        assert yt.asr_preview("different-job") == []
        yield second

    model = Mock()
    model.transcribe.return_value = generate(), SimpleNamespace(language="ru")
    monkeypatch.setattr(asr, "get_whisper_model", lambda: model)
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *_: bytes(32000))
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    try:
        cues, *_ = asr.transcribe_audio_with_whisper(
            Path("sample"), "ru", preview_cb=lambda cue: yt._preview_cue(job, cue)
        )
        assert [c.text for c in cues] == [item["text"] for item in yt.asr_preview(job)]
        with TestClient(app):
            from app.db import get_conn
            with get_conn() as conn:
                yt.cancel_job(conn, 999, job)
            yt._preview_cue(job, cues[0])
            assert not yt.asr_preview(job)
    finally:
        yt._CANCELLED_JOBS.discard(job)
        yt._ASR_PREVIEWS.pop(job, None)


def test_bilibili_unauthenticated_login_required_auto_falls_back_to_cached_whisper(tmp_path, monkeypatch):
    provider = bili.BilibiliProvider()

    def api(url, params, proxy):
        if url.endswith("/view"):
            return {
                "data": {
                    "aid": 456,
                    "bvid": "BV1xx411c7mD",
                    "title": "Bili Russian Talk",
                    "duration": 12,
                    "owner": {"name": "UP"},
                    "pages": [{"cid": 78, "duration": 12}],
                }
            }
        return {"data": {"need_login_subtitle": True, "login_mid": 0, "subtitle": {"subtitles": []}}}

    monkeypatch.setattr(provider, "_json", api)
    ref = registry.detect_media_source("BV1xx411c7mD")
    with pytest.raises(bili.BilibiliLoginRequiredError) as exc_info:
        provider.fetch_captions(ref, "ru")
    assert exc_info.value.expired is False

    download_calls: list[str] = []

    def fake_download_audio(ref_, dest_dir, job_id, *, proxy=""):
        download_calls.append(ref_.source_id)
        p = Path(dest_dir) / f"{job_id}.m4a"
        p.write_bytes(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 512)
        return p, MediaMetadata("Bili Russian Talk", "UP", 12_000, "")

    def fake_transcribe(audio_path, language_code, **kwargs):
        return (
            [ParsedCue(0, 0, 3200, "Привет мир, это тест.")],
            [
                TimedWord("Привет", 0, 800, "asr"),
                TimedWord("мир,", 850, 1500, "asr"),
                TimedWord("это", 1600, 2100, "asr"),
                TimedWord("тест.", 2200, 3200, "asr"),
            ],
            12_000,
            "ru",
            "local_whisper",
        )

    monkeypatch.setattr(provider, "download_audio", fake_download_audio)
    monkeypatch.setattr(
        asr,
        "get_asr_capabilities",
        lambda: {"installed": True, "model_cached": True, "device": "cpu", "model_size": "base"},
    )
    monkeypatch.setattr(asr, "warm_bundled_model", lambda *a, **k: None)
    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe)
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    with TestClient(app) as client:
        vid = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"}).json()["id"]
        detail = client.get(f"/api/videos/{vid}").json()
        assert detail["video"]["caption_state"] == "ready", detail["video"]
        assert len(detail["sentences"]) == 1
        assert download_calls == ["BV1xx411c7mD"]


def test_segmenter_smooths_overlapping_and_nested_cues_preserving_real_words(monkeypatch):
    # Real-world manual/bilingual overlap (>250ms) + nested cue (cur.end_ms < prev.end_ms) + 3-cue chain
    cues = [
        ParsedCue(0, 0, 10000, "Привет мир."),
        ParsedCue(1, 2000, 5000, "Как твои дела?"),
        ParsedCue(2, 2400, 2500, "Хорошо."),
        ParsedCue(3, 4900, 8000, "Мы идём дальше."),
    ]
    words = [
        TimedWord("Привет", 0, 900, "caption"),
        TimedWord("мир.", 950, 1800, "caption"),
        TimedWord("Как", 2000, 2300, "caption"),
        TimedWord("твои", 2350, 2700, "caption"),
        TimedWord("дела?", 2750, 3200, "caption"),
        TimedWord("Хорошо.", 3300, 4000, "caption"),
        TimedWord("Мы", 4900, 5200, "caption"),
        TimedWord("идём", 5250, 6000, "caption"),
        TimedWord("дальше.", 6100, 7900, "caption"),
    ]
    segs = SemanticSentenceSegmenter("ru").segment(cues, words)
    report = SentenceIntegrityValidator().validate(cues, segs, words)
    assert report["ok"], report
    assert report["word_timing_preservation_rate"] == 1.0
    for prev_s, cur_s in zip(segs, segs[1:]):
        assert cur_s.start_ms >= prev_s.start_ms
        assert cur_s.start_ms >= prev_s.end_ms - 250
        assert cur_s.end_ms >= prev_s.end_ms
        assert cur_s.end_ms > cur_s.start_ms
    # Real word timestamps must never be altered by sentence boundary smoothing
    assert [(w.text, w.start_ms, w.end_ms) for s in segs for w in s.words] == [
        (w.text, w.start_ms, w.end_ms) for w in words
    ]

    # If youtube_panel still produces a bundle failing SentenceIntegrityValidator, retrieve() falls back to YTA
    bad_bundle = yt.TrackBundle(
        video_id="M7lc1UVf-VE",
        course_lang="en",
        language_code="en",
        is_generated=False,
        extractor_level="youtube_panel",
        raw_cues=[ParsedCue(0, 0, 5000, "Hello world."), ParsedCue(1, 1000, 2000, "Second line.")],
        sentences=[
            PreparedSentence(0, 5000, "Hello world.", [0]),
            PreparedSentence(1000, 2000, "Second line.", [1]),
        ],
    )
    good_bundle = yt.TrackBundle(
        video_id="M7lc1UVf-VE",
        course_lang="en",
        language_code="en",
        is_generated=False,
        extractor_level="L1_manual",
        raw_cues=[ParsedCue(0, 0, 2500, "Hello world."), ParsedCue(1, 2600, 5000, "Second line.")],
        sentences=[
            PreparedSentence(0, 2500, "Hello world.", [0]),
            PreparedSentence(2600, 5000, "Second line.", [1]),
        ],
    )

    monkeypatch.setattr(
        youtube_panel,
        "read_panel",
        lambda *a, **k: (bad_bundle.raw_cues, "Title", "Channel", 6000, ("en", False, "English")),
    )
    monkeypatch.setattr(yt, "retrieve_asr_word_stream", lambda *a, **k: [])
    call_count = {"n": 0}

    def fake_build_bundle(**kwargs):
        call_count["n"] += 1
        if kwargs["extractor_level"] == "youtube_panel":
            return bad_bundle
        return good_bundle

    class _FakeTrack:
        language_code = "en"
        is_generated = False
        is_translatable = False
        _url = "https://www.youtube.com/api/timedtext?v=M7lc1UVf-VE&lang=en"

    class _FakeYTA:
        def __init__(self, http_client=None):
            pass

        def list(self, vid):
            return [_FakeTrack()]

    monkeypatch.setattr(yt, "_build_bundle_from_tracks", fake_build_bundle)
    monkeypatch.setattr(yt, "YouTubeTranscriptApi", _FakeYTA)
    monkeypatch.setattr(yt, "_fetch_yta_track", lambda *a, **k: (good_bundle.raw_cues, [], "json3"))
    monkeypatch.setattr(yt, "fetch_youtube_metadata", lambda *a, **k: {"title": "Title", "channel": "Channel"})
    res = yt.retrieve("M7lc1UVf-VE", "en")
    assert res.extractor_level == "L1_manual"
    assert call_count["n"] == 2


def test_fill_estimated_token_timings_overlapping_anchors_no_backward_jump():
    tokens = [
        {"surface": "first", "is_punctuation": False, "start_ms": 1000, "end_ms": 1600, "timing_source": "caption"},
        {"surface": "gap1", "is_punctuation": False, "start_ms": None, "end_ms": None, "timing_source": "estimated"},
        {"surface": "gap2", "is_punctuation": False, "start_ms": None, "end_ms": None, "timing_source": "estimated"},
        {"surface": "next", "is_punctuation": False, "start_ms": 1400, "end_ms": 1900, "timing_source": "caption"},
    ]
    out = fill_estimated_token_timings(1000, 2000, tokens)
    non_punct = [t for t in out if not t["is_punctuation"]]
    for a, b in zip(non_punct, non_punct[1:]):
        assert a["start_ms"] <= b["start_ms"], (a, b)
    # Gap tokens sit at 1400..1400 (not 1600..1600 after "next")
    assert non_punct[1]["start_ms"] == non_punct[1]["end_ms"] == 1400
    assert non_punct[2]["start_ms"] == non_punct[2]["end_ms"] == 1400
    # Real anchors remain unchanged
    assert non_punct[0]["start_ms"] == 1000 and non_punct[0]["end_ms"] == 1600
    assert non_punct[3]["start_ms"] == 1400 and non_punct[3]["end_ms"] == 1900

@pytest.mark.parametrize("first", ["av123456789", "BV1xx411c7mD"])
def test_bili_verified_aliases_parts_and_languages(first, monkeypatch):
    from app.db import init_db, get_conn

    init_db()
    monkeypatch.setattr(videos, "enqueue", lambda *args, **kwargs: None)
    original = bili.BilibiliProvider.fetch_metadata
    monkeypatch.setattr(bili.BilibiliProvider, "fetch_metadata", lambda self, ref: original(self, ref))
    data = {"aid": 123456789, "bvid": "BV1xx411c7mD", "title": "Course",
            "pages": [{"page": 1, "duration": 20}, {"page": 2, "duration": 40}]}
    monkeypatch.setattr(bili.BilibiliProvider, "_json", lambda *args: {"data": data})
    client = TestClient(app)

    def add(url, lang="es"):
        return client.post("/api/videos", json={"url": url, "language_code": lang,
                                                 "title": "Course", "channel": "channel"})

    a = add(first).json()
    assert a["source_id"] == "BV1xx411c7mD"
    assert add("av123456789").json()["id"] == add("BV1xx411c7mD").json()["id"] == a["id"]
    assert add(first, "ru").json()["id"] != a["id"]
    part = add("av123456789?p=2").json()
    assert part["id"] != a["id"] and part["url"].endswith("BV1xx411c7mD?p=2")
    assert add("BV1xx411c7mD?p=2").json()["id"] == part["id"]
    with get_conn() as conn:
        conn.execute("UPDATE main.videos SET source_id='av123456789', youtube_id='av123456789' WHERE id=?", (a["id"],))
    assert add("BV1xx411c7mD").json()["id"] == a["id"]
    invalid = first + "?p=3"
    for response in [client.get("/api/videos/resolve-meta", params={"url": invalid}), add(invalid)]:
        assert response.status_code == 400 and "1–2" in response.json()["detail"]
    with get_conn() as conn:
        assert conn.execute("SELECT count(*) FROM videos").fetchone()[0] == 3
    monkeypatch.setattr(bili.BilibiliProvider, "_json", Mock(side_effect=requests.Timeout()))
    assert add(first + "?p=4").status_code == 200


def test_stalled_video_mirror_uses_short_idle_timeout_before_backup(tmp_path, monkeypatch):
    from contextlib import nullcontext

    provider = bili.BilibiliProvider()
    provider.progressive = bili.ProgressiveMP4()
    monkeypatch.setattr(bili, "validate_public_url", lambda url: url)
    payload = b"0000ftypisom" + bytes(4096)
    stalled = Mock(status_code=206, headers={})
    stalled.iter_content.side_effect = requests.ConnectionError("body stalled after headers")
    backup = Mock(status_code=200, headers={"Content-Length": str(len(payload))})
    backup.iter_content.return_value = [payload]
    get = Mock(side_effect=[nullcontext(stalled), nullcontext(backup)])
    monkeypatch.setattr(requests.Session, "get", get)
    path = provider._download_stream_with_range(
        ["https://example.org/a", "https://example.org/a", "https://example.org/b"],
        tmp_path / "lesson.mp4", "", "", require_mp4=True,
    )
    assert path.read_bytes() == payload
    assert provider.progressive.available == len(payload)
    assert [c.kwargs["timeout"][1] for c in get.call_args_list] == [5, 45]
    assert get.call_args_list[1].args[0].endswith("/b")


def test_youtube_fallback_reuses_checked_muxed_stream(tmp_path, monkeypatch):
    import yt_dlp
    from contextlib import nullcontext

    selected = {"url": "https://example.org/media", "duration": 45, "title": "Lesson"}
    ydl = Mock()
    ydl.extract_info.return_value = selected
    path = tmp_path / "lesson.mp4"
    ydl.process_info.side_effect = lambda info: path.write_bytes(b"media")
    ydl.prepare_filename.return_value = str(path)
    monkeypatch.setattr(yt_dlp, "YoutubeDL", lambda _: nullcontext(ydl))
    ref = registry.detect_media_source("https://www.youtube.com/watch?v=abcdefghijk")
    result, _ = YouTubeProvider().download_video(ref, tmp_path, "lesson")
    assert result == path
    ydl.extract_info.assert_called_once_with(ref.canonical_url, download=False)
    ydl.process_info.assert_called_once_with(selected)
