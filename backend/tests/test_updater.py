from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db import init_db
from app.main import app
from app.services import updater


@pytest.fixture()
def isolated_update_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "data" / "slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_file))
    monkeypatch.setenv("SLUSHAY_APP_VERSION", "1.0.2")
    monkeypatch.setenv("SLUSHAY_INSTALL_MODE", "windows_installer")
    init_db(db_file)
    updater._CACHE["release"] = None
    updater._CACHE["fetched_at"] = 0.0
    updater._set_job_state("idle", 0, target_version="", message="", error="")
    yield db_file
    updater._set_job_state("idle", 0, target_version="", message="", error="")


def test_semver_comparison_and_url_allowlist():
    assert updater.is_newer_version("v1.0.3", "1.0.2") is True
    assert updater.is_newer_version("1.1.0", "1.0.9") is True
    assert updater.is_newer_version("1.0.2", "1.0.2") is False
    assert updater.is_newer_version("1.0.1", "1.0.2") is False
    assert updater.is_newer_version("media-v1", "1.0.2") is False

    updater._validate_download_url(
        "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/Slushay-Setup-1.0.3-Full.exe"
    )
    for bad in (
        "http://github.com/Vania-YUE/slushay/releases/download/v1.0.3/a.exe",
        "https://evil.example.com/Slushay-Setup-1.0.3-Full.exe",
        "https://github.com/other/repo/releases/download/v1.0.3/a.exe",
    ):
        with pytest.raises(ValueError):
            updater._validate_download_url(bad)


def test_update_check_and_ignore_persists_until_newer_release(isolated_update_env, monkeypatch):
    release_state = {
        "tag_name": "v1.0.3",
        "version": "1.0.3",
        "name": "Слушай v1.0.3",
        "body": "## 修复\n- 零依赖 CDP 公开字幕抓取",
        "notes_summary": "- 零依赖 CDP 公开字幕抓取",
        "html_url": "https://github.com/Vania-YUE/slushay/releases/tag/v1.0.3",
        "published_at": "2026-12-28T05:00:00Z",
        "assets": [
            {
                "name": "Slushay-Setup-1.0.3-Full.exe",
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/Slushay-Setup-1.0.3-Full.exe",
                "size": 120_000_000,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/SHA256SUMS.txt",
                "size": 256,
            },
        ],
    }
    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release_state))

    client = TestClient(app)
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["version"] == "1.0.2"
    assert health["instance_id"] == updater.get_instance_id()
    assert len(health["instance_id"]) == 16

    st = client.get("/api/system/update").json()
    assert st["update_available"] is True
    assert st["ignored"] is False
    assert st["latest_version"] == "1.0.3"
    assert st["can_auto_update"] is True
    assert st["asset_name"] == "Slushay-Setup-1.0.3-Full.exe"

    # Reject invalid version format
    bad = client.post("/api/system/update/ignore", json={"version": "not-a-ver"})
    assert bad.status_code == 400

    # Ignore v1.0.3 -> persists and suppresses notification
    ignored = client.post("/api/system/update/ignore", json={"version": "v1.0.3"}).json()
    assert ignored["ignored"] is True
    assert ignored["ignored_version"] == "1.0.3"

    # Newer release v1.0.4 automatically re-notifies
    release_state["tag_name"] = "v1.0.4"
    release_state["version"] = "1.0.4"
    next_st = client.get("/api/system/update").json()
    assert next_st["update_available"] is True
    assert next_st["ignored"] is False
    assert next_st["latest_version"] == "1.0.4"


