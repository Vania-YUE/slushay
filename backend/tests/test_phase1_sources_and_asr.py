import socket
import wave
from unittest.mock import Mock

import pytest
import requests
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services import asr, billing, cloud_asr, translation
from app.services.captions import ParsedCue, TimedWord
from app.services.media_sources import registry
from app.services.media_sources.base import MediaMetadata, media_session
from app.services.media_sources.bilibili_provider import BilibiliProvider


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "sources.db"))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    for key in ("ASR_PROVIDER", "ASR_API_KEY", "ASR_BASE_URL", "ASR_MODEL", "GROQ_API_KEY",
                "OPENAI_API_KEY", "DISABLE_ASR", "BILIBILI_SESSDATA"):
        monkeypatch.delenv("SLUSHAY_" + key, raising=False)


@pytest.mark.parametrize("raw,platform,ident", [
    ("https://youtu.be/M7lc1UVf-VE?t=4", "youtube", "M7lc1UVf-VE"),
    ("M7lc1UVf-VE", "youtube", "M7lc1UVf-VE"),
    ("BV1xx411c7mD", "bilibili", "BV1xx411c7mD"),
    ("https://www.bilibili.com/video/BV1xx411c7mD/?p=2", "bilibili", "BV1xx411c7mD:p2"),
    ("av1234", "bilibili", "av1234"),
    ("https://podcasts.apple.com/us/podcast/name/id123", "podcast", None),
    ("https://feeds.example.net/show.xml", "podcast", None),
    ("https://vimeo.com/1234", "generic", None),
] + [(f"https://cdn.example/clip.{ext}?token=x", "direct", None)
     for ext in ("mp3", "m4a", "mp4", "webm", "ogg", "wav")])
def test_detection(raw, platform, ident):
    ref = registry.detect_media_source(raw)
    assert ref.platform == platform
    assert registry.detect_media_source(ref.canonical_url).source_id == ref.source_id
    if ident:
        assert ref.source_id == ident
    else:
        assert len(ref.source_id) == 16 and int(ref.source_id, 16)


def test_b23_share_text_and_redirect_boundaries(monkeypatch):
    redirect = requests.Response()
    redirect.status_code = 302
    redirect.headers["Location"] = "https://www.bilibili.com/video/BV1xx411c7mD?p=2"
    redirect.raw = Mock()
    get = Mock(return_value=redirect)
    monkeypatch.setattr(requests.Session, "get", get)
    raw = "【访谈】 https://b23.tv/abc 复制分享"
    ref = registry.detect_media_source(raw)
    assert ref.source_id == "BV1xx411c7mD:p2" and ref.title_hint == "访谈"
    assert get.call_args.kwargs["allow_redirects"] is False
    redirect.headers["Location"] = "https://bilibili.com.evil.example/video/av123"
    with pytest.raises(ValueError):
        registry.detect_media_source(raw)
    assert get.call_count == 2


@pytest.mark.parametrize("url", ["http://127.0.0.1", "http://169.254.169.254/meta", "https://10.0.0.1/x.mp3",
                                 "http://[::1]", "http://192.168.1.1", "http://240.0.0.1", "file:///c:/temp",
                                 "http://user@localhost/", "ftp://example.com"])
def test_ssrf(url, monkeypatch):
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "multi")
    with pytest.raises(ValueError):
        registry.detect_media_source(url)


