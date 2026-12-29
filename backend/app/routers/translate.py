from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.billing import check_endpoint, quota
from app.tenancy import local_mode
from app.services.local_dicts import (
    delete_pack,
    list_packs,
    set_pack_enabled,
    start_pack_download,
)
from app.db import get_conn, utc_now
from app.schemas import (
    AIProviderCreate,
    AIProviderUpdate,
    BatchTranslateRequest,
    CompareTranslateRequest,
    DictionarySourceCreate,
    TranslateRequest,
)
from app.services.translation import (
    error_message,
    mask_api_key,
    test_provider_connection,
    translate_text,
    translate_video_sentences,
)

router = APIRouter(prefix="/api", tags=["translate"])


@router.get("/quota/me")
def daily_quota():
    return quota()


@router.post("/translate")
async def translate_single(payload: TranslateRequest):
    try:
        return await translate_text(
            text=payload.text,
            source_lang=payload.source_lang,
            translation_type=payload.translation_type,
            mode=payload.mode,
            context_before=payload.context_before,
            context_after=payload.context_after,
            sentence_text=payload.sentence_text,
            lemma=payload.lemma,
            provider_id=payload.provider_id,
            use_cache=payload.use_cache,
            allow_mock=payload.allow_mock,
            allow_web_fallback=payload.allow_mock or payload.builtin_only,
            builtin_only=payload.builtin_only,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=error_message(exc)) from exc


MODE_LABELS_ZH = {
    "natural": "自然意译",
    "literal": "直译（保留原文结构）",
    "word_order": "保留原文语序",
    "word_by_word": "逐词解释",
    "context": "语境交际义",
}


@router.post("/translate/compare")
async def compare_translations(payload: CompareTranslateRequest):
    try:
        return await _compare_translations(payload)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=error_message(exc)) from exc


async def _compare_translations(payload: CompareTranslateRequest):
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="待对比文本为空")

    with get_conn() as conn:
        if payload.provider_ids:
            placeholders = ",".join(["?"] * len(payload.provider_ids))
            prov_rows = conn.execute(
                f"SELECT id, name, model FROM ai_providers WHERE service='translation' AND id IN ({placeholders}) ORDER BY id ASC",
                payload.provider_ids,
            ).fetchall()
        else:
            prov_rows = conn.execute("SELECT id, name, model FROM ai_providers WHERE service='translation' ORDER BY is_default DESC, id ASC").fetchall()

    providers = [dict(r) for r in prov_rows]

    if payload.provider_ids and len(providers) != len(set(payload.provider_ids)):
        raise HTTPException(status_code=404, detail="所选翻译服务已不存在，请重新选择。")

    if len(providers) >= 2:
        async def _run_prov(p: dict):
            res = await translate_text(
                text=payload.text,
                source_lang=payload.source_lang,
                translation_type="phrase" if " " in payload.text.strip() else "word",
                mode="natural",
                context_before=payload.context_before,
                context_after=payload.context_after,
                sentence_text=payload.sentence_text,
                lemma=payload.lemma,
                provider_id=p["id"],
                use_cache=True,
                allow_mock=payload.allow_mock,
            )
            return {
                "label": f"{p['name']} ({p['model']})",
                "mode": "natural",
                **res,
            }

        comparisons = await asyncio.gather(*[_run_prov(p) for p in providers])
        return {"strategy": "multi_provider", "comparisons": comparisons}

    # 0 or 1 configured provider -> compare across distinct translation modes
    modes = payload.modes or ["natural", "literal", "word_order"]

    async def _run_mode(m: str):
        res = await translate_text(
            text=payload.text,
            source_lang=payload.source_lang,
            translation_type="phrase" if " " in payload.text.strip() else "word",
            mode=m,
            context_before=payload.context_before,
            context_after=payload.context_after,
            sentence_text=payload.sentence_text,
            lemma=payload.lemma,
            provider_id=providers[0]["id"] if providers else None,
            use_cache=True,
            allow_mock=payload.allow_mock,
        )
        return {
            "label": MODE_LABELS_ZH.get(m, m),
            "mode": m,
            **res,
        }

    comparisons = await asyncio.gather(*[_run_mode(m) for m in modes])
    return {"strategy": "multi_mode", "comparisons": comparisons}


