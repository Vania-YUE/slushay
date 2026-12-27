from dataclasses import dataclass, field
import ipaddress
from pathlib import Path
import re
import socket
from typing import Any, Protocol
from urllib.parse import urlsplit

import requests

from app.services.captions import ParsedCue, TimedWord
from app.tenancy import local_mode


class MediaUnavailableError(RuntimeError):
    """Raised when remote media cannot be extracted or downloaded."""

    error_code = "AUDIO_UNAVAILABLE"


@dataclass
class MediaSourceRef:
    platform: str
    source_id: str
    canonical_url: str
    title_hint: str = ""
    thumbnail_url: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class MediaMetadata:
    title: str = ""
    channel: str = ""
    duration_ms: int = 0
    thumbnail_url: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


class MediaProvider(Protocol):
    def fetch_metadata(self, ref: MediaSourceRef, *, proxy: str = "") -> MediaMetadata: ...
    def fetch_captions(self, ref: MediaSourceRef, lang: str, *, proxy: str = "") -> tuple[list[ParsedCue], list[TimedWord], str] | None: ...
    def download_audio(self, ref: MediaSourceRef, dest_dir: Path, job_id: str, *, proxy: str = "") -> tuple[Path, MediaMetadata]: ...
    def download_video(self, ref: MediaSourceRef, dest_dir: Path, job_id: str, *, max_height: int = 720, proxy: str = "") -> tuple[Path, MediaMetadata]: ...


_CLOUD_METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
    "metadata",
    "instance-data",
}
_CLOUD_METADATA_IPS = {"169.254.169.254", "100.100.100.200"}


def _is_link_local_or_metadata_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_link_local or ip.is_unspecified or str(ip) in _CLOUD_METADATA_IPS


def _parse_literal_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    # Also catch decimal / hex / octal IPv4 forms like 2852039166 or 0xa9fea9fe
    try:
        packed = socket.inet_aton(host)
        return ipaddress.IPv4Address(packed)
    except OSError:
        return None


def _public_address(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme not in {"https", "http"} or not host or parts.username is not None
                or "\\" in url or "%" in host or parts.port == 0
                or re.search(r"[\x00-\x20\x7f<>\"'`]", url)):
            raise ValueError
        norm_host = host.lower().rstrip(".")
        if norm_host in _CLOUD_METADATA_HOSTS:
            raise ValueError
        literal_ip = _parse_literal_ip(norm_host)
        if literal_ip is not None and _is_link_local_or_metadata_ip(literal_ip):
            raise ValueError
        if local_mode():
            return host
        addresses = socket.getaddrinfo(host, parts.port or 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise ValueError
        for result in addresses:
            ip = ipaddress.ip_address(result[4][0])
            if (not ip.is_global or ip.is_multicast or ip.is_reserved
                    or ip.is_loopback or _is_link_local_or_metadata_ip(ip)):
                raise ValueError
        return addresses[0][4][0]
    except (OSError, ValueError, UnicodeError) as exc:
        raise ValueError("请输入可访问的公开 HTTP 或 HTTPS 媒体链接") from exc


def validate_public_url(url: str) -> str:
    _public_address(url)
    return url


class PublicAdapter(requests.adapters.HTTPAdapter):
    """Validate each redirect and pin the checked address while preserving TLS SNI."""

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        address = _public_address(request.url)
        if local_mode():
            # Even in local mode, block DNS names that resolve to link-local / cloud metadata IPs.
            parts = urlsplit(request.url)
            if parts.hostname and _parse_literal_ip(parts.hostname) is None:
                try:
                    for result in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM):
                        ip = ipaddress.ip_address(result[4][0])
                        if _is_link_local_or_metadata_ip(ip):
                            raise ValueError("禁止访问云元数据或链路本地地址")
                except OSError:
                    pass
            return super().get_connection_with_tls_context(request, verify, proxies, cert)
        if requests.utils.select_proxy(request.url, proxies or {}):
            return super().get_connection_with_tls_context(request, verify, proxies, cert)
        parts = urlsplit(request.url)
        request.headers["Host"] = parts.netloc
        tls = {"server_hostname": parts.hostname, "assert_hostname": parts.hostname} if parts.scheme == "https" else {}
        return self.poolmanager.connection_from_host(address, parts.port, parts.scheme, pool_kwargs=tls)


def media_session(proxy: str = "") -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    for scheme in ("http", "https"):
        session.mount(scheme + "://", PublicAdapter())
        if proxy:
            session.proxies[scheme] = proxy
    return session


def output_stem(dest_dir: Path, job_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", job_id):
        raise ValueError("无效的下载任务编号")
    dest_dir.mkdir(parents=True, exist_ok=True)
    return dest_dir / job_id
