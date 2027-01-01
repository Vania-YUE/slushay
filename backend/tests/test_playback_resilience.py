from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.db import get_conn, init_db
from app.main import app
from app.routers import catalog
from app.services.media_sources.base import MediaMetadata, MediaSourceRef
from app.services.media_sources.bilibili_provider import BilibiliProvider


def test_bilibili_download_video_uses_wbi_progressive_mp4_without_ffmpeg(tmp_path: Path, monkeypatch):
    provider = BilibiliProvider()
    calls: list[tuple[str, dict]] = []

    monkeypatch.setattr(
        provider,
        "_view",
        lambda ref, proxy: (
            {
                "aid": 12345,
                "title": "B站测试视频",
                "desc": "demo",
                "pic": "https://i0.hdslb.com/demo.jpg",
                "duration": 95,
                "owner": {"name": "UP主"},
            },
            {"cid": 67890, "duration": 95},
        ),
    )

    def fake_json(url, params, proxy):
        calls.append((url, dict(params)))
        assert params.get("fnval") == 1
        assert params.get("try_look") == 1
        return {
            "code": 0,
            "data": {
                "durl": [
                    {
                        "url": "https://upos-sz-mirrorcos.bilivideo.com/demo.mp4",
                        "backup_url": ["https://upos-sz-mirrorali.bilivideo.com/demo.mp4"],
                    }
                ]
            },
        }

    def fake_download(urls, dest: Path, referer: str, proxy: str, *, require_mp4: bool = False):
        assert "bilibili.com/video/BV1test000001" in referer
        assert require_mp4 is True
        dest.write_bytes(b"\x00\x00\x00\x20ftypmp42" + b"0" * 2048)
        return dest

    monkeypatch.setattr(provider, "_json", fake_json)
    monkeypatch.setattr(provider, "_download_stream_with_range", fake_download)

    ref = MediaSourceRef("bilibili", "BV1test000001", "https://www.bilibili.com/video/BV1test000001")
    out_path, meta = provider.download_video(ref, tmp_path, "job1")
    assert out_path.is_file() and out_path.suffix == ".mp4"
    assert meta.title == "B站测试视频"
    assert meta.duration_ms == 95000
    assert calls and calls[0][1]["qn"] == 64


def test_video_media_supports_youtube_fallback_and_video_to_audio_graceful_downgrade(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "data" / "slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    init_db(db_path)

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, thumbnail_url,
                language_code, source_platform, source_id, source_meta_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
            """,
            (
                "dQw4w9WgXcQ",
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "Embed Blocked Demo",
                "Demo Channel",
                120000,
                "",
                "en",
                "youtube",
                "dQw4w9WgXcQ",
                "{}",
            ),
        )
        vid_id = int(cur.lastrowid)

    seen_proxies: list[str] = []

    class _FakeYouTubeProvider:
        def download_video(self, ref, dest_dir: Path, job_id: str, *, max_height=720, proxy=""):
            seen_proxies.append(proxy)
            raise RuntimeError("no progressive video available")

        def download_audio(self, ref, dest_dir: Path, job_id: str, *, proxy=""):
            seen_proxies.append(proxy)
            out = dest_dir / f"{job_id}.m4a"
            out.write_bytes(b"FAKE-M4A-AUDIO-STREAM" * 128)
            return out, MediaMetadata("Embed Blocked Demo", "Demo Channel", 120000)

    monkeypatch.setattr("app.services.youtube.get_effective_youtube_proxy", lambda: "http://127.0.0.1:7897")
    monkeypatch.setattr("app.services.media_sources.registry.get_provider", lambda platform: _FakeYouTubeProvider())
    assert "youtube" in catalog._DOWNLOADABLE_PLATFORMS

    client = TestClient(app)
    res = client.get(f"/api/videos/{vid_id}/media?mode=video&resolve=json")
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "audio"
    assert body["source"] == "local"
    assert "/api/videos/" in body["url"]
    assert seen_proxies == ["http://127.0.0.1:7897", "http://127.0.0.1:7897"]

    # Range streaming must return 206 Partial Content
    stream_res = client.get(body["url"], headers={"Range": "bytes=0-31"})
    assert stream_res.status_code == 206
    assert len(stream_res.content) == 32


def test_detect_os_proxy_normalizes_windows_socks_and_https(monkeypatch):
    from app.services import youtube

    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setattr("urllib.request.getproxies", lambda: {"socks": "http://127.0.0.1:10808"})
    assert youtube._detect_os_proxy() == "socks5://127.0.0.1:10808"

    monkeypatch.setattr("urllib.request.getproxies", lambda: {"https": "http://127.0.0.1:7897"})
    assert youtube._detect_os_proxy() == "http://127.0.0.1:7897"


def test_bilibili_create_resolves_metadata_and_media_backfills_placeholder(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "slushay_bili_meta.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    init_db()

    monkeypatch.setattr(
        BilibiliProvider,
        "fetch_metadata",
        lambda self, ref, proxy="": MediaMetadata(
            title="俄语新年演讲原声精听",
            channel="RussianClub",
            duration_ms=302000,
            thumbnail_url="https://i0.hdslb.com/cover.jpg",
        ),
    )

    client = TestClient(app)
    meta_res = client.get("/api/videos/resolve-meta", params={"url": "https://www.bilibili.com/video/BV1xx411c7mD"})
    assert meta_res.status_code == 200
    assert meta_res.json()["title"] == "俄语新年演讲原声精听"
    assert meta_res.json()["channel"] == "RussianClub"

    # Also test placeholder backfill when downloading cached video
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, thumbnail_url,
                language_code, source_platform, source_id, source_meta_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
            """,
            (
                "BV192iuBzEfj",
                "https://www.bilibili.com/video/BV192iuBzEfj",
                "Bilibili 学习单元 (BV192iuBzEfj)",
                "",
                0,
                "",
                "ru",
                "bilibili",
                "BV192iuBzEfj",
                "{}",
            ),
        )
        vid_id = int(cur.lastrowid)

    class _FakeBiliProvider:
        def download_video(self, ref, dest_dir: Path, job_id: str, *, max_height=720, proxy=""):
            out = dest_dir / f"{job_id}.mp4"
            out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 512)
            return out, MediaMetadata("真实B站俄语标题", "测试UP主", 301000, "https://i0.hdslb.com/real.jpg")

    monkeypatch.setattr("app.services.media_sources.registry.get_provider", lambda platform: _FakeBiliProvider())
    res = client.get(f"/api/videos/{vid_id}/media?mode=video&resolve=json")
    assert res.status_code == 200
    assert res.json()["mode"] == "video"

    with get_conn() as conn:
        row = conn.execute("SELECT title, channel, duration_ms, thumbnail_url FROM videos WHERE id = ?", (vid_id,)).fetchone()
    assert row["title"] == "真实B站俄语标题"
    assert row["channel"] == "测试UP主"
    assert row["duration_ms"] == 301000
    assert row["thumbnail_url"] == "https://i0.hdslb.com/real.jpg"