def test_windows_update_verifies_sha256_backs_up_db_and_launches_silent(isolated_update_env: Path, monkeypatch):
    payload_bytes = b"MZ-fake-slushay-installer-payload-v1.0.3"
    good_sha = hashlib.sha256(payload_bytes).hexdigest()
    sums_text = f"{good_sha}  Slushay-Setup-1.0.3-Full.exe\n"

    class _FakeStream:
        def __init__(self, data: bytes):
            self.status_code = 200
            self.headers = {"content-length": str(len(data))}
            self._data = data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, chunk_size: int = 131072):
            yield self._data

    class _FakeClient:
        def __init__(self, sums_body: str):
            self._sums = sums_body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method: str, url: str, headers=None):
            return _FakeStream(payload_bytes)

        def get(self, url: str, headers=None):
            return SimpleNamespace(status_code=200, text=self._sums)

    launched: list[Path] = []
    monkeypatch.setattr(updater, "_launch_windows_installer", lambda p: launched.append(p))

    status_payload = {
        "current_version": "1.0.2",
        "latest_version": "1.0.3",
        "asset_name": "Slushay-Setup-1.0.3-Full.exe",
        "asset_size": len(payload_bytes),
        "_asset_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/Slushay-Setup-1.0.3-Full.exe",
        "_sums_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/SHA256SUMS.txt",
    }

    # 1. Tampered SHA-256 MUST abort and NEVER launch installer
    bad_sums = ("0" * 64) + "  Slushay-Setup-1.0.3-Full.exe\n"
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient(bad_sums))
    updater._run_windows_installer_update(status_payload)
    snap_bad = updater._get_job_snapshot()
    assert snap_bad["state"] == "error"
    assert "SHA-256" in snap_bad["error"]
    assert launched == []

    # 2. Valid SHA-256 creates DB backup and launches verified installer
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient(sums_text))
    updater._run_windows_installer_update(status_payload)
    snap_ok = updater._get_job_snapshot()
    assert snap_ok["state"] == "restarting"
    assert len(launched) == 1 and launched[0].exists()
    assert (isolated_update_env.parent / "backups" / "pre-update-v1.0.3.db").is_file()


def test_macos_updater_detects_release_without_windows_exe_and_guides_upgrade(
    isolated_update_env: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("SLUSHAY_INSTALL_MODE", "macos_app")
    monkeypatch.setenv("SLUSHAY_APP_VERSION", "1.0.5")
    release_state = {
        "tag_name": "v1.0.6",
        "version": "1.0.6",
        "name": "Слушай v1.0.6",
        "body": "## 更新\n- macOS 改进",
        "notes_summary": "- macOS 改进",
        "html_url": "https://github.com/Vania-YUE/slushay/releases/tag/v1.0.6",
        "published_at": "2026-12-28T14:00:00Z",
        "assets": [
            {
                "name": "Slushay-Setup-1.0.6-Full.exe",
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.6/Slushay-Setup-1.0.6-Full.exe",
                "size": 135_000_000,
            },
            {
                "name": "slushay-macos-bundle.tar.gz",
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.6/slushay-macos-bundle.tar.gz",
                "size": 1_200_000,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.6/SHA256SUMS.txt",
                "size": 320,
            },
        ],
    }
    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release_state))

    client = TestClient(app)
    st = client.get("/api/system/update").json()
    assert st["install_mode"] == "macos_app"
    assert st["update_available"] is True
    assert st["latest_version"] == "1.0.6"
    assert st["can_auto_update"] is False
    assert st["asset_name"] == "slushay-macos-bundle.tar.gz"
    assert not st["asset_name"].endswith(".exe")
    assert "install_macos.sh" in st["manual_update_command"]
    assert "install_macos.sh" in st["message"]

    # Calling /apply on macOS returns a clear 400 guidance message instead of trying Windows .exe
    resp = client.post("/api/system/update/apply", json={})
    assert resp.status_code == 400
    detail = resp.json().get("detail", "")
    assert "macOS" in detail and "install_macos.sh" in detail



def test_windows_build_version_survives_powershell_bom(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "ROOT_DIR", tmp_path)
    monkeypatch.delenv("SLUSHAY_APP_VERSION", raising=False)
    (tmp_path / "build_meta.json").write_text(
        '{"version":"8.2.1","install_mode":"windows_installer","variant":"Lite"}', encoding="utf-8-sig"
    )
    assert updater.get_current_version() == "8.2.1"


def test_windows_installer_uses_verysilent_and_no_duplicate_browser_tab():
    cmd = updater._windows_installer_cmd(Path("C:/tmp/Slushay-Setup-1.0.9-Full.exe"))
    assert "/VERYSILENT" in cmd
    assert "/SILENT" not in cmd
    assert "/SUPPRESSMSGBOXES" in cmd
    assert "/NORESTART" in cmd
    assert any(arg.startswith("/LOG=") and arg.endswith(".install.log") for arg in cmd)

    iss_path = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "slushay.iss"
    iss_text = iss_path.read_text(encoding="utf-8")
    iss_lines = iss_text.splitlines()
    silent_run_lines = [line for line in iss_lines if "skipifnotsilent" in line]
    interactive_run_lines = [line for line in iss_lines if "skipifsilent" in line]
    assert silent_run_lines and all("--no-browser" in line for line in silent_run_lines)
    assert interactive_run_lines and all("--no-browser" not in line for line in interactive_run_lines)
    assert "PrepareToInstall" in iss_text
    assert "--stop --preserve-port" in iss_text


