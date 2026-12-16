from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.db import ROOT_DIR, init_db
from app.routers import backup, captions, corpus, nlp, translate, videos


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE videos
            SET caption_state = CASE
                    WHEN EXISTS(SELECT 1 FROM sentences s WHERE s.video_id = videos.id) THEN 'ready'
                    ELSE 'failed'
                END,
                pipeline_stage = CASE
                    WHEN EXISTS(SELECT 1 FROM sentences s WHERE s.video_id = videos.id) THEN 'partial'
                    ELSE 'failed'
                END,
                caption_message = CASE
                    WHEN EXISTS(SELECT 1 FROM sentences s WHERE s.video_id = videos.id)
                        THEN '上次后台补全被中断，可点击继续自动补全'
                    ELSE '上次处理被中断，请点击重试'
                END,
                caption_job = ''
            WHERE caption_state IN ('fetching', 'checking')
               OR pipeline_stage IN (
                   'parsing_video', 'fetching_captions', 'transcribing_audio',
                   'verifying_captions', 'aligning_words', 'translating_zh', 'translating_en'
               )
            """
        )
    yield


app = FastAPI(
    title="Слушай API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8765",
        "http://127.0.0.1:8765",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(videos.router)
app.include_router(captions.router)
app.include_router(nlp.router)
app.include_router(translate.router)
app.include_router(corpus.router)
app.include_router(backup.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "slushay"}


# Serve built frontend SPA when available (single-port production/local mode)
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return {"detail": "Not found"}
        candidate = (FRONTEND_DIST / full_path).resolve()
        if candidate.is_relative_to(FRONTEND_DIST.resolve()) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
