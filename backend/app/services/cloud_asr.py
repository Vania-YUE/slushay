"""Whisper-compatible ASR. Decode only the first audio track, never external playlists."""
from contextlib import nullcontext
from io import BytesIO
from itertools import chain
from math import ceil
from pathlib import Path
from tempfile import TemporaryFile

import av
import httpx
from fastapi import HTTPException

from app.services import billing
from app.services.asr import _cloud_provider, transcribe_audio_auto
from app.services.captions import ParsedCue, TimedWord
from app.services.segmenter import SemanticSentenceSegmenter

__all__ = ["MAX_BYTES", "transcribe", "transcribe_audio_auto"]

MAX_BYTES = 24_000_000  # Existing explicit upload route limit.
CHUNK_SAMPLES = 600 * 16000  # Even uncompressed s16 mono stays below 20 MB.


def _check(cancel):
    if cancel and cancel():
        raise InterruptedError("cancelled")


def _decode(stream, pcm, cancel):
    options = {"protocol_whitelist": "pipe", "format_whitelist":
               "wav,mp3,ogg,flac,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,aac"}
    try:
        with av.open(stream, mode="r", options=options) as src:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in chain(src.decode(audio=0), (None,)):
                _check(cancel)
                for out in resampler.resample(frame):
                    pcm.write(memoryview(out.planes[0])[:out.samples * 2])
                    if pcm.tell() > 32000 * 7200:
                        raise HTTPException(413, "音频超过两小时，请分段转写")
        if not pcm.tell():
            raise ValueError
    except (ValueError, IndexError, av.error.FFmpegError, EOFError) as exc:
        raise HTTPException(422, "音频无效") from exc
    samples = pcm.tell() // 2
    pcm.seek(0)
    return samples


def _flac(raw):
    buf = BytesIO()
    with av.open(buf, mode="w", format="flac") as dst:
        track = dst.add_stream("flac", rate=16000)
        track.codec_context.layout = "mono"
        for start in range(0, len(raw), 32000):
            block = raw[start:start + 32000]
            frame = av.AudioFrame(format="s16", layout="mono", samples=len(block) // 2)
            frame.sample_rate = 16000
            frame.pts = start // 2
            frame.planes[0].update(block)
            for packet in track.encode(frame):
                dst.mux(packet)
        for packet in track.encode(None):
            dst.mux(packet)
    return buf.getvalue()


_CLOUD_PROMPTS = {
    "ru": "Привет! Это русская речь с правильной орфографией и пунктуацией.",
    "es": "¡Hola! Esto es español hablado con ortografía y puntuación correctas.",
    "en": "Hello! This is spoken English with accurate spelling and punctuation.",
}


def _request(provider, audio, lang):
    form = {
        "model": provider["model"],
        "response_format": "verbose_json",
        "timestamp_granularities[]": ["segment", "word"],
        "temperature": "0",
    }
    if lang != "auto":
        form["language"] = lang
        if lang in _CLOUD_PROMPTS:
            form["prompt"] = _CLOUD_PROMPTS[lang]
    response = httpx.post(provider["base_url"].rstrip("/") + "/audio/transcriptions",
                          headers={"Authorization": "Bearer " + provider["api_key"]},
                          files={"file": ("audio.flac", audio, "audio/flac")}, data=form, timeout=180)
    response.raise_for_status()
    return response.json()


def _recognize(stream, lang, provider, progress_cb=None, cancel_check=None):
    cues, words = [], []
    _check(cancel_check)
    stream.seek(0, 2)
    large = stream.tell() > 20_000_000
    stream.seek(0)
    with TemporaryFile() as pcm:
        samples = _decode(stream, pcm, cancel_check)
        size = min(CHUNK_SAMPLES, ceil(samples / 2)) if large else CHUNK_SAMPLES
        seconds = ceil(samples / 16000)
        hold = billing.reserve("asr", seconds) if provider["id"] == "env" else nullcontext(None)
        with hold as ticket:
            for start in range(0, samples, size):
                _check(cancel_check)
                end = min(samples, start + size)
                audio = _flac(pcm.read((end - start) * 2))
                _check(cancel_check)
                try:
                    data = _request(provider, audio, lang)
                    if ticket is not None:
                        ticket["used"] = ceil(end / 16000)
                    if lang == "auto":
                        code = str(data.get("language", "")).lower()
                        lang = {"russian": "ru", "spanish": "es", "english": "en"}.get(code, code)
                    if lang not in {"ru", "es", "en"}:
                        raise ValueError

                    def timestamp(value):
                        return round(min(end / 16, start / 16 + max(0, value * 1000)))

                    for seg in data.get("segments") or []:
                        a, b = timestamp(seg["start"]), timestamp(seg["end"])
                        if b > a and str(seg.get("text") or "").strip():
                            cues.append(ParsedCue(len(cues), a, b, str(seg["text"]).strip()))
                    for word in data.get("words") or []:
                        raw_word = str(word.get("word") or "").strip()
                        if not raw_word:
                            continue
                        a, b = timestamp(word["start"]), timestamp(word["end"])
                        if b <= a:
                            b = a + 40
                        if words and a <= words[-1].start_ms:
                            a = words[-1].start_ms + 1
                            b = max(a + 40, b)
                        if words:
                            words[-1].end_ms = min(words[-1].end_ms, a)
                        words.append(TimedWord(raw_word, a, b, "asr", float(word.get("probability") or 0)))
                except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise HTTPException(502, "云端转写失败，请检查密钥、模型及时间戳支持") from exc
                _check(cancel_check)
                if progress_cb:
                    progress_cb(int(end * 100 / samples), "正在进行云端语音识别…")
    if not cues:
        raise HTTPException(502, "未检测到可识别语音")
    return cues, words, ceil(samples / 16), lang


def transcribe_path(audio_path: Path, lang, provider, progress_cb=None, cancel_check=None):
    with audio_path.open("rb") as stream:
        return _recognize(stream, lang, provider, progress_cb, cancel_check)


def transcribe(video, stream, provider_id):
    from app.services.youtube import TrackBundle, _verify_bundle_stage1

    provider = billing.resolve_provider("asr", provider_id)
    if provider is None or provider["id"] == "env":
        provider = _cloud_provider() or provider
    if not provider:
        raise HTTPException(503, "尚未配置云端转写服务")
    cues, words, duration_ms, lang = _recognize(stream, video["language_code"], provider)
    sentences = SemanticSentenceSegmenter(lang).segment(cues, words, strict_words=False)
    bundle = TrackBundle(video_id=video["youtube_id"], course_lang=lang, language_code=lang,
                         is_generated=True, extractor_level="cloud_asr", duration_ms=duration_ms,
                         raw_cues=cues, sentences=sentences, verification_summary="云端转写",
                         word_timing_source="asr" if words else "estimated",
                         word_timing_coverage=1.0 if words else 0.0, job_id=video["caption_job"])
    _verify_bundle_stage1(bundle)
    return bundle
