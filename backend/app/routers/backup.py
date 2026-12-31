from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.db import (
    checkpoint_db,
    detect_alternate_local_dbs,
    export_backup,
    get_conn,
    merge_local_db,
    resolve_db_path,
    restore_backup,
    snapshot_db,
    utc_now,
)
from app.routers import auth
from app.schemas import BackupRestoreRequest
from app.tenancy import local_mode

router = APIRouter(prefix="/api/backup", tags=["backup"])


class LocalMergeRequest(BaseModel):
    source_path: str


@router.get("/storage")
def api_storage_info():
    with get_conn() as conn:
        video_count = int(conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0])
        sentence_count = int(conn.execute("SELECT COUNT(*) FROM sentences").fetchone()[0])
        corpus_count = int(conn.execute("SELECT COUNT(*) FROM corpus_items").fetchone()[0])
        lemma_count = int(conn.execute("SELECT COUNT(*) FROM lemmas").fetchone()[0])
    is_local = local_mode()
    payload = {
        "local_mode": is_local,
        "video_count": video_count,
        "sentence_count": sentence_count,
        "corpus_count": corpus_count,
        "lemma_count": lemma_count,
    }
    if is_local:
        db_path, storage_mode = resolve_db_path()
        wal_path = db_path.parent / f"{db_path.name}-wal"
        payload.update(
            {
                "storage_mode": storage_mode,
                "db_path": str(db_path),
                "data_dir": str(db_path.parent),
                "backup_dir": str(db_path.parent / "backups"),
                "db_size_bytes": db_path.stat().st_size if db_path.is_file() else 0,
                "wal_size_bytes": wal_path.stat().st_size if wal_path.is_file() else 0,
                "alternate_dbs": detect_alternate_local_dbs(db_path),
            }
        )
    return payload


@router.post("/merge-local", dependencies=[Depends(auth.admin)])
def api_merge_local_db(payload: LocalMergeRequest):
    if not local_mode():
        raise HTTPException(status_code=403, detail="仅本地单机模式支持合并本地数据库")
    db_path, _ = resolve_db_path()
    allowed = detect_alternate_local_dbs(db_path)
    matched = next((item for item in allowed if item["path"] == payload.source_path), None)
    if not matched:
        raise HTTPException(status_code=400, detail="未在已检测的本地数据库列表中找到该路径")
    try:
        return merge_local_db(Path(matched["path"]), db_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/snapshot", dependencies=[Depends(auth.admin)])
def api_create_snapshot():
    if not local_mode():
        raise HTTPException(status_code=403, detail="仅本地单机模式支持数据库快照")
    db_path, _ = resolve_db_path()
    checkpoint_db(db_path)
    dest = snapshot_db(db_path, label="manual")
    if not dest:
        raise HTTPException(status_code=404, detail="当前尚无本地数据库文件")
    return {
        "created": True,
        "path": str(dest),
        "filename": dest.name,
        "size_bytes": dest.stat().st_size,
        "created_at": utc_now(),
    }


@router.get("/export")
def api_export_backup():
    return export_backup()


@router.post("/restore")
def api_restore_backup(payload: BackupRestoreRequest):
    try:
        counts = restore_backup(payload.model_dump())
        return {"restored": True, "counts": counts}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
