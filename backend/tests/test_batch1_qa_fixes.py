from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app.main import app
from app.routers import captions, catalog, videos
from app.services import asr, youtube as yt, youtube_panel
from app.services.captions import ParsedCue, PreparedSentence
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
    with pytest.raises(bili.BilibiliLoginRequiredError, match="已失效"):
        provider.fetch_captions(ref, "ru")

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
