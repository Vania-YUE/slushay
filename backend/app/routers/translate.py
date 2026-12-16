from __future__ import annotations

import asyncio
from fastapi import APIRouter, HTTPException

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
    get_active_provider,
    mask_api_key,
    provider_ready,
    test_provider_connection,
    translate_text,
)

router = APIRouter(prefix="/api", tags=["translate"])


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
        )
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
                f"SELECT id, name, model FROM ai_providers WHERE id IN ({placeholders}) ORDER BY id ASC",
                payload.provider_ids,
            ).fetchall()
        else:
            prov_rows = conn.execute("SELECT id, name, model FROM ai_providers ORDER BY is_default DESC, id ASC").fetchall()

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
    with get_conn() as conn:
        vid_row = conn.execute("SELECT language_code FROM videos WHERE id = ?", (payload.video_id,)).fetchone()
        video_lang = (vid_row["language_code"] if vid_row and vid_row["language_code"] else "ru")
        if payload.sentence_ids:
            placeholders = ",".join(["?"] * len(payload.sentence_ids))
            rows = conn.execute(
                f"SELECT * FROM sentences WHERE video_id = ? AND id IN ({placeholders}) ORDER BY seq_index ASC",
                [payload.video_id, *payload.sentence_ids],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sentences WHERE video_id = ? ORDER BY seq_index ASC",
                (payload.video_id,),
            ).fetchall()

    sentences = [dict(r) for r in rows]
    if not sentences:
        return {"translated": 0, "cache_hits": 0, "total_tokens": 0, "items": []}

    # Fill blank fields only. Never pay for lines already translated or overwrite edits.
    pending = [(idx, s) for idx, s in enumerate(sentences)
               if not (s["text_zh"] and s["text_en"])]
    if not pending:
        return {"translated": 0, "cache_hits": 0, "total_tokens": 0, "items": []}
    provider = get_active_provider(payload.provider_id)
    if not provider or not provider_ready(provider):
        raise HTTPException(
            status_code=400,
            detail="批量翻译需要可用的模型，请先在设置中配置翻译服务或导入中英文字幕。",
        )
    concurrency = max(1, min(8, provider["max_concurrency"]))
    provider_id = None if provider["id"] == "env" else provider["id"]

    async def _one(idx: int, s: dict):
        return await translate_text(
            text=s["text_ru"],
            source_lang=video_lang,
            translation_type="sentence",
            mode=payload.mode,
            context_before=sentences[idx - 1]["text_ru"] if idx else "",
            context_after=sentences[idx + 1]["text_ru"] if idx + 1 < len(sentences) else "",
            sentence_text=s["text_ru"],
            provider_id=provider_id,
            use_cache=True,
            allow_mock=False,
        )

    cache_hits = total_tokens = 0
    items = []
    # Bound task count and release the SQLite write lock before each network request.
    for start in range(0, len(pending), concurrency):
        batch = pending[start:start + concurrency]
        results = await asyncio.gather(*(_one(i, s) for i, s in batch), return_exceptions=True)
        failure = None
        with get_conn() as conn:
            for (_, s), res in zip(batch, results):
                if isinstance(res, Exception):
                    failure = res
                    continue
                if res.get("is_mock") or not (res.get("zh") and res.get("en")):
                    continue
                if res.get("cache_hit"):
                    cache_hits += 1
                else:
                    total_tokens += int((res.get("token_usage") or {}).get("total_tokens", 0))
                updated = conn.execute(
                    """
                    UPDATE sentences
                    SET text_zh = COALESCE(NULLIF(text_zh, ''), ?),
                        text_en = COALESCE(NULLIF(text_en, ''), ?)
                    WHERE id = ? AND video_id = ? AND text_ru = ?
                      AND (COALESCE(text_zh, '') = '' OR COALESCE(text_en, '') = '')
                    """,
                    (res["zh"], res["en"], s["id"], payload.video_id, s["text_ru"]),
                )
                if updated.rowcount:
                    items.append({"sentence_id": s["id"], **res})
        if failure:
            raise HTTPException(status_code=502, detail=f"已补全 {len(items)} 句。{error_message(failure)}")

    return {
        "translated": len(items),
        "cache_hits": cache_hits,
        "total_tokens": total_tokens,
        "items": items,
    }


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
    now = utc_now()
    with get_conn() as conn:
        if payload.is_default:
            conn.execute("UPDATE ai_providers SET is_default = 0")
        cur = conn.execute(
            """
            INSERT INTO ai_providers (
                name, base_url, api_key, model, temperature, system_prompt,
                timeout_sec, max_concurrency, budget_limit_usd, is_default, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                now,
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
        current = conn.execute("SELECT base_url, api_key FROM ai_providers WHERE id = ?", (provider_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Provider 不存在")
        if "base_url" in updates:
            updates["base_url"] = updates["base_url"].strip().rstrip("/")
            if (current["api_key"] and updates["base_url"] != current["base_url"].rstrip("/")
                    and not updates.get("api_key", "").strip()):
                raise HTTPException(status_code=400, detail="更改接口地址时请重新输入密钥，以免将旧密钥发送到新地址。")
        if updates.get("is_default"):
            conn.execute("UPDATE ai_providers SET is_default = 0")
            updates["is_default"] = 1
        elif "is_default" in updates:
            updates["is_default"] = 0
        if "api_key" in updates and updates["api_key"] == "":
            # Keep existing key if blank submitted during edit
            updates.pop("api_key")
        if updates:
            cols = ", ".join(f"{k} = ?" for k in updates)
            cur = conn.execute(f"UPDATE ai_providers SET {cols} WHERE id = ?", list(updates.values()) + [provider_id])
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Provider 不存在")
        row = dict(conn.execute("SELECT * FROM ai_providers WHERE id = ?", (provider_id,)).fetchone())
    row["has_api_key"] = bool(row["api_key"])
    row["api_key_masked"] = mask_api_key(row.pop("api_key", ""))
    return row


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM ai_providers WHERE id = ?", (provider_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Provider 不存在")
    return {"deleted": True}


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: int):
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
            "INSERT INTO dictionary_sources (name, url_template, kind, enabled, sort_order, language_code) VALUES (?, ?, ?, ?, 99, ?)",
            (payload.name.strip(), payload.url_template.strip(), payload.kind, 1 if payload.enabled else 0, payload.language_code),
        )
        row = conn.execute("SELECT * FROM dictionary_sources WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.delete("/dictionaries/{dict_id}")
def delete_dictionary(dict_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM dictionary_sources WHERE id = ?", (dict_id,))
    return {"deleted": True}
