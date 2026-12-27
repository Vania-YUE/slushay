from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

from .base import MediaMetadata, MediaUnavailableError, media_session, output_stem, validate_public_url

EXTENSIONS = {".mp3", ".m4a", ".mp4", ".webm", ".ogg", ".wav"}


class DirectProvider:
    def fetch_metadata(self, ref, *, proxy=""):
        path = urlsplit(validate_public_url(ref.canonical_url)).path
        return MediaMetadata(title=ref.title_hint or unquote(Path(path).stem))

    def fetch_captions(self, ref, lang, *, proxy=""):
        validate_public_url(ref.canonical_url)
        return None

    def download_audio(self, ref, dest_dir, job_id, *, proxy=""):
        meta = self.fetch_metadata(ref)
        ext = Path(urlsplit(ref.canonical_url).path).suffix.lower()
        if ext not in EXTENSIONS:
            raise MediaUnavailableError("不支持的媒体格式")
        path = output_stem(dest_dir, job_id).with_suffix(ext)
        temp = path.with_suffix(".part")
        try:
            with media_session(proxy) as session, session.get(ref.canonical_url, stream=True, timeout=30) as response:
                response.raise_for_status()
                with temp.open("wb") as output:
                    for chunk in response.iter_content(128 * 1024):
                        output.write(chunk)
            temp.replace(path)
        except requests.HTTPError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            detail = f"HTTP {status}" if status else type(exc).__name__
            raise MediaUnavailableError(f"无法读取媒体（{detail}），请确认链接可公开播放") from exc
        except requests.RequestException as exc:
            raise MediaUnavailableError(f"无法读取媒体（{type(exc).__name__}），请确认链接可公开播放") from exc
        finally:
            temp.unlink(missing_ok=True)
        return path, meta

    def download_video(self, ref, dest_dir, job_id, *, max_height=720, proxy=""):
        return self.download_audio(ref, dest_dir, job_id, proxy=proxy)
