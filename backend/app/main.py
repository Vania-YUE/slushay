from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles

from app.db import ROOT_DIR, checkpoint_db, ensure_daily_snapshot, init_db, resolve_db_path
from app.routers import auth, backup, captions, catalog, corpus, nlp, translate, videos
from app.schemas import (
    AsrSettingsUpdate,
    BilibiliQrPollRequest,
    BilibiliSettingsUpdate,
    FreeTranslateSettingUpdate,
    TelemetryConsentUpdate,
    TelemetryEventRequest,
    UpdateIgnoreRequest,
    YouTubeProxyTestRequest,
    YouTubeSettingsUpdate,
)
from app.tenancy import local_mode
from app.version import APP_VERSION

logger = logging.getLogger("slushay")


def build_allowed_origins() -> list[str]:
    defaults = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8765",
        "http://127.0.0.1:8765",
    ]
    raw = os.getenv("SLUSHAY_ALLOWED_ORIGINS", "").strip()
    seen: list[str] = list(defaults)
    if raw:
        for item in raw.split(","):
            origin = item.strip().rstrip("/")
            if not origin or origin == "*":
                continue
            if origin not in seen:
                seen.append(origin)
    return seen


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db_path, storage_mode = resolve_db_path()
    logger.info("Slushay database: %s (mode=%s)", db_path, storage_mode)
    init_db()
    auth.bootstrap()
    reporting = None
    if local_mode():
        try:
            ensure_daily_snapshot(db_path)
        except Exception:
            logger.warning("Daily auto-snapshot skipped", exc_info=True)
        try:
            from app.services.telemetry import record_event, start_reporting, stop_reporting

            record_event("app_launch")
            if not os.getenv("PYTEST_CURRENT_TEST"):
                reporting = start_reporting()
        except Exception:
            logger.debug("Telemetry startup hook skipped", exc_info=True)
    from app.db import get_conn
    with get_conn(system=True) as conn:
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
                   'verifying_captions', 'aligning_words', 'translating_zh', 'translating_en',
                   'FETCHING_METADATA', 'LISTING_TRACKS', 'SELECTING_TRACK',
                   'FETCHING_CAPTION_BODY', 'PARSING_CAPTIONS', 'VALIDATING_CAPTIONS',
                   'PROCESSING_SENTENCES', 'SAVING_CAPTIONS', 'TRANSCRIBING', 'TRANSLATING', 'ALIGNING'
               )
            """
        )
    from app.services.youtube import word_timing_healer
    word_timing_healer.start()
    try:
        yield
    finally:
        if reporting is not None:
            stop_reporting(reporting)
        word_timing_healer.stop()
        from app.services.youtube_panel import close_guest
        close_guest()
        checkpoint_db()


app = FastAPI(
    title="Слушай API",
    version=APP_VERSION,
    lifespan=lifespan,
)

class _DynamicCORSMiddleware(CORSMiddleware):
    def is_allowed_origin(self, origin: str) -> bool:
        return origin.rstrip("/") in build_allowed_origins()


app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(
    _DynamicCORSMiddleware,
    allow_origins=build_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    # Validation errors can echo passwords, invite codes or provider keys.
    return JSONResponse(status_code=422, content={"detail": [
        {k: err[k] for k in ("type", "loc", "msg")} for err in exc.errors()
    ]})


app.include_router(auth.router)
protected = [Depends(auth.current_user)]
app.include_router(videos.router, dependencies=protected)
app.include_router(captions.router, dependencies=protected)
app.include_router(nlp.router, dependencies=protected)
app.include_router(translate.router, dependencies=protected)
app.include_router(corpus.router, dependencies=protected)
app.include_router(backup.router, dependencies=protected)
app.include_router(catalog.router, dependencies=protected)


@app.get("/api/health")
def health():
    from app.services.updater import get_current_version, get_instance_id

    return {
        "status": "ok",
        "service": "slushay",
        "version": get_current_version(),
        "instance_id": get_instance_id(),
    }


@app.get("/api/system/update", dependencies=[Depends(auth.admin)])
def check_app_update(force: bool = False):
    from app.services.updater import public_update_status

    return public_update_status(force=force)


@app.post("/api/system/update/ignore", dependencies=[Depends(auth.admin)])
def ignore_app_update(payload: UpdateIgnoreRequest):
    from app.services.updater import public_update_status, set_ignored_version

    try:
        set_ignored_version(payload.version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return public_update_status(force=False)


@app.post("/api/system/update/apply", dependencies=[Depends(auth.admin)])
def apply_app_update(restart: bool = False):
    from app.services.updater import start_update

    try:
        return start_update(force_refresh=False, restart=restart)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/update/import-patch", dependencies=[Depends(auth.admin)])
async def import_local_app_patch(file: UploadFile = File(...)):
    import tempfile
    from app.db import get_db_path
    from app.services.updater import _MAX_LOCAL_PATCH_BYTES, import_local_patch_update

    updates_dir = get_db_path().parent.parent / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".import-", suffix=".part", dir=str(updates_dir))
    staged_path = Path(tmp_name)
    try:
        total = 0
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = await file.read(131072)
                if not chunk:
                    break
                total += len(chunk)
                if total > _MAX_LOCAL_PATCH_BYTES:
                    raise HTTPException(
                        status_code=400,
                        detail="更新包体积超过 64 MB 限制，请确认选择的是增量补丁包而非完整安装包",
                    )
                out.write(chunk)
        return import_local_patch_update(staged_path, file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await file.close()
        staged_path.unlink(missing_ok=True)


@app.get("/api/system/asr-status", dependencies=protected)
def asr_status():
    from app.services.asr import get_asr_capabilities

    return get_asr_capabilities()


@app.get("/api/system/asr-settings", dependencies=[Depends(auth.admin)])
def get_asr_settings_endpoint():
    from app.services.asr import get_asr_capabilities

    return get_asr_capabilities()


@app.put("/api/system/asr-settings", dependencies=[Depends(auth.admin)])
def update_asr_settings_endpoint(payload: AsrSettingsUpdate):
    from app.services.asr import save_asr_settings

    try:
        return save_asr_settings(
            model_size=payload.model_size,
            provider_mode=payload.provider_mode,
            beam_size=payload.beam_size,
            auto_cleanup_old_models=payload.auto_cleanup_old_models,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/asr-models/{size}/download", dependencies=[Depends(auth.admin)])
async def download_asr_model_endpoint(
    size: str,
    activate: bool = True,
    cleanup_others: bool | None = None,
):
    from app.services.asr import start_model_download

    try:
        return start_model_download(size, activate=activate, cleanup_others=cleanup_others)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/asr-models/{size}/cancel", dependencies=[Depends(auth.admin)])
def cancel_asr_model_download_endpoint(size: str):
    from app.services.asr import cancel_model_download

    try:
        return cancel_model_download(size)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@app.delete("/api/system/asr-models/{size}", dependencies=[Depends(auth.admin)])
def delete_asr_model_endpoint(size: str):
    from app.services.asr import delete_asr_model

    try:
        return delete_asr_model(size)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _build_readiness_payload() -> dict:
    from app.services.local_dicts import (
        get_pack_status,
        get_ru_stress_lexicon_status,
        has_any_offline_dict,
        has_offline_zh_dict,
    )
    from app.services.media_sources.bilibili_provider import get_bilibili_sessdata_settings
    from app.services.translation import get_translation_engine_status

    ru_stress = get_ru_stress_lexicon_status()
    openrussian = get_pack_status("openrussian")
    dabruks = get_pack_status("dabruks")
    tr = get_translation_engine_status()
    bili = get_bilibili_sessdata_settings()
    any_zh_by_lang = {
        "ru": has_offline_zh_dict("ru"),
        "en": has_offline_zh_dict("en"),
        "es": has_offline_zh_dict("es"),
    }
    any_dict_by_lang = {
        "ru": has_any_offline_dict("ru"),
        "en": has_any_offline_dict("en"),
        "es": has_any_offline_dict("es"),
    }
    needs_attention = (
        (not ru_stress["installed"])
        or (not dabruks["installed"])
        or (not openrussian["installed"])
        or (not tr["has_ai_provider"])
    )
    return {
        "ru_stress_lexicon": ru_stress,
        "offline_dicts": {
            "openrussian": openrussian,
            "dabruks": dabruks,
            "any_zh_by_lang": any_zh_by_lang,
            "any_installed_by_lang": any_dict_by_lang,
        },
        "translation": tr,
        "bilibili": {
            "configured": bool(bili["configured"]),
            "masked": str(bili["masked"]),
            "source": str(bili["source"]),
        },
        "needs_attention": needs_attention,
    }


@app.get("/api/system/readiness", dependencies=protected)
def system_readiness():
    return _build_readiness_payload()


@app.post("/api/system/readiness/build-ru-stress", dependencies=protected)
async def build_ru_stress_lexicon_endpoint():
    from app.services.local_dicts import start_ru_stress_lexicon_build

    start_ru_stress_lexicon_build()
    return _build_readiness_payload()


@app.put("/api/system/readiness/free-translate", dependencies=protected)
def update_free_translate_setting(payload: FreeTranslateSettingUpdate):
    from app.services.translation import set_builtin_free_translate_enabled

    set_builtin_free_translate_enabled(payload.enabled)
    return _build_readiness_payload()


@app.get("/api/system/youtube-settings", dependencies=[Depends(auth.admin)])
def get_youtube_settings():
    from app.services.youtube import get_youtube_proxy_settings, word_timing_healer

    return {
        **get_youtube_proxy_settings(),
        "healer": word_timing_healer.get_status(),
    }


@app.put("/api/system/youtube-settings", dependencies=[Depends(auth.admin)])
def update_youtube_settings(payload: YouTubeSettingsUpdate):
    from app.services.youtube import save_youtube_proxy_settings, word_timing_healer

    try:
        saved = save_youtube_proxy_settings(
            youtube_proxy=payload.youtube_proxy,
            auto_heal_enabled=payload.auto_heal_enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        **saved,
        "healer": word_timing_healer.get_status(),
    }


@app.post("/api/system/youtube-proxy/test", dependencies=[Depends(auth.admin)])
def probe_youtube_proxy(payload: YouTubeProxyTestRequest):
    from app.services.youtube import test_youtube_proxy

    try:
        return test_youtube_proxy(proxy_url=payload.youtube_proxy, probe_video_id=payload.probe_video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/system/bilibili-settings", dependencies=[Depends(auth.admin)])
def get_bilibili_settings():
    from app.services.media_sources.bilibili_provider import get_bilibili_sessdata_settings

    return get_bilibili_sessdata_settings()


@app.put("/api/system/bilibili-settings", dependencies=[Depends(auth.admin)])
def update_bilibili_settings(payload: BilibiliSettingsUpdate):
    from app.services.media_sources.bilibili_provider import save_bilibili_sessdata_settings

    try:
        return save_bilibili_sessdata_settings(payload.sessdata)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/bilibili-qr/generate", dependencies=[Depends(auth.admin)])
def generate_bilibili_qr():
    from app.services.media_sources.bilibili_provider import (
        BilibiliRequestBlockedError,
        generate_bilibili_qr_login,
    )

    try:
        return generate_bilibili_qr_login()
    except BilibiliRequestBlockedError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/system/bilibili-qr/poll", dependencies=[Depends(auth.admin)])
def poll_bilibili_qr(payload: BilibiliQrPollRequest):
    from app.services.media_sources.bilibili_provider import (
        BilibiliRequestBlockedError,
        poll_bilibili_qr_login,
    )

    try:
        result = poll_bilibili_qr_login(payload.qrcode_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (BilibiliRequestBlockedError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if result.get("status") == "confirmed":
        result["readiness"] = _build_readiness_payload()
    return result


@app.get("/api/system/telemetry", dependencies=protected)
def get_telemetry_status_endpoint():
    from app.services.telemetry import get_telemetry_status

    return get_telemetry_status()


@app.put("/api/system/telemetry/consent", dependencies=[Depends(auth.admin)])
def update_telemetry_consent_endpoint(payload: TelemetryConsentUpdate):
    from app.services.telemetry import set_telemetry_consent

    try:
        return set_telemetry_consent(
            payload.consent,
            language=payload.language,
            theme=payload.theme,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/system/telemetry/event", dependencies=protected)
def record_telemetry_event_endpoint(payload: TelemetryEventRequest):
    from app.services.telemetry import record_event

    recorded = record_event(
        payload.event,
        delta=payload.delta,
        error_code=payload.error_code,
        language=payload.language,
        theme=payload.theme,
    )
    return {"recorded": recorded}


@app.post("/api/system/telemetry/flush", dependencies=[Depends(auth.admin)])
def flush_telemetry_endpoint():
    from app.services.telemetry import flush_telemetry

    return flush_telemetry(force=True)


# Serve built frontend SPA when available (single-port production/local mode)
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if candidate.is_relative_to(FRONTEND_DIST.resolve()) and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