def test_dns_change_rechecked_at_connection(monkeypatch):
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "multi")
    answers = iter(["8.8.8.8", "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (next(answers), 443))])
    url = registry.validate_public_url("https://example.net/audio.mp3")
    with media_session() as session, pytest.raises(ValueError):
        session.get(url)


def test_cc_selects_page_and_language(monkeypatch):
    def api(url, params, proxy):
        if url.endswith("/view"):
            return {"data": {"aid": 123, "pages": [{"cid": 45}, {"cid": 46}]}}
        if url.endswith("/v2"):
            assert params == {"aid": 123, "cid": 46}
            return {"data": {"subtitle": {"subtitles": [
                {"lan": "zh"}, {"lan": "ru", "subtitle_url": "//i.hdslb.com/ru.json"}]}}}
        assert url == "https://i.hdslb.com/ru.json"
        return {"body": [{"from": 0.125, "to": 2.75, "content": "Привет!"}]}

    provider = BilibiliProvider()
    monkeypatch.setattr(provider, "_json", api)
    ref = registry.detect_media_source("av123?p=2")
    assert provider.fetch_captions(ref, "ru") == ([ParsedCue(0, 125, 2750, "Привет!")], [], "ru")
    assert provider.fetch_captions(ref, "es") is None


@pytest.mark.parametrize("raw,native", [("BV1xx411c7mD", True), ("av456?p=2", False),
                                         ("https://cdn.example/news.mp3", False),
                                         ("https://podcasts.example/program", False),
                                         ("https://vimeo.com/1234", False)])
def test_first_import_via_shared_pipeline(raw, native, monkeypatch):
    cues = [ParsedCue(0, 0, 1000, "Привет мир!")]
    words = [TimedWord("Привет", 0, 500, "asr"), TimedWord("мир", 500, 1000, "asr")]
    provider = Mock()
    provider.fetch_captions.return_value = (cues, [], "ru") if native else None
    provider.download_audio.return_value = ("clip", MediaMetadata(duration_ms=1000))
    get = Mock(return_value=provider)
    monkeypatch.setattr(registry, "get_provider", get)
    transcribe = Mock(return_value=(cues, words, 1000, 0.9, "groq"))
    monkeypatch.setattr(asr, "transcribe_audio_auto", transcribe)
    translated = []

    async def translate(video_id, **kwargs):
        translated.append(video_id)
        return {"translated": 0}

    monkeypatch.setattr(translation, "translate_video_sentences", translate)
    with TestClient(app) as client:
        response = client.post("/api/videos", json={"url": raw, "language_code": "ru"})
        vid = response.json()["id"]
        detail = client.get(f"/api/videos/{vid}").json()
        get.assert_called_once_with(registry.detect_media_source(raw).platform)
        assert detail["video"]["caption_state"] == "ready", detail["video"]["caption_diagnostics_json"]
        assert detail["sentences"][0]["text_ru"] == "Привет мир!"
        assert translated == [vid]
        assert detail["video"]["word_timing_source"] == ("estimated" if native else "asr")
        assert provider.download_audio.call_count == transcribe.call_count == int(not native)


def test_auto_fallback_and_disable(monkeypatch, tmp_path):
    local = Mock(return_value=([], [], 10, 0.1))
    monkeypatch.setattr(asr, "transcribe_audio_with_whisper", local)
    path = tmp_path / "test"
    assert asr.transcribe_audio_auto(path, "es")[-1] == "local"
    monkeypatch.setenv("SLUSHAY_ASR_API_KEY", "test")
    cloud = Mock(side_effect=HTTPException(502))
    monkeypatch.setattr(cloud_asr, "transcribe_path", cloud)
    assert asr.transcribe_audio_auto(path, "es")[-1] == "local"
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    with pytest.raises(HTTPException):
        asr.transcribe_audio_auto(path, "es")
    monkeypatch.setenv("SLUSHAY_ASR_PROVIDER", "local")
    with pytest.raises(asr.TranscriptionUnavailableError):
        asr.transcribe_audio_auto(path, "es")
    assert local.call_count == 2


@pytest.mark.parametrize("name,model,rate,width,seconds,offsets", [
    ("groq", "whisper-large-v3-turbo", 8000, 1, 1201, [0, 600000, 1200000]),
    ("openai", "whisper-1", 48000, 2, 220, [0, 110000]),
])
def test_chunk_offsets_and_quota(tmp_path, monkeypatch, name, model, rate, width, seconds, offsets):
    init_db()
    path = tmp_path / "sound.wav"
    with wave.open(str(path), "wb") as writer:
        writer.setparams((1, width, rate, 0, "NONE", ""))
        writer.writeframes(bytes(rate * width * seconds))
    monkeypatch.setenv("SLUSHAY_ASR_API_KEY", "test")
    monkeypatch.setenv("SLUSHAY_ASR_PROVIDER", name)
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    monkeypatch.setenv("SLUSHAY_ASR_DAILY_SECONDS", str(seconds))
    calls = []

    def request(provider, audio, lang):
        assert provider["model"] == model and name in provider["base_url"]
        assert audio.startswith(b"fLaC") and len(audio) < 20_000_000
        calls.append(lang)
        return {"segments": [{"text": "Привет!", "start": 0.1, "end": 0.95}],
                "words": [{"word": "Привет", "start": 0.175, "end": 0.9, "probability": 0.9}]}

    monkeypatch.setattr(cloud_asr, "_request", request)
    cues, words, duration, confidence, engine = asr.transcribe_audio_auto(path, "ru", duration_ms=1)
    assert duration == seconds * 1000 and engine == name and confidence == pytest.approx(0.9)
    assert [c.start_ms for c in cues] == [t + 100 for t in offsets]
    assert [w.start_ms for w in words] == [t + 175 for t in offsets]
    assert [w.end_ms for w in words] == [t + 900 for t in offsets]
    assert billing.quota()["asr"]["used"] == seconds
    with pytest.raises(HTTPException) as error:
        asr.transcribe_audio_auto(path, "ru")
    assert error.value.status_code == 429 and len(calls) == len(offsets)


def test_bilibili_cookie_scope(monkeypatch, capsys, caplog):
    from app.services.media_sources.bilibili_provider import _BUVID_CACHE, _WBI_CACHE
    from app.services.media_sources.generic_provider import _Downloader

    _BUVID_CACHE.clear()
    _WBI_CACHE.clear()
    monkeypatch.setenv("SLUSHAY_BILIBILI_SESSDATA", "dummy-private-cookie")
    provider = BilibiliProvider()
    with _Downloader({"quiet": True, "cachedir": False}) as downloader:
        provider._configure(downloader)
        cookie = downloader.cookiejar.get_cookie_header
        assert cookie("https://api.bilibili.com/") == "SESSDATA=dummy-private-cookie"
        for url in ("https://b23.tv/", "https://bilibili.com.evil.example/", "https://i.hdslb.com/",
                    "http://www.bilibili.com/"):
            assert not cookie(url)
    observed = []

    def capture(session, url, **kwargs):
        if url.endswith("/spi"):
            assert session.cookies.get("SESSDATA") is None
            return Mock(status_code=200, json=lambda: {"code": 0, "data": {"b_3": "b3-test", "b_4": "b4-test"}})
        observed.append(session.cookies.get("SESSDATA"))
        return Mock(status_code=200, json=lambda: {})

    monkeypatch.setattr(requests.Session, "get", capture)
    provider._json("https://api.bilibili.com/x/player/wbi/v2", {}, "")
    provider._json("https://i.hdslb.com/subtitles", {}, "")
    assert observed == ["dummy-private-cookie", None]
    assert "dummy-private-cookie" not in caplog.text + "".join(capsys.readouterr())


def test_cancel_after_first_upload_keeps_only_actual_usage(tmp_path, monkeypatch):
    init_db()
    path = tmp_path / "short.wav"
    with wave.open(str(path), "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", ""))
        writer.writeframes(bytes(64000))
    monkeypatch.setenv("SLUSHAY_ASR_API_KEY", "test")
    monkeypatch.setenv("SLUSHAY_ASR_DAILY_SECONDS", "2")
    monkeypatch.setattr(cloud_asr, "CHUNK_SAMPLES", 16000)
    request = Mock(return_value={"segments": [{"text": "Hola", "start": 0, "end": 1}]})
    monkeypatch.setattr(cloud_asr, "_request", request)
    with pytest.raises(InterruptedError):
        asr.transcribe_audio_auto(path, "es", cancel_check=lambda: request.called)
    assert request.call_count == 1
    assert billing.quota()["asr"]["used"] == 1
    with billing.reserve("asr", 1):
        pass


def test_bilibili_412_html_and_non_json_raises_blocked_not_internal_error(monkeypatch):
    from app.services.media_sources.bilibili_provider import (
        BilibiliRequestBlockedError,
        _WBI_CACHE,
    )
    from app.services.youtube import classify_caption_error

    _WBI_CACHE.clear()
    provider = BilibiliProvider()
    ref = registry.detect_media_source("BV1xx411c7mD")

    # 1. HTTP 412 anti-bot response
    resp_412 = requests.Response()
    resp_412.status_code = 412
    resp_412._content = b"<html><body>412 Precondition Failed</body></html>"
    monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: resp_412)
    with pytest.raises(BilibiliRequestBlockedError) as exc_412:
        provider.fetch_metadata(ref)
    code, msg = classify_caption_error(exc_412.value)
    assert code == "REQUEST_BLOCKED" and "412" in msg

    # 2. HTTP 200 HTML block page (response.json() raises ValueError)
    resp_html = requests.Response()
    resp_html.status_code = 200
    resp_html._content = b"<!DOCTYPE html><html><body>blocked</body></html>"
    monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: resp_html)
    with pytest.raises(BilibiliRequestBlockedError) as exc_html:
        provider.fetch_metadata(ref)
    code2, msg2 = classify_caption_error(exc_html.value)
    assert code2 == "REQUEST_BLOCKED" and "HTML" in msg2


