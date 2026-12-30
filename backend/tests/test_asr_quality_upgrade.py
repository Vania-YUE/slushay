from __future__ import annotations

import json
import os
import sys
import threading
import time
import types
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from app.db import get_conn, init_db, utc_now
from app.services import asr, cloud_asr, translation, youtube as yt
from app.services.captions import ParsedCue, PreparedSentence, TimedWord
from app.services.media_sources import bilibili_provider as bili
from app.services.media_sources import registry
from app.services.media_sources.base import MediaMetadata


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    db_path = tmp_path / "asr_upgrade.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    for key in (
        "ASR_PROVIDER",
        "ASR_API_KEY",
        "ASR_BASE_URL",
        "ASR_MODEL",
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "DISABLE_ASR",
        "WHISPER_MODEL",
        "WHISPER_BEAM_SIZE",
        "WHISPER_DEVICE",
        "BILIBILI_SESSDATA",
    ):
        monkeypatch.delenv("SLUSHAY_" + key, raising=False)
    for key in ("HF_ENDPOINT", "HF_HUB_DISABLE_XET"):
        monkeypatch.delenv(key, raising=False)
    with asr._MODEL_LOCK:
        asr._MODELS.clear()
    with asr._MODEL_DOWNLOAD_LOCK:
        asr._MODEL_DOWNLOAD_STATES.clear()
        asr._MODEL_DOWNLOAD_CANCEL.clear()
    bili._WBI_CACHE.clear()
    bili._BUVID_CACHE.clear()
    init_db(db_path)


def test_bilibili_audio_stream_rank_prefers_30232_30280_over_30216_and_falls_back(tmp_path, monkeypatch):
    streams = [
        {"id": 30251, "bandwidth": 950_000, "baseUrl": "https://cdn.example/hires.flac"},
        {"id": 30250, "bandwidth": 420_000, "baseUrl": "https://cdn.example/dolby.m4s"},
        {"id": 30216, "bandwidth": 67_000, "baseUrl": "https://cdn.example/lo.m4s"},
        {"id": 30280, "bandwidth": 192_000, "baseUrl": "https://cdn.example/hi.m4s"},
        {"id": 30232, "bandwidth": 132_000, "baseUrl": "https://cdn.example/mid.m4s"},
        {"id": 30233, "bandwidth": 128_000, "baseUrl": "https://cdn.example/std.m4s"},
    ]
    ranked = [s["id"] for s in sorted(streams, key=bili._audio_stream_rank)]
    assert ranked == [30232, 30280, 30233, 30216, 30250, 30251]

    # When only 30216 exists, it is still selected cleanly
    only_low = [{"id": 30216, "bandwidth": 64_000, "baseUrl": "https://cdn.example/only_lo.m4s"}]
    assert [s["id"] for s in sorted(only_low, key=bili._audio_stream_rank)] == [30216]

    # End-to-end download_audio picks 30232 first over 30216 and uses qns=(32, 64, 16) for progressive fallback
    provider = bili.BilibiliProvider()
    ref = registry.detect_media_source("BV1xx411c7mD")
    seen_urls: list[str] = []

    def fake_json(url, params, proxy):
        if url.endswith("/view"):
            return {
                "data": {
                    "aid": 100,
                    "bvid": "BV1xx411c7mD",
                    "title": "Russian Dialogue",
                    "duration": 60,
                    "owner": {"name": "UP"},
                    "pages": [{"cid": 200, "duration": 60}],
                }
            }
        return {
            "data": {
                "dash": {
                    "audio": [
                        {"id": 30216, "bandwidth": 65_000, "baseUrl": "https://cdn.example/lo30216.m4s"},
                        {"id": 30280, "bandwidth": 192_000, "baseUrl": "https://cdn.example/hi30280.m4s"},
                        {"id": 30232, "bandwidth": 132_000, "baseUrl": "https://cdn.example/crisp30232.m4s"},
                    ]
                }
            }
        }

    class _Resp:
        status_code = 206
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_content(self, chunk_size=65536):
            yield b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048

    def fake_get(self, url, **kwargs):
        seen_urls.append(url)
        return _Resp()

    monkeypatch.setattr(provider, "_json", fake_json)
    monkeypatch.setattr(bili, "validate_public_url", lambda u: u)
    monkeypatch.setattr(requests.Session, "get", fake_get)

    got_path, _ = provider.download_audio(ref, tmp_path, "job_hi")
    assert got_path.is_file()
    assert seen_urls == ["https://cdn.example/crisp30232.m4s"]

    # Verify progressive durl fallback passes qns=(32, 64, 16) when DASH audio is absent
    captured_qns: list[tuple[int, ...]] = []

    def fake_json_no_dash(url, params, proxy):
        if url.endswith("/view"):
            return fake_json(url, params, proxy)
        return {"data": {"dash": {"audio": []}}}

    def fake_durl(ident, cid, stem, referer, proxy, qns=(64, 32, 16), video=None):
        captured_qns.append(qns)
        out = stem.with_suffix(".mp4")
        out.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\x00" * 2048)
        return out

    monkeypatch.setattr(provider, "_json", fake_json_no_dash)
    monkeypatch.setattr(provider, "_download_wbi_durl_mp4", fake_durl)
    got_durl, _ = provider.download_audio(ref, tmp_path, "job_durl")
    assert got_durl.is_file()
    assert captured_qns == [(32, 64, 16)]


