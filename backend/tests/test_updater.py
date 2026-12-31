from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import zipfile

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
    updater._CACHE["patch_manifest_url"] = ""
    updater._CACHE["patch_manifest"] = None
    updater._CACHE["patch_manifest_fetched_at"] = 0.0
    updater._PENDING.clear()
    updater._set_job_state("idle", 0, target_version="", message="", error="")
    yield db_file
    updater._PENDING.clear()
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


def _make_patch_zip_bytes(entries: dict[str, bytes], *, symlink_entry: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink_entry:
            zi = zipfile.ZipInfo(symlink_entry)
            zi.create_system = 3
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, b"../outside")
    return buf.getvalue()


def _setup_patch_capable_install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    version: str = "1.0.12",
    variant: str = "Full",
    deps_hash: str | None = "a1b2c3d4e5f60718",
    patch_schema: int | None = 1,
    with_applier: bool = True,
) -> Path:
    install_dir = tmp_path / "install"
    install_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, object] = {
        "version": version,
        "variant": variant,
        "install_mode": "windows_installer",
    }
    if deps_hash is not None:
        meta["deps_hash"] = deps_hash
    if patch_schema is not None:
        meta["patch_schema"] = patch_schema
    (install_dir / "build_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if with_applier:
        launcher_dir = install_dir / "launcher"
        launcher_dir.mkdir(parents=True, exist_ok=True)
        (launcher_dir / "apply_patch.py").write_text("# stub applier\n", encoding="utf-8")
    python_dir = install_dir / "python"
    python_dir.mkdir(parents=True, exist_ok=True)
    (python_dir / "pythonw.exe").write_bytes(b"")
    monkeypatch.setattr(updater, "ROOT_DIR", install_dir)
    monkeypatch.setenv("SLUSHAY_APP_VERSION", version)
    monkeypatch.setenv("SLUSHAY_INSTALL_MODE", "windows_installer")
    monkeypatch.delenv("SLUSHAY_DEPS_HASH", raising=False)
    monkeypatch.delenv("SLUSHAY_PATCH_SCHEMA", raising=False)
    monkeypatch.delenv("SLUSHAY_PATCH_APPLIER", raising=False)
    return install_dir


def _make_patch_release(
    *,
    version: str = "1.0.13",
    include_full_exe: bool = True,
    patch_size: int = 5_872_026,
    full_size: int = 135_000_000,
) -> dict[str, object]:
    tag = f"v{version}"
    base = f"https://github.com/Vania-YUE/slushay/releases/download/{tag}"
    assets: list[dict[str, object]] = [
        {
            "name": f"Slushay-AppPatch-{version}.zip",
            "browser_download_url": f"{base}/Slushay-AppPatch-{version}.zip",
            "size": patch_size,
        },
        {
            "name": "patch-manifest.json",
            "browser_download_url": f"{base}/patch-manifest.json",
            "size": 312,
        },
        {
            "name": "SHA256SUMS.txt",
            "browser_download_url": f"{base}/SHA256SUMS.txt",
            "size": 256,
        },
    ]
    if include_full_exe:
        assets.insert(
            0,
            {
                "name": f"Slushay-Setup-{version}-Full.exe",
                "browser_download_url": f"{base}/Slushay-Setup-{version}-Full.exe",
                "size": full_size,
            },
        )
    return {
        "tag_name": tag,
        "version": version,
        "name": f"Слушай {tag}",
        "body": "## 更新\n- 5.6 MB 快速增量更新",
        "notes_summary": "- 5.6 MB 快速增量更新",
        "html_url": f"https://github.com/Vania-YUE/slushay/releases/tag/{tag}",
        "published_at": "2026-12-29T08:00:00Z",
        "assets": assets,
    }


def test_windows_patch_eligible_selects_patch_with_sizes(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_patch_capable_install(tmp_path, monkeypatch)
    release = _make_patch_release(version="1.0.13", patch_size=5_872_026, full_size=135_000_000)
    manifest = {
        "schema": 1,
        "version": "1.0.13",
        "patch_asset": "Slushay-AppPatch-1.0.13.zip",
        "patch_size": 5_872_026,
        "patch_sha256": "a" * 64,
        "deps_hashes": {"Full": "a1b2c3d4e5f60718", "Lite": "fedcba9876543210"},
        "min_launcher_schema": 1,
    }

    class _FakeManifestClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, headers=None):
            return SimpleNamespace(status_code=200, json=lambda: dict(manifest))

    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release))
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeManifestClient())

    client = TestClient(app)
    st = client.get("/api/system/update").json()
    assert st["update_available"] is True
    assert st["can_auto_update"] is True
    assert st["update_kind"] == "patch"
    assert st["asset_name"] == "Slushay-AppPatch-1.0.13.zip"
    assert st["asset_size"] == 5_872_026
    assert st["full_asset_size"] == 135_000_000

    # Verify start_update dispatches to _run_windows_patch_update
    dispatched: list[tuple[object, dict]] = []

    class _ImmediateThread:
        def __init__(self, target, args=(), **kwargs):
            self._target = target
            self._args = args

        def start(self):
            dispatched.append((self._target, self._args[0]))

    monkeypatch.setattr(updater.threading, "Thread", _ImmediateThread)
    updater.start_update(force_refresh=False)
    assert len(dispatched) == 1
    assert dispatched[0][0] is updater._run_windows_patch_update
    assert dispatched[0][1]["update_kind"] == "patch"
    assert dispatched[0][1]["_patch_expected_sha256"] == "a" * 64


