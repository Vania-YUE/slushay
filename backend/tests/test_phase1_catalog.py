import sqlite3
from unittest.mock import Mock

import pytest

from app.db import VIDEO_V3_COLUMNS, get_conn, init_db
from app.services import object_storage
from test_phase1 import login, multi


def test_upgrade_v2_preserves_progress_and_installs_triggers(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(path))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    init_db(path)
    with get_conn(path, system=True) as db:
        # Remove the additive v3 schema to exercise real ALTERs on populated v2 tables.
        for table in ("user_sentence_marks", "user_lesson_state", "catalog_topics", "refresh_tokens"):
            db.execute(f"DROP TABLE {table}")
        for table in ("phrases", "corpus_items"):
            for event in ("INSERT", "UPDATE"):
                db.execute(f"DROP TRIGGER IF EXISTS {table}_owner_{event}")
        for idx in ("idx_videos_visibility_lang", "idx_videos_platform_source"):
            db.execute(f"DROP INDEX IF EXISTS {idx}")
        for column, _ in VIDEO_V3_COLUMNS:
            db.execute(f"ALTER TABLE videos DROP COLUMN {column}")
        db.execute("INSERT INTO users(id,username,created_at) VALUES(2,'reader','now')")
        db.execute("""INSERT INTO videos(id,user_id,youtube_id,url,title,last_position_ms,created_at,updated_at)
                      VALUES(7,1,'clip','url','old',1234,'now','now')""")
        db.execute("PRAGMA user_version=2")
    init_db(path)
    init_db(path)
    backups = list((tmp_path / "backups").glob("*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as old:
        assert old.execute("PRAGMA user_version").fetchone() == (2,)
    with get_conn(path, system=True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert tuple(db.execute("""SELECT title,last_position_ms,source_platform,source_id,visibility
                                   FROM videos WHERE id=7""").fetchone()) == ("old", 1234, "youtube", "clip", "private")
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        insert = "INSERT INTO user_lesson_state(user_id,video_id,updated_at) VALUES(2,7,'now')"
        with pytest.raises(sqlite3.IntegrityError, match="Invalid owner"):
            db.execute(insert)
        db.execute("UPDATE videos SET visibility='catalog' WHERE id=7")
        db.execute(insert)
        for name in ("phrases", "corpus_items", "user_lesson_state", "user_sentence_marks"):
            assert db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger' AND tbl_name=? AND sql LIKE '%catalog%'",
                              (name,)).fetchone()[0] == 2


@pytest.fixture
def course(multi, monkeypatch):
    monkeypatch.delenv("SLUSHAY_S3_ENDPOINT", raising=False)
    admin, reader, other = [login(multi, name) for name in ("admin", "alice", "bob")]
    vid = multi.post("/api/videos/seed-sample", headers=admin).json()["id"]
    with get_conn(system=True) as db:
        db.execute("UPDATE main.videos SET url='' WHERE id=?", (vid,))
    return multi, admin, reader, other, vid


def test_catalog_http_and_private_state(course):
    c, admin, alice, bob, vid = course
    url = f"/api/videos/{vid}"
    lesson = f"/api/catalog/lessons/{vid}"
    topics = "/api/catalog/topics"
    sentence = c.get(url, headers=admin).json()["sentences"][0]
    sid = sentence["id"]
    row = f"/api/sentences/{sid}"
    for response in (c.get(url, headers=alice), c.delete(url, headers=alice),
                     c.get(url + "/media", headers=alice), c.patch(row, headers=alice, json={"note": "x"}),
                     c.patch(url, headers=alice, json={"title": "x"})):
        assert response.status_code == 404
    assert len(c.get(topics + "?language_code=all", headers=alice).json()) >= 18
    topic = {"language_code": "ru", "slug": "extra", "name": "访谈"}
    assert c.post(topics, headers=alice, json=topic).status_code == 403
    assert c.post(topics, headers=admin, json=topic).status_code == 201
    assert c.patch(topics + "/ru/extra", headers=admin, json={"name": "对话"}).is_success
    publish = {"topic_slug": "extra", "cefr_level": "A2", "sync": True}
    assert c.post(lesson + "/publish", headers=alice, json=publish).status_code == 403
    assert c.post(lesson + "/publish", headers=admin, json=publish).json()["visibility"] == "catalog"
    found = c.get(topics + "?language_code=ru", headers=alice).json()
    assert any(t["name"] == "对话" and t["lesson_count"] == 1 for t in found)
    lessons = "/api/catalog/lessons?language_code=ru&topic=extra&level=A2&q=莫斯科"
    item, = c.get(lessons, headers=alice).json()
    assert item["id"] == vid and item["sentence_count"] > 0 and not item["in_shelf"]
    assert c.get(lessons.replace("A2", "B1"), headers=alice).json() == []
    assert c.delete(url, headers=alice).status_code == 403
    for endpoint, update in ((url, {"title": "x"}), (url, {"duration_ms": 1}),
                             (row, {"text_ru": "x"}), (row, {"start_ms": 10})):
        assert c.patch(endpoint, headers=alice, json=update).status_code == 403
    assert c.post(lesson + "/shelf", headers=alice, json={"in_shelf": True}).json() == {
        "video_id": vid, "in_shelf": True}
    state = {"last_position_ms": 3210, "playback_rate": 1.25, "subtitle_offset_ms": 200,
             "lead_ms": 300, "lag_ms": 400}
    assert c.patch(url, headers=alice, json=state).is_success
    assert c.patch(row, headers=alice, json={"bookmarked": True, "note": "private"}).is_success
    detail = c.get(url, headers=alice).json()
    assert detail["video"]["read_only_content"] and detail["video"]["in_shelf"]
    assert all(detail["video"][k] == v for k, v in state.items())
    assert detail["sentences"][0]["note"] == "private" and detail["sentences"][0]["bookmarked"]
    item = {"item_type": "sentence", "text_ru": sentence["text_ru"], "sentence_id": sid, "video_id": vid}
    result = c.post("/api/corpus/items", headers=alice, json=item)
    assert result.is_success, result.text
    for viewer in (admin, bob):
        detail = c.get(url, headers=viewer).json()
        assert detail["video"]["last_position_ms"] == 0
        assert not detail["sentences"][0]["bookmarked"] and not detail["sentences"][0]["note"]
    assert not c.get(lessons, headers=bob).json()[0]["in_shelf"]
    assert c.post(lesson + "/shelf", headers=alice, json={"in_shelf": False}).json()["in_shelf"] is False
    assert c.post(lesson + "/unpublish", headers=alice, json={}).status_code == 403
    assert c.post(lesson + "/unpublish", headers=admin, json={}).is_success
    assert c.get(url, headers=alice).status_code == 404
    assert c.get(lessons, headers=alice).json() == []


def test_media_range_and_signed_redirect(course, tmp_path, monkeypatch):
    c, admin, alice, _, vid = course
    key = "catalog/clip.mp3"
    path = tmp_path / "clip.mp3"
    path.write_bytes(b"0123456789")
    object_storage.get_storage().put_file(key, path)
    with get_conn(system=True) as db:
        db.execute("UPDATE main.videos SET media_audio_key=? WHERE id=?", (key, vid))
    url = f"/api/videos/{vid}/media?mode=audio&resolve=redirect"
    assert c.get(url, headers=alice).status_code == 404
    assert c.post(f"/api/catalog/lessons/{vid}/publish", headers=admin,
                  json={"topic_slug": "news", "sync": True}).is_success
    assert c.get(url, headers=alice).content == b"0123456789"
    partial = c.get(url, headers={**alice, "Range": "bytes=2-5"})
    assert partial.status_code == 206 and partial.content == b"2345"
    assert partial.headers["content-range"] == "bytes 2-5/10"
    assert partial.headers["accept-ranges"] == "bytes" and partial.headers["content-length"] == "4"
    assert c.get(url, headers={**alice, "Range": "bytes=20-"}).status_code == 416
    signed = "https://cdn.example/clip?signature=test"
    store = Mock()
    store.presign_get.return_value = signed
    monkeypatch.setattr(object_storage, "get_storage", lambda: store)
    monkeypatch.setenv("SLUSHAY_S3_PRESIGN_TTL_SEC", "7200")
    assert c.get(url.replace("redirect", "json"), headers=alice).json() == {
        "source": "s3", "expires_in": 7200, "mode": "audio", "url": signed}
    redirect = c.get(url, headers=alice, follow_redirects=False)
    assert redirect.status_code == 302 and redirect.headers["location"] == signed
    store.presign_get.assert_called_with(key)


def test_media_scoped_token_auth_in_multi_mode(course, tmp_path):
    c, admin, alice, _, vid = course
    key = "catalog/stream_token.mp3"
    path = tmp_path / "stream_token.mp3"
    path.write_bytes(b"abcdefghij")
    object_storage.get_storage().put_file(key, path)
    with get_conn(system=True) as db:
        db.execute("UPDATE main.videos SET media_audio_key=? WHERE id=?", (key, vid))
    assert c.post(f"/api/catalog/lessons/{vid}/publish", headers=admin,
                  json={"topic_slug": "news", "sync": True}).is_success
    resolved = c.get(f"/api/videos/{vid}/media?mode=audio&resolve=json", headers=alice).json()
    assert resolved["source"] == "local"
    assert "&mt=" in resolved["url"] and resolved["expires_in"] > 0

    # Native <video>/<audio> request without Authorization header succeeds via ?mt=
    direct = c.get(resolved["url"])
    assert direct.status_code == 200 and direct.content == b"abcdefghij"

    # Range request with ?mt= succeeds
    part = c.get(resolved["url"], headers={"Range": "bytes=1-4"})
    assert part.status_code == 206 and part.content == b"bcde"

    # Scope mismatch (wrong mode or wrong video id) is rejected
    wrong_mode = resolved["url"].replace("mode=audio", "mode=video")
    assert c.get(wrong_mode).status_code == 401
    wrong_vid = resolved["url"].replace(f"/videos/{vid}/", f"/videos/{vid + 999}/")
    assert c.get(wrong_vid).status_code == 401

    # Media token cannot be reused as general Bearer token
    mt = resolved["url"].split("&mt=")[1]
    assert c.get("/api/videos", headers={"Authorization": f"Bearer {mt}"}).status_code == 401