def test_asr_settings_persistence_validation_and_bundled_delete_guard(tmp_path, monkeypatch):
    # Prevent reading global user HF cache on host machine
    monkeypatch.setattr(asr, "_hf_candidate_repos", lambda size: [])
    monkeypatch.setattr(asr, "_bundled_model", lambda size: None)

    caps0 = asr.get_asr_capabilities()
    assert caps0["model_size"] == "base"
    assert caps0["provider_mode"] == "auto"
    assert caps0["beam_size"] == 0
    assert [m["id"] for m in caps0["models"]] == ["base", "small", "medium", "large-v3-turbo"]

    # Save valid settings -> persisted in DB app_settings and reflected in capabilities & get_asr_settings
    caps1 = asr.save_asr_settings(model_size="small", provider_mode="local", beam_size=4)
    assert caps1["model_size"] == "small"
    assert caps1["provider_mode"] == "local"
    assert caps1["beam_size"] == 4
    assert asr.get_asr_settings() == {"model_size": "small", "provider_mode": "local", "beam_size": 4}
    small_item = next(m for m in caps1["models"] if m["id"] == "small")
    assert small_item["active"] is True

    # Invalid values rejected with ValueError
    with pytest.raises(ValueError):
        asr.save_asr_settings(model_size="nonexistent-xl")
    with pytest.raises(ValueError):
        asr.save_asr_settings(provider_mode="invalid")
    with pytest.raises(ValueError):
        asr.save_asr_settings(beam_size=9)
    with pytest.raises(ValueError):
        asr.delete_asr_model("nonexistent-xl")

    # Bundled base model deletion rejected with exact ValueError
    fake_bundled = tmp_path / "whisper-base"
    fake_bundled.mkdir()
    for fname in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
        (fake_bundled / fname).write_bytes(b"ok")
    monkeypatch.setattr(asr, "_bundled_model", lambda size: fake_bundled if size == "base" else None)
    with pytest.raises(ValueError, match="内置 Base 模型不可删除"):
        asr.delete_asr_model("base")

    # Download & delete lifecycle for managed model ("small")
    fake_fw = types.ModuleType("faster_whisper")

    def fake_download_model(repo_or_size, output_dir=None):
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "model.bin").write_bytes(b"\x01" * 1024)
        (out / "config.json").write_text("{}", encoding="utf-8")
        return str(out)

    fake_fw.download_model = fake_download_model  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    monkeypatch.setattr(asr, "_is_huggingface_reachable", lambda timeout=4.0: True)

    asr.save_asr_settings(model_size="base")
    started = asr.start_model_download("small", activate=True)
    assert started["id"] == "small"
    assert started["state"] in ("downloading", "ready")

    deadline = time.monotonic() + 5.0
    s_item = started
    while time.monotonic() < deadline:
        caps_now = asr.get_asr_capabilities()
        s_item = next(m for m in caps_now["models"] if m["id"] == "small")
        if s_item["state"] == "ready":
            break
        time.sleep(0.02)
    assert s_item["state"] == "ready" and s_item["installed"] is True
    assert asr.get_asr_settings()["model_size"] == "small"

    # Deleting active "small" removes files and resets active model_size to "base"
    deleted = asr.delete_asr_model("small")
    assert deleted["installed"] is False
    assert asr.get_asr_settings()["model_size"] == "base"
    assert not (asr.get_models_dir() / "small").exists()


def test_cloud_provider_resolves_db_asr_provider_and_respects_local_mode():
    # Insert an ASR provider into DB ai_providers
    with get_conn() as conn:
        now = utc_now()
        conn.execute(
            """
            INSERT INTO main.ai_providers (
                service, name, base_url, api_key, model, is_default, created_at
            ) VALUES ('asr', 'Groq Cloud', 'https://api.groq.com/openai/v1', 'gsk-test-123', 'whisper-large-v3-turbo', 1, ?)
            """,
            (now,),
        )

    # Default auto mode -> resolves DB ai_providers(service="asr")
    prov = asr._cloud_provider()
    assert prov is not None
    assert prov["name"] == "Groq Cloud"
    assert prov["model"] == "whisper-large-v3-turbo"
    assert prov["api_key"] == "gsk-test-123"

    caps = asr.get_asr_capabilities()
    assert caps["cloud_configured"] is True
    assert "Groq Cloud" in caps["cloud_provider_label"]

    # Switching provider_mode to "local" disables cloud provider resolution
    asr.save_asr_settings(provider_mode="local")
    assert asr._cloud_provider() is None
    # Capabilities still shows cloud_configured=True so UI knows cloud is available if switched back
    caps_local = asr.get_asr_capabilities()
    assert caps_local["provider_mode"] == "local"
    assert caps_local["cloud_configured"] is True

    # Switching back to "cloud" re-enables DB cloud provider
    asr.save_asr_settings(provider_mode="cloud")
    prov_cloud = asr._cloud_provider()
    assert prov_cloud is not None and prov_cloud["name"] == "Groq Cloud"


