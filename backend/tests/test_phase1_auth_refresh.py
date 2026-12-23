from test_phase1 import PASSWORD, multi


def _login(client):
    response = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 200
    tokens = response.json()
    assert tokens["access_token"] and tokens["refresh_token"] and tokens["refresh_expires_in"] > 0
    return tokens


def _refresh(client, tokens):
    return client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})


def test_rotation_replay_revokes_descendants_only(multi):
    first, other = _login(multi), _login(multi)
    second = _refresh(multi, first).json()
    third = _refresh(multi, second).json()
    assert len({t["refresh_token"] for t in (first, second, third)}) == 3
    assert _refresh(multi, first).status_code == 401
    assert _refresh(multi, third).status_code == 401
    assert _refresh(multi, other).status_code == 200


def test_logout_device_and_all(multi):
    first, other = _login(multi), _login(multi)
    url = "/api/auth/logout"
    assert multi.post(url, json={"refresh_token": first["refresh_token"]}).json()["revoked"] == 1
    assert _refresh(multi, first).status_code == 401
    active = _refresh(multi, other).json()
    last = _login(multi)
    headers = {"Authorization": "Bearer " + last["access_token"]}
    assert multi.post(url, json={"all_devices": True}, headers=headers).json()["revoked"] == 2
    for tokens in (active, last):
        assert _refresh(multi, tokens).status_code == 401


def test_cors_allowlist(multi, monkeypatch):
    monkeypatch.setenv("SLUSHAY_ALLOWED_ORIGINS", "https://app.example/, https://second.example,*")
    for origin in ("https://app.example", "https://second.example", "https://app.example.evil"):
        response = multi.options("/api/auth/refresh", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        })
        if origin.endswith(".evil"):
            assert response.status_code == 400
            assert "access-control-allow-origin" not in response.headers
        else:
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin
