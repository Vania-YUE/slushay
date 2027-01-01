import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import threading
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests

from app.db import get_conn, get_db_path
from app.services.captions import ParsedCue
from app.tenancy import ADMIN_ID, local_mode, user_id
from .base import (
    MediaMetadata,
    MediaSourceRef,
    MediaUnavailableError,
    media_session,
    output_stem,
    validate_public_url,
)
from .generic_provider import GenericProvider

_BILIBILI_SESSDATA_SETTING_KEY = "bilibili_sessdata"
_QR_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_QR_GENERATE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
_QR_POLL_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"

VIDEO_ID = r"(BV[0-9A-Za-z]{10}|av\d+)"
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MIXIN_KEY_ENC_TAB = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
)
# The link preview, create request, player and transcript use distinct providers.
# Share only the last validated local metadata response, never a media URL or credentials.
_recent_view: tuple[tuple[Path, int, str, str], float, dict, dict] | None = None
_WBI_TTL_SECONDS = 1800
_WBI_CACHE: dict[str, tuple[float, str]] = {}
_BUVID_TTL_SECONDS = 3600
_BUVID_CACHE: dict[str, tuple[float, dict[str, str]]] = {}


def _audio_stream_rank(item: dict) -> tuple[int, int]:
    """Rank Bilibili DASH audio streams for speech recognition clarity (lower tuple wins)."""
    try:
        sid = int(item.get("id") or 0)
    except (TypeError, ValueError):
        sid = 0
    try:
        bw = int(item.get("bandwidth") or 0)
    except (TypeError, ValueError):
        bw = 0
    if sid == 30232:
        return (0, -bw)
    if sid == 30280:
        return (1, -bw)
    if sid not in (30250, 30251) and 96_000 <= bw <= 384_000:
        return (2, abs(bw - 132_000))
    if sid == 30216 or (0 < bw < 96_000 and sid not in (30250, 30251)):
        return (3, -bw)
    return (4, bw)


def _clean_sessdata(raw: str) -> str:
    val = (raw or "").strip()
    if val.upper().startswith("SESSDATA="):
        val = val.split("=", 1)[1].strip()
    if ";" in val:
        val = val.split(";", 1)[0].strip()
    if any(ch in val for ch in ("\r", "\n", "\x00")):
        raise ValueError("SESSDATA 包含非法换行或控制字符")
    return val


def mask_sessdata(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    if len(val) <= 8:
        return "****"
    return f"****{val[-4:]}"


def _read_db_bilibili_sessdata() -> str:
    try:
        with get_conn(system=True) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE user_id=? AND key = ?",
                (ADMIN_ID, _BILIBILI_SESSDATA_SETTING_KEY),
            ).fetchone()
            if row and row["value_json"]:
                data = json.loads(row["value_json"])
                if isinstance(data, dict):
                    return str(data.get("sessdata") or "").strip()
                if isinstance(data, str):
                    return data.strip()
    except Exception:
        pass
    return ""


def get_effective_bilibili_sessdata() -> str:
    return _read_db_bilibili_sessdata() or os.getenv("SLUSHAY_BILIBILI_SESSDATA", "").strip()


def get_bilibili_sessdata_settings() -> dict:
    db_val = _read_db_bilibili_sessdata()
    env_val = os.getenv("SLUSHAY_BILIBILI_SESSDATA", "").strip()
    effective = db_val or env_val
    source = "db" if db_val else ("env" if env_val else "none")
    return {
        "configured": bool(effective),
        "saved_in_db": bool(db_val),
        "using_env_fallback": bool(not db_val and env_val),
        "source": source,
        "masked": mask_sessdata(effective),
    }