@router.post("/translate/batch")
async def translate_batch(payload: BatchTranslateRequest):
    try:
        return await translate_video_sentences(
            video_id=payload.video_id,
            sentence_ids=payload.sentence_ids or None,
            mode=payload.mode,
            provider_id=payload.provider_id,
            force=False,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=error_message(exc)) from exc


@router.get("/providers")
def list_providers():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM ai_providers ORDER BY is_default DESC, id ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["has_api_key"] = bool(d["api_key"])
        d["api_key_masked"] = mask_api_key(d.pop("api_key", ""))
        out.append(d)
    return out


@router.post("/providers")
def create_provider(payload: AIProviderCreate):
    check_endpoint(payload.base_url.strip())
    now = utc_now()
    with get_conn() as conn:
        if payload.is_default:
            conn.execute("UPDATE main.ai_providers SET is_default = 0 WHERE user_id=current_user_id() AND service=?", (payload.service,))
        cur = conn.execute(
            """
            INSERT INTO main.ai_providers (
                name, base_url, api_key, model, temperature, system_prompt,
                timeout_sec, max_concurrency, budget_limit_usd, is_default, created_at, service
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip(),
                payload.base_url.strip().rstrip("/"),
                payload.api_key.strip(),
                payload.model.strip(),
                payload.temperature,
                payload.system_prompt,
                payload.timeout_sec,
                payload.max_concurrency,
                payload.budget_limit_usd,
                1 if payload.is_default else 0,
                now, payload.service,
            ),
        )
        row = dict(conn.execute("SELECT * FROM ai_providers WHERE id = ?", (cur.lastrowid,)).fetchone())
    row["has_api_key"] = bool(row["api_key"])
    row["api_key_masked"] = mask_api_key(row.pop("api_key", ""))
    return row


@router.patch("/providers/{provider_id}")
def update_provider(provider_id: int, payload: AIProviderUpdate):
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="无更新字段")
    with get_conn() as conn:
        current = conn.execute("SELECT base_url, api_key, service FROM ai_providers WHERE id = ?", (provider_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Provider 不存在")
        if "base_url" in updates:
            updates["base_url"] = updates["base_url"].strip().rstrip("/")
            check_endpoint(updates["base_url"])
            if (current["api_key"] and updates["base_url"] != current["base_url"].rstrip("/")
                    and not updates.get("api_key", "").strip()):
                raise HTTPException(status_code=400, detail="更改接口地址时请重新输入密钥，以免将旧密钥发送到新地址。")
        if updates.get("is_default"):
            conn.execute("UPDATE main.ai_providers SET is_default = 0 WHERE user_id=current_user_id() AND service=?", (current["service"],))
            updates["is_default"] = 1
        elif "is_default" in updates:
            updates["is_default"] = 0
        if "api_key" in updates and updates["api_key"] == "":
            # Keep existing key if blank submitted during edit
            updates.pop("api_key")
        if updates:
            cols = ", ".join(f"{k} = ?" for k in updates)
            cur = conn.execute(f"UPDATE main.ai_providers SET {cols} WHERE user_id=current_user_id() AND id = ?", list(updates.values()) + [provider_id])
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Provider 不存在")
        row = dict(conn.execute("SELECT * FROM ai_providers WHERE id = ?", (provider_id,)).fetchone())
    row["has_api_key"] = bool(row["api_key"])
    row["api_key_masked"] = mask_api_key(row.pop("api_key", ""))
    return row


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM main.ai_providers WHERE user_id=current_user_id() AND id = ?", (provider_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Provider 不存在")
    return {"deleted": True}


async def _test_asr_provider_connection(row: dict) -> dict:
    name = str(row.get("name") or "")
    model = str(row.get("model") or "")
    base_url = str(row.get("base_url") or "").strip().rstrip("/")
    api_key = str(row.get("api_key") or "").strip()

    if not base_url:
        return {"ok": False, "provider": name, "model": model, "error": "请填写有效的 ASR 接口地址（Base URL）。"}

    check_endpoint(base_url)

    is_local_host = local_mode() and (urlsplit(base_url).hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}
    if not api_key and not is_local_host:
        return {"ok": False, "provider": name, "model": model, "error": "请检查接口地址及密钥，免密模式仅支持本地模型。"}

    probe_base = base_url[:-len("/audio/transcriptions")].rstrip("/") if base_url.endswith("/audio/transcriptions") else base_url
    probe_url = f"{probe_base}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    started = time.monotonic()
    try:
        resp = await asyncio.to_thread(
            httpx.get,
            probe_url,
            headers=headers,
            timeout=15.0,
            follow_redirects=True,
        )
    except httpx.TimeoutException:
        latency_ms = int(round((time.monotonic() - started) * 1000))
        return {
            "ok": False,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "error": "连接 ASR 接口超时（15s），请检查网络或代理设置。",
        }
    except httpx.RequestError as exc:
        latency_ms = int(round((time.monotonic() - started) * 1000))
        return {
            "ok": False,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "error": f"无法连接到 ASR 接口：{exc}",
        }
    except Exception as exc:
        latency_ms = int(round((time.monotonic() - started) * 1000))
        return {
            "ok": False,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "error": error_message(exc),
        }

    latency_ms = int(round((time.monotonic() - started) * 1000))
    if 200 <= resp.status_code < 300:
        return {
            "ok": True,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "sample": "ASR 接口连通正常",
        }
    if resp.status_code in (404, 405):
        return {
            "ok": True,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "sample": f"ASR 接口连通正常（服务端未公开 /models 列表，HTTP {resp.status_code}）",
        }
    if resp.status_code in (401, 403):
        return {
            "ok": False,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "error": f"ASR 接口认证失败（HTTP {resp.status_code}），请检查 API Key 是否有权访问该服务。",
        }
    if resp.status_code == 429:
        return {
            "ok": False,
            "provider": name,
            "model": model,
            "latency_ms": latency_ms,
            "error": "ASR 接口触发限流（HTTP 429），请稍后重试或检查配额。",
        }
    return {
        "ok": False,
        "provider": name,
        "model": model,
        "latency_ms": latency_ms,
        "error": f"ASR 接口返回异常状态（HTTP {resp.status_code}），请检查接口地址是否正确。",
    }


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (provider_id,)).fetchone()
    if row is not None and row["service"] == "asr":
        return await _test_asr_provider_connection(dict(row))
    return await test_provider_connection(provider_id)


@router.get("/dictionaries")
def list_dictionaries(language_code: str | None = None):
    with get_conn() as conn:
        if language_code and language_code != "all":
            rows = conn.execute(
                "SELECT * FROM dictionary_sources WHERE language_code = ? ORDER BY sort_order ASC, id ASC",
                (language_code,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM dictionary_sources ORDER BY language_code ASC, sort_order ASC, id ASC").fetchall()
    return [dict(r) for r in rows]


@router.post("/dictionaries")
def create_dictionary(payload: DictionarySourceCreate):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO main.dictionary_sources (name, url_template, kind, enabled, sort_order, language_code) VALUES (?, ?, ?, ?, 99, ?)",
            (payload.name.strip(), payload.url_template.strip(), payload.kind, 1 if payload.enabled else 0, payload.language_code),
        )
        row = conn.execute("SELECT * FROM dictionary_sources WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.delete("/dictionaries/{dict_id}")
def delete_dictionary(dict_id: int):
    with get_conn() as conn:
        deleted = conn.execute(
            "DELETE FROM main.dictionary_sources WHERE user_id=current_user_id() AND id = ?", (dict_id,)
        )
        if not deleted.rowcount:
            raise HTTPException(404, "词典不存在")
    return {"deleted": True}


class LocalDictPackToggle(BaseModel):
    enabled: bool


@router.get("/dictionaries/packs")
def list_local_dictionary_packs(language_code: str | None = None):
    lang = None if not language_code or language_code == "all" else language_code
    return list_packs(lang)


@router.post("/dictionaries/packs/{pack_id}/download")
async def download_local_dictionary_pack(pack_id: str):
    try:
        return start_pack_download(pack_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/dictionaries/packs/{pack_id}")
def toggle_local_dictionary_pack(pack_id: str, payload: LocalDictPackToggle):
    try:
        return set_pack_enabled(pack_id, payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/dictionaries/packs/{pack_id}")
def remove_local_dictionary_pack(pack_id: str):
    try:
        return delete_pack(pack_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
