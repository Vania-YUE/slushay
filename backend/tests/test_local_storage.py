from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import (
    checkpoint_db,
    detect_alternate_local_dbs,
    ensure_daily_snapshot,
    export_backup,
    get_conn,
    get_db_instance_id,
    init_db,
    merge_local_db,
    resolve_db_path,
    restore_backup,
    snapshot_db,
    utc_now,
)
from app.main import app


def _insert_video(db_path: Path, yt_id: str, title: str, lang: str = "ru", channel: str = "Channel") -> tuple[int, int]:
    now = utc_now()
    with get_conn(db_path) as conn:
        vid = conn.execute(
            """INSERT INTO main.videos (youtube_id, url, title, channel, language_code, source_platform, source_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'youtube', ?, ?, ?)""",
            (yt_id, f"https://youtu.be/{yt_id}", title, channel, lang, yt_id, now, now),
        ).lastrowid
        sid = conn.execute(
            """INSERT INTO main.sentences (video_id, seq_index, start_ms, end_ms, text_ru,
               original_text_ru, original_start_ms, original_end_ms)
               VALUES (?, 0, 0, 1000, 'Привет', 'Привет', 0, 1000)""",
            (vid,),
        ).lastrowid
        return int(vid), int(sid)


def test_resolve_db_path_uses_canonical_user_data_and_respects_overrides(monkeypatch, tmp_path):
    fake_repo_db = tmp_path / "repo" / "data" / "slushay.db"
    fake_user_root = tmp_path / "appdata" / "Slushay"
    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", fake_repo_db)
    monkeypatch.delenv("SLUSHAY_DB_PATH", raising=False)
    monkeypatch.delenv("SLUSHAY_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("SLUSHAY_IN_DOCKER", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr("app.db.get_user_data_root", lambda: fake_user_root)

    # 1. Desktop OS always resolves to canonical shared user data DB (prevents split-brain across folders)
    path, mode = resolve_db_path()
    assert path == fake_user_root / "data" / "slushay.db"
    assert mode == "user_data"

    # 2. Even if a legacy repo-local DB exists, canonical path remains user_data (adopted on init_db)
    fake_repo_db.parent.mkdir(parents=True, exist_ok=True)
    fake_repo_db.write_bytes(b"")
    path, mode = resolve_db_path()
    assert path == fake_user_root / "data" / "slushay.db"
    assert mode == "user_data"

    # 3. Docker stays repo_local
    monkeypatch.setenv("SLUSHAY_IN_DOCKER", "1")
    path, mode = resolve_db_path()
    assert path == fake_repo_db
    assert mode == "repo_local"
    monkeypatch.delenv("SLUSHAY_IN_DOCKER", raising=False)

    # 4. Explicit SLUSHAY_DB_PATH always wins
    explicit = tmp_path / "custom" / "my.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(explicit))
    path, mode = resolve_db_path()
    assert path == explicit
    assert mode == "env"


def test_auto_adopt_legacy_repo_db_on_first_canonical_init(monkeypatch, tmp_path):
    legacy_db = tmp_path / "repo" / "data" / "slushay.db"
    user_root = tmp_path / "appdata" / "Slushay"
    init_db(legacy_db)
    _insert_video(legacy_db, "legacy12345", "Legacy Saved Video")

    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", legacy_db)
    monkeypatch.setattr("app.db.get_user_data_root", lambda: user_root)
    monkeypatch.delenv("SLUSHAY_DB_PATH", raising=False)
    monkeypatch.delenv("SLUSHAY_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("SLUSHAY_IN_DOCKER", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    # First init_db() with canonical user_data DB automatically adopts legacy repo DB
    init_db()
    canonical = user_root / "data" / "slushay.db"
    assert canonical.is_file()
    with get_conn(canonical) as conn:
        titles = [r["title"] for r in conn.execute("SELECT title FROM videos").fetchall()]
    assert titles == ["Legacy Saved Video"]
    # Original legacy file remains untouched as backup
    assert legacy_db.is_file()


def test_detect_and_merge_alternate_local_db(monkeypatch, tmp_path):
    legacy_db = tmp_path / "repo" / "data" / "slushay.db"
    user_root = tmp_path / "appdata" / "Slushay"
    canonical = user_root / "data" / "slushay.db"
    init_db(legacy_db)
    init_db(canonical)

    # Both DBs have Video A; legacy also has Video B + corpus; canonical also has Video C
    _insert_video(legacy_db, "shared11111", "Shared Video")
    b_vid, b_sid = _insert_video(legacy_db, "legacy22222", "Only In Legacy")
    now = utc_now()
    with get_conn(legacy_db) as conn:
        conn.execute(
            """INSERT INTO main.corpus_items (item_type, text_ru, normalized, sentence_id, video_id, created_at, updated_at)
               VALUES ('word', 'привет', 'привет', ?, ?, ?, ?)""",
            (b_sid, b_vid, now, now),
        )
    _insert_video(canonical, "shared11111", "Shared Video")
    _insert_video(canonical, "canon333333", "Only In Canonical")

    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", legacy_db)
    monkeypatch.setattr("app.db.get_user_data_root", lambda: user_root)
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(canonical))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")

    alts = detect_alternate_local_dbs(canonical)
    assert len(alts) == 1
    assert alts[0]["missing_video_count"] == 1
    assert Path(alts[0]["path"]) == legacy_db.resolve()

    with TestClient(app) as client:
        # Reject arbitrary non-allowlisted paths
        bad = client.post("/api/backup/merge-local", json={"source_path": str(tmp_path / "evil.db")})
        assert bad.status_code == 400

        # Merge detected alternate DB safely via API
        res = client.post("/api/backup/merge-local", json={"source_path": alts[0]["path"]})
        assert res.status_code == 200
        body = res.json()
        assert body["imported_videos"] == 1
        assert body["skipped_videos"] == 1
        assert body["imported_corpus"] == 1
        assert Path(body["backup_path"]).is_file()

        # Verify all 3 videos and the corpus item exist without loss or duplicates
        vids = client.get("/api/videos").json()
        assert sorted(v["title"] for v in vids) == ["Only In Canonical", "Only In Legacy", "Shared Video"]
        # After merge, missing_video_count drops to 0
        after = client.get("/api/backup/storage").json()
        assert after["alternate_dbs"][0]["missing_video_count"] == 0


def test_wal_enforced_daily_snapshot_and_pruning(tmp_path):
    db_file = tmp_path / "local.db"
    init_db(db_file)
    _insert_video(db_file, "snap1234567", "Snapshot Lesson")

    conn = sqlite3.connect(str(db_file))
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()

    init_db(db_file)
    conn = sqlite3.connect(str(db_file))
    assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    conn.close()

    assert checkpoint_db(db_file) is True
    # Seed 6 older auto snapshots to verify rolling pruning
    bdir = tmp_path / "backups"
    bdir.mkdir(exist_ok=True)
    for d in ("20260101", "20260102", "20260103", "20260104", "20260105", "20260106"):
        (bdir / f"auto-{d}.db").write_bytes(b"old")

    snap = ensure_daily_snapshot(db_file, keep_days=5)
    assert snap is not None and snap.is_file()
    # Second call same day is a no-op
    assert ensure_daily_snapshot(db_file, keep_days=5) is None
    assert len(list(bdir.glob("auto-*.db"))) == 5


def test_backup_preserves_lesson_state_and_takes_pre_restore_snapshot(tmp_path):
    src_db = tmp_path / "src.db"
    dst_db = tmp_path / "dst.db"
    init_db(src_db)
    init_db(dst_db)

    now = utc_now()
    vid, sid = _insert_video(src_db, "abc12345678", "Saved Lesson")
    with get_conn(src_db) as conn:
        conn.execute(
            """INSERT INTO main.user_lesson_state (video_id, last_position_ms, in_shelf, updated_at)
               VALUES (?, 4200, 1, ?)""",
            (vid, now),
        )
        conn.execute(
            """INSERT INTO main.user_sentence_marks (video_id, sentence_id, bookmarked, note, updated_at)
               VALUES (?, ?, 1, 'keep note', ?)""",
            (vid, sid, now),
        )

    backup = export_backup(src_db)
    assert len(backup["tables"]["user_lesson_state"]) == 1
    assert len(backup["tables"]["user_sentence_marks"]) == 1

    _insert_video(dst_db, "old99999999", "Old Lesson")
    backup["tables"]["user_lesson_state"].append(
        {
            "video_id": 88888,
            "last_position_ms": 100,
            "playback_rate": 1.0,
            "subtitle_offset_ms": 0,
            "lead_ms": 0,
            "lag_ms": 0,
            "in_shelf": 1,
            "last_opened_at": "",
            "updated_at": now,
        }
    )

    counts = restore_backup(backup, dst_db)
    assert counts["videos"] == 1
    assert counts["user_lesson_state"] == 1
    assert counts["user_sentence_marks"] == 1
    assert len(list((tmp_path / "backups").glob("dst-pre-restore-*.db"))) == 1

    with get_conn(dst_db) as conn:
        uls = conn.execute("SELECT last_position_ms, in_shelf FROM user_lesson_state").fetchone()
        assert uls["last_position_ms"] == 4200 and uls["in_shelf"] == 1
        mark = conn.execute("SELECT bookmarked, note FROM user_sentence_marks").fetchone()
        assert mark["bookmarked"] == 1 and mark["note"] == "keep note"


def test_local_media_upload_persists_streams_and_cleans_up(monkeypatch, tmp_path):
    db_file = tmp_path / "media_persist.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    init_db(db_file)
    vid, _ = _insert_video(db_file, "loc12345678", "Local Media Lesson")

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["instance_id"] == get_db_instance_id(db_file)

        payload = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"A" * 1024
        up = client.post(
            f"/api/videos/{vid}/local-media",
            files={"file": ("clip.mp4", payload, "video/mp4")},
        )
        assert up.status_code == 200
        up_body = up.json()
        assert up_body["saved"] is True
        assert up_body["media_video_key"] == f"local/{vid}/video.mp4"
        saved_file = tmp_path / "local_s3" / "local" / str(vid) / "video.mp4"
        assert saved_file.is_file()

        # Re-fetching lesson returns persisted key and media endpoint streams it with Range support
        lesson = client.get(f"/api/videos/{vid}").json()["video"]
        assert lesson["media_video_key"] == f"local/{vid}/video.mp4"
        stream = client.get(f"/api/videos/{vid}/media?mode=video", headers={"Range": "bytes=0-15"})
        assert stream.status_code == 206
        assert stream.content == payload[:16]

        # Clear local media removes disk file and resets key
        cleared = client.delete(f"/api/videos/{vid}/local-media")
        assert cleared.status_code == 200
        assert cleared.json()["media_video_key"] == ""
        assert not saved_file.exists()

        # Re-upload then delete video -> disk file is also cleaned up
        assert client.post(
            f"/api/videos/{vid}/local-media",
            files={"file": ("clip.mp4", payload, "video/mp4")},
        ).status_code == 200
        assert saved_file.is_file()
        assert client.delete(f"/api/videos/{vid}").status_code == 200
        assert not saved_file.exists()
