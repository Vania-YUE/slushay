import io
import json
import sqlite3
import wave
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.db import ADMIN_ID, get_conn, init_db
from app.main import app
from app.services import billing, youtube
from app.tenancy import as_user, run_owned

PASSWORD = "only-for-temp-tests"
SECRET = "x" * 40


@pytest.fixture
def multi(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "multi")
    monkeypatch.setenv("SLUSHAY_JWT_SECRET", SECRET)
    monkeypatch.setenv("SLUSHAY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setenv("SLUSHAY_INVITE_CODE", "test-invite")
    monkeypatch.setenv("SLUSHAY_REGISTRATION", "invite")
    for service in ("AI", "ASR"):
        monkeypatch.setenv(f"SLUSHAY_{service}_API_KEY", "site")
        monkeypatch.setenv(f"SLUSHAY_{service}_BASE_URL", "https://site.invalid/v1")
    with TestClient(app) as client:
        yield client


def login(client, username):
    body = {"username": username, "password": PASSWORD}
    if username != "admin":
        r = client.post("/api/auth/register", json={**body, "invite_code": "test-invite"})
        assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json=body)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_migration(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE videos(id INTEGER PRIMARY KEY AUTOINCREMENT, youtube_id TEXT, url TEXT,
            title TEXT, created_at TEXT, updated_at TEXT, last_position_ms INTEGER);
        INSERT INTO videos VALUES(17,'test','url','old','a','b',4567);
        CREATE TABLE app_settings(key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
        INSERT INTO app_settings VALUES('youtube_proxy_config','{"youtube_proxy":"sensitive"}');
        CREATE TABLE lemmas(id INTEGER PRIMARY KEY,lemma TEXT,normalized TEXT,pos TEXT,
           created_at TEXT,updated_at TEXT,notes TEXT,UNIQUE(lemma,pos));
        INSERT INTO lemmas VALUES(35,'test','test','n','a','b','original');
    """)
    conn.close()
    init_db(path)
    init_db(path)
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1
    with get_conn(path) as db:
        assert tuple(db.execute("SELECT user_id,id,last_position_ms FROM videos").fetchone()) == (1, 17, 4567)
        assert tuple(db.execute("SELECT user_id,id,notes FROM lemmas").fetchone()) == (1, 35, "original")
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("SELECT user_id FROM app_settings").fetchone()[0] == ADMIN_ID


def test_rollback_if_unknown_legacy_column(tmp_path):
    path = tmp_path / "broken.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE videos(unexpected TEXT)")
        db.execute("INSERT INTO videos VALUES ('keep')")
    with pytest.raises(RuntimeError):
        init_db(path)
    assert db.execute("SELECT * FROM videos").fetchall() == [("keep",)]
    assert db.execute("PRAGMA user_version").fetchone()[0] == 0
    db.close()


def test_auth(multi, monkeypatch):
    c = multi
    body = {"username": "alice", "password": PASSWORD}
    assert c.get("/api/health").status_code == 200
    for url in ("videos", "auth/me", "backup/export", "languages", "providers", "quota/me", "system/asr-status"):
        assert c.get("/api/" + url).status_code == 401
    assert c.post("/api/auth/register", json=body).status_code == 403
    a = login(c, "alice")
    assert c.get("/api/auth/me", headers=a).json()["role"] == "user"
    assert c.post("/api/auth/register", json={**body, "invite_code": "test-invite"}).status_code == 409
    assert c.post("/api/auth/login", json={**body, "password": PASSWORD + "x"}).status_code == 401
    assert c.get("/api/system/youtube-settings", headers=a).status_code == 403
    assert c.get("/api/system/youtube-settings", headers=login(c, "admin")).status_code == 200
    expired = jwt.encode({"sub": "1", "exp": 1, "iat": 0, "iss": "slushay"}, SECRET, algorithm="HS256")
    for token in ("invalid", expired):
        assert c.get("/api/videos", headers={"Authorization": "Bearer " + token}).status_code == 401
    monkeypatch.setenv("SLUSHAY_REGISTRATION", "closed")
    assert c.post("/api/auth/register", json=body).status_code == 403
    monkeypatch.setenv("SLUSHAY_REGISTRATION", "open")
    assert c.post("/api/auth/register", json={**body, "username": "bob"}).status_code == 201
    with get_conn(system=True) as db:
        assert PASSWORD not in db.execute("SELECT password_hash FROM users WHERE username='alice'").fetchone()[0]
        db.execute("UPDATE users SET is_active=0 WHERE username='alice'")
    assert c.get("/api/videos", headers=a).status_code == 401
    with pytest.raises(RuntimeError):
        with get_conn():
            pass


def test_isolation_restore_and_background(multi):
    c = multi
    a, b = login(c, "alice"), login(c, "bob")
    v, w = [c.post("/api/videos/seed-sample", headers=h).json()["id"] for h in (a, b)]
    assert v != w
    assert [row["id"] for row in c.get("/api/videos", headers=b).json()] == [w]
    sent = c.get(f"/api/videos/{v}", headers=a).json()["sentences"][0]
    sid = sent["id"]
    assert c.patch(f"/api/sentences/{sid}", headers=a, json={"note": "private"}).is_success
    item = {"text_ru": "привет", "item_type": "word", "video_id": v, "sentence_id": sid, "note": "private"}
    iid = c.post("/api/corpus/items", headers=a, json=item).json()["id"]
    for path in ("notes", "review"):
        url = f"/api/corpus/{path}?language_code=all"
        own = c.get(url, headers=a)
        other = c.get(url, headers=b)
        assert own.is_success and own.json()[0]["note"] == "private"
        assert other.is_success and other.json() == []
    rate = f"/api/corpus/review/{iid}?language_code=ru&rating=2"
    assert c.post(rate, headers=b).status_code == 404
    assert c.post(rate, headers=a).is_success
    for method, path, payload in [
        ("GET", f"videos/{v}", None), ("PATCH", f"videos/{v}", {"title": "hijack"}),
        ("DELETE", f"videos/{v}", None), ("PATCH", f"sentences/{sid}", {"note": "edit"}),
        ("POST", "corpus/items", item), ("POST", "corpus/items", {**item, "video_id": w}),
        ("DELETE", f"corpus/items/{iid}", None), ("PATCH", f"corpus/items/{iid}", {"note": "edit"}),
        ("POST", "translate/batch", {"video_id": v}), ("POST", f"videos/{v}/captions/cancel", {}),
    ]:
        assert c.request(method, "/api/" + path, headers=b, json=payload).status_code == 404, path
    assert not c.get("/api/corpus/items", headers=b).json()
    aid = c.get("/api/auth/me", headers=a).json()["id"]
    with as_user(aid), get_conn() as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE main.sentences SET video_id=? WHERE id=?", (w, sid))
        db.execute("INSERT INTO main.app_settings(key,value_json) VALUES('youtube_proxy_config','secret')")
    def background():
        with get_conn() as conn:
            return [r[0] for r in conn.execute("SELECT id FROM videos")]
    with ThreadPoolExecutor() as pool:
        assert pool.submit(run_owned, aid, background).result() == [v]
    backup = c.get("/api/backup/export", headers=a).json()
    other = c.get("/api/backup/export", headers=b).json()["tables"]
    assert "secret" not in json.dumps(backup)
    backup["tables"]["videos"][0]["user_id"] = 3
    restore = c.post("/api/backup/restore", headers=a, json=backup)
    assert restore.is_success, restore.text
    assert c.get("/api/backup/export", headers=b).json()["tables"] == other
    restored = c.get("/api/backup/export", headers=a).json()["tables"]
    new_cues = {r["id"] for r in restored["raw_cues"]}
    assert set(json.loads(restored["sentences"][0]["raw_cue_ids_json"])) <= new_cues
    assert restored["learning_records"][0]["target_id"] == restored["corpus_items"][0]["id"]
    assert restored["corpus_items"][0]["sentence_id"] == restored["sentences"][0]["id"]
    backup["tables"]["corpus_items"][0]["video_id"] = w
    assert c.post("/api/backup/restore", headers=a, json=backup).status_code == 400
    assert c.get("/api/backup/export", headers=a).json()["tables"] == restored
    assert c.get("/api/backup/export", headers=b).json()["tables"] == other


def test_concurrent_last_unit_and_day_rollover(multi, monkeypatch):
    monkeypatch.setenv("SLUSHAY_ASR_DAILY_SECONDS", "1")
    go = Barrier(5)

    def take():
        go.wait()
        try:
            with billing.reserve("asr", 1) as hold:
                hold["used"] = 1
            return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: run_owned(1, take), range(5)))
    assert sorted(results) == [200, 429, 429, 429, 429]
    with as_user(1):
        assert billing.quota()["asr"]["remaining"] == 0
        monkeypatch.setattr(billing, "today", lambda: "2099-01-01")
        with pytest.raises(ValueError), billing.reserve("asr", 1):
            raise ValueError("upstream failed")
        assert billing.quota()["asr"]["remaining"] == 1


def byok(client, headers, service):
    r = client.post("/api/providers", headers=headers,
                    json={"name": "mine", "service": service, "api_key": "personal-key",
                          "base_url": "https://api.openai.com/v1", "model": "test", "is_default": True})
    assert r.is_success and "personal-key" not in r.text
    return r.json()["id"]


def test_translation_billing_and_provider_isolation(multi, monkeypatch):
    c = multi
    a, b = login(c, "alice"), login(c, "bob")
    calls = []

    async def respond(self, url, *, headers, json):
        calls.append((url, headers["Authorization"]))
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": '{"zh":"你好","en":"hello"}'}}],
                                    "usage": {"total_tokens": 43}})

    monkeypatch.setattr(httpx.AsyncClient, "post", respond)
    body = {"text": "Здравствуйте!"}
    assert c.post("/api/translate", headers=a, json=body).is_success
    assert c.post("/api/translate", headers=a, json=body).json()["cache_hit"]
    assert calls == [("https://site.invalid/v1/chat/completions", "Bearer site")]
    assert c.get("/api/quota/me", headers=a).json()["translation"]["used"] == 43
    assert c.get("/api/quota/me", headers=b).json()["translation"]["used"] == 0
    monkeypatch.setenv("SLUSHAY_AI_DAILY_TOKENS", "43")
    for path, payload in (("translate", {"text": "Привет!"}), ("translate/compare", body)):
        assert c.post("/api/" + path, headers=a, json=payload).status_code == 429
    pid = byok(c, a, "translation")
    assert c.post("/api/translate", headers=a, json=body).is_success
    assert calls[-1][1] == "Bearer personal-key"
    assert c.get("/api/providers", headers=b).json() == []
    assert c.patch(f"/api/providers/{pid}", headers=b, json={"name": "x"}).status_code == 404
    assert c.post("/api/translate", headers=b, json={**body, "provider_id": pid}).status_code == 404
    assert c.delete(f"/api/providers/{pid}", headers=b).status_code == 404
    monkeypatch.setenv("SLUSHAY_AI_DAILY_TOKENS", "50000")

    async def fail(self, url, *, headers, json):
        calls.append((url, headers["Authorization"]))
        raise httpx.ConnectError("failed")

    monkeypatch.setattr(httpx.AsyncClient, "post", fail)
    assert c.post("/api/translate", headers=a, json={"text": "Привет!"}).status_code >= 400
    assert len(calls) == 3 and calls[-1][1] == "Bearer personal-key"
    assert c.get("/api/quota/me", headers=a).json()["translation"]["used"] == 43
    assert c.post("/api/translate", headers=b, json=body).status_code >= 400
    assert calls[-1][1] == "Bearer site"
    assert c.get("/api/quota/me", headers=b).json()["translation"]["remaining"] == 50000


def wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        w.writeframes(bytes(32000))
    return {"file": ("sample.wav", buf.getvalue(), "audio/wav")}


def test_cloud_asr(multi, monkeypatch):
    c = multi
    a, b = login(c, "alice"), login(c, "bob")
    vid = c.post("/api/videos/seed-sample", headers=a).json()["id"]
    url = f"/api/videos/{vid}/captions/transcribe-cloud"
    calls = []

    def fake(url, **kw):
        calls.append(kw["headers"]["Authorization"])
        assert kw["files"]["file"][1].startswith(b"fLaC")
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"segments": [{"start": 0, "end": 1, "text": "Привет!"}],
                                    "words": [{"start": 0, "end": 1, "word": "Привет!"}]})

    monkeypatch.setattr(httpx, "post", fake)
    monkeypatch.setenv("SLUSHAY_ASR_DAILY_SECONDS", "1")
    assert c.post(url, headers=b, files=wav()).status_code == 404
    r = c.post(url, headers=a, files=wav())
    assert r.is_success, r.text
    assert c.post(url, headers=a, files=wav()).status_code == 429
    byok(c, a, "asr")
    assert c.post(url, headers=a, files=wav()).is_success
    assert calls == ["Bearer site", "Bearer personal-key"]
    assert c.get("/api/quota/me", headers=a).json()["asr"]["used"] == 1
    assert c.get("/api/quota/me", headers=b).json()["asr"]["used"] == 0
    detail = c.get(f"/api/videos/{vid}", headers=a).json()
    assert detail["sentences"][0]["text_ru"] == "Привет!"
    assert detail["video"]["caption_job"] == ""


def test_local_guard_and_admin_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "local.db"))
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "local")
    with TestClient(app) as client:
        assert client.get("/api/auth/me").json()["id"] == ADMIN_ID
        for headers in ({"host": "public.invalid"}, {"x-forwarded-for": "127.0.0.1"},
                        {"origin": "https://public.invalid"}):
            assert client.get("/api/videos", headers=headers).status_code == 403
        assert client.post("/api/auth/register", json={"username": "alice", "password": PASSWORD}).status_code == 403
    monkeypatch.setenv("SLUSHAY_AUTH_MODE", "multi")
    monkeypatch.delenv("SLUSHAY_JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"), TestClient(app):
        pass
    monkeypatch.setenv("SLUSHAY_JWT_SECRET", SECRET)
    monkeypatch.delenv("SLUSHAY_ADMIN_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"), TestClient(app):
        pass


def test_parallel_sessions_and_user_data(multi, monkeypatch):
    c = multi
    a, b = login(c, "alice"), login(c, "bob")
    va, vb = [c.post("/api/videos/seed-sample", headers=h).json()["id"] for h in (a, b)]
    def save(h, vid, pos):
        assert c.patch(f"/api/videos/{vid}", headers=h, json={"last_position_ms": pos}).is_success
        assert [x["last_position_ms"] for x in c.get("/api/videos", headers=h).json()] == [pos]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(save, a, va, 111), pool.submit(save, b, vb, 222)]
        for f in futures:
            f.result()
    backups = [c.get("/api/backup/export", headers=h).json()["tables"] for h in (a, b)]
    first = backups[0]["lemmas"][0]
    assert not {r["id"] for r in backups[0]["lemmas"]} & {r["id"] for r in backups[1]["lemmas"]}
    path = f"/api/corpus/lemmas/{first['id']}"
    data = {"mastery_status": "Known", "notes": "personal"}
    assert c.patch(path, headers=b, json=data).status_code == 404
    assert c.patch(path, headers=a, json=data).status_code == 200
    ds = backups[0]["dictionary_sources"][0]["id"]
    assert c.delete(f"/api/dictionaries/{ds}", headers=b).status_code == 404
    assert c.get("/api/backup/export", headers=b).json()["tables"] == backups[1]
    assert c.post("/api/providers", headers=a, json={
        "name": "bad", "base_url": "http://localhost", "model": "fake", "api_key": "foo"
    }).status_code == 400
    assert "tiny" not in c.post("/api/auth/login", json={"username": "alice", "password": "tiny"}).text

    seen = []
    def job(video, job, action, force):
        with get_conn() as conn:
            seen.extend(r["id"] for r in conn.execute("SELECT id FROM videos"))
    monkeypatch.setattr(youtube, "process", job)
    assert c.post(f"/api/videos/{vb}/pipeline/run", headers=b, json={"action": "retranslate"}).is_success
    assert seen == [vb]


def test_batch_budget_and_invalid_response(multi, monkeypatch):
    c = multi
    a = login(c, "alice")
    vid = c.post("/api/videos/seed-sample", headers=a).json()["id"]
    uid = c.get("/api/auth/me", headers=a).json()["id"]
    with as_user(uid), get_conn() as db:
        db.execute("UPDATE main.sentences SET text_zh='', text_en='' WHERE user_id=current_user_id()")
        ids = [r[0] for r in db.execute("SELECT id FROM sentences LIMIT 3")]
    calls = []

    async def send(self, url, *, headers, json):
        calls.append(headers["Authorization"])
        content = '{"items":[' + ','.join('{"id":%d,"zh":"你好","en":"Hello"}' % i for i in ids) + ']}'
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": content}}], "usage": {"total_tokens": 120}})

    monkeypatch.setattr(httpx.AsyncClient, "post", send)
    assert c.post("/api/translate", headers=a, json={"text": "Неверный ответ"}).status_code == 400
    assert c.get("/api/quota/me", headers=a).json()["translation"]["used"] == 0
    body = {"video_id": vid, "sentence_ids": ids}
    monkeypatch.setenv("SLUSHAY_AI_DAILY_TOKENS", "0")
    assert c.post("/api/translate/batch", headers=a, json=body).status_code == 429
    monkeypatch.setenv("SLUSHAY_AI_DAILY_TOKENS", "50000")
    assert c.post("/api/translate/batch", headers=a, json=body).json()["translated"] == 3
    assert calls == ["Bearer site", "Bearer site"]
    assert c.get("/api/quota/me", headers=a).json()["translation"]["used"] == 120