def test_windows_patch_falls_back_to_full_on_deps_mismatch_or_legacy_install(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    release = _make_patch_release(version="1.0.13", include_full_exe=True, full_size=135_000_000)
    manifest = {
        "schema": 1,
        "version": "1.0.13",
        "patch_asset": "Slushay-AppPatch-1.0.13.zip",
        "patch_size": 5_872_026,
        "patch_sha256": "b" * 64,
        "deps_hashes": {"Full": "aaaaaaaaaaaaaaaa", "Lite": "bbbbbbbbbbbbbbbb"},
        "min_launcher_schema": 1,
    }
    net_calls = 0

    class _FakeManifestClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, headers=None):
            nonlocal net_calls
            net_calls += 1
            return SimpleNamespace(status_code=200, json=lambda: dict(manifest))

    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release))
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeManifestClient())

    # 1. deps_hash mismatch -> fallback to full .exe
    _setup_patch_capable_install(tmp_path / "mismatch", monkeypatch, deps_hash="1111111111111111", patch_schema=1)
    st_mismatch = updater.public_update_status()
    assert st_mismatch["update_kind"] == "full"
    assert st_mismatch["asset_name"] == "Slushay-Setup-1.0.13-Full.exe"
    assert st_mismatch["asset_size"] == 135_000_000
    assert st_mismatch["can_auto_update"] is True
    assert net_calls == 1

    # 2. Legacy <=1.0.12 build_meta.json missing deps_hash & patch_schema -> fallback without fetching manifest
    updater._CACHE["patch_manifest_url"] = ""
    updater._CACHE["patch_manifest"] = None
    updater._CACHE["patch_manifest_fetched_at"] = 0.0
    _setup_patch_capable_install(
        tmp_path / "legacy",
        monkeypatch,
        deps_hash=None,
        patch_schema=None,
        with_applier=False,
    )
    st_legacy = updater.public_update_status()
    assert st_legacy["update_kind"] == "full"
    assert st_legacy["asset_name"] == "Slushay-Setup-1.0.13-Full.exe"
    assert st_legacy["can_auto_update"] is True
    assert net_calls == 1


def test_patch_only_release_disables_auto_update_with_guidance_for_incompatible_install(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_patch_capable_install(
        tmp_path / "legacy-only",
        monkeypatch,
        version="1.0.12",
        deps_hash=None,
        patch_schema=None,
        with_applier=False,
    )
    release = _make_patch_release(version="1.0.13", include_full_exe=False)
    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release))

    client = TestClient(app)
    st = client.get("/api/system/update").json()
    assert st["update_available"] is True
    assert st["can_auto_update"] is False
    assert st["asset_name"] == ""
    assert "GitHub Releases" in st["message"]

    resp = client.post("/api/system/update/apply", json={})
    assert resp.status_code == 400
    assert "GitHub Releases" in resp.json().get("detail", "")


