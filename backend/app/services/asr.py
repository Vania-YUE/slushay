"""Local CPU INT8 speech recognition (faster-whisper + PyAV) and Stage 3 audio verification."""
from __future__ import annotations

import difflib
import os
import shutil
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from app.db import get_db_path
from app.services.captions import ParsedCue, TimedWord, clean_caption_text, norm_match_token

_MODEL_LOCK = threading.Lock()
_MODELS: dict[str, Any] = {}
_HF_MIRROR_URL = "https://hf-mirror.com"


def _apply_hf_mirror() -> None:
    os.environ["HF_ENDPOINT"] = _HF_MIRROR_URL
    try:
        import huggingface_hub.constants as hf_constants

        hf_constants.ENDPOINT = _HF_MIRROR_URL
    except Exception:
        pass
    try:
        import huggingface_hub.hf_api as hf_api

        if getattr(hf_api, "api", None) is not None:
            hf_api.api.endpoint = _HF_MIRROR_URL
    except Exception:
        pass


def _is_huggingface_reachable(timeout: float = 4.0) -> bool:
    try:
        resp = httpx.head("https://huggingface.co", timeout=timeout, follow_redirects=False)
        return resp.status_code < 500
    except Exception:
        return False


class AudioDownloadError(RuntimeError):
    pass


class TranscriptionUnavailableError(RuntimeError):
    pass


def _detect_asr_device() -> tuple[str, str]:
    forced = (os.environ.get("SLUSHAY_WHISPER_DEVICE") or "").strip().lower()
    if forced == "cpu":
        return "cpu", "int8"
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def _bundled_model(size: str) -> Path | None:
    path = Path(__file__).resolve().parents[3] / "data" / "whisper-base"
    if size == "base" and all((path / name).is_file() for name in (
        "config.json", "model.bin", "tokenizer.json", "vocabulary.txt",
    )):
        return path
    return None


def _is_model_cached(model_size: str) -> bool:
    """Check whether faster-whisper CTranslate2 model is already cached locally without downloading."""
    if _bundled_model(model_size):
        return True
    try:
        from huggingface_hub import try_to_load_from_cache

        repo = f"Systran/faster-whisper-{model_size}"
        hit = try_to_load_from_cache(repo, "model.bin")
        return isinstance(hit, str) and Path(hit).exists()
    except Exception:
        return False


def get_asr_capabilities() -> dict[str, Any]:
    size = (os.environ.get("SLUSHAY_WHISPER_MODEL", "base")).strip() or "base"
    fw_installed = False
    av_installed = False
    try:
        if os.getenv("SLUSHAY_DISABLE_ASR") != "1":
            import faster_whisper  # noqa: F401
            fw_installed = True
    except Exception:
        pass
    try:
        import av  # noqa: F401
        av_installed = True
    except Exception:
        pass
    device, compute_type = _detect_asr_device()
    cached = (size in _MODELS or _is_model_cached(size)) if fw_installed else False
    return {
        "installed": fw_installed and av_installed,
        "faster_whisper": fw_installed,
        "pyav": av_installed,
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "device": device,
        "compute_type": compute_type,
        "model_size": size,
        "model_cached": cached,
        "cpu_count": os.cpu_count() or 2,
    }


def get_tmp_audio_dir() -> Path:
    d = get_db_path().parent / "tmp_audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_whisper_model(model_size: str | None = None):
    if os.getenv("SLUSHAY_DISABLE_ASR") == "1":
        raise TranscriptionUnavailableError("已禁用本地语音转写")
    size = (model_size or os.environ.get("SLUSHAY_WHISPER_MODEL", "base")).strip() or "base"
    with _MODEL_LOCK:
        if size in _MODELS:
            return _MODELS[size]
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise TranscriptionUnavailableError("本地语音转写模块 (faster-whisper) 未安装") from exc

        model_path = str(_bundled_model(size) or size)
        if model_path == size and not os.environ.get("HF_ENDPOINT") and not _is_huggingface_reachable(timeout=4.0):
            _apply_hf_mirror()

        device, compute_type = _detect_asr_device()
        threads = min(8, max(2, os.cpu_count() or 4))
        last_exc: Exception | None = None
        try:
            model = WhisperModel(model_path, device=device, compute_type=compute_type, cpu_threads=threads)
        except Exception as exc:
            last_exc = exc
            model = None
            if device != "cpu":
                try:
                    model = WhisperModel(model_path, device="cpu", compute_type="int8", cpu_threads=threads)
                except Exception as exc_cpu:
                    last_exc = exc_cpu
            if model is None and model_path == size and not os.environ.get("HF_ENDPOINT"):
                _apply_hf_mirror()
                try:
                    model = WhisperModel(model_path, device="cpu", compute_type="int8", cpu_threads=threads)
                except Exception as exc_mirror:
                    last_exc = exc_mirror
            if model is None:
                raise TranscriptionUnavailableError(f"无法加载本地语音识别模型 ({size}): {last_exc}") from last_exc
        _MODELS[size] = model
        return model


def warm_bundled_model() -> None:
    # Only warm a local model. Cloud preferences and Lite installs must not start downloads.
    size = os.getenv("SLUSHAY_WHISPER_MODEL", "base").strip() or "base"
    if size in _MODELS or not _bundled_model(size) or _cloud_provider():
        return

    def load():
        try:
            get_whisper_model(size)
        except TranscriptionUnavailableError:
            pass  # The actual transcription call reports any persistent failure.

    threading.Thread(target=load, daemon=True, name="whisper-warmup").start()


def cleanup_audio_file(path: Path | None) -> None:
    if not path:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
    # Also remove any .part leftover for same stem
    if path.parent.exists():
        for extra in path.parent.glob(f"{path.stem}*"):
            try:
                if extra.is_file():
                    extra.unlink()
            except OSError:
                pass


def classify_ytdlp_error(raw: str, *, context: str = "caption") -> str:
    low = (raw or "").lower()
    if "private video" in low or "is private" in low:
        return "该视频为私有视频，无权访问。"
    if "not a bot" in low or "confirm you’re not a bot" in low or "confirm you're not a bot" in low:
        if context == "playback":
            return "当前代理 IP 触发了 YouTube 人机验证（本工具不绕过验证）。请切换代理节点，或在浏览器登录 YouTube 后点「重试 YouTube 嵌入」，也可点「选择本地音视频」离线播放。"
        return "当前代理 IP 触发了 YouTube 人机验证（本工具不绕过验证）。请切换代理节点后点「重试获取字幕」，或点击「粘贴 YouTube 文字记录」/「导入字幕」。"
    if "sign in to confirm" in low or ("age" in low and "confirm" in low):
        return "视频需要登录或年龄验证，当前平台不绕过访问限制。"
    if "not available in your country" in low or "geo" in low and "blocked" in low:
        return "该视频存在地区访问限制，无法在当前网络获取。"
    if "members-only" in low or "join this channel" in low:
        return "该视频为频道会员专享内容，无法自动获取。"
    if (
        "live event will begin" in low
        or "live stream recording is not available" in low
        or "is currently live" in low
        or "正在直播" in low
        or "直播流" in low
        or ("is a live" in low and ("soon" in low or "event" in low or "stream" in low))
    ):
        return "该视频为正在直播或未结束的直播流，暂不支持下载或自动提取完整字幕。"
    if "video unavailable" in low or "video is unavailable" in low or "removed" in low:
        return "视频不可用、已删除或已下架。"
    if "ffmpeg is not installed" in low or "ffmpeg not found" in low:
        return "本机未安装 ffmpeg，无法合并高画质音视频流。"
    if "429" in low or "too many requests" in low:
        return "YouTube 暂时限流，请稍后重试。"
    return f"无法读取该视频信息（{(raw or '').strip()[:120]}）"


def get_youtube_cookies_file() -> str:
    """Return optional user-supplied Netscape cookies.txt path for yt-dlp if configured and present."""
    raw = (os.environ.get("SLUSHAY_YOUTUBE_COOKIES") or "").strip()
    if not raw:
        return ""
    candidate = Path(raw).expanduser()
    try:
        if candidate.is_file():
            return str(candidate)
    except OSError:
        return ""
    return ""


def cleanup_stale_tmp_audio(max_age_sec: int = 7200) -> int:
    """Remove orphaned temporary audio downloads older than max_age_sec."""
    tmp_dir = get_tmp_audio_dir()
    cutoff = time.time() - max(60, max_age_sec)
    removed = 0
    for item in tmp_dir.iterdir():
        if not item.is_file():
            continue
        try:
            if item.stat().st_mtime < cutoff:
                item.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def download_youtube_audio(
    yt_id: str,
    job_id: str,
    proxy: str = "",
    *,
    dest_dir: Path | None = None,
    error_context: str = "caption",
) -> tuple[Path, dict[str, Any]]:
    import yt_dlp

    if dest_dir is None:
        cleanup_stale_tmp_audio()
    tmp_dir = dest_dir or get_tmp_audio_dir()
    outtmpl = str(tmp_dir / f"{yt_id}_{job_id}.%(ext)s")
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 2,
        "socket_timeout": 20,
        "noplaylist": True,
    }
    if proxy:
        ydl_opts["proxy"] = proxy
    cookies_file = get_youtube_cookies_file()
    if cookies_file:
        ydl_opts["cookiefile"] = cookies_file
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            probe = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
            if isinstance(probe, dict):
                if probe.get("is_live") or probe.get("live_status") in ("is_live", "is_upcoming"):
                    raise AudioDownloadError("该视频为正在直播或未开始的直播流，暂不支持自动下载。")
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=True)
            filename = ydl.prepare_filename(info)
    except AudioDownloadError:
        raise
    except Exception as exc:
        raise AudioDownloadError(classify_ytdlp_error(str(exc), context=error_context)) from exc

    audio_path = Path(filename)
    if not audio_path.exists():
        matches = list(tmp_dir.glob(f"{yt_id}_{job_id}.*"))
        if not matches:
            raise AudioDownloadError("音频下载完成但未找到本地临时文件。")
        audio_path = matches[0]

    meta = {
        "title": str(info.get("title") or "").strip(),
        "channel": str(info.get("uploader") or info.get("channel") or "").strip(),
        "duration_ms": int((info.get("duration") or 0) * 1000),
    }
    return audio_path, meta


def _decode_audio_window(audio_path: Path, start_ms: int = 0, window_ms: int | None = 16000):
    """Decode [start_ms, start_ms + window_ms] (or full audio when window_ms is None) to 16kHz mono float32 PCM using PyAV."""
    import av
    import numpy as np

    # A remote file can be a disguised playlist. Never let FFmpeg fetch its references.
    container = av.open(str(audio_path), options={"protocol_whitelist": "file", "format_whitelist":
                        "wav,mp3,ogg,flac,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,aac"})
    try:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise AudioDownloadError("未找到音轨")
        if start_ms > 0 and stream.time_base:
            target_ts = int((start_ms / 1000.0) / float(stream.time_base))
            container.seek(target_ts, stream=stream, backward=True)

        resampler = av.audio.resampler.AudioResampler(format="flt", layout="mono", rate=16000)
        chunks = []
        end_sec = ((start_ms + window_ms) / 1000.0) if window_ms is not None else None
        start_sec = start_ms / 1000.0

        for packet in container.demux(stream):
            for frame in packet.decode():
                pts_sec = float(frame.pts * frame.time_base) if frame.pts is not None and frame.time_base else start_sec
                if start_ms > 0 and pts_sec + 1.5 < start_sec:
                    continue
                for resampled in resampler.resample(frame):
                    arr = resampled.to_ndarray().reshape(-1).astype(np.float32)
                    chunks.append(arr)
                if end_sec is not None and pts_sec >= end_sec:
                    break
            else:
                continue
            break

        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)
    finally:
        container.close()


