#!/usr/bin/env python3
"""Consistent online SQLite hot backup with integrity_check, gzip compression, and optional S3 upload."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"


def _default_db_path() -> Path:
    raw = os.environ.get("SLUSHAY_DB_PATH", "").strip()
    if not raw:
        return ROOT_DIR / "data" / "slushay.db"
    p = Path(raw)
    return p if p.is_absolute() else (ROOT_DIR / p)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _prune_old_backups(backup_dir: Path, stem: str, keep_local: int) -> list[str]:
    if keep_local <= 0:
        return []
    candidates = sorted(
        (
            p
            for p in backup_dir.iterdir()
            if p.is_file() and p.name.startswith(f"{stem}-hot-") and (p.name.endswith(".db") or p.name.endswith(".db.gz"))
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed: list[str] = []
    for old in candidates[keep_local:]:
        try:
            old.unlink(missing_ok=True)
            removed.append(old.name)
        except OSError:
            continue
    return removed


def _upload_to_s3(local_path: Path, s3_prefix: str, compressed: bool) -> str | None:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.services.object_storage import get_storage, is_s3_configured

    if not is_s3_configured():
        return None
    prefix = s3_prefix.strip().strip("/")
    key = f"{prefix}/{local_path.name}" if prefix else local_path.name
    content_type = "application/gzip" if compressed else "application/x-sqlite3"
    get_storage().put_file(key, local_path, content_type=content_type)
    return key


def hot_backup_sqlite(
    db_path: Path | str,
    backup_dir: Path | str | None = None,
    *,
    compress: bool = True,
    keep_local: int = 14,
    upload_s3: bool = False,
    s3_prefix: str = "backups/db",
) -> dict[str, Any]:
    src_path = Path(db_path).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {src_path}")

    out_dir = Path(backup_dir).resolve() if backup_dir is not None else (src_path.parent / "backups")
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    raw_dest = out_dir / f"{src_path.stem}-hot-{stamp}.db"

    src_conn = sqlite3.connect(str(src_path), timeout=30.0)
    dst_conn = sqlite3.connect(str(raw_dest))
    try:
        src_conn.execute("PRAGMA busy_timeout = 30000;")
        src_conn.backup(dst_conn)
        check_row = dst_conn.execute("PRAGMA integrity_check").fetchone()
        integrity = str(check_row[0]) if check_row else "unknown"
        if integrity.lower() != "ok":
            raise RuntimeError(f"SQLite integrity_check failed: {integrity}")
    except Exception:
        dst_conn.close()
        raw_dest.unlink(missing_ok=True)
        raise
    finally:
        src_conn.close()
        try:
            dst_conn.close()
        except Exception:
            pass

    final_path = raw_dest
    if compress:
        gz_path = raw_dest.with_suffix(".db.gz")
        with raw_dest.open("rb") as f_in, gzip.open(gz_path, "wb", compresslevel=6) as f_out:
            shutil.copyfileobj(f_in, f_out, length=256 * 1024)
        raw_dest.unlink(missing_ok=True)
        final_path = gz_path

    sha256 = _sha256_file(final_path)
    size_bytes = final_path.stat().st_size

    s3_key: str | None = None
    if upload_s3:
        s3_key = _upload_to_s3(final_path, s3_prefix=s3_prefix, compressed=compress)

    pruned = _prune_old_backups(out_dir, src_path.stem, keep_local)
    return {
        "ok": True,
        "source": str(src_path),
        "backup_path": str(final_path),
        "size_bytes": size_bytes,
        "sha256": sha256,
        "integrity": "ok",
        "compressed": compress,
        "s3_key": s3_key,
        "pruned": pruned,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Online SQLite hot backup for Slushay")
    parser.add_argument("--db", type=Path, default=_default_db_path(), help="Path to SQLite database file")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory to store backup files")
    parser.add_argument("--no-compress", action="store_true", help="Keep uncompressed .db file instead of .db.gz")
    parser.add_argument("--keep", type=int, default=14, help="Number of local backups to retain (0 disables pruning)")
    parser.add_argument("--upload-s3", action="store_true", help="Upload backup to configured S3 bucket")
    parser.add_argument("--s3-prefix", default="backups/db", help="S3 key prefix for uploaded backups")
    parser.add_argument("--json", action="store_true", help="Emit JSON result to stdout")
    args = parser.parse_args(argv)

    result = hot_backup_sqlite(
        args.db,
        args.out_dir,
        compress=not args.no_compress,
        keep_local=args.keep,
        upload_s3=args.upload_s3,
        s3_prefix=args.s3_prefix,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            f"[OK] backup={result['backup_path']} size={result['size_bytes']} "
            f"sha256={result['sha256'][:12]} s3={result['s3_key'] or 'skipped'}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