def test_cloud_asr_clamps_equal_overlapping_timestamps_and_handles_missing_words(tmp_path, monkeypatch):
    wav_path = tmp_path / "clip.wav"
    with wave.open(str(wav_path), "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", ""))
        writer.writeframes(bytes(16000 * 2 * 3))  # 3s silence

    provider = {
        "id": 99,
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key": "gsk-test",
        "model": "whisper-large-v3-turbo",
    }

    # 1. Verify _request includes temperature=0 and language prompt
    captured_posts: list[dict] = []

    def fake_post(url, headers=None, files=None, data=None, timeout=180):
        captured_posts.append({"url": url, "data": dict(data or {})})
        resp = Mock()
        resp.raise_for_status = lambda: None
        resp.json.return_value = {"segments": [], "words": []}
        return resp

    monkeypatch.setattr(cloud_asr.httpx, "post", fake_post)
    cloud_asr._request(provider, b"fLaC...", "ru")
    assert captured_posts[0]["data"]["temperature"] == "0"
    assert "Привет" in captured_posts[0]["data"]["prompt"]

    # 2. Equal / overlapping / regressing timestamps must be clamped monotonically instead of raising HTTP 502
    monkeypatch.setattr(
        cloud_asr,
        "_request",
        lambda prov, audio, lang: {
            "language": "russian",
            "segments": [{"text": "Привет мир сегодня", "start": 0.2, "end": 2.4}],
            "words": [
                {"word": "Привет", "start": 0.50, "end": 0.90, "probability": 0.95},
                {"word": "мир", "start": 0.50, "end": 1.10, "probability": 0.92},  # equal start
                {"word": "сегодня", "start": 0.40, "end": 0.40, "probability": 0.90},  # regressing + zero-len
            ],
        },
    )
    cues, words, dur_ms, det_lang = cloud_asr.transcribe_path(wav_path, "ru", provider)
    assert len(cues) == 1
    assert [w.text for w in words] == ["Привет", "мир", "сегодня"]
    assert words[0].start_ms < words[1].start_ms < words[2].start_ms
    assert all(w.end_ms > w.start_ms for w in words)
    assert all(a.end_ms <= b.start_ms for a, b in zip(words, words[1:]))
    assert det_lang == "ru"

    # 3. Missing `words` field still returns cues gracefully
    monkeypatch.setattr(
        cloud_asr,
        "_request",
        lambda prov, audio, lang: {
            "language": "spanish",
            "segments": [{"text": "Hola mundo.", "start": 0.1, "end": 1.2}],
        },
    )
    cues2, words2, _, det_lang2 = cloud_asr.transcribe_path(wav_path, "es", provider)
    assert len(cues2) == 1 and cues2[0].text == "Hola mundo."
    assert words2 == []
    assert det_lang2 == "es"


def test_transcribe_audio_with_whisper_high_accuracy_defaults_and_minimal_mock_compat(monkeypatch):
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a, **k: [0.0] * 32000)
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: None)

    # 1. Full kwargs passed to standard / Mock model on CPU balanced mode
    seg = SimpleNamespace(
        text="Привет мир.",
        start=0.0,
        end=1.8,
        words=[
            SimpleNamespace(word=" Привет", start=0.0, end=0.8, probability=0.94),
            SimpleNamespace(word=" мир.", start=0.9, end=1.7, probability=0.90),
        ],
    )
    full_model = Mock()
    full_model.transcribe.return_value = ([seg], SimpleNamespace(language="ru", duration=2.0))
    monkeypatch.setattr(asr, "get_whisper_model", lambda size=None: full_model)

    progress_events: list[tuple[int, str]] = []
    lang_res: dict = {}
    cues, words, dur_ms, avg_conf = asr.transcribe_audio_with_whisper(
        Path("dummy.m4a"),
        "ru",
        progress_cb=lambda pct, msg: progress_events.append((pct, msg)),
        language_result=lang_res,
        model_size="small",
    )
    assert len(cues) == 1 and len(words) == 2
    assert progress_events[0][0] == 5 and "small" in progress_events[0][1]
    kw = full_model.transcribe.call_args.kwargs
    assert kw["beam_size"] == 3
    assert kw["condition_on_previous_text"] is True
    assert kw["compression_ratio_threshold"] == 2.4
    assert kw["no_speech_threshold"] == 0.6
    assert kw["repetition_penalty"] == 1.05
    assert kw["vad_filter"] is True
    assert kw["vad_parameters"] == {"min_silence_duration_ms": 700, "speech_pad_ms": 400}
    assert "Привет" in kw["initial_prompt"]
    assert lang_res["asr_provider"] == "local"
    assert lang_res["asr_model"] == "small"
    assert lang_res["asr_beam_size"] == 3
    assert lang_res["asr_avg_confidence"] == pytest.approx(0.92, abs=0.01)

    # 2. CPU + large-v3-turbo defaults to beam_size=1
    full_model.transcribe.reset_mock()
    full_model.transcribe.return_value = ([seg], SimpleNamespace(language="ru", duration=2.0))
    asr.transcribe_audio_with_whisper(Path("dummy.m4a"), "ru", model_size="large-v3-turbo")
    assert full_model.transcribe.call_args.kwargs["beam_size"] == 1

    # 3. Minimal dummy model accepting ONLY (audio, language=None) must NOT raise TypeError
    class MinimalDummyModel:
        def transcribe(self, audio, language=None):
            return [seg], SimpleNamespace(language=language or "ru", duration=2.0)

    monkeypatch.setattr(asr, "get_whisper_model", lambda: MinimalDummyModel())
    cues_min, words_min, _, _ = asr.transcribe_audio_with_whisper(Path("dummy.m4a"), "ru")
    assert len(cues_min) == 1 and len(words_min) == 2


