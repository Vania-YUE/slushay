from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import urlsplit

from .base import MediaProvider, MediaSourceRef, validate_public_url
from .bilibili_provider import BilibiliProvider, VIDEO_ID, parse_bilibili
from .direct_provider import DirectProvider, EXTENSIONS
from .generic_provider import GenericProvider
from .youtube_provider import YouTubeProvider, parse_youtube


def extract_url_from_share_text(raw: str) -> str:
    match = re.search(r"https?://[^\s【】]+", raw, re.I)
    if match:
        candidate = match[0].rstrip(".,);]!?，。！？】）")
        if re.search(r"[<>\"'`]", candidate):
            raise ValueError("链接包含非法字符，请提供有效的公开媒体链接")
        return candidate
    match = re.search(r"(?<![\w./:])(?:[\w-]+\.)*(?:b23\.tv|bilibili\.com|youtube(?:-nocookie)?\.com|youtu\.be)/\S+", raw, re.I)
    if match:
        candidate = "https://" + match[0]
        if re.search(r"[<>\"'`]", candidate):
            raise ValueError("链接包含非法字符，请提供有效的公开媒体链接")
        return candidate
    return raw.strip()


def detect_media_source(raw: str) -> MediaSourceRef:
    url = extract_url_from_share_text(raw)
    if re.fullmatch(VIDEO_ID + r"(?:\?p=\d+)?", url, re.I):
        return parse_bilibili(url)
    if re.fullmatch(r"[\w-]{11}", url, re.ASCII):
        return parse_youtube(url)
    parts = urlsplit(validate_public_url(url))
    host = parts.hostname.lower()
    if host in {"b23.tv", "www.b23.tv", "bilibili.com"} or host.endswith(".bilibili.com"):
        ref = parse_bilibili(url)
        title = re.search(r"【([^】]+)】", raw)
        if title:
            ref.title_hint = title[1]
        return ref
    if host in {"youtu.be", "www.youtu.be", "youtube.com", "www.youtube-nocookie.com"} or host.endswith(".youtube.com"):
        return parse_youtube(url)
    path = parts.path.lower()
    if Path(path).suffix in EXTENSIONS:
        platform = "direct"
    elif ("podcast" in host or host in {"open.spotify.com", "www.xiaoyuzhoufm.com", "feeds.simplecast.com"}
          or "/podcast/" in path or path.endswith((".rss", ".xml", "/feed", "/rss"))):
        platform = "podcast"
    else:
        platform = "generic"
    return MediaSourceRef(platform, sha256(url.encode()).hexdigest()[:16], url)


def get_provider(platform: str) -> MediaProvider:
    providers = {"youtube": YouTubeProvider, "bilibili": BilibiliProvider, "generic": GenericProvider,
                 "podcast": GenericProvider, "direct": DirectProvider}
    if platform not in providers:
        raise ValueError("不支持的媒体来源")
    return providers[platform]()
