import os
import re
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

from app.services.captions import ParsedCue
from .base import MediaMetadata, MediaSourceRef, media_session, validate_public_url
from .generic_provider import GenericProvider

VIDEO_ID = r"(BV[0-9A-Za-z]{10}|av\d+)"


def _domain(host, domain):
    return host == domain or host.endswith("." + domain)


def resolve_short_url(url: str) -> str:
    with media_session() as session:
        for _ in range(4):
            parts = urlsplit(url)
            host = parts.hostname or ""
            if parts.port not in (None, 80, 443):
                break
            if _domain(host, "bilibili.com"):
                return validate_public_url(url)
            if host not in {"b23.tv", "www.b23.tv"}:
                break
            try:
                with session.get(validate_public_url(url), allow_redirects=False, stream=True, timeout=6) as response:
                    if not response.is_redirect:
                        break
                    url = urljoin(url, response.headers["Location"])
            except requests.RequestException:
                break
    raise ValueError("B 站短链无效或跳转到不受信任的域名")


def parse_bilibili(url: str) -> MediaSourceRef:
    if urlsplit(url).hostname in {"b23.tv", "www.b23.tv"}:
        url = resolve_short_url(url)
    parts = urlsplit(url)
    match = re.fullmatch(r"(?:/video/)?" + VIDEO_ID + r"/?", parts.path, re.I)
    page = parse_qs(parts.query).get("p", ["1"])[0]
    if not match or not re.fullmatch(r"[1-9]\d{0,5}", page):
        raise ValueError("请提供有效的 B 站视频编号和分 P")
    raw = match[1]
    ident = ("BV" if raw[:2].lower() == "bv" else "av") + raw[2:]
    canonical = f"https://www.bilibili.com/video/{ident}"
    if page != "1":
        canonical += "?p=" + page
        ident += ":p" + page
    return MediaSourceRef("bilibili", ident, canonical, meta={"p": int(page)})


def parse_cc(data: dict) -> list[ParsedCue]:
    cues = []
    for row in data.get("body") or []:
        text = (row.get("content") or "").strip()
        start, end = round(row["from"] * 1000), round(row["to"] * 1000)
        if text and 0 <= start < end:
            cues.append(ParsedCue(len(cues), start, end, text))
    return cues


class BilibiliProvider(GenericProvider):
    def _configure(self, ydl):
        value = os.getenv("SLUSHAY_BILIBILI_SESSDATA", "").strip()
        if value:
            ydl.cookiejar.set_cookie(requests.cookies.create_cookie(
                "SESSDATA", value, domain=".bilibili.com", secure=True))

    def _json(self, url, params, proxy):
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not any(_domain(host, d) for d in ("bilibili.com", "hdslb.com", "bilivideo.com")):
            raise ValueError("字幕服务器域名无效")
        with media_session(proxy) as session:
            value = os.getenv("SLUSHAY_BILIBILI_SESSDATA", "").strip()
            if value and _domain(host, "bilibili.com"):
                session.cookies.set("SESSDATA", value, domain=".bilibili.com", secure=True)
            response = session.get(validate_public_url(url), params=params, timeout=10,
                                   headers={"Referer": "https://www.bilibili.com/"}, allow_redirects=False)
            response.raise_for_status()
            return response.json()

    def _view(self, ref, proxy):
        ident, _, page = ref.source_id.partition(":p")
        params = {"bvid": ident} if ident.startswith("BV") else {"aid": ident[2:]}
        data = self._json("https://api.bilibili.com/x/web-interface/view", params, proxy)["data"]
        return data, data["pages"][int(page or 1) - 1]

    def fetch_metadata(self, ref, *, proxy=""):
        data, page = self._view(ref, proxy)
        return MediaMetadata(data["title"], data["owner"]["name"], round(page["duration"] * 1000), data["pic"])

    def fetch_captions(self, ref, lang, *, proxy=""):
        try:
            video, page = self._view(ref, proxy)
            params = {"aid": video["aid"], "cid": page["cid"]}
            player = self._json("https://api.bilibili.com/x/player/wbi/v2", params, proxy)
            tracks = (player.get("data") or {}).get("subtitle", {}).get("subtitles") or []
            for track in sorted(tracks, key=lambda t: t["lan"].startswith("ai-")):
                code = track["lan"].removeprefix("ai-").split("-")[0]
                if code not in ({"ru", "es", "en"} if lang == "auto" else {lang}):
                    continue
                url = urljoin("https://www.bilibili.com/", track["subtitle_url"])
                cues = parse_cc(self._json(url, {}, proxy))
                if cues:
                    return cues, [], code
        except (KeyError, TypeError, ValueError, IndexError, requests.RequestException):
            return None
        return None