def test_run_windows_patch_update_validates_sha256_zip_safety_backups_db_and_launches_runner(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    install_dir = _setup_patch_capable_install(tmp_path / "app", monkeypatch)

    valid_zip = _make_patch_zip_bytes(
        {
            "backend/app/main.py": b"print('ok')\n",
            "frontend/dist/index.html": b"<html>ok</html>",
            "launcher/apply_patch.py": b"# v1.0.13\n",
        }
    )
    evil_zip = _make_patch_zip_bytes(
        {
            "backend/app/main.py": b"print('ok')\n",
            "frontend/dist/index.html": b"<html>ok</html>",
            "../evil.txt": b"pwned",
        }
    )
    symlink_zip = _make_patch_zip_bytes(
        {
            "backend/app/main.py": b"print('ok')\n",
            "frontend/dist/index.html": b"<html>ok</html>",
        },
        symlink_entry="backend/app/link.py",
    )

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
        def __init__(self, data: bytes, sums_body: str):
            self._data = data
            self._sums = sums_body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method: str, url: str, headers=None):
            return _FakeStream(self._data)

        def get(self, url: str, headers=None):
            return SimpleNamespace(status_code=200, text=self._sums)

    launched_calls: list[dict[str, object]] = []
    monkeypatch.setattr(updater, "_launch_windows_patch_applier", lambda **kw: launched_calls.append(kw))

    def _status_for(data: bytes, expected_manifest_sha: str) -> dict[str, object]:
        return {
            "current_version": "1.0.12",
            "latest_version": "1.0.13",
            "variant": "Full",
            "update_kind": "patch",
            "asset_name": "Slushay-AppPatch-1.0.13.zip",
            "asset_size": len(data),
            "_asset_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.13/Slushay-AppPatch-1.0.13.zip",
            "_sums_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.13/SHA256SUMS.txt",
            "_patch_expected_sha256": expected_manifest_sha,
            "_target_deps_hash": "a1b2c3d4e5f60718",
        }

    # 1. Tampered SHA-256 aborts cleanly and never launches applier
    valid_sha = hashlib.sha256(valid_zip).hexdigest()
    bad_sums = ("0" * 64) + "  Slushay-AppPatch-1.0.13.zip\n"
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient(valid_zip, bad_sums))
    updater._run_windows_patch_update(_status_for(valid_zip, valid_sha))
    snap = updater._get_job_snapshot()
    assert snap["state"] == "error" and "SHA-256" in snap["error"]
    assert launched_calls == []

    # 2. Zip with ../evil.txt traversal aborts even with matching SHA-256
    evil_sha = hashlib.sha256(evil_zip).hexdigest()
    evil_sums = f"{evil_sha}  Slushay-AppPatch-1.0.13.zip\n"
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient(evil_zip, evil_sums))
    updater._run_windows_patch_update(_status_for(evil_zip, evil_sha))
    snap_evil = updater._get_job_snapshot()
    assert snap_evil["state"] == "error" and "不安全路径" in snap_evil["error"]
    assert launched_calls == []

    # 3. Symlink entry is rejected by _validate_patch_zip
    sym_path = tmp_path / "sym.zip"
    sym_path.write_bytes(symlink_zip)
    with pytest.raises(ValueError, match="软链接"):
        updater._validate_patch_zip(sym_path)

    # 4. Valid zip backs up SQLite DB and launches applier with exact contract kwargs
    valid_sums = f"{valid_sha}  Slushay-AppPatch-1.0.13.zip\n"
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _FakeClient(valid_zip, valid_sums))
    updater._run_windows_patch_update(_status_for(valid_zip, valid_sha))
    snap_ok = updater._get_job_snapshot()
    assert snap_ok["state"] == "restarting"
    assert snap_ok["progress"] == 92
    assert (isolated_update_env.parent / "backups" / "pre-update-v1.0.13.db").is_file()
    assert len(launched_calls) == 1
    call = launched_calls[0]
    assert call["install_dir"] == install_dir
    assert call["user_root"] == isolated_update_env.parent.parent
    assert call["target_version"] == "1.0.13"
    assert call["variant"] == "Full"
    assert call["deps_hash"] == "a1b2c3d4e5f60718"
    assert Path(call["patch_zip"]).is_file()
    assert str(call["log_path"]).endswith("Slushay-AppPatch-1.0.13.patch.log")

    # 5. Verify _launch_windows_patch_applier copies runner and passes exact CLI contract
    monkeypatch.undo()
    install_dir2 = _setup_patch_capable_install(tmp_path / "app2", monkeypatch)
    popen_cmds: list[list[str]] = []

    def _fake_popen(cmd, **kwargs):
        popen_cmds.append(list(cmd))
        return SimpleNamespace(pid=12345)

    monkeypatch.setattr(updater.subprocess, "Popen", _fake_popen)
    patch_zip = tmp_path / "updates" / "Slushay-AppPatch-1.0.13.zip"
    patch_zip.parent.mkdir(parents=True, exist_ok=True)
    patch_zip.write_bytes(valid_zip)
    updater._launch_windows_patch_applier(
        patch_zip=patch_zip,
        install_dir=install_dir2,
        user_root=tmp_path,
        target_version="1.0.13",
        variant="Full",
        deps_hash="a1b2c3d4e5f60718",
    )
    assert (patch_zip.parent / "apply_patch_runner.py").is_file()
    assert len(popen_cmds) == 1
    cmd = popen_cmds[0]
    assert cmd[0].endswith("pythonw.exe")
    assert cmd[1] == "-I"
    assert cmd[2] == str(patch_zip.parent / "apply_patch_runner.py")
    assert "--install-dir" in cmd and str(install_dir2) in cmd
    assert "--user-root" in cmd and str(tmp_path) in cmd
    assert "--patch-zip" in cmd and str(patch_zip) in cmd
    assert "--target-version" in cmd and "1.0.13" in cmd
    assert "--variant" in cmd and "Full" in cmd
    assert "--deps-hash" in cmd and "a1b2c3d4e5f60718" in cmd
    assert "--log" in cmd and str(patch_zip.with_suffix(".patch.log")) in cmd


