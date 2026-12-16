from fastapi.testclient import TestClient

from app.db import get_conn
from app.main import app


def test_due_notes_and_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "review.db"))
    with TestClient(app) as c:
        items = "/api/corpus/items"
        review = "/api/corpus/review"
        word = c.post(items, json={"text_ru":"tener", "language_code":"es", "meaning_zh":"有"}).json()
        saved = c.patch(f"{items}/{word['id']}", json={"note":"特殊动词"}).json()
        assert c.get(items,params={"language_code":"es","q":"特殊"}).json() == [saved]
        assert c.get(review+"?language_code=es").json() == [saved]
        assert c.get(review+"?language_code=ru").json() == []
        rate = f"{review}/{word['id']}"
        assert c.post(rate+"?language_code=ru&rating=2").status_code == 404
        assert c.post(rate+"?language_code=es&rating=2").json()["interval_days"] == 1
        assert c.get(review+"?language_code=es").json() == []
        with get_conn() as conn:
            conn.execute("UPDATE review_records SET reviewed_at='2020-01-01'")
        assert c.get(review+"?language_code=es").json()[0]["mastery_status"] == "Reviewing"
        c.delete(f"{items}/{word['id']}")
        with get_conn() as conn:
            assert conn.execute("SELECT COUNT(*) FROM review_records").fetchone()[0] == 0


def test_sentence_notes_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "notes.db"))
    with TestClient(app) as c:
        vid = c.post("/api/videos/seed-sample?language_code=es").json()["id"]
        sid = c.get(f"/api/videos/{vid}").json()["sentences"][0]["id"]
        c.patch(f"/api/sentences/{sid}", json={"bookmarked":1,"note":"甲"})
        assert not c.get("/api/corpus/notes?language_code=ru").json()
        assert c.get("/api/corpus/notes?language_code=es").json()[0]["note"] == "甲"
        row = c.get("/api/corpus/items?item_type=sentence&language_code=es").json()[0]
        assert row["note"] == "甲"
        c.patch(f"/api/corpus/items/{row['id']}", json={"note":"乙"})
        c.delete(f"/api/corpus/items/{row['id']}")
        updated = c.get(f"/api/videos/{vid}").json()["sentences"][0]
        assert not updated["bookmarked"] and updated["note"] == "乙"