def test_load_caption_cache_bypasses_stale_base_asr_after_upgrade(monkeypatch):
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: None)

    cues = [ParsedCue(0, 0, 2200, "Привет, как твои дела?")]
    words = [
        TimedWord("Привет,", 0, 600, "asr", 0.8),
        TimedWord("как", 650, 1000, "asr", 0.8),
        TimedWord("твои", 1050, 1500, "asr", 0.8),
        TimedWord("дела?", 1550, 2150, "asr", 0.8),
    ]
    base_bundle = yt.TrackBundle(
        video_id="BV1basecache1",
        course_lang="ru",
        language_code="ru",
        is_generated=True,
        extractor_level="bilibili_local_asr",
        title="Test Bili",
        channel="UP",
        duration_ms=2200,
        raw_cues=cues,
        sentences=[PreparedSentence(0, 2200, "Привет, как твои дела?", [0], words, "asr")],
        word_timing_source="asr",
        word_timing_coverage=1.0,
    )
    with get_conn() as conn:
        yt.save_caption_cache(conn, base_bundle)

    # While active model is still "base", cache hits normally
    with get_conn() as conn:
        hit_base = yt.load_caption_cache(conn, "BV1basecache1", "ru", "job1")
    assert hit_base is not None

    # After upgrading active model to "small", stale base cache is bypassed
    asr.save_asr_settings(model_size="small")
    with get_conn() as conn:
        bypassed = yt.load_caption_cache(conn, "BV1basecache1", "ru", "job2")
    assert bypassed is None

    # Once re-saved with @small, cache hits again even while active model is "small"
    small_bundle = yt.TrackBundle(
        video_id="BV1basecache1",
        course_lang="ru",
        language_code="ru",
        is_generated=True,
        extractor_level="bilibili_local_asr@small",
        title="Test Bili",
        channel="UP",
        duration_ms=2200,
        raw_cues=cues,
        sentences=[PreparedSentence(0, 2200, "Привет, как твои дела?", [0], words, "asr")],
        word_timing_source="asr",
        word_timing_coverage=1.0,
    )
    with get_conn() as conn:
        yt.save_caption_cache(conn, small_bundle)
        hit_small = yt.load_caption_cache(conn, "BV1basecache1", "ru", "job3")
    assert hit_small is not None
    assert hit_small.word_timing_source == "asr"