def test_bilibili_wbi_signing_and_caption_error_distinction(monkeypatch):
    from app.services.media_sources.bilibili_provider import (
        BilibiliLoginRequiredError,
        BilibiliRequestBlockedError,
        _BUVID_CACHE,
        _WBI_CACHE,
        sign_wbi_params,
    )
    from app.services.youtube import classify_caption_error

    _WBI_CACHE.clear()
    _BUVID_CACHE.clear()
    signed = sign_wbi_params({"aid": 123, "cid": 46}, "a" * 32, wts=1700000000)
    assert signed["wts"] == "1700000000" and len(signed["w_rid"]) == 32

    seen_wbi_params = {}
    seen_cookies: dict[str, str] = {}

    def fake_get(session, url, params=None, **kwargs):
        resp = requests.Response()
        resp.status_code = 200
        if url.endswith("/spi"):
            body = {"code": 0, "data": {"b_3": "BUVID3-TEST-TOKEN", "b_4": "BUVID4-TEST-TOKEN"}}
        elif url.endswith("/nav"):
            seen_cookies.update(session.cookies.get_dict())
            body = {
                "code": 0,
                "data": {
                    "wbi_img": {
                        "img_url": "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png",
                        "sub_url": "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png",
                    }
                },
            }
        elif url.endswith("/view"):
            seen_cookies.update(session.cookies.get_dict())
            body = {"code": 0, "data": {"aid": 123, "pages": [{"cid": 46}]}}
        elif url.endswith("/wbi/v2"):
            seen_wbi_params.update(params or {})
            seen_cookies.update(session.cookies.get_dict())
            body = {"code": 0, "data": {"subtitle": {"subtitles": []}}}
        else:
            raise AssertionError(f"unexpected url: {url}")
        import json as _json
        resp._content = _json.dumps(body).encode("utf-8")
        return resp

    monkeypatch.setattr(requests.Session, "get", fake_get)
    provider = BilibiliProvider()
    ref = registry.detect_media_source("av123")

    # Genuinely no CC subtitles -> returns None, sends WBI signature params, and attaches buvid3/buvid4 cookies
    assert provider.fetch_captions(ref, "ru") is None
    assert "w_rid" in seen_wbi_params and "wts" in seen_wbi_params
    assert seen_cookies.get("buvid3") == "BUVID3-TEST-TOKEN"
    assert seen_cookies.get("buvid4") == "BUVID4-TEST-TOKEN"

    # Blocked (-352) must raise BilibiliRequestBlockedError (not silently return None)
    def blocked_api(url, params, proxy):
        if url.endswith("/view"):
            return {"code": 0, "data": {"aid": 123, "pages": [{"cid": 46}]}}
        raise BilibiliRequestBlockedError("B 站接口触发风控或鉴权限制（code=-352）")

    monkeypatch.setattr(provider, "_json", blocked_api)
    with pytest.raises(BilibiliRequestBlockedError) as exc_blk:
        provider.fetch_captions(ref, "ru")
    assert classify_caption_error(exc_blk.value)[0] == "REQUEST_BLOCKED"

    # Login required (need_login_subtitle=True with no SESSDATA) must raise BilibiliLoginRequiredError
    def login_api(url, params, proxy):
        if url.endswith("/view"):
            return {"code": 0, "data": {"aid": 123, "pages": [{"cid": 46}]}}
        return {"code": 0, "data": {"need_login_subtitle": True, "subtitle": {"subtitles": []}}}

    monkeypatch.setattr(provider, "_json", login_api)
    with pytest.raises(BilibiliLoginRequiredError) as exc_login:
        provider.fetch_captions(ref, "ru")
    assert classify_caption_error(exc_login.value)[0] == "LOGIN_REQUIRED"


