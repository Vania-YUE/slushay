from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db
from app.main import app
from app.routers import catalog, videos
from app.services.media_sources import registry
from app.services.media_sources.base import MediaMetadata, MediaUnavailableError


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "export_downgrade.db"))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    monkeypatch.setenv("SLUSHAY_DISABLE_ASR", "1")
    init_db()


def _seed_video_with_sentences(
    *,
    title: str,
    language_code: str = "ru",
    sentences: list[tuple[int, int, str, str, str]] | None = None,
) -> int:
    with get_conn() as conn:
        yt_id = f"vid_{abs(hash((title, language_code))) % 10_000_000}"
        cur = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, source_platform, source_id, title, language_code,
                created_at, updated_at
            ) VALUES (?, ?, 'youtube', ?, ?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')
            """,
            (yt_id, f"https://www.youtube.com/watch?v={yt_id}", "src_demo", title, language_code),
        )
        video_id = int(cur.lastrowid)
        for idx, (start_ms, end_ms, text_ru, text_zh, text_en) in enumerate(sentences or []):
            conn.execute(
                """
                INSERT INTO main.sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru, text_zh, text_en,
                    timing_source, raw_cue_ids_json, is_edited,
                    original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'caption', '[]', 0, ?, ?, ?)
                """,
                (
                    video_id,
                    idx,
                    start_ms,
                    end_ms,
                    text_ru,
                    text_zh,
                    text_en,
                    text_ru,
                    start_ms,
                    end_ms,
                ),
            )
    return video_id


def test_export_captions_srt_modes_and_timestamp_clamping():
    vid = _seed_video_with_sentences(
        title="Russian Basics",
        language_code="ru",
        sentences=[
            (-50, -50, "Привет, мир!", "你好，世界！", "Hello, world!"),
            (1250, 3500, "Как дела?", "", ""),
        ],
    )

    with TestClient(app) as client:
        res_bi = client.get(f"/api/videos/{vid}/captions/export?format=SRT&mode=Bilingual")
        assert res_bi.status_code == 200
        assert res_bi.headers["content-type"].startswith("application/x-subrip")
        assert "charset=utf-8" in res_bi.headers["content-type"].lower()
        assert res_bi.text == (
            "1\n"
            "00:00:00,000 --> 00:00:00,001\n"
            "Привет, мир!\n"
            "你好，世界！\n"
            "Hello, world!\n\n"
            "2\n"
            "00:00:01,250 --> 00:00:03,500\n"
            "Как дела?\n"
        )

        res_src = client.get(f"/api/videos/{vid}/captions/export?format=srt&mode=source")
        assert res_src.status_code == 200
        assert "你好，世界！" not in res_src.text
        assert "Hello, world!" not in res_src.text
        assert "Привет, мир!" in res_src.text
        assert "Как дела?" in res_src.text

        res_zh = client.get(f"/api/videos/{vid}/captions/export?format=srt&mode=zh")
        assert res_zh.status_code == 200
        assert "你好，世界！" in res_zh.text
        assert "Привет, мир!" not in res_zh.text
        # Fallback to source when zh is empty
        assert "Как дела?" in res_zh.text

        res_en = client.get(f"/api/videos/{vid}/captions/export?format=srt&mode=en")
        assert res_en.status_code == 200
        assert "Hello, world!" in res_en.text
        assert "Привет, мир!" not in res_en.text
        # Fallback to source when en is empty
        assert "Как дела?" in res_en.text


def test_export_captions_english_course_avoids_duplicate_en():
    vid = _seed_video_with_sentences(
        title="English Podcast",
        language_code="en",
        sentences=[
            (0, 2000, "Good morning everyone.", "大家早上好。", "Duplicate English"),
        ],
    )

    with TestClient(app) as client:
        res_en = client.get(f"/api/videos/{vid}/captions/export?format=srt&mode=en")
        assert res_en.status_code == 200
        assert "Good morning everyone." in res_en.text
        assert "Duplicate English" not in res_en.text

        res_bi = client.get(f"/api/videos/{vid}/captions/export?format=srt&mode=bilingual")
        assert res_bi.status_code == 200
        assert "Good morning everyone.\n大家早上好。" in res_bi.text
        assert "Duplicate English" not in res_bi.text


def test_export_captions_vtt_txt_and_unicode_content_disposition():
    raw_title = 'Привет / 西语: "Русский" урок?*<>| ' + ("а" * 80)
    vid = _seed_video_with_sentences(
        title=raw_title,
        language_code="ru",
        sentences=[
            (1250, 3500, "Первая фраза", "第一句", "First phrase"),
            (65000, 68000, "Вторая фраза", "第二句", ""),
        ],
    )

    with TestClient(app) as client:
        res_vtt = client.get(f"/api/videos/{vid}/captions/export?format=vtt&mode=bilingual")
        assert res_vtt.status_code == 200
        assert res_vtt.headers["content-type"].startswith("text/vtt")
        assert res_vtt.text.startswith("WEBVTT\n\n")
        assert "00:00:01.250 --> 00:00:03.500\nПервая фраза\n第一句\nFirst phrase" in res_vtt.text
        assert "00:01:05.000 --> 00:01:08.000\nВторая фраза\n第二句" in res_vtt.text

        cd = res_vtt.headers["content-disposition"]
        assert 'filename="slushay-captions.vtt"' in cd
        assert "filename*=UTF-8''" in cd
        encoded_part = cd.split("filename*=UTF-8''", 1)[1]
        assert encoded_part.endswith("-bilingual.vtt")
        decoded_stem = unquote(encoded_part[: -len("-bilingual.vtt")])
        assert len(decoded_stem) <= 60
        for bad_ch in '\\/:*?"<>|\r\n':
            assert bad_ch not in decoded_stem
        assert "Привет" in decoded_stem and "西语" in decoded_stem

        res_txt = client.get(f"/api/videos/{vid}/captions/export?format=txt&mode=bilingual")
        assert res_txt.status_code == 200
        assert res_txt.headers["content-type"].startswith("text/plain")
        assert res_txt.text.startswith(f"# {raw_title}\n\n")
        assert "[00:01] Первая фраза\n  第一句\n  First phrase\n\n[01:05] Вторая фраза\n  第二句\n" in res_txt.text


def test_export_captions_validation_and_error_cases():
    empty_vid = _seed_video_with_sentences(title="Empty Course", sentences=[])
    sparse_vid = _seed_video_with_sentences(
        title="Sparse Course",
        sentences=[
            (0, 1000, "   ", "", ""),
            (1000, 2000, "Реальная строка", "真实句子", ""),
        ],
    )

    with TestClient(app) as client:
        r_bad_fmt = client.get(f"/api/videos/{sparse_vid}/captions/export?format=pdf")
        assert r_bad_fmt.status_code == 400
        assert "不支持的导出格式" in r_bad_fmt.json()["detail"]

        r_bad_mode = client.get(f"/api/videos/{sparse_vid}/captions/export?format=srt&mode=fr")
        assert r_bad_mode.status_code == 400
        assert "不支持的导出模式" in r_bad_mode.json()["detail"]

        r_empty = client.get(f"/api/videos/{empty_vid}/captions/export?format=srt")
        assert r_empty.status_code == 400
        assert "暂无可导出的字幕" in r_empty.json()["detail"]

        r_404 = client.get("/api/videos/999999/captions/export?format=srt")
        assert r_404.status_code == 404
        assert "课程不存在" in r_404.json()["detail"]

        # Blank sentence is skipped without breaking sequential SRT numbering
        r_sparse = client.get(f"/api/videos/{sparse_vid}/captions/export?format=srt&mode=source")
        assert r_sparse.status_code == 200
        assert r_sparse.text.startswith("1\n00:00:01,000 --> 00:00:02,000\nРеальная строка\n")


def test_friendly_downgrade_reason_sanitizes_ytdlp_and_preserves_ffmpeg():
    assert catalog._friendly_downgrade_reason("") == "当前课程暂无可用视频画面流，已自动切换为省流音频模式"
    assert catalog._friendly_downgrade_reason("   ") == "当前课程暂无可用视频画面流，已自动切换为省流音频模式"

    raw_ytdlp = (
        "无法读取该视频信息（ERROR: [youtube] k2qgadSvNyU: "
        "Requested format is not available. Use --list-formats for a list of available formats）"
    )
    sanitized = catalog._friendly_downgrade_reason(raw_ytdlp)
    assert sanitized == "当前视频画面流暂不可用，已自动切换为省流音频模式"
    assert "ERROR:" not in sanitized
    assert "--list-formats" not in sanitized
    assert "Requested format" not in sanitized

    tb_err = "yt-dlp Traceback (most recent call last): RuntimeError: boom"
    assert catalog._friendly_downgrade_reason(tb_err) == "当前视频画面流暂不可用，已自动切换为省流音频模式"

    ffmpeg_msg = "当前环境未安装 ffmpeg，无法合并视频流，已切换为音频模式"
    assert catalog._friendly_downgrade_reason(ffmpeg_msg) == ffmpeg_msg

    ffmpeg_cli_msg = "ERROR: ffmpeg is required to merge streams"
    assert catalog._friendly_downgrade_reason(ffmpeg_cli_msg) == ffmpeg_cli_msg

    clean_msg = "该课程仅提供音频流，已自动切换音频"
    assert catalog._friendly_downgrade_reason(clean_msg) == clean_msg


def test_media_api_downgrade_sanitizes_raw_ytdlp_and_preserves_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(videos, "enqueue", lambda *a, **k: None)

    def make_provider(video_error_msg: str):
        provider = Mock()

        def fake_video(*args, **kwargs):
            raise MediaUnavailableError(video_error_msg)

        def fake_audio(ref_, dest_dir, job_id, *, proxy=""):
            p = Path(dest_dir) / f"{job_id}.m4a"
            p.write_bytes(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 2048)
            return p, MediaMetadata("Demo Video", "Channel", 10_000, "")

        provider.download_video.side_effect = fake_video
        provider.download_audio.side_effect = fake_audio
        return provider

    ytdlp_provider = make_provider(
        "无法读取该视频信息（ERROR: [youtube] k2qgadSvNyU: "
        "Requested format is not available. Use --list-formats for a list of available formats）"
    )
    monkeypatch.setattr(registry, "get_provider", lambda platform: ytdlp_provider)

    with TestClient(app) as client:
        vid1 = client.post(
            "/api/videos",
            json={"url": "https://www.youtube.com/watch?v=k2qgadSvNyU", "language_code": "ru"},
        ).json()["id"]
        res1 = client.get(f"/api/videos/{vid1}/media?mode=video&resolve=json")
        assert res1.status_code == 200, res1.text
        data1 = res1.json()
        assert data1["mode"] == "audio"
        assert data1["downgraded_from"] == "video"
        reason1 = data1.get("downgrade_reason", "")
        assert "ERROR:" not in reason1
        assert "--list-formats" not in reason1
        assert "Requested format" not in reason1
        assert "省流音频模式" in reason1

        ffmpeg_provider = make_provider("未检测到 ffmpeg，无法合并视频流，已切换为音频")
        monkeypatch.setattr(registry, "get_provider", lambda platform: ffmpeg_provider)
        vid2 = client.post(
            "/api/videos",
            json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "language_code": "ru"},
        ).json()["id"]
        res2 = client.get(f"/api/videos/{vid2}/media?mode=video&resolve=json")
        assert res2.status_code == 200, res2.text
        data2 = res2.json()
        assert data2["mode"] == "audio"
        assert data2["downgraded_from"] == "video"
        assert "ffmpeg" in data2.get("downgrade_reason", "")


@pytest.mark.parametrize("fmt", ["srt", "vtt", "txt"])
def test_youtube_bilingual_export_skips_standalone_speaker_markers(fmt):
    vid = _seed_video_with_sentences(title="Dialog", sentences=[
        (0, 700, "Да.", "是。", "Yes."),
        (700, 900, " >> ", "", ""),
        (900, 1900, ">> Нет.", "不。", "No."),
        (2000, 2300, "Ah.", "", ""),
    ])
    client = TestClient(app)
    url = f"/api/videos/{vid}/captions/export?format={fmt}"
    study = client.get(url + "&mode=bilingual").text
    original = client.get(url + "&mode=source").text
    assert study.count(">>") == 1 and ">> Нет." in study and "不。" in study
    assert original.count(">>") == 2 and "Ah." in original and "Ah." not in study
    if fmt != "txt":
        assert study.count(" --> ") == 2


@pytest.mark.parametrize("suffix,position", [
    ("?t=35", 35000), ("?t=1m05s", 65000), ("#t=1h2m3s", 3723000),
    ("?start=45", 45000), ("?t=-3", 0), ("?t=999999", 0), ("?t=oops", 0),
])
def test_youtube_start_only_on_first_import(monkeypatch, suffix, position):
    monkeypatch.setattr(videos, "enqueue", lambda *a, **kw: None)
    client = TestClient(app)
    def create(url):
        res = client.post("/api/videos", json={"url": url, "title": "Video", "channel": "Channel",
                                               "duration_ms": 4000000, "language_code": "es"})
        assert res.status_code == 200
        return res.json()

    first = create("https://youtu.be/abcdefghijk" + suffix)
    assert first["last_position_ms"] == position
    assert first["url"] == "https://www.youtube.com/watch?v=abcdefghijk"
    with get_conn() as conn:
        conn.execute("UPDATE main.videos SET last_position_ms=12345 WHERE id=?", (first["id"],))
    again = create(first["url"] + "&t=50")
    assert again["id"] == first["id"] and again["last_position_ms"] == 12345