def save_bilibili_sessdata_settings(sessdata: str) -> dict:
    cleaned = _clean_sessdata(sessdata)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO main.app_settings (key, value_json) VALUES (?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json
            """,
            (_BILIBILI_SESSDATA_SETTING_KEY, json.dumps({"sessdata": cleaned}, ensure_ascii=False)),
        )
    global _recent_view
    _recent_view = None
    _WBI_CACHE.clear()
    _BUVID_CACHE.clear()
    return get_bilibili_sessdata_settings()


def _qr_headers() -> dict[str, str]:
    return {
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
        "User-Agent": _BROWSER_UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }


def _extract_sessdata_from_qr_response(response: requests.Response, session: requests.Session, cross_url: str) -> str:
    cookie_val = (response.cookies.get("SESSDATA") or session.cookies.get("SESSDATA") or "").strip()
    if cookie_val:
        return cookie_val
    if cross_url:
        parsed = urlsplit(cross_url)
        qs_vals = parse_qs(parsed.query).get("SESSDATA") or []
        if qs_vals and qs_vals[0].strip():
            return qs_vals[0].strip()
    return ""


def generate_bilibili_qr_login() -> dict:
    """Request an official Bilibili Web login QR code directly from passport.bilibili.com."""
    try:
        with media_session() as session:
            resp = session.get(
                validate_public_url(_QR_GENERATE_URL),
                timeout=10,
                headers=_qr_headers(),
                allow_redirects=False,
            )
            if resp.status_code in (403, 412, 429):
                raise BilibiliRequestBlockedError(
                    f"B 站扫码接口触发风控拦截（HTTP {resp.status_code}），请稍后重试或改用手动粘贴 SESSDATA。"
                )
            resp.raise_for_status()
            payload = resp.json()
    except BilibiliRequestBlockedError:
        raise
    except (requests.RequestException, ValueError, OSError) as exc:
        raise RuntimeError(f"无法连接 B 站生成登录二维码：{exc}") from exc

    if not isinstance(payload, dict) or payload.get("code") != 0:
        msg = str((payload or {}).get("message") or "").strip() if isinstance(payload, dict) else ""
        raise RuntimeError(f"B 站生成二维码失败{('：' + msg) if msg else ''}")

    data = payload.get("data") or {}
    qr_url = str(data.get("url") or "").strip()
    qr_key = str(data.get("qrcode_key") or "").strip()
    url_parts = urlsplit(qr_url)
    if (
        not qr_url
        or url_parts.scheme != "https"
        or not _domain(url_parts.hostname or "", "bilibili.com")
        or not _QR_KEY_RE.fullmatch(qr_key)
    ):
        raise RuntimeError("B 站返回的二维码数据格式异常，请稍后重试。")

    return {
        "qrcode_url": qr_url,
        "qrcode_key": qr_key,
        "expires_in_sec": 180,
    }


def poll_bilibili_qr_login(qrcode_key: str) -> dict:
    """Poll Bilibili Web QR login status directly and persist SESSDATA on confirmation."""
    key = (qrcode_key or "").strip()
    if not _QR_KEY_RE.fullmatch(key):
        raise ValueError("无效的二维码标识")

    try:
        with media_session() as session:
            resp = session.get(
                validate_public_url(_QR_POLL_URL),
                params={"qrcode_key": key},
                timeout=10,
                headers=_qr_headers(),
                allow_redirects=False,
            )
            if resp.status_code in (403, 412, 429):
                raise BilibiliRequestBlockedError(
                    f"B 站扫码查询触发风控拦截（HTTP {resp.status_code}），请稍后重试。"
                )
            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict) or payload.get("code") != 0:
                msg = str((payload or {}).get("message") or "").strip() if isinstance(payload, dict) else ""
                raise RuntimeError(f"查询 B 站扫码状态失败{('：' + msg) if msg else ''}")
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            poll_code = int(data.get("code", -1))
            if poll_code == 86101:
                return {"status": "waiting", "code": 86101, "message": "请用手机哔哩哔哩 App 扫一扫"}
            if poll_code == 86090:
                return {"status": "scanned", "code": 86090, "message": "已扫码，请在手机上点击「确认登录」"}
            if poll_code == 86038:
                return {"status": "expired", "code": 86038, "message": "二维码已过期，请点击刷新"}
            if poll_code == 0:
                sessdata = _extract_sessdata_from_qr_response(resp, session, str(data.get("url") or ""))
                if not sessdata:
                    raise RuntimeError("手机已确认登录，但未返回 SESSDATA，请刷新二维码重试或改用手动粘贴。")
                settings = save_bilibili_sessdata_settings(sessdata)
                return {
                    "status": "confirmed",
                    "code": 0,
                    "message": f"B 站扫码登录成功（{settings['masked']}）",
                    "settings": settings,
                }
            msg = str(data.get("message") or "").strip()
            return {
                "status": "error",
                "code": poll_code,
                "message": msg or f"B 站扫码状态异常（code={poll_code}）",
            }
    except (BilibiliRequestBlockedError, ValueError, RuntimeError):
        raise
    except (requests.RequestException, OSError) as exc:
        raise RuntimeError(f"查询 B 站扫码状态失败：{exc}") from exc


class BilibiliPartError(ValueError):
    """The platform returned a valid page list without the requested part."""


class BilibiliRequestBlockedError(RuntimeError):
    """Raised when Bilibili returns HTTP 412/403/429, HTML block page, or risk-control code."""

    error_code = "REQUEST_BLOCKED"


class BilibiliLoginRequiredError(RuntimeError):
    """Raised when Bilibili requires login / SESSDATA to access metadata or CC subtitles."""

    error_code = "LOGIN_REQUIRED"

    def __init__(self, message: str = "", *, expired: bool = False):
        super().__init__(message)
        self.expired = bool(expired)


def _mixin_key(img_key: str, sub_key: str) -> str:
    raw = img_key + sub_key
    if len(raw) < max(_MIXIN_KEY_ENC_TAB) + 1:
        raise BilibiliRequestBlockedError("B 站 WBI 密钥格式异常，无法完成请求签名。")
    return "".join(raw[i] for i in _MIXIN_KEY_ENC_TAB)[:32]


def _extract_wbi_key(url: str) -> str:
    stem = (url or "").rsplit("/", 1)[-1].split(".", 1)[0]
    return stem.strip()


def sign_wbi_params(params: dict, mixin_key: str, *, wts: int | None = None) -> dict[str, str]:
    signed = {str(k): str(v) for k, v in (params or {}).items() if v is not None}
    signed["wts"] = str(int(time.time()) if wts is None else int(wts))
    cleaned = {
        k: re.sub(r"[!'()*]", "", v)
        for k, v in sorted(signed.items())
    }
    query = urlencode(cleaned)
    cleaned["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return cleaned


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
    qs = parse_qs(parts.query)
    match = re.fullmatch(r"(?:/video/)?" + VIDEO_ID + r"/?", parts.path, re.I)
    raw = match[1] if match else ""
    if not raw:
        q_bvid = (qs.get("bvid") or [""])[0].strip()
        if re.fullmatch(VIDEO_ID, q_bvid, re.I):
            raw = q_bvid
        else:
            path_hit = re.search(r"/" + VIDEO_ID + r"(?:/|$)", parts.path, re.I)
            if path_hit:
                raw = path_hit[1]
    page = qs.get("p", ["1"])[0]
    if not raw or not re.fullmatch(r"[1-9]\d{0,5}", page):
        raise ValueError("请提供有效的 B 站视频编号和分 P")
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


class ProgressiveMP4:
    """Expose only a validated, contiguous prefix while a single cache writer runs."""

    def __init__(self):
        self.changed = threading.Condition()
        self.path: Path | None = None
        self.total = self.available = 0
        self.done = False
        self.error = ""
        self.generation = 0

    def publish(self, part: Path, size: int, written: int) -> None:
        with self.changed:
            self.path, self.total, self.available = part, size, written
            self.changed.notify_all()

    def reset(self) -> None:
        with self.changed:
            self.generation += 1
            self.path = None
            self.total = self.available = 0
            self.changed.notify_all()

    def finish(self, path: Path | None, error: str) -> None:
        with self.changed:
            self.path, self.error, self.done = path, error, True
            self.changed.notify_all()

    def read(self, start: int, end: int, generation: int):
        while start <= end:
            with self.changed:
                ready = self.changed.wait_for(
                    lambda: self.done or self.generation != generation or self.available > start, timeout=50
                )
                if not ready or not self.path or generation != self.generation:
                    raise OSError("视频流已中断，请重新加载")
                # Close each handle before releasing the lock so Windows can rename the file.
                with self.path.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(min(128 * 1024, end + 1 - start, self.available - start))
            if not chunk:
                raise OSError("视频流提前结束")
            start += len(chunk)
            yield chunk


def _format_page_title(video: dict, page: dict) -> str:
    base_title = str(video.get("title") or "").strip()
    pages = video.get("pages")
    if isinstance(pages, list) and len(pages) > 1:
        part = str(page.get("part") or "").strip()
        p_num = int(page.get("page") or 0)
        if part and part != base_title and part not in base_title:
            prefix = f"P{p_num} " if p_num > 0 else ""
            return f"{base_title} · {prefix}{part}" if base_title else f"{prefix}{part}"
    return base_title


class BilibiliProvider(GenericProvider):
    progressive: ProgressiveMP4 | None = None
    _last_view: tuple[str, str, float, dict, dict] | None = None

    def _configure(self, ydl):
        value = get_effective_bilibili_sessdata()
        if value:
            ydl.cookiejar.set_cookie(requests.cookies.create_cookie(
                "SESSDATA", value, domain=".bilibili.com", secure=True))
        cached = _BUVID_CACHE.get("direct")
        if cached and time.monotonic() - cached[0] < _BUVID_TTL_SECONDS:
            for k, v in cached[1].items():
                ydl.cookiejar.set_cookie(requests.cookies.create_cookie(
                    k, v, domain=".bilibili.com", secure=True))

    def _get_buvid_cookies(self, proxy: str) -> dict[str, str]:
        cache_key = proxy or "direct"
        cached = _BUVID_CACHE.get(cache_key)
        now = time.monotonic()
        if cached and now - cached[0] < _BUVID_TTL_SECONDS:
            return cached[1]
        try:
            with media_session(proxy) as session:
                resp = session.get(
                    validate_public_url("https://api.bilibili.com/x/frontend/finger/spi"),
                    timeout=6,
                    headers={
                        "Referer": "https://www.bilibili.com/",
                        "Origin": "https://www.bilibili.com",
                        "User-Agent": _BROWSER_UA,
                        "Accept": "application/json, text/plain, */*",
                        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                    },
                    allow_redirects=False,
                )
                if resp.status_code != 200:
                    return {}
                payload = resp.json()
        except (requests.RequestException, ValueError, OSError):
            return {}
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return {}
        cookies: dict[str, str] = {}
        b3 = str(data.get("b_3") or "").strip()
        b4 = str(data.get("b_4") or "").strip()
        if b3:
            cookies["buvid3"] = b3
            cookies["b_nut"] = str(int(time.time()))
        if b4:
            cookies["buvid4"] = b4
        if cookies:
            _BUVID_CACHE[cache_key] = (now, cookies)
        return cookies

    def _request_json(self, url: str, params: dict, proxy: str) -> dict:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or not any(_domain(host, d) for d in ("bilibili.com", "hdslb.com", "bilivideo.com")):
            raise ValueError("字幕服务器域名无效")
        buvid_cookies = (
            self._get_buvid_cookies(proxy)
            if _domain(host, "bilibili.com") and "/x/frontend/finger/spi" not in parts.path
            else {}
        )
        with media_session(proxy) as session:
            if _domain(host, "bilibili.com"):
                for ck, cv in buvid_cookies.items():
                    session.cookies.set(ck, cv, domain=".bilibili.com", secure=True)
                value = get_effective_bilibili_sessdata()
                if value:
                    session.cookies.set("SESSDATA", value, domain=".bilibili.com", secure=True)
            response = session.get(
                validate_public_url(url),
                params=params,
                timeout=10,
                headers={
                    "Referer": "https://www.bilibili.com/",
                    "Origin": "https://www.bilibili.com",
                    "User-Agent": _BROWSER_UA,
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                },
                allow_redirects=False,
            )
            if response.status_code in (403, 412, 429):
                raise BilibiliRequestBlockedError(
                    f"B 站接口触发风控拦截（HTTP {response.status_code}），请稍后重试或在「设置 → 字幕」配置 B 站 SESSDATA。"
                )
            if response.status_code == 401:
                raise BilibiliLoginRequiredError(
                    "B 站接口需要登录后访问（HTTP 401），请在「设置 → 字幕」配置 B 站 SESSDATA。"
                )
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                snippet = (response.text or "").lstrip()[:120].lower()
                hint = "HTML 拦截页" if snippet.startswith(("<!doctype", "<html")) else "非 JSON 响应"
                raise BilibiliRequestBlockedError(
                    f"B 站接口返回{hint}（疑似反爬/412 风控拦截），请稍后重试或在「设置 → 字幕」配置 B 站 SESSDATA。"
                ) from exc
        if not isinstance(payload, dict):
            raise BilibiliRequestBlockedError("B 站接口返回格式异常（非 JSON 对象），请稍后重试。")
        code = payload.get("code")
        if code is not None and code != 0:
            # Guest account status is distinct from player/subtitle authorization.
            if code == -101 and parts.path == "/x/web-interface/nav":
                data = payload.get("data")
                if isinstance(data, dict) and data.get("wbi_img"):
                    return payload
            if code == -101:
                raise BilibiliLoginRequiredError(
                    "B 站接口需要登录（code=-101），请在「设置 → 字幕」配置 B 站 SESSDATA 后重试。"
                )
            if code in (-352, -412, -403, -509, -799):
                raise BilibiliRequestBlockedError(
                    f"B 站接口触发风控或鉴权限制（code={code}），请稍后重试或在「设置 → 字幕」配置 B 站 SESSDATA。"
                )
            if code in (-404, 62002, 62004):
                raise ValueError(f"B 站视频不存在或不可访问（code={code}）")
            msg = str(payload.get("message") or "").strip()
            raise ValueError(f"B 站接口返回错误（code={code}{'：' + msg if msg else ''}）")
        return payload

    def _wbi_mixin_key(self, proxy: str) -> str:
        cache_key = proxy or "direct"
        cached = _WBI_CACHE.get(cache_key)
        now = time.monotonic()
        if cached and now - cached[0] < _WBI_TTL_SECONDS:
            return cached[1]
        nav = self._request_json("https://api.bilibili.com/x/web-interface/nav", {}, proxy)
        wbi = (nav.get("data") or {}).get("wbi_img") or {}
        img_key = _extract_wbi_key(wbi.get("img_url") or "")
        sub_key = _extract_wbi_key(wbi.get("sub_url") or "")
        if not img_key or not sub_key:
            raise BilibiliRequestBlockedError("无法从 B 站获取 WBI 签名密钥，请稍后重试或在「设置 → 字幕」配置 B 站 SESSDATA。")
        key = _mixin_key(img_key, sub_key)
        _WBI_CACHE[cache_key] = (now, key)
        return key

    def _json(self, url, params, proxy):
        req_params = params or {}
        if "/wbi/" in url and req_params:
            mixin = self._wbi_mixin_key(proxy)
            req_params = sign_wbi_params(req_params, mixin)
        return self._request_json(url, req_params, proxy)

    def _view(self, ref, proxy):
        global _recent_view
        key = (get_db_path(), user_id(), ref.source_id, proxy) if local_mode() else None
        recent = _recent_view
        if key and recent and recent[0] == key and time.monotonic() - recent[1] < 30:
            return recent[2], recent[3]
        # Caption lookup and its audio fallback share this per-request provider.
        cached = self._last_view
        if cached and cached[:2] == (ref.source_id, proxy) and time.monotonic() - cached[2] < 30:
            return cached[3], cached[4]
        ident, _, page = ref.source_id.partition(":p")
        params = {"bvid": ident} if ident.startswith("BV") else {"aid": ident[2:]}
        payload = self._json("https://api.bilibili.com/x/web-interface/view", params, proxy)
        data = payload.get("data")
        pages = data.get("pages") if isinstance(data, dict) else None
        idx = int(page or 1) - 1
        if not isinstance(pages, list) or not pages:
            raise ValueError("B 站视频元数据不完整")
        if not 0 <= idx < len(pages):
            raise BilibiliPartError(f"该视频没有 P{idx + 1}，请选择分集 1–{len(pages)}")
        if key and data.get("aid") and pages[idx].get("cid"):
            _recent_view = (key, time.monotonic(), data, pages[idx])
        self._last_view = (ref.source_id, proxy, time.monotonic(), data, pages[idx])
        return data, pages[idx]

    def fetch_metadata(self, ref, *, proxy=""):
        data, page = self._view(ref, proxy)
        owner = data.get("owner") or {}
        duration = page.get("duration") or data.get("duration") or 0
        return MediaMetadata(
            _format_page_title(data, page),
            str(owner.get("name") or ""),
            round(float(duration) * 1000),
            str(data.get("pic") or ""),
            meta={"bvid": data.get("bvid"), "aid": data.get("aid")},
        )

    def fetch_captions(self, ref, lang, *, proxy=""):
        video, page = self._view(ref, proxy)
        params = {"aid": video["aid"], "cid": page["cid"]}
        player = self._json("https://api.bilibili.com/x/player/wbi/v2", params, proxy)
        pdata = player.get("data") or {}
        tracks = (pdata.get("subtitle") or {}).get("subtitles") or []
        has_sessdata = bool(get_effective_bilibili_sessdata())
        login_mid = int(pdata.get("login_mid") or 0)
        needs_valid_login = bool(pdata.get("need_login_subtitle")) and (not has_sessdata or login_mid == 0)
        if not tracks:
            if needs_valid_login:
                if has_sessdata and login_mid == 0:
                    raise BilibiliLoginRequiredError(
                        "当前配置的 B 站 SESSDATA 已失效或未生效，请重新扫码登录或在「设置 → 字幕」更新 SESSDATA。",
                        expired=True,
                    )
                raise BilibiliLoginRequiredError(
                    "该 B 站视频的 CC 字幕需要登录后获取，请在「设置 → 字幕」配置 B 站 SESSDATA。"
                )
            return None
        candidates: list[tuple[tuple[int, int], str, str]] = []
        avail_codes: set[str] = set()
        raw_matched: list[tuple[dict, str, bool]] = []
        for track in tracks:
            lan = str(track.get("lan") or "").strip().lower().replace("_", "-")
            is_ai = lan.startswith("ai-")
            code = lan.removeprefix("ai-").split("-")[0]
            if code not in ({"ru", "es", "en"} if lang == "auto" else {lang}):
                continue
            subtitle_url = str(track.get("subtitle_url") or "").strip()
            if not subtitle_url:
                continue
            avail_codes.add(code)
            raw_matched.append((track, code, is_ai))
        if not raw_matched and needs_valid_login:
            if has_sessdata and login_mid == 0:
                raise BilibiliLoginRequiredError(
                    "当前配置的 B 站 SESSDATA 已失效或未生效，请重新扫码登录或在「设置 → 字幕」更新 SESSDATA。",
                    expired=True,
                )
            raise BilibiliLoginRequiredError("该 B 站视频的 CC 字幕需要登录，请在「设置 → 字幕」配置 B 站 SESSDATA。")
        target_hint = ""
        if lang == "auto" and len(avail_codes) > 1:
            from app.services import youtube_panel

            owner_name = str((video.get("owner") or {}).get("name") or "")
            target_hint = youtube_panel._infer_spoken_lang_from_meta(
                str(video.get("title") or ""),
                channel=owner_name,
                description=str(video.get("desc") or ""),
                available_langs=avail_codes,
            )
            if not target_hint:
                pref = str((ref.meta or {}).get("preferred_language") or "")
                if pref in avail_codes:
                    target_hint = pref
        for track, code, is_ai in raw_matched:
            subtitle_url = str(track.get("subtitle_url") or "").strip()
            lang_prio = 0 if (target_hint and code == target_hint) else 1
            ai_prio = 1 if is_ai else 0
            candidates.append(((lang_prio, ai_prio), code, subtitle_url))
        for _, code, subtitle_url in sorted(candidates, key=lambda x: x[0]):
            url = urljoin("https://www.bilibili.com/", subtitle_url)
            try:
                cues = parse_cc(self._json(url, {}, proxy))
            except (BilibiliRequestBlockedError, BilibiliLoginRequiredError):
                raise
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if cues:
                return cues, [], code
        return None

    def _download_stream_with_range(
        self,
        urls: list[str],
        dest: Path,
        referer: str,
        proxy: str,
        *,
        require_mp4: bool = False,
    ) -> Path | None:
        headers = {
            "Referer": referer,
            "User-Agent": _BROWSER_UA,
            "Accept": "*/*",
            "Range": "bytes=0-",
        }
        part = dest.with_name(dest.name + ".part")
        stream = self.progressive if require_mp4 else None
        candidates = list(dict.fromkeys(url for url in urls if url))
        for index, raw_url in enumerate(candidates):
            try:
                safe_url = validate_public_url(raw_url)
            except ValueError:
                continue
            try:
                with media_session(proxy) as session:
                    # A CDN can return 206 immediately and then send no body. Keep
                    # the long idle allowance for audio and the last video mirror.
                    timeout = (4, 5) if stream and index + 1 < len(candidates) else (10, 45)
                    with session.get(safe_url, headers=headers, stream=True, timeout=timeout) as resp:
                        if resp.status_code == 429:
                            raise BilibiliRequestBlockedError("B 站媒体请求过于频繁，请稍后重试")
                        if resp.status_code not in (200, 206):
                            continue
                        resp_headers = getattr(resp, "headers", None) or {}
                        expected_len = 0
                        raw_cl = resp_headers.get("Content-Length") or resp_headers.get("content-length")
                        if raw_cl and str(raw_cl).strip().isdigit():
                            expected_len = int(str(raw_cl).strip())
                        publish_prefix = bool(stream and expected_len > 1024)
                        if stream and resp.status_code == 206:
                            cr = resp_headers.get("Content-Range", "")
                            if cr != f"bytes 0-{expected_len - 1}/{expected_len}":
                                # Unknown or partial lengths are never advertised to the player.
                                if cr:
                                    continue
                                publish_prefix = False
                        written = 0
                        header_head = bytearray()
                        with part.open("wb") as fh:
                            for chunk in resp.iter_content(chunk_size=65536):
                                if chunk:
                                    if len(header_head) < 12:
                                        need = 12 - len(header_head)
                                        header_head.extend(chunk[:need])
                                    fh.write(chunk)
                                    written += len(chunk)
                                    if publish_prefix and written > 1024:
                                        if header_head[4:8] != b"ftyp" or written > expected_len:
                                            break
                                        fh.flush()
                                        stream.publish(part, expected_len, written)
                        if written <= 1024:
                            continue
                        if expected_len > 0 and written != expected_len:
                            continue
                        if require_mp4 and (len(header_head) < 8 or bytes(header_head[4:8]) != b"ftyp"):
                            continue
                        if stream:
                            with stream.changed:
                                part.replace(dest)
                                stream.path = dest
                        else:
                            part.replace(dest)
                        return dest
            except (requests.RequestException, OSError):
                continue
            finally:
                if stream and stream.path == part:
                    stream.reset()
                part.unlink(missing_ok=True)
        return None

    def _bilibili_meta(self, video: dict, page: dict) -> MediaMetadata:
        owner = video.get("owner") or {}
        duration = page.get("duration") or video.get("duration") or 0
        return MediaMetadata(
            _format_page_title(video, page),
            str(owner.get("name") or ""),
            round(float(duration) * 1000),
            str(video.get("pic") or ""),
            meta={"description": str(video.get("desc") or "")},
        )

    def _playurl_id_params(self, ident: str, video: dict | None = None) -> dict[str, int | str]:
        bvid = str((video or {}).get("bvid") or "").strip()
        if bvid.startswith("BV"):
            return {"bvid": bvid}
        if ident.startswith("BV"):
            return {"bvid": ident}
        aid = (video or {}).get("aid")
        if aid is not None and str(aid).strip().isdigit():
            return {"avid": int(aid)}
        return {"avid": ident[2:] if ident.lower().startswith("av") else ident}

    def _download_wbi_durl_mp4(
        self,
        ident: str,
        cid: int,
        stem: Path,
        referer: str,
        proxy: str,
        qns: tuple[int, ...] = (64, 32, 16),
        video: dict | None = None,
    ) -> Path | None:
        """Download progressive muxed MP4 via Bilibili WBI playurl (fnval=1, zero login, zero ffmpeg)."""
        base = self._playurl_id_params(ident, video)
        for qn in qns:
            try:
                play_durl = self._json(
                    "https://api.bilibili.com/x/player/wbi/playurl",
                    {**base, "cid": cid, "qn": qn, "fnval": 1, "try_look": 1},
                    proxy,
                )
            except (BilibiliRequestBlockedError, BilibiliLoginRequiredError):
                raise
            except Exception:
                continue
            durls = (play_durl.get("data") or {}).get("durl") or []
            if not durls:
                continue
            first = durls[0]
            urls = [str(first.get("url") or "").strip()] + [
                str(u or "").strip() for u in (first.get("backup_url") or [])
            ]
            got = self._download_stream_with_range(
                urls, stem.with_suffix(".mp4"), referer, proxy, require_mp4=True
            )
            if got is not None:
                return got
        return None

    def download_audio(self, ref, dest_dir, job_id, *, proxy=""):
        """Prefer Bilibili's WBI playurl lightweight speech audio (no login required), falling back to yt-dlp."""
        stem = output_stem(dest_dir, job_id)
        try:
            video, page = self._view(ref, proxy)
            meta = self._bilibili_meta(video, page)
            ident, _, _ = ref.source_id.partition(":p")
            base_params = self._playurl_id_params(ident, video)
            base_params.update({"cid": page["cid"], "qn": 16, "try_look": 1})
            referer_id = str(video.get("bvid") or ident)
            referer = f"https://www.bilibili.com/video/{referer_id}"

            # 1. Speech-clarity-first DASH audio stream (30232 ~132kbps -> 30280 ~192kbps -> standard AAC -> 30216)
            play_dash = self._json(
                "https://api.bilibili.com/x/player/wbi/playurl",
                {**base_params, "fnval": 16, "fourk": 0},
                proxy,
            )
            dash_audios = sorted(
                ((play_dash.get("data") or {}).get("dash") or {}).get("audio") or [],
                key=_audio_stream_rank,
            )
            for stream in dash_audios:
                urls: list[str] = []
                for k in ("baseUrl", "base_url"):
                    u = str(stream.get(k) or "").strip()
                    if u and u not in urls:
                        urls.append(u)
                for k in ("backupUrl", "backup_url"):
                    for u in (stream.get(k) or []):
                        s = str(u or "").strip()
                        if s and s not in urls:
                            urls.append(s)
                got = self._download_stream_with_range(urls, stem.with_suffix(".m4a"), referer, proxy)
                if got is not None:
                    return got, meta

            # 2. Progressive durl fallback (fnval=1) when DASH audio isn't exposed
            got = self._download_wbi_durl_mp4(ident, page["cid"], stem, referer, proxy, qns=(32, 64, 16), video=video)
            if got is not None:
                return got, meta
        except (BilibiliRequestBlockedError, BilibiliLoginRequiredError):
            raise
        except Exception:
            pass

        # 3. Last-resort fallback to yt-dlp with buvid cookies warmed
        self._get_buvid_cookies(proxy)
        return super().download_audio(ref, dest_dir, job_id, proxy=proxy)

    def download_video(self, ref, dest_dir, job_id, *, max_height=720, proxy=""):
        """Download muxed progressive MP4 directly via Bilibili WBI playurl (no ffmpeg or login needed)."""
        stem = output_stem(dest_dir, job_id)
        try:
            video, page = self._view(ref, proxy)
            meta = self._bilibili_meta(video, page)
            ident, _, _ = ref.source_id.partition(":p")
            referer_id = str(video.get("bvid") or ident)
            referer = f"https://www.bilibili.com/video/{referer_id}"
            qns = (64, 32, 16) if max_height >= 720 else (32, 16)
            got = self._download_wbi_durl_mp4(ident, page["cid"], stem, referer, proxy, qns=qns, video=video)
            if got is not None:
                return got, meta
        except (BilibiliRequestBlockedError, BilibiliLoginRequiredError):
            raise
        except Exception:
            pass

        if shutil.which("ffmpeg") is None:
            raise MediaUnavailableError(
                "当前 B 站视频未提供直链 MP4（且本机未安装 ffmpeg 无法合并高画质流），暂无法加载视频画面。"
            )
        self._get_buvid_cookies(proxy)
        return super().download_video(ref, dest_dir, job_id, max_height=max_height, proxy=proxy)
