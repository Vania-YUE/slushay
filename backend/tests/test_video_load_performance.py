from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, init_db, utc_now
from app.main import app


@pytest.fixture()
def perf_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "perf_test.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    init_db(db_file)
    return db_file


def test_get_video_uses_composite_index_gzip_and_preserves_payload(perf_db: Path):
    now = utc_now()
    with get_conn(perf_db) as conn:
        # 1. Verify composite index exists and avoids TEMP B-TREE sort
        indexes = {r["name"] for r in conn.execute("PRAGMA index_list('token_occurrences')")}
        assert "idx_tokens_video_sent_idx" in indexes

        eqp_rows = [
            dict(r)["detail"]
            for r in conn.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT t.id, t.sentence_id, t.token_index
                FROM main.token_occurrences t
                LEFT JOIN main.lemmas cl ON cl.id = t.lemma_id
                LEFT JOIN main.word_forms wf ON wf.id = t.word_form_id
                WHERE t.video_id = 1
                ORDER BY t.sentence_id ASC, t.token_index ASC
                """
            )
        ]
        assert any("idx_tokens_video_sent_idx" in d for d in eqp_rows), eqp_rows
        assert not any("TEMP B-TREE" in d for d in eqp_rows), eqp_rows

        # 2. Seed a realistic multi-hundred-sentence lesson with tokens
        vid = conn.execute(
            """
            INSERT INTO main.videos (
                youtube_id, url, title, channel, duration_ms, thumbnail_url,
                language_code, source_platform, source_id, caption_state,
                pipeline_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "perfVid0001",
                "https://www.youtube.com/watch?v=perfVid0001",
                "Long Lesson Load Regression",
                "Test Channel",
                600_000,
                "",
                "ru",
                "youtube",
                "perfVid0001",
                "ready",
                "completed",
                now,
                now,
            ),
        ).lastrowid

        lemma_id = conn.execute(
            """
            INSERT INTO main.lemmas (lemma, normalized, pos, mastery_status, gloss_zh, gloss_en, language_code, created_at, updated_at)
            VALUES ('слово', 'слово', 'NOUN', 'Learning', '词', 'word', 'ru', ?, ?)
            """,
            (now, now),
        ).lastrowid

        wf_id = conn.execute(
            """
            INSERT INTO main.word_forms (
                lemma_id, surface, normalized, stressed_form, stress_confidence,
                pos, language_code, stress_positions_json, stress_alternatives_json
            ) VALUES (?, 'слово', 'слово', 'сло́во', 'verified', 'NOUN', 'ru', '[2]', '[]')
            """,
            (lemma_id,),
        ).lastrowid

        sent_rows = []
        for idx in range(180):
            start_ms = idx * 3000
            end_ms = start_ms + 2800
            sid = conn.execute(
                """
                INSERT INTO main.sentences (
                    video_id, seq_index, start_ms, end_ms, text_ru, text_zh, text_en,
                    raw_cue_ids_json, original_text_ru, original_start_ms, original_end_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?)
                """,
                (
                    vid,
                    idx,
                    start_ms,
                    end_ms,
                    "слово слово слово слово слово",
                    f"第 {idx} 句中文",
                    f"Sentence {idx} English",
                    "слово слово слово слово слово",
                    start_ms,
                    end_ms,
                ),
            ).lastrowid
            sent_rows.append((sid, start_ms))

        tok_params = []
        for sid, start_ms in sent_rows:
            for ti in range(5):
                c0 = ti * 6
                tok_params.append(
                    (
                        sid,
                        vid,
                        ti,
                        "слово",
                        "слово",
                        c0,
                        c0 + 5,
                        wf_id,
                        lemma_id,
                        0,
                        start_ms + ti * 400,
                        start_ms + (ti + 1) * 400,
                        "caption",
                        0.95,
                    )
                )
        conn.executemany(
            """
            INSERT INTO main.token_occurrences (
                sentence_id, video_id, token_index, surface, normalized,
                start_char, end_char, word_form_id, lemma_id, is_punctuation,
                start_ms, end_ms, timing_source, confidence
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tok_params,
        )

    with TestClient(app) as client:
        resp = client.get(
            f"/api/videos/{vid}?study=true",
            headers={"Accept-Encoding": "gzip"},
        )
        assert resp.status_code == 200
        assert resp.headers.get("content-encoding") == "gzip"
        data = resp.json()
        assert data["video"]["id"] == vid
        assert len(data["sentences"]) == 180
        tok0 = data["sentences"][0]["tokens"][0]
        assert tok0["surface"] == "слово"
        assert tok0["stressed_form"] == "сло́во"
        assert tok0["stress_confidence"] == "verified"
        assert tok0["stress_positions"] == [2]
        assert tok0["stress_alternatives"] == []
        assert tok0["mastery_status"] == "Learning"
        assert tok0["gloss_zh"] == "词"

        # Background study_activity write still executes cleanly
        act = client.get("/api/corpus/activity?days=7&language_code=all")
        assert act.status_code == 200
        assert any(v["video_id"] == vid for v in act.json()["selected_videos"])