@pytest.mark.parametrize(
    "caption_exc,expected_fallback_prefix",
    [
        (requests.exceptions.SSLError("certificate verify failed"), "TLS_ERROR (SSLError)"),
        ("blocked", "REQUEST_BLOCKED"),
    ],
)
def test_media_import_ssl_or_blocked_fallback_and_audio_unavailable_error(
    caption_exc, expected_fallback_prefix, monkeypatch
):
    from app.services.media_sources.bilibili_provider import BilibiliRequestBlockedError
    from app.services.media_sources.generic_provider import _Downloader

    err = (
        BilibiliRequestBlockedError("B 站接口触发风控拦截（HTTP 412）")
        if caption_exc == "blocked"
        else caption_exc
    )
    provider = BilibiliProvider()
    monkeypatch.setattr(provider, "fetch_captions", Mock(side_effect=err))
    # Simulate a locally cached Whisper model so blocked Bilibili captions still test the ASR audio-download fallback path
    monkeypatch.setattr(asr, "_is_model_cached", lambda _size: True)
    # Force both WBI playurl and GenericProvider._extract -> download_audio failure without live network calls
    monkeypatch.setattr(provider, "_view", Mock(side_effect=requests.exceptions.ConnectionError("playurl offline")))
    monkeypatch.setattr(_Downloader, "extract_info", Mock(side_effect=RuntimeError("yt-dlp boom")))
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    with TestClient(app) as client:
        created = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"})
        assert created.status_code == 200
        vid = created.json()["id"]
        detail = client.get(f"/api/videos/{vid}").json()
        video = detail["video"]
        assert video["caption_state"] == "failed"
        assert video["caption_error_code"] == "AUDIO_UNAVAILABLE"
        assert "无法读取媒体" in video["caption_message"]
        status = client.get(f"/api/videos/{vid}/captions/status").json()
        assert status["error_code"] == "AUDIO_UNAVAILABLE"
        diag = status.get("diagnostics") or {}
        assert diag.get("fallback_reason", "").startswith(expected_fallback_prefix), diag