def test_windows_update_surfaces_error_immediately_when_installer_exits_early(
    isolated_update_env: Path, monkeypatch: pytest.MonkeyPatch
):
    payload_bytes = b"MZ-fake-slushay-installer-early-exit"
    good_sha = hashlib.sha256(payload_bytes).hexdigest()
    sums_text = f"{good_sha}  Slushay-Setup-1.0.3-Full.exe\n"

    class _FakeStream:
        status_code = 200
        headers = {"content-length": str(len(payload_bytes))}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, chunk_size: int = 131072):
            yield payload_bytes

    class _FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method: str, url: str, headers=None):
            return _FakeStream()

        def get(self, url: str, headers=None):
            return SimpleNamespace(status_code=200, text=sums_text)

    class _EarlyExitProc:
        def wait(self):
            return 2

    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient())
    monkeypatch.setattr(updater, "_launch_windows_installer", lambda p: _EarlyExitProc())

    updater._run_windows_installer_update(
        {
            "current_version": "1.0.2",
            "latest_version": "1.0.3",
            "asset_name": "Slushay-Setup-1.0.3-Full.exe",
            "asset_size": len(payload_bytes),
            "_asset_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/Slushay-Setup-1.0.3-Full.exe",
            "_sums_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.3/SHA256SUMS.txt",
        }
    )
    snap = updater._get_job_snapshot()
    assert snap["state"] == "error"
    assert "退出码 2" in snap["error"]


def test_windows_launcher_preserves_port_and_ignores_other_slushay_instances(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import importlib.util

    launcher_path = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "slushay_desktop.py"
    spec = importlib.util.spec_from_file_location("slushay_desktop_testmod", launcher_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    user_root = tmp_path / "user-a"
    (user_root / "data").mkdir(parents=True)
    db_path = user_root / "data" / "slushay.db"
    monkeypatch.setenv("SLUSHAY_DB_PATH", str(db_path))
    monkeypatch.delenv("SLUSHAY_RELAUNCH_PORT", raising=False)

    # 1. Launcher instance_id matches backend updater.get_instance_id()
    inst_id = mod.compute_instance_id(user_root)
    assert inst_id == updater.get_instance_id()

    # 2. A different Slushay instance on port 8765 (e.g. local dev server) must NOT be treated as this instance
    monkeypatch.setattr(
        mod,
        "get_slushay_health",
        lambda port, timeout=1.2: {"status": "ok", "service": "slushay", "instance_id": "deadbeefcafebabe"}
        if port == 8765
        else None,
    )
    assert mod.is_same_slushay_instance(8765, inst_id, allow_legacy_unidentified=False) is False

    # Legacy unidentified server on default port must also NOT hijack startup when runtime.json is absent
    monkeypatch.setattr(
        mod,
        "get_slushay_health",
        lambda port, timeout=1.2: {"status": "ok", "service": "slushay", "version": "1.0.9"}
        if port == 8765
        else None,
    )
    assert mod.is_same_slushay_instance(8765, inst_id, allow_legacy_unidentified=False) is False
    assert mod.is_same_slushay_instance(8765, inst_id, allow_legacy_unidentified=True) is True

    # Matching instance_id is recognized as same instance
    monkeypatch.setattr(
        mod,
        "get_slushay_health",
        lambda port, timeout=1.2: {"status": "ok", "service": "slushay", "instance_id": inst_id}
        if port == 8766
        else None,
    )
    assert mod.is_same_slushay_instance(8766, inst_id, allow_legacy_unidentified=False) is True

    # 3. stop_running_instance(--preserve-port) persists port 8766 even if old PID already exited,
    #    and next startup consumes it once cleanly.
    (user_root / "runtime.json").write_text('{"pid": 999999, "port": 8766}', encoding="utf-8")
    monkeypatch.setattr(mod, "_is_process_alive", lambda pid: False)
    monkeypatch.setattr(mod, "is_slushay_healthy", lambda port, timeout=0.3: False)
    monkeypatch.setattr(mod, "is_port_free", lambda port: True)
    assert mod.stop_running_instance(user_root, preserve_port=True) == 0
    assert not (user_root / "runtime.json").exists()
    assert mod._resolve_launch_port(user_root) == 8766
    # Consumed once -> subsequent manual launch returns to DEFAULT_PORT (8765)
    assert mod._resolve_launch_port(user_root) == mod.DEFAULT_PORT

    # 4. Normal --stop (without --preserve-port) clears any stale relaunch_port.json
    mod.write_relaunch_port(user_root, 8766)
    assert mod.stop_running_instance(user_root, preserve_port=False) == 0
    assert mod._resolve_launch_port(user_root) == mod.DEFAULT_PORT