def _coalesce_whisper_segment_words(seg_words) -> list[tuple[str, int, int, float]]:
    """Merge faster-whisper subword/contraction/hyphen/punctuation continuations
    inside a single segment when a piece has no leading whitespace and the
    previous piece did not end with whitespace (e.g. ' It' + "'s" -> "It's",
    ' well' + '-known' -> 'well-known', ' по' + '-русски' -> 'по-русски',
    ' 50' + '%.' -> '50%.'). Never merges across segments or whitespace.
    """
    grouped: list[tuple[str, int, int, list[float]]] = []
    prev_ended_space = True
    for w in seg_words:
        raw = getattr(w, "word", None) or ""
        if not raw.strip():
            prev_ended_space = True
            continue
        starts_space = raw[0].isspace()
        ws = max(0, round(float(w.start) * 1000))
        we = max(ws + 80, round(float(w.end) * 1000))
        prob = float(getattr(w, "probability", 0.85) or 0.85)
        if grouped and not starts_space and not prev_ended_space:
            p_raw, p_start, p_end, p_probs = grouped[-1]
            grouped[-1] = (p_raw + raw, p_start, max(p_end, we), p_probs + [prob])
        else:
            grouped.append((raw, ws, we, [prob]))
        prev_ended_space = raw[-1].isspace()

    out: list[tuple[str, int, int, float]] = []
    for raw, ws, we, probs_list in grouped:
        cleaned = clean_caption_text(raw)
        if not cleaned:
            continue
        avg_p = sum(probs_list) / len(probs_list)
        out.append((cleaned, ws, max(ws + 80, we), avg_p))
    return out


def transcribe_audio_with_whisper(
    audio_path: Path,
    lang: str,
    duration_ms: int = 0,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    *, language_result: dict | None = None,
    preview_cb: Callable[[ParsedCue], None] | None = None,
) -> tuple[list[ParsedCue], list[TimedWord], int, float]:
    """Run CPU INT8 / GPU faster-whisper transcription with word timestamps and cooperative cancellation."""
    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    model = get_whisper_model()
    # Decode via PyAV directly (av==19.1.0 lacks av.open(..., metadata_errors=...) expected by faster-whisper 1.2.1)
    pcm = _decode_audio_window(audio_path, 0, None)
    if len(pcm) < 1600:
        raise AudioDownloadError("音轨解码后为空，无法执行本地语音识别")
    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    pcm_dur_ms = int(round((len(pcm) / 16000.0) * 1000))
    device, _ = _detect_asr_device()
    env_beam = (os.environ.get("SLUSHAY_WHISPER_BEAM_SIZE") or "").strip()
    if env_beam.isdigit() and int(env_beam) >= 1:
        beam_size = int(env_beam)
    else:
        beam_size = 1 if device == "cpu" else 5
    segments_iter, info = model.transcribe(
        pcm,
        language=None if lang == "auto" else lang,
        beam_size=beam_size,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 450},
        condition_on_previous_text=False,
    )
    if language_result is not None:
        language_result["detected_language"] = info.language
    est_dur_ms = duration_ms or pcm_dur_ms or int((getattr(info, "duration", 0) or 0) * 1000)

    cues: list[ParsedCue] = []
    words: list[TimedWord] = []
    probs: list[float] = []
    last_reported = -1
    last_report_ts = time.monotonic()

    for seg in segments_iter:
        if cancel_check and cancel_check():
            raise InterruptedError("cancelled")
        text = clean_caption_text(seg.text or "")
        if not text:
            continue
        s_ms = max(0, round(seg.start * 1000))
        e_ms = max(s_ms + 150, round(seg.end * 1000))
        cues.append(ParsedCue(cue_index=len(cues), start_ms=s_ms, end_ms=e_ms, text=text))

        if preview_cb is not None:
            preview_cb(cues[-1])

        seg_words = getattr(seg, "words", None) or []
        if seg_words:
            for w_txt, ws, we, prob in _coalesce_whisper_segment_words(seg_words):
                probs.append(prob)
                if words and ws <= words[-1].start_ms:
                    ws = words[-1].start_ms + 30
                    we = max(ws + 80, we)
                if words:
                    words[-1].end_ms = min(words[-1].end_ms, ws)
                words.append(
                    TimedWord(
                        text=w_txt,
                        start_ms=ws,
                        end_ms=we,
                        timing_source="asr",
                        confidence=round(prob, 3),
                    )
                )

        if progress_cb and est_dur_ms > 0:
            pct = min(98, max(5, int((e_ms / est_dur_ms) * 100)))
            now_ts = time.monotonic()
            if pct > last_reported or (now_ts - last_report_ts) >= 4.0:
                last_reported = max(last_reported, pct)
                last_report_ts = now_ts
                progress_cb(pct, f"本地语音识别中（{pct}%）…")

    avg_conf = round(sum(probs) / len(probs), 3) if probs else 0.0
    return cues, words, est_dur_ms, avg_conf


