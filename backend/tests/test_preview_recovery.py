from types import SimpleNamespace

from app.services import asr


def test_sparse_preview_retries_with_independent_windows(monkeypatch, tmp_path):
    import numpy as np

    seen = []

    def transcribe(block, **opts):
        seen.append(opts)
        starts = [36, 42, 51] if len(seen) == 1 else [1]
        return [SimpleNamespace(text=f"пример речи {len(seen)}", start=s, end=s+3, words=[])
                for s in starts], SimpleNamespace(language="ru")

    monkeypatch.setattr(asr, "_decode_audio_window", lambda *_: np.ones(60 * 16000, dtype=np.float32))
    monkeypatch.setattr(asr, "_resolve_model_size", lambda *_: "base")
    monkeypatch.setattr(asr, "_is_model_cached", lambda *_: True)
    monkeypatch.setattr(asr, "_detect_asr_device", lambda: ("cpu", "int8"))
    monkeypatch.setattr(asr, "get_whisper_model", lambda *_: SimpleNamespace(transcribe=transcribe))
    cues, *_ = asr.transcribe_audio_with_whisper(tmp_path/"a.wav", "ru", 60000, preview_cb=lambda _: None)
    assert [c.start_ms for c in cues] == [1000, 11000, 21000, 31000, 41000, 51000]
    assert seen[0]["temperature"] == 0 and not seen[1]["vad_filter"]


def test_gap_and_repeat_signals():
    assert asr.suspect_coverage([(100, 3000), (40000, 49000)], 50000)
    assert not asr.suspect_coverage([(0, 15000), (19000, 42000)], 50000)
    assert asr.repetitive_cues([SimpleNamespace(text="hello")] * 4)


def test_bili_preview_reuses_metadata_only_for_same_part_and_owner(monkeypatch):
    from app.services.media_sources import bilibili_provider as bili
    from app.tenancy import as_user

    calls = []
    def fetch(self, url, params, proxy):
        calls.append(params)
        return {"data": {"aid": 42, "pages": [{"cid": 7}, {"cid": 8}]}}

    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    monkeypatch.setattr(bili, "_recent_view", None)
    monkeypatch.setattr(bili.BilibiliProvider, "_json", fetch)
    ref = SimpleNamespace(source_id="av42")
    with as_user(1):
        for _ in range(3):
            assert bili.BilibiliProvider()._view(ref, "")[1]["cid"] == 7
        assert len(calls) == 1
        ref.source_id = "av42:p2"
        assert bili.BilibiliProvider()._view(ref, "")[1]["cid"] == 8
    with as_user(2):
        bili.BilibiliProvider()._view(ref, "")
    assert len(calls) == 3


def test_spoken_explanation_is_not_a_translation_row():
    from app.services.study_rows import reading_rows

    rows = [dict(text_ru=text, start_ms=n*2000, end_ms=n*2000+1900)
            for n, text in enumerate(["我们来练习", "Добрый день!", "再来一次"])]
    assert reading_rows(rows, "ru", spoken_track=True) == rows
    assert len(reading_rows(rows, "ru")) == 1


def test_gap_repair_inserts_only_speech_with_absolute_word_times(monkeypatch):
    from faster_whisper import vad
    from app.services.captions import ParsedCue, TimedWord

    monkeypatch.setattr(vad, "get_speech_timestamps", lambda x, **kw: [{"start": 0, "end": x}])
    cues = [ParsedCue(0, 0, 5000, "a"), ParsedCue(1, 34000, 35000, "c")]
    words = [TimedWord("a", 0, 5000), TimedWord("c", 34000, 35000)]
    def transcribe(x, rest):
        return [ParsedCue(0, 2000, 3000, "b")], [TimedWord("b", 2000, 3000, "asr", .91)], []
    asr._fill_spoken_gaps(cues, words, 45000, lambda start, length: 32000 if start == 5000 else 0,
                          transcribe, None)
    assert [(c.cue_index, c.text) for c in cues] == [(0, "a"), (1, "b"), (2, "c")]
    assert [w.start_ms for w in words] == [0, 7000, 34000]
