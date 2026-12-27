from __future__ import annotations

import json
import re
from typing import Literal

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from app.db import get_conn, utc_now
from app.languages.registry import get_adapter, list_languages
from app.schemas import MorphAnalyzeRequest, StressOverrideRequest
from app.services.dictionaries import build_dictionary_links
from app.services.insights import build_video_difficulty, build_video_expressions
from app.services.local_dicts import lookup_local_dictionaries
from app.services.russian_stress import (
    ACUTE,
    RussianStressResolver,
    digest,
    plain,
    positions,
    refresh_tokens,
)
from app.services.translation import TranslationError

router = APIRouter(prefix="/api", tags=["nlp"])


class VideoExpressionsRequest(BaseModel):
    mode: Literal["auto", "local", "ai"] = "auto"
    force_refresh: bool = False


@router.get("/languages")
def get_languages():
    return list_languages()


_EDGE_PUNCT_RE = re.compile(
    r"^[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+|[\s.,;:!?¡¿\"'«»„“”‘’()\[\]{}<>—–\-…/|\\]+$"
)


def strip_edge_punctuation(word: str) -> str:
    """Strip surrounding punctuation/quotes while preserving internal hyphens (кто-то) and apostrophes (don't)."""
    return _EDGE_PUNCT_RE.sub("", word or "")


@router.post("/nlp/analyze")
def analyze_word_endpoint(payload: MorphAnalyzeRequest):
    adapter = get_adapter(payload.language_code)
    cleaned_word = strip_edge_punctuation(payload.word)
    lookup_word = cleaned_word or payload.word
    with get_conn() as conn:
        result = adapter.analyze_word(
            lookup_word,
            payload.sentence,
            payload.include_paradigm,
            **(
                {"resolver": RussianStressResolver(conn)}
                if payload.language_code == "ru"
                else {}
            ),
        )
    primary = result.get("primary")
    lemma_str = primary["lemma"] if primary else adapter.normalize(lookup_word)

    # Instant (<2ms) local offline dictionary pack enrichment
    local_hit = lookup_local_dictionaries(lookup_word, adapter.language_code, lemma=lemma_str)
    if local_hit:
        if primary is not None:
            if not primary.get("gloss_zh") and local_hit.get("zh"):
                primary["gloss_zh"] = local_hit["zh"]
            if not primary.get("gloss_en") and local_hit.get("en"):
                primary["gloss_en"] = local_hit["en"]
            if not primary.get("phonetic") and local_hit.get("phonetic"):
                primary["phonetic"] = local_hit["phonetic"]
        if not result.get("phonetic") and local_hit.get("phonetic"):
            result["phonetic"] = local_hit["phonetic"]

    # Enrich with local DB lemma state & saved senses if present
    db_lemma = None
    with get_conn() as conn:
        if lemma_str:
            row = conn.execute(
                "SELECT id, lemma, pos, mastery_status, gloss_zh, gloss_en, notes, language_code FROM lemmas WHERE language_code = ? AND normalized = ? ORDER BY id ASC LIMIT 1",
                (adapter.language_code, adapter.normalize(lemma_str)),
            ).fetchone()
            if row:
                db_lemma = dict(row)

    result["db_lemma"] = db_lemma
    result["language_code"] = adapter.language_code
    result["dictionaries"] = build_dictionary_links(
        lookup_word, lemma=lemma_str, language_code=adapter.language_code
    )
    return result


@router.get("/videos/{video_id}/difficulty")
def get_video_difficulty(video_id: int):
    with get_conn() as conn:
        result = build_video_difficulty(conn, video_id)
    if result is None:
        raise HTTPException(status_code=404, detail="视频学习单元不存在")
    return result


@router.post("/videos/{video_id}/expressions")
async def extract_video_expressions(
    video_id: int,
    payload: VideoExpressionsRequest | None = Body(default=None),
):
    req = payload or VideoExpressionsRequest()
    try:
        result = await build_video_expressions(
            video_id,
            mode=req.mode,
            force_refresh=req.force_refresh,
        )
    except TranslationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="视频学习单元不存在")
    return result


@router.post("/nlp/stress/override")
def stress_override(payload: StressOverrideRequest):
    word = plain(payload.surface)
    lemma = plain(payload.lemma)
    ctx = digest(payload.sentence)
    if not word:
        raise HTTPException(422, "请输入词形")
    with get_conn() as conn:
        if payload.action == "override":
            form = payload.stressed_form.lower()
            if (
                plain(form).replace("ё", "е") != word.replace("ё", "е")
                or len(positions(form)) != 1
                or form.count(ACUTE) + form.count("ё") != 1
            ):
                raise HTTPException(422, "请保留原词并标注一个重读元音")
            now = utc_now()
            conn.execute(
                """INSERT INTO main.stress_overrides
                (normalized_surface,lemma,context_hash,stressed_form,stress_positions_json,note,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id, normalized_surface,lemma,context_hash)
                DO UPDATE SET stressed_form=excluded.stressed_form, stress_positions_json=excluded.stress_positions_json,
                note=excluded.note,updated_at=excluded.updated_at""",
                (
                    word,
                    lemma,
                    ctx,
                    form,
                    json.dumps(positions(form)),
                    payload.note,
                    now,
                    now,
                ),
            )
        elif payload.action == "clear":
            conn.execute(
                "DELETE FROM main.stress_overrides WHERE user_id=current_user_id() AND normalized_surface=? AND lemma=? AND context_hash=?",
                (word, lemma, ctx),
            )
        conn.execute("DELETE FROM main.stress_cache WHERE user_id=current_user_id() AND surface=?", (word,))
        refresh_tokens(conn, word=word)
        return RussianStressResolver(conn).resolve_word(
            payload.surface, payload.sentence, lemma
        )