def test_patch_manifest_is_cached_within_ttl_without_repeated_network_calls(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_patch_capable_install(tmp_path, monkeypatch)
    release = _make_patch_release(version="1.0.13")
    manifest = {
        "schema": 1,
        "version": "1.0.13",
        "patch_asset": "Slushay-AppPatch-1.0.13.zip",
        "patch_size": 5_872_026,
        "patch_sha256": "c" * 64,
        "deps_hashes": {"Full": "a1b2c3d4e5f60718", "Lite": "fedcba9876543210"},
        "min_launcher_schema": 1,
    }
    fetch_count = 0

    class _CountingClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, headers=None):
            nonlocal fetch_count
            fetch_count += 1
            return SimpleNamespace(status_code=200, json=lambda: dict(manifest))

    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(release))
    monkeypatch.setattr(updater.httpx, "Client", lambda **kw: _CountingClient())

    st1 = updater.public_update_status(force=False)
    st2 = updater.public_update_status(force=False)
    st3 = updater.public_update_status(force=False)
    assert st1["update_kind"] == "patch"
    assert st2["update_kind"] == "patch"
    assert st3["update_kind"] == "patch"
    assert fetch_count == 1

    # Explicit force=True bypasses TTL cache
    st4 = updater.public_update_status(force=True)
    assert st4["update_kind"] == "patch"
    assert fetch_count == 2


def test_deferred_restart_requires_confirmation_and_rechecks_bytes(isolated_update_env, monkeypatch):
    import threading

    path = isolated_update_env.parent / "patch.zip"
    path.write_bytes(b"original")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    waiting = threading.Event()
    signal = threading.Event()
    monkeypatch.setattr(updater, "_RESTART", signal)
    monkeypatch.setattr(updater, "_PENDING", {"latest_version": "1.2.3", "_asset_url": "private"})
    errors = []

    def worker():
        try:
            updater._await_restart({"_defer_restart": True}, path, digest)
        except RuntimeError as exc:
            errors.append(str(exc))

    original = updater._set_job_state

    def observe(state, *args, **kwargs):
        original(state, *args, **kwargs)
        if state == "ready":
            waiting.set()

    monkeypatch.setattr(updater, "_set_job_state", observe)
    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert waiting.wait(2)
    status = updater.start_update()
    assert status["state"] == "ready" and "_asset_url" not in status
    assert not signal.is_set()
    path.write_bytes(b"changed")
    updater.start_update(restart=True)
    thread.join(2)
    assert not thread.is_alive()
    assert errors and "重新下载" in errors[0]
    original("idle", 0)