def test_local_mode_blocks_cloud_metadata_ssrf_script_urls_and_overlong_title():
    with TestClient(app) as client:
        for bad_url in (
            "http://169.254.169.254/latest/meta-data/",
            "http://169.254.170.2/v2/credentials",
            "http://[fe80::1]/",
            "http://[::ffff:169.254.169.254]/latest/meta-data/",
            "http://metadata.google.internal/computeMetadata/v1/",
            "https://example.com/<script>alert(1)</script>",
        ):
            res = client.post("/api/videos", json={"url": bad_url, "language_code": "ru"})
            assert res.status_code == 400, (bad_url, res.status_code, res.text)

        overlong = client.post(
            "/api/videos",
            json={"url": "https://www.youtube.com/watch?v=M7lc1UVf-VE", "title": "A" * 525, "language_code": "ru"},
        )
        assert overlong.status_code == 422


def test_direct_media_failure_records_download_reason_not_no_cc(monkeypatch):
    def fail_get(session, url, **kwargs):
        resp = requests.Response()
        resp.status_code = 404
        resp.url = url
        resp.raw = Mock()
        return resp

    monkeypatch.setattr(requests.Session, "get", fail_get)
    with TestClient(app) as client:
        created = client.post("/api/videos", json={"url": "https://cdn.example/missing.ogg", "language_code": "ru"})
        assert created.status_code == 200
        vid = created.json()["id"]
        status = client.get(f"/api/videos/{vid}/captions/status").json()
        assert status["state"] == "failed"
        assert status["error_code"] == "AUDIO_UNAVAILABLE"
        fallback = (status.get("diagnostics") or {}).get("fallback_reason", "")
        assert fallback.startswith("DOWNLOAD_FAILED"), fallback
        assert "NO_CC_CAPTIONS" not in fallback
        assert "404" in fallback


