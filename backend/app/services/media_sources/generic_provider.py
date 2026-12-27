from pathlib import Path

import yt_dlp
from yt_dlp.networking._requests import RequestsRH

from app.services.captions import parse_vtt_with_words
from app.tenancy import local_mode
from .base import MediaMetadata, MediaUnavailableError, PublicAdapter, media_session, output_stem, validate_public_url


class _MediaRH(RequestsRH):
    def _create_instance(self, *args, **kwargs):
        session = super()._create_instance(*args, **kwargs)
        for scheme in ("https://", "http://"):
            session.mount(scheme, PublicAdapter())
        return session


class _Downloader(yt_dlp.YoutubeDL):
    def dl(self, name, info, subtitle=False, test=False):
        # External manifest fetchers bypass the redirect/IP checks in PublicAdapter.
        if not local_mode() and info.get("protocol") not in {"http", "https"}:
            raise ValueError("多用户模式只允许直接 HTTP 媒体流")
        return super().dl(name, info, subtitle, test)

    def build_request_director(self, handlers, preferences=None):
        return super().build_request_director([_MediaRH])


class _Quiet:
    def debug(self, message):
        pass

    warning = error = debug


def _metadata(info):
    return MediaMetadata(info.get("title") or "", info.get("channel") or info.get("uploader") or "",
                         round((info.get("duration") or 0) * 1000), info.get("thumbnail") or "")


class GenericProvider:
    def _configure(self, ydl):
        pass

    def _extract(self, ref, proxy, stem=None, height=0):
        url = validate_public_url(ref.canonical_url)
        opts = dict(quiet=True, logger=_Quiet(), noplaylist=True, playlistend=1, cachedir=False,
                    proxy=proxy, retries=1, socket_timeout=20, hls_prefer_native=True,
                    fixup="never", format="bestaudio/best" if not height else
                    f"best[height<={height}]/bestvideo[height<={height}]+bestaudio")
        if stem:
            opts["outtmpl"] = str(stem) + ".%(ext)s"
        try:
            with _Downloader(opts) as ydl:
                self._configure(ydl)
                info = ydl.extract_info(url, download=bool(stem))
                if "entries" in info:
                    info = next(item for item in info["entries"] if item)
                if not stem:
                    return info
                path = Path(ydl.prepare_filename(info))
                if not path.is_file() or path.resolve().parent != stem.parent.resolve():
                    raise ValueError
                return path, _metadata(info)
        except MediaUnavailableError:
            raise
        except Exception as exc:
            if "多用户模式" in str(exc):
                raise MediaUnavailableError(str(exc)) from None
            raise MediaUnavailableError("无法读取媒体，请确认链接可公开播放") from None

    def fetch_metadata(self, ref, *, proxy=""):
        return _metadata(self._extract(ref, proxy))

    def fetch_captions(self, ref, lang, *, proxy=""):
        info = self._extract(ref, proxy)
        for code, tracks in (info.get("subtitles") or {}).items():
            language = code.split("-")[0]
            if language not in ({"ru", "es", "en"} if lang == "auto" else {lang}):
                continue
            for track in tracks:
                if track.get("ext") == "vtt" and track.get("url"):
                    with media_session(proxy) as session:
                        response = session.get(validate_public_url(track["url"]), timeout=15)
                        response.raise_for_status()
                        cues, words = parse_vtt_with_words(response.content.decode("utf-8-sig"))
                        if cues:
                            return cues, words, language
        return None

    def download_audio(self, ref, dest_dir, job_id, *, proxy=""):
        return self._extract(ref, proxy, output_stem(dest_dir, job_id))

    def download_video(self, ref, dest_dir, job_id, *, max_height=720, proxy=""):
        return self._extract(ref, proxy, output_stem(dest_dir, job_id), max_height)