def test_retranscribe_skips_cc_uses_asr_model_and_records_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: None)

    # Seed an existing Bilibili video with old inaccurate sentences + stale caption_cache
    with get_conn() as conn:
        now = utc_now()
        vid = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, language_code,
                source_platform, source_id, caption_state, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "BV1retrans01",
                "https://www.bilibili.com/video/BV1retrans01",
                "Russian Vlog",
                "UP",
                5000,
                "ru",
                "bilibili",
                "BV1retrans01",
                "ready",
                now,
                now,
            ),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO main.sentences (
                video_id, seq_index, start_ms, end_ms, text_ru, text_zh, text_en,
                original_text_ru, original_start_ms, original_end_ms
            )
            VALUES (?, 0, 0, 3000, 'Старая плохая фраза.', '旧译文', 'Old', 'Старая плохая фраза.', 0, 3000)
            """,
            (vid,),
        )
        old_bundle = yt.TrackBundle(
            video_id="BV1retrans01",
            course_lang="ru",
            language_code="ru",
            is_generated=True,
            extractor_level="bilibili_local_asr",
            title="Russian Vlog",
            channel="UP",
            duration_ms=5000,
            raw_cues=[ParsedCue(0, 0, 3000, "Старая плохая фраза.")],
            sentences=[PreparedSentence(0, 3000, "Старая плохая фраза.", [0])],
        )
        yt.save_caption_cache(conn, old_bundle)
        video_row = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())

    provider = Mock()
    provider.fetch_captions.side_effect = AssertionError("retranscribe must skip platform CC fetch")

    def fake_dl(ref, dest_dir, job_id, *, proxy=""):
        p = Path(dest_dir) / f"{job_id}.m4a"
        p.write_bytes(b"fake-audio")
        return p, MediaMetadata(title="Russian Vlog", channel="UP", duration_ms=5000)

    provider.download_audio.side_effect = fake_dl
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    seen_models: list[str | None] = []

    def fake_transcribe_auto(audio_path, lang, *, model_size=None, language_result=None, **kwargs):
        seen_models.append(model_size)
        if language_result is not None:
            language_result["asr_provider"] = "local"
            language_result["asr_model"] = model_size or "small"
            language_result["asr_avg_confidence"] = 0.934
            language_result["asr_beam_size"] = 3
        cues = [ParsedCue(0, 0, 4200, "Доброе утро, сегодня отличная погода.")]
        words = [
            TimedWord("Доброе", 0, 700, "asr", 0.95),
            TimedWord("утро,", 750, 1400, "asr", 0.92),
            TimedWord("сегодня", 1450, 2300, "asr", 0.94),
            TimedWord("отличная", 2350, 3200, "asr", 0.93),
            TimedWord("погода.", 3250, 4150, "asr", 0.93),
        ]
        return cues, words, 5000, 0.934, "local"

    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe_auto)
    translated_vids: list[int] = []

    async def fake_translate(video_id, **kwargs):
        translated_vids.append(video_id)
        return {"translated": 1, "engine": "free"}

    monkeypatch.setattr(translation, "translate_video_sentences", fake_translate)

    # Enqueue and execute immediately via lightweight task runner
    queued: list[tuple] = []

    class _SyncTasks:
        def add_task(self, fn, *args, **kwargs):
            queued.append((fn, args, kwargs))

    with get_conn() as conn:
        yt.enqueue(conn, _SyncTasks(), video_row, action="retranscribe", force=True, asr_model="small")
    assert len(queued) == 1
    fn, args, kwargs = queued[0]
    fn(*args, **kwargs)

    assert provider.fetch_captions.call_count == 0
    assert provider.download_audio.call_count == 1
    assert seen_models == ["small"]
    assert translated_vids == [vid]

    with get_conn() as conn:
        updated_video = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())
        sents = [
            dict(r)
            for r in conn.execute("SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index", (vid,)).fetchall()
        ]
        cache_row = dict(
            conn.execute("SELECT * FROM caption_cache WHERE youtube_id = ?", ("BV1retrans01",)).fetchone()
        )

    assert updated_video["caption_state"] == "ready"
    assert "small" in updated_video["caption_message"]
    assert len(sents) == 1
    assert sents[0]["text_ru"] == "Доброе утро, сегодня отличная погода."
    assert cache_row["extractor_level"] == "bilibili_local_asr@small"

    diag = json.loads(updated_video["caption_diagnostics_json"])
    assert diag["asr_provider"] == "local"
    assert diag["asr_model"] == "small"
    assert diag["asr_avg_confidence"] == pytest.approx(0.934, abs=0.001)
    assert diag["asr_beam_size"] == 3


def test_asr_granular_progress_and_english_cpu_beam_speedup(monkeypatch):
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a, **k: [0.0] * 32000)
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: Path("fake_dir"))

    seg = SimpleNamespace(
        text="Good morning everyone.",
        start=0.0,
        end=1.8,
        words=[
            SimpleNamespace(word=" Good", start=0.0, end=0.5, probability=0.96),
            SimpleNamespace(word=" morning", start=0.55, end=1.1, probability=0.95),
            SimpleNamespace(word=" everyone.", start=1.15, end=1.75, probability=0.94),
        ],
    )
    model = Mock()
    model.transcribe.return_value = ([seg], SimpleNamespace(language="en", duration=2.0))
    monkeypatch.setattr(asr, "get_whisper_model", lambda size=None: model)

    events: list[tuple[int, str]] = []
    cues, words, _, _ = asr.transcribe_audio_with_whisper(
        Path("dummy.m4a"),
        "en",
        progress_cb=lambda pct, msg: events.append((pct, msg)),
        model_size="small",
    )
    assert len(cues) == 1 and len(words) == 3
    # English small on CPU defaults to beam_size=1 for ~2x speedup
    assert model.transcribe.call_args.kwargs["beam_size"] == 1
    # Granular progress messages distinguish model load vs audio decode vs first-block inference
    msgs = [m for _, m in events]
    assert any("正在加载语音识别模型 (small)" in m for m in msgs)
    assert any("模型已就绪，正在解码首段音轨 (small)" in m for m in msgs)
    assert any("正在识别首段语音 (small)" in m for m in msgs)


def test_auto_cleanup_deletes_previous_downloaded_models_on_switch_and_download(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_hf_candidate_repos", lambda size: [])
    fake_bundled = tmp_path / "whisper-base"
    fake_bundled.mkdir()
    for fname in ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"):
        (fake_bundled / fname).write_bytes(b"ok")
    monkeypatch.setattr(asr, "_bundled_model", lambda size: fake_bundled if size == "base" else None)

    models_dir = asr.get_models_dir()
    old_small = models_dir / "small"
    old_small.mkdir(parents=True)
    (old_small / "model.bin").write_bytes(b"\x01" * 2048)
    (old_small / "config.json").write_text("{}", encoding="utf-8")

    # Default auto_cleanup_old_models is True
    assert asr.get_asr_capabilities()["auto_cleanup_old_models"] is True
    asr.save_asr_settings(model_size="small")

    # 1. Failed download must NOT delete old_small
    fake_fw = types.ModuleType("faster_whisper")

    def fail_download_model(repo_or_size, output_dir=None):
        raise RuntimeError("network timeout")

    fake_fw.download_model = fail_download_model  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    monkeypatch.setattr(asr, "_is_huggingface_reachable", lambda timeout=4.0: True)

    asr.start_model_download("medium", activate=True)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        med = next(m for m in asr.get_asr_capabilities()["models"] if m["id"] == "medium")
        if med["state"] == "error":
            break
        time.sleep(0.02)
    assert med["state"] == "error"
    assert old_small.exists() and (old_small / "model.bin").is_file()
    assert asr.get_asr_settings()["model_size"] == "small"

    # 2. While downloading large-v3-turbo, old_small stays intact until download completes and validates
    started_evt = threading.Event()
    release_evt = threading.Event()

    def gated_download_model(repo_or_size, output_dir=None):
        started_evt.set()
        release_evt.wait(5.0)
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "model.bin").write_bytes(b"\x02" * 4096)
        (out / "config.json").write_text("{}", encoding="utf-8")
        return str(out)

    fake_fw.download_model = gated_download_model  # type: ignore[attr-defined]
    started = asr.start_model_download("large-v3-turbo", activate=True)
    assert started_evt.wait(3.0)
    assert "cleaned_models" not in started
    assert old_small.exists()  # preserved while downloading!
    assert fake_bundled.exists()

    release_evt.set()
    deadline = time.monotonic() + 5.0
    turbo = started
    while time.monotonic() < deadline:
        caps = asr.get_asr_capabilities()
        turbo = next(m for m in caps["models"] if m["id"] == "large-v3-turbo")
        if turbo["state"] == "ready":
            break
        time.sleep(0.02)
    assert turbo["state"] == "ready"
    assert (models_dir / "large-v3-turbo" / "model.bin").is_file()
    assert not old_small.exists()  # cleaned AFTER new model validated & swapped
    assert fake_bundled.exists()  # builtin base never deleted
    assert [c["id"] for c in turbo.get("cleaned_models", [])] == ["small"]
    assert "已清理旧模型 small" in turbo["message"]

    # 3. Switching back to base with auto_cleanup=True removes large-v3-turbo
    switched = asr.save_asr_settings(model_size="base")
    assert not (models_dir / "large-v3-turbo").exists()
    assert [c["id"] for c in switched.get("cleaned_models", [])] == ["large-v3-turbo"]

    # 4. When auto_cleanup_old_models is False, switching preserves other downloaded models
    old_medium = models_dir / "medium"
    old_medium.mkdir(parents=True)
    (old_medium / "model.bin").write_bytes(b"\x03" * 2048)
    (old_medium / "config.json").write_text("{}", encoding="utf-8")
    asr.save_asr_settings(auto_cleanup_old_models=False)
    switched_keep = asr.save_asr_settings(model_size="base")
    assert old_medium.exists()
    assert "cleaned_models" not in switched_keep


def test_mid_run_retranscribe_preempts_inflight_transcription():
    now = utc_now()
    with get_conn() as conn:
        vid = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, language_code, source_platform, source_id,
                caption_state, pipeline_stage, caption_job, created_at, updated_at
            ) VALUES ('BV1midswitch', 'https://www.bilibili.com/video/BV1midswitch',
                      'Long Bili', 'en', 'bilibili', 'BV1midswitch',
                      'fetching', 'TRANSCRIBING', 'old_job_123', ?, ?)
            """,
            (now, now),
        ).lastrowid
        video_row = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())

    yt._preview_cue("old_job_123", ParsedCue(0, 0, 1000, "Stale preview"), "en")
    queued = []

    class _Tasks:
        def add_task(self, fn, *args, **kwargs):
            queued.append((fn, args, kwargs))

    with get_conn() as conn:
        yt.enqueue(conn, _Tasks(), video_row, action="retranscribe", force=True, asr_model="large-v3-turbo")

    assert yt.is_cancelled("old_job_123") is True
    assert yt.asr_preview("old_job_123") == []
    assert len(queued) == 1
    with get_conn() as conn:
        updated = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())
    assert updated["caption_job"] and updated["caption_job"] != "old_job_123"
    assert updated["pipeline_stage"] == "TRANSCRIBING"
    assert "large-v3-turbo" in updated["caption_message"]