def _cloud_provider():
    mode = os.getenv("SLUSHAY_ASR_PROVIDER", "auto").strip().lower() or "auto"
    if mode == "local":
        return None
    if mode not in {"auto", "groq", "openai"}:
        raise TranscriptionUnavailableError("未知语音转写服务")
    url = os.getenv("SLUSHAY_ASR_BASE_URL", "").strip()
    key = os.getenv("SLUSHAY_ASR_API_KEY", "").strip()
    model = os.getenv("SLUSHAY_ASR_MODEL", "").strip()
    name = mode
    if mode == "auto":
        name = "groq" if "groq.com" in url or (not url and model.startswith("whisper-large")) else "openai"
    if not key and not url:
        for candidate in (("groq", "openai") if mode == "auto" else (mode,)):
            key = os.getenv("SLUSHAY_" + candidate.upper() + "_API_KEY", "").strip()
            if key:
                name = candidate
                break
    if not key:
        if mode == "auto":
            return None
        raise TranscriptionUnavailableError("未配置云端转写密钥")
    groq = name == "groq"
    return {"id": "env", "name": name, "api_key": key,
            "base_url": url or ("https://api.groq.com/openai/v1" if groq else "https://api.openai.com/v1"),
            "model": model or ("whisper-large-v3-turbo" if groq else "whisper-1")}


def transcribe_audio_auto(
    audio_path: Path, lang: str, *, video: dict[str, Any] | None = None, duration_ms: int = 0,
    progress_cb=None, cancel_check=None, preview_cb=None,
) -> tuple[list[ParsedCue], list[TimedWord], int, float, str]:
    from fastapi import HTTPException

    if cancel_check and cancel_check():
        raise InterruptedError("cancelled")
    provider = _cloud_provider()
    disabled = os.getenv("SLUSHAY_DISABLE_ASR") == "1"
    if provider:
        from app.services.cloud_asr import transcribe_path

        try:
            cues, words, duration, detected = transcribe_path(audio_path, lang, provider, progress_cb, cancel_check)
            if lang == "auto" and video is not None:
                video["detected_language"] = detected
            confidence = sum(w.confidence for w in words) / max(1, len(words))
            return cues, words, duration, confidence, provider["name"]
        except HTTPException as exc:
            if exc.status_code != 502 or disabled or os.getenv("SLUSHAY_ASR_PROVIDER", "auto") != "auto":
                raise
    if disabled:
        raise TranscriptionUnavailableError("本地语音转写已禁用，且未配置云端转写")
    options = {"language_result": video} if lang == "auto" else {}
    if preview_cb is not None:
        options["preview_cb"] = preview_cb
    result = transcribe_audio_with_whisper(audio_path, lang, duration_ms=duration_ms,
                                           progress_cb=progress_cb, cancel_check=cancel_check, **options)
    return (*result, "local")