@pytest.mark.parametrize(
    "exc_cls,expected_code",
    [
        ("login", "LOGIN_REQUIRED"),
        ("blocked", "REQUEST_BLOCKED"),
    ],
)
def test_bilibili_auth_or_block_fast_fails_without_cached_whisper(exc_cls, expected_code, monkeypatch):
    from app.services.media_sources.bilibili_provider import (
        BilibiliLoginRequiredError,
        BilibiliRequestBlockedError,
    )

    err = (
        BilibiliLoginRequiredError("该 B 站视频的 CC 字幕需要登录后获取，请在「设置 → 字幕」配置 B 站 SESSDATA。")
        if exc_cls == "login"
        else BilibiliRequestBlockedError("B 站接口触发风控拦截（HTTP 412）")
    )
    provider = BilibiliProvider()
    download_mock = Mock(side_effect=AssertionError("should not download audio without cached Whisper model"))
    monkeypatch.setattr(provider, "fetch_captions", Mock(side_effect=err))
    monkeypatch.setattr(provider, "download_audio", download_mock)
    monkeypatch.setattr(asr, "_is_model_cached", lambda _size: False)
    monkeypatch.setattr(asr, "_MODELS", {})
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    with TestClient(app) as client:
        created = client.post("/api/videos", json={"url": "BV1xx411c7mD", "language_code": "ru"})
        assert created.status_code == 200
        vid = created.json()["id"]
        detail = client.get(f"/api/videos/{vid}").json()
        video = detail["video"]
        assert video["caption_state"] == "failed"
        assert video["caption_error_code"] == expected_code
        assert "SESSDATA" in video["caption_message"]
        assert "导入" in video["caption_message"]
        assert download_mock.call_count == 0


def test_whisper_model_probes_hf_and_falls_back_to_mirror_even_from_gpu(monkeypatch):
    import sys
    import types
    import huggingface_hub.constants as hf_constants
    import huggingface_hub.hf_api as hf_api

    monkeypatch.setattr(hf_constants, "ENDPOINT", hf_constants.ENDPOINT)
    monkeypatch.setattr(hf_api.api, "endpoint", hf_api.api.endpoint)

    # Case 1: huggingface.co unreachable -> immediately switches to hf-mirror before first WhisperModel call
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    monkeypatch.setattr(asr, "_MODELS", {})
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "_is_huggingface_reachable", lambda timeout=4.0: False)

    seen_calls: list[tuple[str, str, str | None]] = []

    class FakeWhisperModel:
        def __init__(self, size, device="cpu", compute_type="int8", cpu_threads=4):
            import os

            seen_calls.append((device, compute_type, os.environ.get("HF_ENDPOINT")))

    fake_fw = types.ModuleType("faster_whisper")
    fake_fw.WhisperModel = FakeWhisperModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)

    m1 = asr.get_whisper_model("tiny")
    assert isinstance(m1, FakeWhisperModel)
    assert seen_calls == [("cpu", "int8", "https://hf-mirror.com")]
    assert hf_constants.ENDPOINT == "https://hf-mirror.com"
    assert hf_api.api.endpoint == "https://hf-mirror.com"

    # Case 2: device != "cpu", probe succeeds, both CUDA & CPU fail on primary hub -> still retries on hf-mirror
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    monkeypatch.setattr(asr, "_MODELS", {})
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cuda", "float16"))
    monkeypatch.setattr(asr, "_is_huggingface_reachable", lambda timeout=4.0: True)
    seen_calls.clear()

    class FlakyThenMirrorWhisperModel:
        def __init__(self, size, device="cpu", compute_type="int8", cpu_threads=4):
            import os

            ep = os.environ.get("HF_ENDPOINT")
            seen_calls.append((device, compute_type, ep))
            if ep != "https://hf-mirror.com":
                raise RuntimeError(f"primary hub failed on {device}")

    fake_fw.WhisperModel = FlakyThenMirrorWhisperModel  # type: ignore[attr-defined]
    m2 = asr.get_whisper_model("tiny")
    assert isinstance(m2, FlakyThenMirrorWhisperModel)
    assert seen_calls == [
        ("cuda", "float16", None),
        ("cpu", "int8", None),
        ("cpu", "int8", "https://hf-mirror.com"),
    ]


def test_network_timeout_caption_error_is_platform_neutral():
    from app.services.youtube import CaptionTimeout, classify_caption_error

    code, msg = classify_caption_error(CaptionTimeout("timed out"))
    assert code == "NETWORK_TIMEOUT"
    assert "YouTube" not in msg
    assert "手动导入字幕" in msg