def test_hf_mirror_updates_template_disables_xet_reachability_and_cancel_download(tmp_path, monkeypatch):
    fake_hub = types.ModuleType("huggingface_hub")
    fake_constants = types.ModuleType("huggingface_hub.constants")
    fake_constants.ENDPOINT = "https://huggingface.co"  # type: ignore[attr-defined]
    fake_constants.HUGGINGFACE_CO_URL_TEMPLATE = "https://huggingface.co/{repo_id}/resolve/{revision}/{filename}"  # type: ignore[attr-defined]
    fake_constants.HF_HUB_DISABLE_XET = False  # type: ignore[attr-defined]
    fake_hf_api = types.ModuleType("huggingface_hub.hf_api")
    fake_hf_api.api = SimpleNamespace(endpoint="https://huggingface.co")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", fake_constants)
    monkeypatch.setitem(sys.modules, "huggingface_hub.hf_api", fake_hf_api)

    asr._apply_hf_mirror()
    assert os.environ["HF_ENDPOINT"] == asr._HF_MIRROR_URL
    assert os.environ["HF_HUB_DISABLE_XET"] == "1"
    assert fake_constants.ENDPOINT == asr._HF_MIRROR_URL
    assert fake_constants.HUGGINGFACE_CO_URL_TEMPLATE == (
        f"{asr._HF_MIRROR_URL}/{{repo_id}}/resolve/{{revision}}/{{filename}}"
    )
    assert fake_constants.HF_HUB_DISABLE_XET is True
    assert fake_hf_api.api.endpoint == asr._HF_MIRROR_URL

    # Reachability rejects 403/429 captive/blocked responses, accepts 200/302
    monkeypatch.setattr(asr.httpx, "head", lambda *a, **k: SimpleNamespace(status_code=403))
    assert asr._is_huggingface_reachable() is False
    monkeypatch.setattr(asr.httpx, "head", lambda *a, **k: SimpleNamespace(status_code=429))
    assert asr._is_huggingface_reachable() is False
    monkeypatch.setattr(asr.httpx, "head", lambda *a, **k: SimpleNamespace(status_code=302))
    assert asr._is_huggingface_reachable() is True

    # Cancel download aborts cleanly without installing or activating
    monkeypatch.setattr(asr, "_hf_candidate_repos", lambda size: [])
    monkeypatch.setattr(asr, "_bundled_model", lambda size: None)
    with pytest.raises(ValueError):
        asr.cancel_model_download("nonexistent-model")

    entered = threading.Event()
    release = threading.Event()
    fake_fw = types.ModuleType("faster_whisper")

    def slow_download_model(repo_or_size, output_dir=None):
        entered.set()
        release.wait(5.0)
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "model.bin").write_bytes(b"\x01" * 1024)
        (out / "config.json").write_text("{}", encoding="utf-8")
        return str(out)

    fake_fw.download_model = slow_download_model  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)

    asr.start_model_download("small", activate=True)
    assert entered.wait(3.0)
    cancelled = asr.cancel_model_download("small")
    assert cancelled["state"] == "not_installed"
    assert cancelled["progress"] == 0
    assert "取消" in cancelled["message"]
    release.set()
    time.sleep(0.15)
    assert not (asr.get_models_dir() / "small").exists()
    assert asr.get_asr_settings()["model_size"] == "base"
    final_small = next(m for m in asr.get_asr_capabilities()["models"] if m["id"] == "small")
    assert final_small["state"] == "not_installed" and final_small["installed"] is False


def test_local_model_dir_rejects_half_deleted_directory_without_config_json(monkeypatch):
    monkeypatch.setattr(asr, "_hf_candidate_repos", lambda size: [])
    monkeypatch.setattr(asr, "_bundled_model", lambda size: None)

    half_dir = asr.get_models_dir() / "small"
    half_dir.mkdir(parents=True)
    (half_dir / "model.bin").write_bytes(b"\x01" * 2048)

    # Missing config.json -> must NOT report installed
    assert asr._local_model_dir("small") is None
    assert asr._is_model_cached("small") is False
    small_item = next(m for m in asr.get_asr_capabilities()["models"] if m["id"] == "small")
    assert small_item["installed"] is False

    # Empty 0-byte model.bin with config.json -> must NOT report installed
    (half_dir / "config.json").write_text("{}", encoding="utf-8")
    (half_dir / "model.bin").write_bytes(b"")
    assert asr._local_model_dir("small") is None

    # Valid non-empty model.bin + config.json -> installed
    (half_dir / "model.bin").write_bytes(b"\x01" * 2048)
    assert asr._local_model_dir("small") == half_dir
    assert asr._is_model_cached("small") is True