def _make_local_patch_zip_bytes(
    *,
    version: str = "1.0.3",
    deps_hashes: dict[str, str] | None = None,
    min_launcher_schema: int = 1,
    include_manifest: bool = True,
    extra_entries: dict[str, bytes] | None = None,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("backend/app/version.py", f'APP_VERSION = "{version}"\n')
        zf.writestr("frontend/dist/index.html", "<!doctype html><html></html>")
        if include_manifest:
            manifest = {
                "schema": 1,
                "version": version,
                "patch_asset": f"Slushay-AppPatch-{version}.zip",
                "deps_hashes": deps_hashes if deps_hashes is not None else {"Full": "abc1234567890def", "Lite": "lite1234567890ab"},
                "min_launcher_schema": min_launcher_schema,
            }
            zf.writestr("patch_manifest.json", json.dumps(manifest))
        for name, data in (extra_entries or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_import_local_patch_offline_happy_path_and_restart_apply(isolated_update_env: Path, tmp_path: Path, monkeypatch):
    import threading

    applier = tmp_path / "apply_patch.py"
    applier.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("SLUSHAY_DEPS_HASH", "abc1234567890def")
    monkeypatch.setenv("SLUSHAY_PATCH_SCHEMA", "1")
    monkeypatch.setenv("SLUSHAY_PATCH_APPLIER", str(applier))
    # Simulate completely offline environment (GitHub unreachable)
    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: None)

    launched_done = threading.Event()
    launched_calls: list[dict[str, object]] = []

    def _fake_launch(**kwargs):
        launched_calls.append(kwargs)
        launched_done.set()
        return None

    monkeypatch.setattr(updater, "_launch_windows_patch_applier", _fake_launch)

    client = TestClient(app)
    patch_bytes = _make_local_patch_zip_bytes(version="1.0.3")
    res = client.post(
        "/api/system/update/import-patch",
        files={"file": ("Slushay-AppPatch-1.0.3.zip", patch_bytes, "application/zip")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["state"] == "ready"
    assert body["progress"] == 100
    assert body["latest_version"] == "1.0.3"
    assert body["target_version"] == "1.0.3"
    assert body["update_kind"] == "patch"
    assert body["update_available"] is True
    assert "_local_patch_path" not in body

    staged_zip = isolated_update_env.parent.parent / "updates" / "Slushay-AppPatch-1.0.3.zip"
    assert staged_zip.is_file()
    assert list((isolated_update_env.parent.parent / "updates").glob(".import-*.part")) == []

    # Trigger deferred restart -> backs up DB & launches patch applier without touching GitHub
    apply_res = client.post("/api/system/update/apply?restart=true")
    assert apply_res.status_code == 200
    assert apply_res.json()["state"] == "restarting"
    assert launched_done.wait(3)
    assert len(launched_calls) == 1
    assert launched_calls[0]["patch_zip"] == staged_zip
    assert launched_calls[0]["target_version"] == "1.0.3"
    assert launched_calls[0]["deps_hash"] == "abc1234567890def"
    assert (isolated_update_env.parent / "backups" / "pre-update-v1.0.3.db").is_file()


def test_import_local_patch_rejects_invalid_and_tampered_archives(isolated_update_env: Path, tmp_path: Path, monkeypatch):
    applier = tmp_path / "apply_patch.py"
    applier.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("SLUSHAY_DEPS_HASH", "abc1234567890def")
    monkeypatch.setenv("SLUSHAY_PATCH_SCHEMA", "1")
    monkeypatch.setenv("SLUSHAY_PATCH_APPLIER", str(applier))

    client = TestClient(app)

    # 1. Wrong extension
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("Slushay-Setup-1.0.3-Full.exe", b"MZ123", "application/octet-stream")},
    )
    assert r.status_code == 400 and ".zip" in r.json()["detail"]

    # 2. Missing inner patch_manifest.json
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(include_manifest=False), "application/zip")},
    )
    assert r.status_code == 400 and "patch_manifest.json" in r.json()["detail"]

    # 3. Same version or downgrade rejected
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(version="1.0.2"), "application/zip")},
    )
    assert r.status_code == 400 and "一致" in r.json()["detail"]

    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(version="1.0.1"), "application/zip")},
    )
    assert r.status_code == 400 and "降级" in r.json()["detail"]

    # 4. Incompatible deps_hash rejected
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(version="1.0.3", deps_hashes={"Full": "0000000000000000"}), "application/zip")},
    )
    assert r.status_code == 400 and "依赖不兼容" in r.json()["detail"]

    # 5. Path traversal entry rejected
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(version="1.0.3", extra_entries={"../evil.txt": b"boom"}), "application/zip")},
    )
    assert r.status_code == 400 and "不安全路径" in r.json()["detail"]

    # 6. Non-windows_installer mode rejected
    monkeypatch.setenv("SLUSHAY_INSTALL_MODE", "git_source")
    r = client.post(
        "/api/system/update/import-patch",
        files={"file": ("patch.zip", _make_local_patch_zip_bytes(version="1.0.3"), "application/zip")},
    )
    assert r.status_code == 400 and "Windows 安装版" in r.json()["detail"]

    # 7. Zero leftover .part files
    updates_dir = isolated_update_env.parent.parent / "updates"
    assert list(updates_dir.glob(".import-*.part")) == []


