from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services.media_sources import bilibili_provider as bp


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "bili_qr.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_LOCAL_MODE", "1")
    monkeypatch.delenv("SLUSHAY_BILIBILI_SESSDATA", raising=False)
    init_db(db_file)
    return db_file


class _FakeSession:
    def __init__(self, handler):
        self._handler = handler
        self.cookies = requests.cookies.RequestsCookieJar()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url, params=None, timeout=None, headers=None, allow_redirects=False):
        return self._handler(self, url, params or {})


class _FakeResponse:
    def __init__(self, payload: dict, *, status_code: int = 200, cookies: dict | None = None):
        self._payload = payload
        self.status_code = status_code
        self.cookies = requests.cookies.RequestsCookieJar()
        for k, v in (cookies or {}).items():
            self.cookies.set(k, v, domain=".bilibili.com")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_bilibili_qr_generate_and_poll_lifecycle_saves_sessdata_masked(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    raw_secret = "abc123%2C9999999999%2Cff001*99"
    poll_states = iter(
        [
            _FakeResponse({"code": 0, "data": {"code": 86101, "message": "未扫码"}}),
            _FakeResponse({"code": 0, "data": {"code": 86090, "message": "二维码已扫码未确认"}}),
            _FakeResponse(
                {
                    "code": 0,
                    "data": {
                        "code": 0,
                        "url": f"https://passport.biligame.com/x/passport-login/web/crossDomain?SESSDATA={raw_secret}",
                        "refresh_token": "secret_refresh_token_never_leak",
                    },
                },
                cookies={"SESSDATA": raw_secret},
            ),
        ]
    )

    def handler(session, url, params):
        if "qrcode/generate" in url:
            return _FakeResponse(
                {
                    "code": 0,
                    "data": {
                        "url": "https://passport.bilibili.com/h5-app/passport/login/scan?navhide=1&qrcode_key=deadbeef12345678",
                        "qrcode_key": "deadbeef12345678",
                    },
                }
            )
        if "qrcode/poll" in url:
            assert params.get("qrcode_key") == "deadbeef12345678"
            return next(poll_states)
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(bp, "media_session", lambda proxy="": _FakeSession(handler))
    client = TestClient(app)

    gen = client.post("/api/system/bilibili-qr/generate")
    assert gen.status_code == 200, gen.text
    gen_body = gen.json()
    assert gen_body["qrcode_key"] == "deadbeef12345678"
    assert gen_body["qrcode_url"].startswith("https://passport.bilibili.com/")

    # 1. Waiting
    p1 = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "deadbeef12345678"})
    assert p1.status_code == 200
    assert p1.json()["status"] == "waiting"
    assert p1.json()["code"] == 86101

    # 2. Scanned
    p2 = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "deadbeef12345678"})
    assert p2.status_code == 200
    assert p2.json()["status"] == "scanned"
    assert p2.json()["code"] == 86090

    # 3. Confirmed -> persists SESSDATA, never echoes plaintext secret, returns readiness
    p3 = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "deadbeef12345678"})
    assert p3.status_code == 200
    body3 = p3.json()
    assert body3["status"] == "confirmed"
    assert body3["settings"]["configured"] is True
    assert body3["settings"]["saved_in_db"] is True
    assert body3["settings"]["masked"] == "****1*99"
    assert body3["readiness"]["bilibili"]["configured"] is True
    assert raw_secret not in p3.text
    assert "secret_refresh_token_never_leak" not in p3.text
    assert bp.get_effective_bilibili_sessdata() == raw_secret


def test_bilibili_qr_poll_handles_expired_cross_url_fallback_and_bad_key(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    fallback_secret = "fallback_cookie_7788"

    def handler(session, url, params):
        if params.get("qrcode_key") == "expiredkey123456":
            return _FakeResponse({"code": 0, "data": {"code": 86038, "message": "二维码已失效"}})
        if params.get("qrcode_key") == "urlonlykey123456":
            return _FakeResponse(
                {
                    "code": 0,
                    "data": {
                        "code": 0,
                        "url": f"https://passport.biligame.com/cross?DedeUserID=1&SESSDATA={fallback_secret}",
                    },
                }
            )
        raise AssertionError(f"Unexpected params: {params}")

    monkeypatch.setattr(bp, "media_session", lambda proxy="": _FakeSession(handler))
    client = TestClient(app)

    # Invalid qrcode_key rejected cleanly with 400/422
    bad = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "bad key!@#"})
    assert bad.status_code in (400, 422)

    # Expired QR
    exp = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "expiredkey123456"})
    assert exp.status_code == 200
    assert exp.json()["status"] == "expired"

    # Cross-domain URL query fallback when Set-Cookie header is absent
    ok = client.post("/api/system/bilibili-qr/poll", json={"qrcode_key": "urlonlykey123456"})
    assert ok.status_code == 200
    assert ok.json()["status"] == "confirmed"
    assert ok.json()["settings"]["masked"] == "****7788"
    assert fallback_secret not in ok.text
    assert bp.get_effective_bilibili_sessdata() == fallback_secret
