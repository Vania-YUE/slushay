import asyncio
import threading
import time

import pytest

from app.db import get_conn, init_db, utc_now
from app.services import translation as tr, youtube as yt
from app.services.captions import ParsedCue


@pytest.mark.parametrize("lang,first,second", [
    ("en", "I need a pencil.", "Can I borrow your rubber?"),
    ("ru", "Добрый день.", "Где метро?"),
    ("es", "Buenos días.", "¿Dónde está el metro?"),
])
def test_live_translation_before_last_cue_and_safe_handoff(tmp_path, monkeypatch, lang, first, second):
    path = tmp_path / "preview.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    init_db(path)
    job = "live-" + lang
    calls = []
    monkeypatch.setattr(tr, "is_builtin_free_translate_enabled", lambda: True)

    async def translate(texts, source, target):
        calls.append((source, target, texts))
        return ["第一句话。", "第二句话。"] if target == "zh-CN" else ["First sentence.", "Second sentence."]

    monkeypatch.setattr(tr, "translate_free_gtx_batch", translate)
    try:
        yt._preview_cue(job, ParsedCue(0, 0, 1000, first), lang)
        yt._preview_cue(job, ParsedCue(1, 1000, 2000, second), lang)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            preview = yt.asr_preview(job)
            if preview[0].get("text_zh") and (lang == "en" or preview[0].get("text_en")):
                break
            time.sleep(.03)
        assert preview[0]["text_zh"] == "第一句话。"
        assert ("text_en" in preview[0]) == (lang != "en")
        assert "_context" not in preview[0]
        assert calls[0][0] == lang and len(calls[0][2]) == 2
        assert yt.asr_preview(job+"-other") == []
        with get_conn() as db:
            assert db.execute("SELECT COUNT(*) FROM sentences").fetchone()[0] == 0
            vid = db.execute("""INSERT INTO videos(youtube_id,url,title,language_code,created_at,updated_at)
                VALUES ('preview1234','local://preview','Lesson',?,?,?)""", (lang, utc_now(), utc_now())).lastrowid
            for i, text in enumerate((first, second)):
                db.execute("""INSERT INTO sentences(video_id,seq_index,start_ms,end_ms,text_ru,original_text_ru,
                    original_start_ms,original_end_ms) VALUES (?,?,?,?,?,?,?,?)""",
                    (vid, i, i*1000, i*1000+1000, text, text, i*1000, i*1000+1000))
        with yt._CANCEL_LOCK:
            rows = yt._ASR_PREVIEWS.pop(job)
        pairs = {(r["text"], r["_context"]): {"zh": r["text_zh"], "en": r.get("text_en", "")} for r in rows}
        calls.clear()
        result = asyncio.run(tr.translate_video_sentences(video_id=vid, builtin_only=True, preview_pairs=pairs))
        assert result["cache_hits"] == 2 and not calls
    finally:
        with yt._CANCEL_LOCK:
            yt._ASR_PREVIEWS.pop(job, None)


def test_late_translation_cannot_replace_restarted_stream(monkeypatch):
    job = "restarted"
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    monkeypatch.setattr(tr, "is_builtin_free_translate_enabled", lambda: True)

    async def translate(*args):
        started.set()
        await asyncio.to_thread(release.wait, 3)
        finished.set()
        return ["过期译文"]

    monkeypatch.setattr(tr, "translate_free_gtx_batch", translate)
    try:
        yt._preview_cue(job, ParsedCue(0, 0, 1000, "First attempt."), "en")
        assert started.wait(3)
        yt._preview_cue(job, ParsedCue(0, 0, 1000, "Replacement."))
        release.set()
        assert finished.wait(3)
        assert yt.asr_preview(job) == [{"start_ms": 0, "end_ms": 1000, "text": "Replacement."}]
    finally:
        release.set()
        with yt._CANCEL_LOCK:
            yt._ASR_PREVIEWS.pop(job, None)


def test_long_audio_is_lazy_sample_exact_and_uses_absolute_word_times(monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from faster_whisper import vad
    from app.services import asr

    decoded = []
    def frames(*args):
        for i in range(190):
            decoded.append(i)
            yield np.full(16000, i, dtype=np.float32)

    monkeypatch.setattr(vad, "get_speech_timestamps", lambda *a, **kw: [])
    blocks = asr._speech_blocks(frames(), None)
    first = next(blocks)
    assert len(decoded) == 40 and len(first) == 35 * 16000
    assert np.array_equal(np.concatenate([first, *blocks]), np.repeat(np.arange(190), 16000))
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda audio, **kw: [{"start": 0, "end": len(audio)}])
    assert len(list(asr._speech_blocks(frames(), None))) == 1
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda *a, **kw: [])
    decoded.clear()
    monkeypatch.setattr(asr, "_audio_frames", frames)
    monkeypatch.setattr(asr, "_resolve_effective_beam_size", lambda *args: 1)
    def transcribe(audio, **kwargs):
        word = SimpleNamespace(word=" Hola", start=.1, end=.6, probability=.95)
        segment = SimpleNamespace(start=.1, end=.6, text="Hola", words=[word])
        return [segment], SimpleNamespace(language="es")

    monkeypatch.setattr(asr, "get_whisper_model", lambda size: SimpleNamespace(transcribe=transcribe))
    seen = []
    cues, words, _, _ = asr.transcribe_audio_with_whisper(
        None, "es", model_size="small", duration_ms=190000,
        preview_cb=lambda cue: seen.append((cue.cue_index, cue.start_ms, len(decoded))),
    )
    assert seen == [(0, 100, 40), (1, 35100, 155), (2, 150100, 190)]
    assert [word.start_ms for word in words] == [cue.start_ms for cue in cues]