def test_import_local_patch_aborts_if_file_tampered_before_restart(isolated_update_env: Path, tmp_path: Path, monkeypatch):
    applier = tmp_path / "apply_patch.py"
    applier.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("SLUSHAY_DEPS_HASH", "abc1234567890def")
    monkeypatch.setenv("SLUSHAY_PATCH_SCHEMA", "1")
    monkeypatch.setenv("SLUSHAY_PATCH_APPLIER", str(applier))

    launched = []
    monkeypatch.setattr(updater, "_launch_windows_patch_applier", lambda **kw: launched.append(kw))

    client = TestClient(app)
    res = client.post(
        "/api/system/update/import-patch",
        files={"file": ("Slushay-AppPatch-1.0.3.zip", _make_local_patch_zip_bytes(version="1.0.3"), "application/zip")},
    )
    assert res.status_code == 200
    staged_zip = isolated_update_env.parent.parent / "updates" / "Slushay-AppPatch-1.0.3.zip"
    staged_zip.write_bytes(b"tampered-after-import")

    with updater._STATE_LOCK:
        pending = dict(updater._PENDING)
    updater._run_ready_local_patch_apply(pending)
    snap = updater._get_job_snapshot()
    assert snap["state"] == "error"
    assert "发生变化" in snap["error"]
    assert launched == []


def test_windows_updater_waits_when_release_only_has_macos_assets(
    isolated_update_env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup_patch_capable_install(tmp_path / "win-wait", monkeypatch, version="1.0.25")
    macos_only_release = {
        "tag_name": "v1.0.26",
        "version": "1.0.26",
        "name": "Слушай v1.0.26",
        "body": "",
        "notes_summary": "local storage",
        "html_url": "https://github.com/Vania-YUE/slushay/releases/tag/v1.0.26",
        "published_at": "2026-12-31T12:12:00Z",
        "assets": [
            {
                "name": "slushay-macos-bundle.tar.gz",
                "size": 123456,
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.26/slushay-macos-bundle.tar.gz",
            },
            {
                "name": "SHA256SUMS.txt",
                "size": 256,
                "browser_download_url": "https://github.com/Vania-YUE/slushay/releases/download/v1.0.26/SHA256SUMS.txt",
            },
        ],
    }
    monkeypatch.setattr(updater, "fetch_latest_release", lambda force=False: dict(macos_only_release))

    st = updater.public_update_status()
    assert st["update_available"] is False
    assert st["can_auto_update"] is True
    assert st["message"] == ""


def test_git_source_update_transitions_to_ready_and_triggers_real_restart(
    isolated_update_env: Path, monkeypatch: pytest.MonkeyPatch
):
    assert updater._detect_git_source_bind(["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8769"]) == ("127.0.0.1", 8769)
    assert updater._detect_git_source_bind(["python", "-c", "uvicorn.run('app.main:app',host='127.0.0.1',port=8770)"]) == ("127.0.0.1", 8770)
    assert updater._detect_git_source_bind(["uvicorn", "--host=evil.com", "--port=99999"]) == ("127.0.0.1", 8765)

    monkeypatch.setenv("SLUSHAY_INSTALL_MODE", "git_source")
    monkeypatch.setenv("SLUSHAY_APP_VERSION", "1.0.25")

    class _FakeCompleted:
        def __init__(self, stdout: str = ""):
            self.returncode = 0
            self.stdout = stdout
            self.stderr = ""

    def _fake_run_cmd(args, cwd, timeout=180):
        if args[:2] == ["git", "status"]:
            return _FakeCompleted("")
        if args[:2] == ["git", "rev-parse"]:
            return _FakeCompleted("aaaa111")
        return _FakeCompleted("")

    monkeypatch.setattr(updater, "_run_cmd", _fake_run_cmd)
    import threading
    restarted = threading.Event()
    captured: list[dict] = []

    def _fake_launch(**kw):
        captured.append(kw)
        restarted.set()

    monkeypatch.setattr(updater, "_launch_git_source_restart_helper", _fake_launch)

    updater._run_git_source_update({"latest_version": "1.0.27", "install_mode": "git_source"})
    snap = updater._get_job_snapshot()
    assert snap["state"] == "ready"
    assert snap["target_version"] == "1.0.27"

    client = TestClient(app)
    resp = client.post("/api/system/update/apply?restart=true")
    assert resp.status_code == 200
    assert resp.json()["state"] == "restarting"
    assert restarted.wait(3.0)
    assert len(captured) == 1
    assert captured[0]["port"] == 8765
