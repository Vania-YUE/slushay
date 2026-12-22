"""Explicit cloud ASR only. Never invoked by YouTube ingestion or local Whisper."""
from contextlib import nullcontext
from io import BytesIO
from math import ceil
from itertools import chain

import av
import httpx
from fastapi import HTTPException

from app.services.billing import reserve, resolve_provider
from app.services.captions import ParsedCue, TimedWord
from app.services.segmenter import SemanticSentenceSegmenter
from app.services.youtube import TrackBundle, _verify_bundle_stage1

MAX_BYTES = 24_000_000


def normalize_audio(stream):
    # Decode and re-encode only one audio track. Neither duration metadata nor
    # embedded video, playlists or additional tracks are sent to the provider.
    buf = BytesIO()
    samples = 0
    try:
        with av.open(stream, mode="r", options={"protocol_whitelist": "pipe", "format_whitelist":
                     "wav,mp3,ogg,flac,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,aac"}) as src, av.open(
            buf, mode="w", format="flac"
        ) as dst:
            track = dst.add_stream("flac", rate=16000)
            track.codec_context.layout = "mono"
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in chain(src.decode(audio=0), (None,)):
                for pcm in resampler.resample(frame):
                    pcm.pts = samples
                    samples += pcm.samples
                    if samples > 16000 * 7200 or buf.tell() > MAX_BYTES:
                        raise HTTPException(413, "音频过长，请分段转写")
                    for packet in track.encode(pcm):
                        dst.mux(packet)
            for packet in track.encode(None):
                dst.mux(packet)
        if not samples or len(buf.getbuffer()) > MAX_BYTES:
            raise ValueError
    except (ValueError, IndexError, av.error.FFmpegError, EOFError) as exc:
        raise HTTPException(422, "音频无效或超出大小限制") from exc
    return buf.getvalue(), ceil(samples / 16)


def transcribe(video, stream, provider_id):
    provider = resolve_provider("asr", provider_id)
    if not provider:
        raise HTTPException(503, "尚未配置云端转写服务")
    audio, duration_ms = normalize_audio(stream)
    seconds = ceil(duration_ms / 1000)
    lang = video["language_code"]
    form = {"model": provider["model"], "response_format": "verbose_json",
            "timestamp_granularities[]": ["segment", "word"]}
    if lang != "auto":
        form["language"] = lang
    hold = reserve("asr", seconds) if provider["id"] == "env" else nullcontext(None)
    with hold as ticket:
        try:
            response = httpx.post(provider["base_url"].rstrip("/") + "/audio/transcriptions",
                                  headers={"Authorization": "Bearer " + provider["api_key"]},
                                  files={"file": ("audio.flac", audio, "audio/flac")}, data=form, timeout=180)
            response.raise_for_status()
            data = response.json()
            if lang == "auto":
                lang = {"russian": "ru", "spanish": "es", "english": "en"}.get(
                    str(data.get("language")).lower(), data.get("language"))
            if lang not in {"ru", "es", "en"}:
                raise ValueError
            cues = [ParsedCue(i, round(s["start"] * 1000), round(s["end"] * 1000), s["text"].strip())
                    for i, s in enumerate(data["segments"])]
            words = [TimedWord(w["word"].strip(), round(w["start"] * 1000), round(w["end"] * 1000),
                               timing_source="asr", confidence=float(w.get("probability", 0)))
                     for w in data.get("words", [])]
            sentences = SemanticSentenceSegmenter(lang).segment(cues, words, strict_words=bool(words))
            bundle = TrackBundle(video_id=video["youtube_id"], course_lang=lang, language_code=lang,
                                 is_generated=True, extractor_level="cloud_asr", duration_ms=duration_ms,
                                 raw_cues=cues, sentences=sentences, verification_summary="云端转写",
                                 word_timing_source="asr" if words else "estimated",
                                 word_timing_coverage=1.0 if words else 0.0, job_id=video["caption_job"])
            _verify_bundle_stage1(bundle)
        except Exception as exc:
            raise HTTPException(502, "云端转写失败，请检查密钥、模型及时间戳支持") from exc
        if ticket is not None:
            ticket["used"] = seconds
        return bundle
