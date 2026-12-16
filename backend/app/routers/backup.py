from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.db import export_backup, restore_backup
from app.schemas import BackupRestoreRequest

router = APIRouter(prefix="/api/backup", tags=["backup"])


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
