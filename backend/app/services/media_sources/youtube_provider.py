import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from app.services import asr, youtube
from .base import MediaMetadata, MediaSourceRef, MediaUnavailableError, output_stem
from .generic_provider import GenericProvider


def _start_ms(raw: str) -> int:
    parts = urlsplit(raw)
    query = parse_qs(parts.query)
    fragment = parse_qs(parts.fragment)
    value = (query.get("t") or query.get("start") or fragment.get("t") or [""])[0]
    match = re.fullmatch(r"(?:(\d{1,3})h)?(?:(\d{1,5})m)?(?:(\d{1,6})s?)?", value, re.I)
    if not match:
        return 0
    hours, minutes, seconds = map(int, match.groups("0"))
    return (hours * 3600 + minutes * 60 + seconds) * 1000


def parse_youtube(raw: str) -> MediaSourceRef:
    ident = youtube.extract_youtube_id(raw)
    start = _start_ms(raw)
    return MediaSourceRef("youtube", ident, f"https://www.youtube.com/watch?v={ident}",
                          thumbnail_url=f"https://i.ytimg.com/vi/{ident}/hqdefault.jpg",
                          meta={"start_ms": start} if start else {})


class YouTubeProvider(GenericProvider):
    def fetch_metadata(self, ref, *, proxy=""):
        return MediaMetadata(**youtube.fetch_youtube_metadata(ref.source_id))

    def fetch_captions(self, ref, lang, *, proxy=""):
        bundle = youtube.retrieve(ref.source_id, lang)
        words = [word for s in bundle.sentences for word in s.words if word.timing_source != "estimated"]
        return bundle.raw_cues, words, bundle.language_code

    def download_audio(self, ref, dest_dir, job_id, *, proxy=""):
        output_stem(dest_dir, job_id)
        eff_proxy = proxy or youtube.get_effective_youtube_proxy()
        path, meta = asr.download_youtube_audio(
            youtube.extract_youtube_id(ref.source_id),
            job_id,
            proxy=eff_proxy,
            dest_dir=dest_dir,
            error_context="playback",
        )
        return path, MediaMetadata(**meta)

    def download_video(self, ref, dest_dir, job_id, *, max_height=720, proxy=""):
        """Download a single progressive muxed MP4/WebM stream (no ffmpeg required) for embed-blocked fallback playback."""
        yt_id = youtube.extract_youtube_id(ref.source_id)
        stem = output_stem(dest_dir, job_id)
        eff_proxy = proxy or youtube.get_effective_youtube_proxy()
        fmt = (
            f"best[ext=mp4][height<={max_height}][vcodec!=none][acodec!=none]"
            f"/best[height<={max_height}][vcodec!=none][acodec!=none]"
            "/best[vcodec!=none][acodec!=none]"
        )
        ydl_opts = {
            "format": fmt,
            "outtmpl": f"{stem}.%(ext)s",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "retries": 2,
            "socket_timeout": 20,
            "noplaylist": True,
            "cachedir": False,
        }
        if eff_proxy:
            ydl_opts["proxy"] = eff_proxy
        cookies_file = asr.get_youtube_cookies_file()
        if cookies_file:
            ydl_opts["cookiefile"] = cookies_file
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                probe = ydl.extract_info(f"https://www.youtube.com/watch?v={yt_id}", download=False)
                if isinstance(probe, dict):
                    if probe.get("is_live") or probe.get("live_status") in ("is_live", "is_upcoming"):
                        raise MediaUnavailableError("该视频为正在直播或未开始的直播流，暂不支持下载播放。")
                    dur_s = float(probe.get("duration") or 0)
                    if dur_s > 7200:
                        raise MediaUnavailableError("该视频超过 2 小时，暂不支持自动下载为本地视频流，请改用 YouTube 嵌入或本地文件。")
                # extract_info has already selected a single muxed format. Reuse
                # that stream instead of requesting a second player session.
                if not isinstance(probe, dict) or not probe.get("url"):
                    raise MediaUnavailableError("未找到可播放的 YouTube 视频流。")
                info = probe
                ydl.process_info(info)
                filename = Path(ydl.prepare_filename(info))
        except MediaUnavailableError:
            raise
        except Exception as exc:
            raise MediaUnavailableError(asr.classify_ytdlp_error(str(exc), context="playback")) from exc

        if not filename.is_file():
            matches = [p for p in dest_dir.glob(f"{stem.name}.*") if p.is_file() and not p.name.endswith(".part")]
            if not matches:
                raise MediaUnavailableError("视频流下载完成但未找到本地临时文件")
            filename = matches[0]

        meta = MediaMetadata(
            title=str(info.get("title") or "").strip(),
            channel=str(info.get("uploader") or info.get("channel") or "").strip(),
            duration_ms=int((info.get("duration") or 0) * 1000),
            thumbnail_url=str(info.get("thumbnail") or "").strip(),
        )
        return filename, meta
