from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, local_date_str, record_study_activity
from app.main import app


@pytest.fixture()
def activity_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "study_activity.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    init_db(db_file)
    return db_file


def test_study_activity_links_video_watch_history_and_mistake_book(activity_db: Path):
    today = local_date_str()
    with TestClient(app) as client:
        # 1. Seed a Russian sample lesson and open it in study mode + save playback position
        seeded = client.post("/api/videos/seed-sample?language_code=ru")
        assert seeded.status_code == 200, seeded.text
        vid = seeded.json()["id"]

        opened = client.get(f"/api/videos/{vid}?study=true")
        assert opened.status_code == 200
        patched = client.patch(f"/api/videos/{vid}", json={"last_position_ms": 18500})
        assert patched.status_code == 200

        # 2. Save a corpus item linked to that video and rate it as 'again' (mistake = 1)
        created_item = client.post(
            "/api/corpus/items",
            json={
                "language_code": "ru",
                "item_type": "word",
                "text_ru": "книга",
                "meaning_zh": "书",
                "video_id": vid,
                "video_title": seeded.json()["title"],
                "timestamp_ms": 12000,
            },
        )
        assert created_item.status_code == 200, created_item.text
        item_id = created_item.json()["id"]

        rated = client.post(f"/api/corpus/review/{item_id}", json={"rating": "again"})
        assert rated.status_code == 200, rated.text

        # 3. Also insert a historical watch entry from an earlier date to verify multi-day retention
        with get_conn() as conn:
            record_study_activity(
                conn,
                activity_type="video_watch",
                video_id=vid,
                video_title=seeded.json()["title"],
                language_code="ru",
                last_position_ms=5000,
                study_date="2026-12-20",
            )

        # 4. Query today's activity
        act = client.get("/api/corpus/activity?days=84&language_code=all")
        assert act.status_code == 200, act.text
        data = act.json()
        assert data["today"] == today
        assert data["selected_date"] == today
        assert data["streak_days"] >= 1
        assert len(data["days"]) == 84

        # Today's watched videos include our video with latest playback position
        assert any(v["video_id"] == vid and v["last_position_ms"] == 18500 for v in data["selected_videos"])
        # Today's corpus activity includes BOTH the mistake review (rating=1) and saved item
        assert any(c["id"] == item_id and c["is_mistake"] is True and c["action"] == "mistake" for c in data["selected_corpus"])
        assert any(c["id"] == item_id and c["action"] == "saved" for c in data["selected_corpus"])

        # Recent videos timeline preserves BOTH today and 2026-12-20 watch entries separately
        dates_for_vid = {v["study_date"] for v in data["recent_videos"] if v["video_id"] == vid}
        assert today in dates_for_vid
        assert "2026-12-20" in dates_for_vid

        # Querying the historical date specifically returns that day's watch record
        past = client.get("/api/corpus/activity?days=84&language_code=ru&date=2026-12-20").json()
        assert past["selected_date"] == "2026-12-20"
        assert any(v["video_id"] == vid and v["last_position_ms"] == 5000 for v in past["selected_videos"])