def test_intro_vad_gap_reanchors_first_word_and_monotonic_progress(monkeypatch):
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a, **k: [0.0] * (16000 * 120))
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: Path("fake_dir"))

    # Segment with 14.88s VAD-spliced gap between word 0 ("Let's" at 0.0-1.48s) and word 1 ("talk" at 16.36s)
    seg1 = SimpleNamespace(
        text="Let's talk about music.",
        start=0.0,
        end=18.0,
        words=[
            SimpleNamespace(word=" Let's", start=0.0, end=1.48, probability=0.72),
            SimpleNamespace(word=" talk", start=16.36, end=16.80, probability=0.94),
            SimpleNamespace(word=" about", start=16.84, end=17.20, probability=0.95),
            SimpleNamespace(word=" music.", start=17.24, end=17.90, probability=0.96),
        ],
    )
    # Early tiny segment to ensure progress percentage never regresses below 12 after 11
    seg0 = SimpleNamespace(
        text="Hi.",
        start=0.0,
        end=0.4,
        words=[SimpleNamespace(word=" Hi.", start=0.0, end=0.35, probability=0.95)],
    )
    model = Mock()
    model.transcribe.return_value = ([seg0, seg1], SimpleNamespace(language="en", duration=120.0))
    monkeypatch.setattr(asr, "get_whisper_model", lambda size=None: model)

    pcts: list[int] = []
    cues, words, _, _ = asr.transcribe_audio_with_whisper(
        Path("dummy.m4a"),
        "en",
        duration_ms=120_000,
        progress_cb=lambda pct, msg: pcts.append(pct),
        model_size="small",
    )
    assert model.transcribe.call_args.kwargs["hallucination_silence_threshold"] == 2.0
    # Strictly non-decreasing progress: 5 -> 8 -> 11 -> >=12 -> ...
    assert pcts == sorted(pcts)
    idx_11 = pcts.index(11)
    assert all(p >= 12 for p in pcts[idx_11 + 1 :])

    # Word "Let's" re-anchored directly before "talk" (16360ms), cue start updated too
    lets_word = next(w for w in words if w.text == "Let's")
    talk_word = next(w for w in words if w.text == "talk")
    assert talk_word.start_ms == 16360
    assert lets_word.end_ms == 16320
    assert lets_word.start_ms == 15720
    assert cues[1].start_ms == 15720


def test_heavy_bgm_low_yield_vad_fallback_and_min_coverage_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "_decode_audio_window", lambda *a, **k: [0.0] * (16000 * 60))
    monkeypatch.setattr(asr, "_local_model_dir", lambda size: Path("fake_dir"))

    # 1. vad_filter=True returns only 1 tiny 1.0s cue on 60s BGM audio -> auto retries with vad_filter=False
    seen_vad: list[bool] = []
    tiny_seg = SimpleNamespace(
        text="music",
        start=5.0,
        end=6.0,
        words=[SimpleNamespace(word=" music", start=5.0, end=5.9, probability=0.45)],
    )
    rich_segs = [
        SimpleNamespace(
            text="Welcome to the show everyone.",
            start=4.0,
            end=9.0,
            words=[
                SimpleNamespace(word=" Welcome", start=4.0, end=4.8, probability=0.88),
                SimpleNamespace(word=" to", start=4.9, end=5.2, probability=0.90),
                SimpleNamespace(word=" the", start=5.3, end=5.6, probability=0.91),
                SimpleNamespace(word=" show", start=5.7, end=6.5, probability=0.89),
                SimpleNamespace(word=" everyone.", start=6.6, end=8.9, probability=0.92),
            ],
        ),
        SimpleNamespace(
            text="Today we talk about cinema.",
            start=12.0,
            end=18.0,
            words=[
                SimpleNamespace(word=" Today", start=12.0, end=12.8, probability=0.90),
                SimpleNamespace(word=" we", start=12.9, end=13.3, probability=0.91),
                SimpleNamespace(word=" talk", start=13.4, end=14.1, probability=0.92),
                SimpleNamespace(word=" about", start=14.2, end=15.0, probability=0.90),
                SimpleNamespace(word=" cinema.", start=15.1, end=17.8, probability=0.91),
            ],
        ),
    ]

    class _BgmModel:
        def transcribe(self, audio, **kwargs):
            seen_vad.append(bool(kwargs.get("vad_filter")))
            if kwargs.get("vad_filter"):
                return [tiny_seg], SimpleNamespace(language="en", duration=60.0)
            return rich_segs, SimpleNamespace(language="en", duration=60.0)

    monkeypatch.setattr(asr, "get_whisper_model", lambda size=None: _BgmModel())
    msgs: list[str] = []
    cues, words, _, _ = asr.transcribe_audio_with_whisper(
        Path("dummy.m4a"),
        "en",
        duration_ms=60_000,
        progress_cb=lambda pct, msg: msgs.append(msg),
        model_size="small",
    )
    assert seen_vad == [True, False]
    assert any("识别出的语音较少，自动关闭静音过滤重试" in m for m in msgs)
    assert len(cues) == 2 and len(words) == 10

    # 2. Minimum coverage gate in _retrieve_media rejects 0.6%-coverage (1.6s on 260s video)
    provider = Mock()
    provider.fetch_captions.return_value = None
    provider.download_audio.return_value = (
        tmp_path / "bgm.m4a",
        MediaMetadata(title="Heavy BGM MV", channel="UP", duration_ms=260_000),
    )
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)
    monkeypatch.setattr(
        asr,
        "transcribe_audio_auto",
        lambda *a, **k: (
            [ParsedCue(0, 1000, 2600, "garbled")],
            [TimedWord("garbled", 1000, 2600, "asr", 0.5)],
            260_000,
            0.5,
            "local",
        ),
    )
    video = {
        "id": 99,
        "youtube_id": "BV1bgm00001",
        "source_platform": "bilibili",
        "source_id": "BV1bgm00001",
        "url": "https://www.bilibili.com/video/BV1bgm00001",
        "title": "Heavy BGM MV",
        "duration_ms": 260_000,
        "source_meta_json": "{}",
    }
    tracer = yt._JobTracer("jbgm", "BV1bgm00001", "en")
    with pytest.raises(asr.TranscriptionUnavailableError, match="当前模型未识别出足够的语音，建议尝试更高精度模型或手动导入字幕"):
        yt._retrieve_media(video, "en", "jbgm", tracer, lambda *a: None)

    # 3. Failed retranscribe preserves existing 'ready' state & sentences in DB
    with get_conn() as conn:
        now = utc_now()
        vid = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, language_code,
                source_platform, source_id, caption_state, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?)
            """,
            (
                "BV1retransfail",
                "https://www.bilibili.com/video/BV1retransfail",
                "Heavy BGM MV",
                "UP",
                260_000,
                "en",
                "bilibili",
                "BV1retransfail",
                now,
                now,
            ),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO main.sentences (
                video_id, seq_index, start_ms, end_ms, text_ru, text_zh, text_en,
                original_text_ru, original_start_ms, original_end_ms
            ) VALUES (?, 0, 0, 3000, 'Existing sentence kept.', '旧句', 'Existing', 'Existing sentence kept.', 0, 3000)
            """,
            (vid,),
        )
        vrow = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())

    queued: list[tuple] = []

    class _Tasks:
        def add_task(self, fn, *args, **kwargs):
            queued.append((fn, args, kwargs))

    with get_conn() as conn:
        yt.enqueue(conn, _Tasks(), vrow, action="retranscribe", force=True, asr_model="small")
    from app.routers.videos import caption_status

    with get_conn() as conn:
        job = conn.execute("SELECT caption_job FROM videos WHERE id=?", (vid,)).fetchone()[0]
    yt._preview_cue(job, ParsedCue(0, 100, 800, "New preview."))
    status = caption_status(vid, study=True)
    assert status["sentence_count"] == 1
    assert status["asr_preview"][0]["text"] == "New preview."
    fn, args, kwargs = queued[0]
    fn(*args, **kwargs)
    with get_conn() as conn:
        after_video = dict(conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone())
        after_sents = conn.execute("SELECT text_ru FROM sentences WHERE video_id = ?", (vid,)).fetchall()
    assert after_video["caption_state"] == "ready"
    assert after_video["caption_error_code"] == "TRANSCRIPTION_UNAVAILABLE"
    assert "已保留原有字幕" in after_video["caption_message"]
    assert [r["text_ru"] for r in after_sents] == ["Existing sentence kept."]


