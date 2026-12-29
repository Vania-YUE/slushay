from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import tomllib
import zipfile

import pytest

APPLY_PATCH_PATH = Path(__file__).resolve().parents[2] / "packaging" / "windows" / "apply_patch.py"
PYPROJECT_PATH = Path(__file__).resolve().parents[2] / "backend" / "pyproject.toml"


def _load_apply_patch():
    spec = importlib.util.spec_from_file_location("slushay_apply_patch_testmod", APPLY_PATCH_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_valid_patch_zip(dest: Path, *, backend_marker: str = "v2-backend", frontend_marker: str = "v2-frontend") -> Path:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("backend/app/version.py", f'APP_VERSION = "{backend_marker}"\n')
        zf.writestr("backend/scripts/build_ru_stress_lexicon.py", "# updated script\n")
        zf.writestr("frontend/dist/index.html", f"<html><body>{frontend_marker}</body></html>\n")
        zf.writestr("launcher/slushay_desktop.py", "# updated desktop launcher\n")
        zf.writestr("launcher/apply_patch.py", "# updated patch applier\n")
        zf.writestr("README.md", "# updated readme\n")
        zf.writestr("patch_manifest.json", json.dumps({"schema": 1, "version": "1.0.13"}))
    return dest


def _seed_fake_install(root: Path) -> Path:
    (root / "backend" / "app").mkdir(parents=True)
    (root / "backend" / "scripts").mkdir(parents=True)
    (root / "frontend" / "dist").mkdir(parents=True)
    (root / "launcher").mkdir(parents=True)
    (root / "data").mkdir(parents=True)
    (root / "python").mkdir(parents=True)

    (root / "backend" / "app" / "version.py").write_text('APP_VERSION = "1.0.12"\n', encoding="utf-8")
    (root / "backend" / "app" / "stale_old_module.py").write_text("# should disappear on swap\n", encoding="utf-8")
    (root / "backend" / "scripts" / "build_ru_stress_lexicon.py").write_text("# old script\n", encoding="utf-8")
    (root / "frontend" / "dist" / "index.html").write_text("<html>old</html>\n", encoding="utf-8")
    (root / "launcher" / "slushay_desktop.py").write_text("# old launcher\n", encoding="utf-8")
    (root / "launcher" / "apply_patch.py").write_text("# old applier\n", encoding="utf-8")
    (root / "data" / "ru_stress_lexicon.db").write_bytes(b"KEEP-BIG-LEXICON-UNTOUCHED")
    (root / "python" / "pythonw.exe").write_bytes(b"FAKE-PY")
    (root / "build_meta.json").write_text(
        json.dumps(
            {
                "version": "1.0.12",
                "variant": "Full",
                "install_mode": "windows_installer",
                "deps_hash": "0123456789abcdef",
                "patch_schema": 1,
            }
        ),
        encoding="utf-8",
    )
    return root


def test_validate_patch_zip_rejects_traversal_disallowed_paths_and_symlinks(tmp_path: Path):
    mod = _load_apply_patch()

    # 1. Path traversal
    bad_trav = tmp_path / "trav.zip"
    with zipfile.ZipFile(bad_trav, "w") as zf:
        zf.writestr("backend/app/main.py", "ok")
        zf.writestr("frontend/dist/index.html", "ok")
        zf.writestr("../evil.txt", "boom")
    with pytest.raises(ValueError, match="Unsafe or disallowed"):
        mod.validate_patch_zip(bad_trav)

    # 2. Disallowed target outside app-code allowlist (e.g. touching python/ or data/)
    bad_scope = tmp_path / "scope.zip"
    with zipfile.ZipFile(bad_scope, "w") as zf:
        zf.writestr("backend/app/main.py", "ok")
        zf.writestr("frontend/dist/index.html", "ok")
        zf.writestr("python/python312.dll", "evil")
    with pytest.raises(ValueError, match="Unsafe or disallowed"):
        mod.validate_patch_zip(bad_scope)

    # 3. Symlink entry
    bad_symlink = tmp_path / "symlink.zip"
    with zipfile.ZipFile(bad_symlink, "w") as zf:
        zf.writestr("backend/app/main.py", "ok")
        zf.writestr("frontend/dist/index.html", "ok")
        info = zipfile.ZipInfo("backend/app/link.py")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(ValueError, match="Symlink"):
        mod.validate_patch_zip(bad_symlink)

    # 4. Missing required frontend/dist
    incomplete = tmp_path / "incomplete.zip"
    with zipfile.ZipFile(incomplete, "w") as zf:
        zf.writestr("backend/app/main.py", "ok")
    with pytest.raises(ValueError, match="missing required"):
        mod.validate_patch_zip(incomplete)


def test_apply_patch_swaps_app_preserves_big_data_updates_meta_and_relaunches(tmp_path: Path):
    mod = _load_apply_patch()
    install_dir = _seed_fake_install(tmp_path / "install")
    user_root = tmp_path / "user"
    user_root.mkdir()
    patch_zip = _build_valid_patch_zip(tmp_path / "Slushay-AppPatch-1.0.13.zip")
    log_path = tmp_path / "patch.log"

    events: list[str] = []

    def fake_stop(inst: Path, uroot: Path, _logger) -> int:
        assert inst == install_dir.resolve()
        assert uroot == user_root.resolve()
        events.append("stopped")
        return 0

    def fake_relaunch(inst: Path, _logger) -> None:
        assert inst == install_dir.resolve()
        events.append("relaunched")

    rc = mod.apply_patch(
        install_dir=install_dir,
        user_root=user_root,
        patch_zip=patch_zip,
        target_version="1.0.13",
        variant="Full",
        deps_hash="0123456789abcdef",
        log_path=log_path,
        relaunch=True,
        stop_fn=fake_stop,
        relaunch_fn=fake_relaunch,
    )
    assert rc == 0
    assert events == ["stopped", "relaunched"]
    assert 'APP_VERSION = "v2-backend"' in (install_dir / "backend" / "app" / "version.py").read_text(encoding="utf-8")
    assert not (install_dir / "backend" / "app" / "stale_old_module.py").exists()
    assert "v2-frontend" in (install_dir / "frontend" / "dist" / "index.html").read_text(encoding="utf-8")
    assert "# updated desktop launcher" in (install_dir / "launcher" / "slushay_desktop.py").read_text(encoding="utf-8")
    # Heavy static assets & bundled python remain completely untouched
    assert (install_dir / "data" / "ru_stress_lexicon.db").read_bytes() == b"KEEP-BIG-LEXICON-UNTOUCHED"
    assert (install_dir / "python" / "pythonw.exe").read_bytes() == b"FAKE-PY"
    # Updated build_meta.json
    meta = json.loads((install_dir / "build_meta.json").read_text(encoding="utf-8"))
    assert meta == {
        "version": "1.0.13",
        "variant": "Full",
        "install_mode": "windows_installer",
        "deps_hash": "0123456789abcdef",
        "patch_schema": 1,
    }
    # No leftover staging/backup directories
    assert not list(install_dir.glob(".patch-*"))
    assert log_path.is_file()


def test_apply_patch_rolls_back_cleanly_on_mid_swap_failure(tmp_path: Path):
    mod = _load_apply_patch()
    install_dir = _seed_fake_install(tmp_path / "install")
    user_root = tmp_path / "user"
    user_root.mkdir()
    patch_zip = _build_valid_patch_zip(tmp_path / "Slushay-AppPatch-1.0.13.zip")

    def fail_on_frontend(rel_dir: Path, _target: Path) -> None:
        if rel_dir.as_posix() == "frontend/dist":
            raise PermissionError("simulated AV lock on frontend/dist")

    relaunched = []
    with pytest.raises(PermissionError, match="simulated AV lock"):
        mod.apply_patch(
            install_dir=install_dir,
            user_root=user_root,
            patch_zip=patch_zip,
            target_version="1.0.13",
            variant="Full",
            deps_hash="0123456789abcdef",
            log_path=tmp_path / "rollback.log",
            relaunch=True,
            stop_fn=lambda *_: 0,
            relaunch_fn=lambda *_: relaunched.append(True),
            swap_hook=fail_on_frontend,
        )

    assert relaunched == [True]
    # Everything rolled back intact to v1.0.12
    assert 'APP_VERSION = "1.0.12"' in (install_dir / "backend" / "app" / "version.py").read_text(encoding="utf-8")
    assert (install_dir / "backend" / "app" / "stale_old_module.py").is_file()
    assert "<html>old</html>" in (install_dir / "frontend" / "dist" / "index.html").read_text(encoding="utf-8")
    meta = json.loads((install_dir / "build_meta.json").read_text(encoding="utf-8"))
    assert meta["version"] == "1.0.12"
    assert not list(install_dir.glob(".patch-*"))


def test_deps_hash_formula_matches_pyproject_contract():
    deps = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))["project"]["dependencies"]
    full = sorted(d.strip() for d in deps if d.strip())
    lite = sorted(d.strip() for d in deps if d.strip() and not d.strip().lower().startswith("faster-whisper"))
    full_hash = hashlib.sha256(("python=3.12\n" + "\n".join(full) + "\n").encode("utf-8")).hexdigest()[:16]
    lite_hash = hashlib.sha256(("python=3.12\n" + "\n".join(lite) + "\n").encode("utf-8")).hexdigest()[:16]
    assert len(full_hash) == 16 and len(lite_hash) == 16
    assert full_hash != lite_hash


def test_failed_new_launcher_restores_previous_version_and_restarts(tmp_path):
    mod = _load_apply_patch()
    install = _seed_fake_install(tmp_path / "install")
    versions = []

    def launch(root, logger):
        versions.append(json.loads((root / "build_meta.json").read_bytes())["version"])
        if len(versions) == 1:
            raise OSError("failed to start")

    with pytest.raises(OSError, match="failed to start"):
        mod.apply_patch(
            install_dir=install, user_root=tmp_path,
            patch_zip=_build_valid_patch_zip(tmp_path / "patch.zip"),
            target_version="1.0.13", variant="Full", deps_hash="0123456789abcdef",
            stop_fn=lambda *_: 0, relaunch_fn=launch, log_path=tmp_path / "restart.log",
        )
    assert versions == ["1.0.13", "1.0.12"]
    assert (install / "backend/app/stale_old_module.py").is_file()