def test_bundled_dicts_dir_fallback_for_packaged_windows_installer(tmp_path, monkeypatch):
    from app.services import local_dicts

    bundled_dir = tmp_path / "install_dicts"
    bundled_dir.mkdir()
    fake_db = bundled_dir / "dabruks.db"
    fake_db.write_bytes(b"SQLite format 3\x00" + b"\x00" * 64)

    monkeypatch.setenv("SLUSHAY_BUNDLED_DICTS_DIR", str(bundled_dir))
    assert local_dicts.pack_db_path("dabruks") == fake_db
    with pytest.raises(ValueError, match="不支持删除"):
        local_dicts.delete_pack("dabruks")
    assert fake_db.exists()


def test_guest_navigation_metadata_is_not_player_permission(monkeypatch):
    from app.services.media_sources import bilibili_provider as bili

    provider = BilibiliProvider()
    monkeypatch.setattr(provider, "_get_buvid_cookies", lambda *_: {})
    monkeypatch.setattr(bili, "validate_public_url", lambda url: url)
    response = requests.Response()
    response.status_code = 200
    response._content = b'{"code":-101,"data":{"wbi_img":{"img_url":"public"}}}'
    monkeypatch.setattr(requests.Session, "get", lambda *a, **kw: response)
    assert provider._request_json("https://api.bilibili.com/x/web-interface/nav", {}, "")["data"]["wbi_img"]
    with pytest.raises(bili.BilibiliLoginRequiredError):
        provider._request_json("https://api.bilibili.com/x/player/wbi/v2", {}, "")
    response._content = b'{"code":-101}'
    with pytest.raises(bili.BilibiliLoginRequiredError):
        provider._request_json("https://api.bilibili.com/x/web-interface/nav", {}, "")


def test_parse_bilibili_supports_query_bvid_and_list_urls():
    from app.services.media_sources.bilibili_provider import parse_bilibili

    ref1 = parse_bilibili("https://www.bilibili.com/list/watchlater?bvid=BV1xx411c7mD&p=3")
    assert ref1.source_id == "BV1xx411c7mD:p3"
    assert ref1.canonical_url == "https://www.bilibili.com/video/BV1xx411c7mD?p=3"

    ref2 = parse_bilibili("https://m.bilibili.com/video/BV1xx411c7mD/?spm_id_from=333.1007")
    assert ref2.source_id == "BV1xx411c7mD"


def test_bilibili_download_audio_prefers_wbi_playurl_with_range_and_backup_url(tmp_path, monkeypatch):
    from app.services.media_sources import bilibili_provider as bili

    provider = BilibiliProvider()
    ref = registry.detect_media_source("BV1xx411c7mD")

    def fake_json(url, params, proxy):
        if url.endswith("/view"):
            return {
                "data": {
                    "aid": 100,
                    "title": "慢速俄语 2025 循序渐进",
                    "desc": "每日俄语精听",
                    "duration": 95,
                    "pic": "https://i0.hdslb.com/cover.jpg",
                    "owner": {"name": "俄语电台"},
                    "pages": [{"cid": 200, "duration": 95}],
                }
            }
        assert url.endswith("/playurl")
        return {
            "data": {
                "dash": {
                    "audio": [
                        {
                            "id": 30280,
                            "bandwidth": 160000,
                            "baseUrl": "https://cdn1.example/hi.m4s",
                            "backupUrl": ["https://cdn2.example/hi-backup.m4s"],
                        },
                        {
                            "id": 30216,
                            "bandwidth": 45000,
                            "baseUrl": "https://cdn.example/lo.m4s",
                        },
                    ]
                }
            }
        }

    seen_reqs = []

    class _FakeResp:
        def __init__(self, status_code: int, payload: bytes):
            self.status_code = status_code
            self._payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield self._payload

    def fake_get(self, url, headers=None, **kwargs):
        seen_reqs.append((url, dict(headers or {})))
        if "cdn1.example" in url:
            return _FakeResp(567, b"blocked")
        return _FakeResp(206, b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)

    monkeypatch.setattr(provider, "_json", fake_json)
    monkeypatch.setattr(bili, "validate_public_url", lambda url: url)
    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(
        bili.GenericProvider,
        "download_audio",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not fall back to yt-dlp")),
    )

    path, meta = provider.download_audio(ref, tmp_path, "job_bili")
    assert path.is_file() and path.suffix == ".m4a"
    assert meta.title == "慢速俄语 2025 循序渐进"
    assert meta.channel == "俄语电台"
    assert meta.duration_ms == 95000
    # Must prefer high-clarity standard stream (30280 over 30216), with Range: bytes=0- and Bilibili Referer, then fail over to backupUrl
    assert [u for u, _ in seen_reqs] == [
        "https://cdn1.example/hi.m4s",
        "https://cdn2.example/hi-backup.m4s",
    ]
    assert all(h.get("Range") == "bytes=0-" for _, h in seen_reqs)
    assert all(h.get("Referer") == "https://www.bilibili.com/video/BV1xx411c7mD" for _, h in seen_reqs)