def test_chinese_interpreting_title_does_not_force_english_and_low_conf_warning(tmp_path, monkeypatch):
    called_langs: list[str] = []
    provider = Mock()
    provider.fetch_captions.return_value = None
    provider.download_audio.return_value = (
        tmp_path / "interp.m4a",
        MediaMetadata(title="汉英交传实战练习 英语口译素材", channel="口译课堂", duration_ms=10_000),
    )
    monkeypatch.setattr(registry, "get_provider", lambda platform: provider)

    def fake_transcribe_interp(path, lang, *, video=None, language_result=None, **kwargs):
        called_langs.append(lang)
        if video is not None:
            video["detected_language"] = "zh"
        if language_result is not None:
            language_result["detected_language"] = "zh"
        return [ParsedCue(0, 0, 8000, "各位来宾大家好")], [], 10_000, 0.85, "local"

    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe_interp)
    video = {
        "id": 101,
        "youtube_id": "BV1interp01",
        "source_platform": "bilibili",
        "source_id": "BV1interp01",
        "url": "https://www.bilibili.com/video/BV1interp01",
        "title": "汉英交传实战练习 英语口译素材",
        "duration_ms": 10_000,
        "source_meta_json": json.dumps({"preferred_language": "en"}),
    }
    tracer = yt._JobTracer("jinterp", "BV1interp01", "auto")
    with pytest.raises(yt.InvalidTrack):
        yt._retrieve_media(video, "auto", "jinterp", tracer, lambda *a: None)
    # Must NOT force language="en" from "英语" in Chinese-interpreting title
    assert called_langs == ["auto"]

    # Low-confidence ASR (<0.62) surfaces visible warning in tracer and verification_summary
    def fake_transcribe_low_conf(path, lang, *, video=None, language_result=None, **kwargs):
        if language_result is not None:
            language_result["asr_provider"] = "local"
            language_result["asr_model"] = "small"
            language_result["asr_avg_confidence"] = 0.503
        return (
            [ParsedCue(0, 0, 8000, "Uncertain forced english output.")],
            [
                TimedWord("Uncertain", 0, 2000, "asr", 0.50),
                TimedWord("forced", 2100, 4000, "asr", 0.50),
                TimedWord("english", 4100, 6000, "asr", 0.51),
                TimedWord("output.", 6100, 7900, "asr", 0.50),
            ],
            10_000,
            0.503,
            "local",
        )

    monkeypatch.setattr(asr, "transcribe_audio_auto", fake_transcribe_low_conf)
    tracer2 = yt._JobTracer("jlowc", "BV1interp01", "en")
    bundle = yt._retrieve_media(dict(video), "en", "jlowc", tracer2, lambda *a: None)
    assert "置信度偏低" in bundle.verification_summary
    assert "LOW_CONFIDENCE" in tracer2.fallback_reason