def verify_audio_samples(
    yt_id: str,
    lang: str,
    sentences: list[dict],
    duration_ms: int,
    job_id: str,
    *, media=None,
) -> dict[str, Any]:
    """Stage 3 real audio verification: sample start/middle/end windows, run Whisper on 16kHz windows, and measure match & drift."""
    if not sentences:
        raise ValueError("没有可复验的句子")

    audio_path: Path | None = None
    try:
        if media:
            provider, ref = media
            audio_path, info = provider.download_audio(ref, get_tmp_audio_dir(), f"verify_{job_id}")
            meta = {"duration_ms": info.duration_ms}
        else:
            audio_path, meta = download_youtube_audio(yt_id, f"verify_{job_id}")
        dur = duration_ms or meta.get("duration_ms") or sentences[-1]["end_ms"]
        if dur <= 20000:
            sample_starts = [0]
        elif dur <= 90000:
            sample_starts = [max(0, int(dur * 0.1)), max(0, int(dur * 0.65))]
        else:
            sample_starts = [
                max(0, min(int(dur * 0.10), dur - 18000)),
                max(0, min(int(dur * 0.50), dur - 18000)),
                max(0, min(int(dur * 0.85), dur - 18000)),
            ]

        model = get_whisper_model()
        asr_words: list[TimedWord] = []
        cap_words: list[TimedWord] = []

        for s_start in sample_starts:
            s_end = s_start + 16000
            pcm = _decode_audio_window(audio_path, s_start, 16000)
            if len(pcm) < 3200:
                continue
            segs, _ = model.transcribe(pcm, language=lang, word_timestamps=True, vad_filter=True)
            for seg in segs:
                for w in (getattr(seg, "words", None) or []):
                    wt = (w.word or "").strip()
                    if wt:
                        asr_words.append(
                            TimedWord(
                                text=wt,
                                start_ms=s_start + round(w.start * 1000),
                                end_ms=s_start + round(w.end * 1000),
                                timing_source="asr",
                                confidence=float(getattr(w, "probability", 0.85) or 0.85),
                            )
                        )
            for sent in sentences:
                if sent["end_ms"] < s_start or sent["start_ms"] > s_end:
                    continue
                for tok in (sent.get("tokens") or []):
                    if tok.get("is_punctuation") or tok.get("start_ms") is None:
                        continue
                    if s_start <= tok["start_ms"] <= s_end:
                        cap_words.append(
                            TimedWord(
                                text=tok["surface"],
                                start_ms=int(tok["start_ms"]),
                                end_ms=int(tok.get("end_ms") or tok["start_ms"] + 200),
                                timing_source=str(tok.get("timing_source") or "caption"),
                            )
                        )

        if not asr_words or not cap_words:
            return {
                "verified": False,
                "windows": len(sample_starts),
                "word_match_ratio": 0.0,
                "median_drift_ms": None,
                "message": "抽样音频片段中未检测到足够可对比语音，保留原字幕",
            }

        cap_norms = [norm_match_token(w.text) for w in cap_words]
        asr_norms = [norm_match_token(w.text) for w in asr_words]
        sm = difflib.SequenceMatcher(None, cap_norms, asr_norms, autojunk=False)
        matched = 0
        drifts: list[int] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                matched += (i2 - i1)
                for k in range(i2 - i1):
                    drifts.append(abs(cap_words[i1 + k].start_ms - asr_words[j1 + k].start_ms))

        ratio = round(matched / max(1, len(cap_norms)), 3)
        med_drift = int(statistics.median(drifts)) if drifts else None
        drift_note = f"，中位偏差 {med_drift}ms" if med_drift is not None else ""
        return {
            "verified": True,
            "windows": len(sample_starts),
            "word_match_ratio": ratio,
            "median_drift_ms": med_drift,
            "message": f"三级复验（音频抽样 {len(sample_starts)} 段 · 词重合率 {int(ratio*100)}%{drift_note}）",
        }
    finally:
        cleanup_audio_file(audio_path)