def test_bilibili_auto_asr_resolves_meta_lang_and_recovers_from_chinese_intro(tmp_path, monkeypatch):
    import json
    from app.services import youtube as yt

    cues = [ParsedCue(0, 0, 2000, "С Новым годом!")]
    words = [
        TimedWord("С", 0, 300, "asr"),
        TimedWord("Новым", 300, 1000, "asr"),
        TimedWord("годом", 1000, 1900, "asr"),
    ]

    # Case 1: Title mentions 俄语 -> _retrieve_media pins ASR directly to 'ru' without Whisper auto-detecting 'zh',
    # and tolerates non-1:1 Whisper word tokens (e.g. standalone punctuation/split pieces) without crashing.
    called_langs: list[str] = []
    provider = Mock()
    provider.fetch_captions.return_value = None
    provider.download_audio.return_value = (
        tmp_path / "a.m4a",
        MediaMetadata(title="【新年快乐用俄语怎么说】", channel="俄语外教", duration_ms=2000),
    )
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    def fake_transcribe(path, lang, *, video=None, **kwargs):
        called_langs.append(lang)
        extra_words = [*words, TimedWord("...", 1900, 1980, "asr")]
        return cues, extra_words, 2000, 0.9, "local"

    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe)

    video = {
        "id": 1,
        "youtube_id": "BV1xx411c7mD",
        "source_platform": "bilibili",
        "source_id": "BV1xx411c7mD",
        "url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "title": "Bilibili 学习单元 (BV1xx411c7mD)",
        "duration_ms": 0,
        "source_meta_json": json.dumps({"p": 1, "preferred_language": "ru"}),
    }
    tracer = yt._JobTracer("j1", "BV1xx411c7mD", "auto")
    bundle = yt._retrieve_media(video, "auto", "j1", tracer, lambda *a: None)
    assert bundle.language_code == "ru"
    assert called_langs == ["ru"]

    # Case 2: Ambiguous title -> first auto pass returns 'zh' (Chinese intro) -> automatically retries with preferred_language 'ru'
    called_langs.clear()
    provider.download_audio.return_value = (
        tmp_path / "b.m4a",
        MediaMetadata(title="每日精听第1期", channel="学习号", duration_ms=2000),
    )

    def fake_transcribe_zh_then_ru(path, lang, *, video=None, **kwargs):
        called_langs.append(lang)
        if lang == "auto":
            video["detected_language"] = "zh"
            return [ParsedCue(0, 0, 1000, "大家好")], [], 2000, 0.5, "local"
        return cues, words, 2000, 0.9, "local"

    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe_zh_then_ru)
    bundle2 = yt._retrieve_media(dict(video), "auto", "j2", tracer, lambda *a: None)
    assert bundle2.language_code == "ru"
    assert called_langs == ["auto", "ru"]


def test_bilibili_lite_fails_fast_before_audio_download(monkeypatch):
    import json
    from app.services import youtube as yt

    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    provider_lite = Mock()
    provider_lite.fetch_captions.return_value = None
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider_lite)
    video = {
        "id": 1,
        "youtube_id": "BV1xx411c7mD",
        "source_platform": "bilibili",
        "source_id": "BV1xx411c7mD",
        "url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "title": "Bilibili 学习单元 (BV1xx411c7mD)",
        "duration_ms": 0,
        "source_meta_json": json.dumps({"p": 1, "preferred_language": "ru"}),
    }
    tracer = yt._JobTracer("j3", "BV1xx411c7mD", "ru")
    with pytest.raises(asr.TranscriptionUnavailableError, match="Full"):
        yt._retrieve_media(video, "ru", "j3", tracer, lambda *a: None)
    assert provider_lite.download_audio.call_count == 0
