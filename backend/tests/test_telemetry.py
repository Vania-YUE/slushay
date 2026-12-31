"""Tests for opt-in anonymous usage statistics (strict allowlist, no PII, no device ID)."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import telemetry


@pytest.fixture()
def isolated_telemetry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setattr(telemetry, "get_db_path", lambda: db_file)
    monkeypatch.setenv("SLUSHAY_TELEMETRY_URL", "https://telemetry.example.workers.dev")
    yield tmp_path


def test_default_endpoint_is_configured_when_env_unset(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SLUSHAY_TELEMETRY_URL", raising=False)
    assert telemetry.get_telemetry_endpoint() == "https://slushay-telemetry.18311594013.workers.dev"


def test_opt_in_default_is_undecided_and_never_records_or_sends(
    isolated_telemetry: Path, monkeypatch: pytest.MonkeyPatch
):
    sent_calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        telemetry,
        "_send_http_post",
        lambda url, payload: (sent_calls.append((url, payload)) or (True, None)),
    )

    st = telemetry.get_telemetry_status()
    assert st["consent"] == "undecided"
    assert st["enabled"] is False
    assert st["endpoint_configured"] is True

    # Recording and flushing must be strict no-ops until user explicitly accepts.
    assert telemetry.record_event("word_click", delta=5) is False
    res = telemetry.flush_telemetry(force=True)
    assert res["sent"] is False
    assert res["reason"] == "consent_not_accepted"
    assert sent_calls == []


def test_accept_records_only_allowlisted_events_and_flushes_clean_payload(
    isolated_telemetry: Path, monkeypatch: pytest.MonkeyPatch
):
    sent_calls: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, payload: dict[str, Any]):
        sent_calls.append((url, payload))
        return True, None

    monkeypatch.setattr(telemetry, "_send_http_post", fake_post)

    st = telemetry.set_telemetry_consent("accepted", language="ru", theme="print", trigger_flush=False)
    assert st["consent"] == "accepted"
    assert st["enabled"] is True

    # Allowlisted events succeed; arbitrary/PII keys are ignored.
    assert telemetry.record_event("word_click", delta=12) is True
    assert telemetry.record_event("import_youtube") is True
    assert telemetry.record_event("secret_user_url") is False
    assert telemetry.record_event(error_code="yt_dlp_429") is True
    assert telemetry.record_event(error_code="C:\\Users\\Alice\\secret.mp4") is False

    res = telemetry.flush_telemetry(force=True)
    assert res["sent"] is True
    assert len(sent_calls) == 1

    _url, payload = sent_calls[0]
    assert set(payload.keys()) == {"schema_version", "date", "env", "preferences", "counts", "errors"}
    assert "device_id" not in payload
    assert "user_id" not in payload
    assert payload["preferences"] == {"language": "ru", "theme": "print"}
    assert payload["counts"]["word_click"] == 12
    assert payload["counts"]["import_youtube"] == 1
    assert payload["errors"] == {"yt_dlp_429": 1}

    # Counts are cleared after successful flush.
    after = telemetry.get_telemetry_status()
    assert after["pending_events"] == 0
    assert after["last_sent_at"] is not None


def test_declining_consent_wipes_buffered_counts(isolated_telemetry: Path):
    telemetry.set_telemetry_consent("accepted", language="es", theme="film", trigger_flush=False)
    telemetry.record_event("blind_mode_toggle", delta=3)
    assert telemetry.get_telemetry_status()["pending_events"] >= 3

    after = telemetry.set_telemetry_consent("declined")
    assert after["consent"] == "declined"
    assert after["enabled"] is False
    assert after["pending_events"] == 0
    assert telemetry.record_event("word_click") is False


def test_error_classifier_never_leaks_paths_or_urls():
    code1 = telemetry.classify_error_code(
        "yt-dlp failed HTTP Error 429 on https://youtube.com/watch?v=secret123"
    )
    assert code1 == "yt_dlp_429"
    code2 = telemetry.classify_error_code("Whisper OOM at C:\\Users\\Alice\\private.mp4")
    assert code2 == "whisper_oom"
    code3 = telemetry.classify_error_code("totally unknown failure /home/bob/notes.txt")
    assert code3 == "other_error"
    assert telemetry.classify_error_code("RATE_LIMITED yt blocked") == "yt_dlp_429"
    assert telemetry.classify_error_code("VIDEO_UNAVAILABLE private") == "yt_dlp_unavailable"
    assert code1 in telemetry.ALLOWED_ERRORS
    assert code2 in telemetry.ALLOWED_ERRORS
    assert code3 in telemetry.ALLOWED_ERRORS


def test_telemetry_http_endpoints(isolated_telemetry: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(telemetry, "_send_http_post", lambda _u, _p: (True, None))
    with TestClient(app) as client:
        r0 = client.get("/api/system/telemetry")
        assert r0.status_code == 200
        assert r0.json()["consent"] == "undecided"
        assert "preview_payload" in r0.json()

        r1 = client.put(
            "/api/system/telemetry/consent",
            json={"consent": "accepted", "language": "en", "theme": "classic"},
        )
        assert r1.status_code == 200
        assert r1.json()["enabled"] is True

        r2 = client.post(
            "/api/system/telemetry/event",
            json={"event": "subtitle_export", "delta": 2, "theme": "film"},
        )
        assert r2.status_code == 200
        assert r2.json()["recorded"] is True

        r3 = client.post("/api/system/telemetry/flush")
        assert r3.status_code == 200
        assert r3.json()["sent"] is True


def test_bookmarks_count_new_saves_only(isolated_telemetry: Path):
    with TestClient(app) as client:
        telemetry.set_telemetry_consent("accepted", trigger_flush=False)
        vid = client.post("/api/videos/seed-sample?language_code=en").json()["id"]
        sid = client.get(f"/api/videos/{vid}").json()["sentences"][0]["id"]
        url = f"/api/sentences/{sid}"
        for change in ({"bookmarked": True}, {"bookmarked": True}, {"note": "private"},
                       {"bookmarked": False}, {"bookmarked": True}):
            assert client.patch(url, json=change).status_code == 200
        assert client.post("/api/corpus/items", json={
            "item_type": "word", "text_ru": "check", "language_code": "en",
        }).status_code == 200
        data = telemetry.get_telemetry_status()["preview_payload"]
        assert data["counts"]["sentence_save"] == 2
        assert data["counts"]["word_save"] == 1
        assert data["counts"]["corpus_save"] == 3
        assert "private" not in str(data)


def test_running_and_exit_upload_retry(isolated_telemetry: Path, monkeypatch: pytest.MonkeyPatch):
    sent = []
    delivered = threading.Event()

    def post(url, payload):
        sent.append(payload["counts"])
        if len(sent) == 1:
            return False, "network_error"
        delivered.set()
        return True, None

    monkeypatch.setattr(telemetry, "_send_http_post", post)
    monkeypatch.setattr(telemetry, "_REPORT_INTERVAL_SEC", 0.03)
    telemetry.set_telemetry_consent("accepted", trigger_flush=False)
    telemetry.record_video_import("bilibili")
    session = telemetry.start_reporting(initial_delay=0.01)
    try:
        assert delivered.wait(3)
    finally:
        telemetry.stop_reporting(session)
    assert sent == [{"app_launch": 1, "import_bilibili": 1}] * 2
    telemetry.record_event("word_click", delta=3)
    telemetry.stop_reporting(telemetry.start_reporting())
    assert sent[2:] == [{"word_click": 3}]
    assert telemetry.get_telemetry_status()["pending_events"] == 0
    telemetry.set_telemetry_consent("declined")
    telemetry.stop_reporting(telemetry.start_reporting())
    assert len(sent) == 3
