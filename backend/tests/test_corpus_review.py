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


def test_combined_library_retains_language_for_notes_search_and_rating(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "combined.db"))
    with TestClient(app) as c:
        for language in ("es", "en"):
            vid = c.post(f"/api/videos/seed-sample?language_code={language}").json()["id"]
            sid = c.get(f"/api/videos/{vid}").json()["sentences"][0]["id"]
            c.patch(f"/api/sentences/{sid}", json={"note": language}).raise_for_status()
        notes = c.get("/api/corpus/notes?language_code=all").json()
        assert {(n["language_code"], n["note"]) for n in notes} == {("en", "en"), ("es", "es")}
        assert len(c.get("/api/corpus/notes?language_code=en").json()) == 1
        matches = c.get("/api/corpus/search?language_code=all&q=podcast").json()["matches"]
        assert any(m["language_code"] == "en" and m["video_id"] == vid for m in matches)
        assert all(m["language_code"] in {"es", "en"} for m in matches)
        for path in ("notes", "review"):
            assert c.get(f"/api/corpus/{path}?language_code=invalid").status_code == 422

        review = "/api/corpus/review"
        for code, word in (("es", "tener"), ("en", "studio")):
            c.post("/api/corpus/items", json={"language_code": code, "text_ru": word}).raise_for_status()
        cards = c.get(review + "?language_code=all").json()
        assert {card["language_code"] for card in cards} == {"en", "es"}
        english = c.get(review + "?language_code=en").json()[0]
        rate = f"{review}/{english['id']}"
        assert c.post(rate + "?language_code=all&rating=2").status_code == 422
        assert c.post(rate + "?language_code=es&rating=2").status_code == 404
        c.post(rate + "?language_code=en&rating=2").raise_for_status()
        assert [r["language_code"] for r in c.get(review + "?language_code=all").json()] == ["es"]
        for i in range(21):
            c.post("/api/corpus/items", json={"text_ru": f"слово {i}"}).raise_for_status()
        due = c.get(review + "?language_code=all").json()
        assert len(due) == 20
        assert {r["language_code"] for r in due} == {"ru", "es"}


def test_corpus_item_aliases_strict_fields_and_review_default(tmp_path, monkeypatch):
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(tmp_path / "corpus_ux.db"))
    with TestClient(app) as c:
        # Accepts generic 'text' and 'translation_zh'/'translation_en' aliases
        res = c.post(
            "/api/corpus/items",
            json={
                "text": "привет",
                "language_code": "ru",
                "translation_zh": "你好",
                "translation_en": "hello",
            },
        )
        assert res.status_code == 200, res.text
        created = res.json()
        assert created["text_ru"] == "привет"
        assert created["meaning_zh"] == "你好"
        assert created["meaning_en"] == "hello"

        # Unrecognized typo field must raise 422 instead of silently saving empty
        bad = c.post(
            "/api/corpus/items",
            json={"text": "спасибо", "language_code": "ru", "unknown_meaning_field": "谢谢"},
        )
        assert bad.status_code == 422

        # GET /api/corpus/review works without language_code (defaults to 'all')
        due_default = c.get("/api/corpus/review")
        assert due_default.status_code == 200
        rows = due_default.json()
        assert [row["text_ru"] for row in rows] == ["привет"]
        assert rows[0]["text"] == "привет"

        # POST /api/corpus/review/{item_id} supports JSON body with optional language_code
        es_item = c.post(
            "/api/corpus/items",
            json={"text": "tener", "language_code": "es", "translation_zh": "有"},
        ).json()
        assert es_item["text"] == "tener" and es_item["text_ru"] == "tener"
        rated = c.post(f"/api/corpus/review/{es_item['id']}", json={"rating": 2})
        assert rated.status_code == 200, rated.text
        assert rated.json()["interval_days"] == 1
        assert rated.json()["language_code"] == "es"

        rated_explicit = c.post(
            f"/api/corpus/review/{es_item['id']}",
            json={"rating": 3, "language_code": "es"},
        )
        assert rated_explicit.status_code == 200 and rated_explicit.json()["interval_days"] == 7

        # Missing rating in both body and query returns 422
        assert c.post(f"/api/corpus/review/{es_item['id']}").status_code == 422