def test_video_media_surfaces_youtube_bot_check_502_and_skips_redundant_audio_retry(tmp_path: Path, monkeypatch):
    from app.services import asr
    from app.services.media_sources.base import MediaUnavailableError

    db_path = tmp_path / "data" / "slushay_bot.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    init_db(db_path)

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, thumbnail_url,
                language_code, source_platform, source_id, source_meta_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
            """,
            (
                "abcDEF12345",
                "https://www.youtube.com/watch?v=abcDEF12345",
                "Proxy Bot Check Video",
                "Demo",
                600000,
                "",
                "ru",
                "youtube",
                "abcDEF12345",
                "{}",
            ),
        )
        vid_id = int(cur.lastrowid)

    calls: list[str] = []

    class _BotBlockedYouTubeProvider:
        def download_video(self, ref, dest_dir: Path, job_id: str, *, max_height=720, proxy=""):
            calls.append("video")
            raise MediaUnavailableError(
                asr.classify_ytdlp_error("Sign in to confirm you're not a bot", context="playback")
            )

        def download_audio(self, ref, dest_dir: Path, job_id: str, *, proxy=""):
            calls.append("audio")
            raise AssertionError("Should not retry audio after fatal bot-check failure")

    monkeypatch.setattr("app.services.media_sources.registry.get_provider", lambda platform: _BotBlockedYouTubeProvider())

    client = TestClient(app)
    res = client.get(f"/api/videos/{vid_id}/media?mode=video&resolve=json")
    assert res.status_code == 502
    detail = res.json()["detail"]
    assert "人机验证" in detail
    assert "代理 IP" not in detail
    assert "重试 YouTube 嵌入" in detail
    assert calls == ["video"]


def test_get_youtube_cookies_file_respects_existing_env_path(tmp_path: Path, monkeypatch):
    from app.services import asr

    missing = tmp_path / "missing_cookies.txt"
    monkeypatch.setenv("SLUSHAY_YOUTUBE_COOKIES", str(missing))
    assert asr.get_youtube_cookies_file() == ""

    existing = tmp_path / "youtube_cookies.txt"
    existing.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    monkeypatch.setenv("SLUSHAY_YOUTUBE_COOKIES", str(existing))
    assert asr.get_youtube_cookies_file() == str(existing)
