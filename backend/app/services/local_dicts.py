from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import os
import re
import sqlite3
import tarfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from app.db import get_conn, get_db_path, utc_now
from app.services.russian_nlp import get_gloss_db_path, lookup_openrussian_gloss, normalize_ru
from app.services.russian_stress import (
    candidates as stress_candidates_cache,
    dictionary as stress_dictionary_cache,
    get_stress_lexicon_path,
)

_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data"

_COMBINING_ACUTE_RE = re.compile(r"\u0301")
_WS_RE = re.compile(r"\s+")
_DSL_EX_RE = re.compile(r"\[ex\](.*?)\[/ex\]", re.DOTALL)
_DSL_REF_RE = re.compile(r"\[ref\](.*?)\[/ref\]", re.DOTALL)
_DSL_POS_RE = re.compile(r"\[p\](.*?)\[/p\]", re.DOTALL)
_DSL_M_RE = re.compile(r"\[m\d*\](.*?)\[/m\]", re.DOTALL)
_DSL_TAG_RE = re.compile(r"\[/?[a-zA-Z*][^\]]*\]")
_DSL_STAR_BLOCK_RE = re.compile(r"\[\*\].*?\[/\*\]", re.DOTALL)

_PINYIN_TONES = "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜĀÁǍÀĒÉĚÈĪÍǏÌŌÓǑÒŪÚǓÙǕǗǙǛ"
_LATIN_CHARS = "A-Za-z\u00C0-\u024F'"
# A Latin word carrying a pinyin tone mark (e.g. yuǎn, xiāngchā, hé...), never touching Cyrillic or CJK.
_PINYIN_RE = re.compile(
    rf"(?<![{_LATIN_CHARS}\u0400-\u04FF])[{_LATIN_CHARS}]*[{_PINYIN_TONES}][{_LATIN_CHARS}]*"
    rf"(?:\.{{2,3}}|…)?(?![{_LATIN_CHARS}\u0400-\u04FF])"
)


def strip_pinyin(text: str) -> str:
    """Remove Hanyu Pinyin romanization from BKRS Chinese glosses, keeping Chinese and Russian notes."""
    if not text or not _PINYIN_RE.search(text):
        return text
    out = _PINYIN_RE.sub("", text)
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r"\s+([,，;；)\]])", r"\1", out)
    out = re.sub(r"([,，;；])(?:\s*[,，;；])+", r"\1", out)
    out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
    return out.strip(" ,，;；")


def _strip_senses_pinyin(senses: list[Any]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for s in senses:
        if not isinstance(s, dict):
            continue
        meanings = [strip_pinyin(str(m)) for m in (s.get("meanings") or [])]
        meanings = [m for m in meanings if m]
        if meanings:
            cleaned.append({**s, "meanings": meanings})
    return cleaned


_DISABLED_SETTING_KEY = "disabled_local_dict_packs"
_MAX_EXAMPLES = 3
_MAX_SENSES = 5


@dataclass(frozen=True)
class DictPackSpec:
    id: str
    name: str
    language_code: str
    direction: str
    description: str
    source_label: str
    approx_size_mb: float
    license: str
    builtin: bool = False
    priority: int = 10


PACK_SPECS: tuple[DictPackSpec, ...] = (
    DictPackSpec(
        id="dabruks",
        name="大BKRS 俄汉词典 (БРуКС)",
        language_code="ru",
        direction="俄 → 中",
        description="权威俄汉大词典，覆盖海量俄语单词、固定词组、成语与双语例句，支持秒级本地查词。",
        source_label="大BKRS 俄汉",
        approx_size_mb=8.2,
        license="BKRS 公开词库",
        priority=1,
    ),
    DictPackSpec(
        id="openrussian",
        name="OpenRussian 俄英词典",
        language_code="ru",
        direction="俄 → 英",
        description="4.5 万+ 俄语词元权威英文释义（CC BY-SA 4.0），与大BKRS 配合可离线秒出中英双解。",
        source_label="OpenRussian",
        approx_size_mb=7.0,
        license="CC BY-SA 4.0",
        builtin=True,
        priority=2,
    ),
    DictPackSpec(
        id="freedict_rus_eng",
        name="FreeDict 俄英词典",
        language_code="ru",
        direction="俄 → 英",
        description="开源 4.2 万词条俄英词典，可补充 OpenRussian 未收录的英文释义。",
        source_label="FreeDict 俄英",
        approx_size_mb=1.0,
        license="GPL / CC",
        priority=3,
    ),
    DictPackSpec(
        id="ecdict",
        name="ECDICT 权威英汉词典",
        language_code="en",
        direction="英 → 中/英",
        description="77 万+ 英语词条与词组，包含国际音标、分项中文释义与简明英英释义（MIT 开源）。",
        source_label="ECDICT 英汉",
        approx_size_mb=18.0,
        license="MIT",
        priority=1,
    ),
    DictPackSpec(
        id="wiktionary_en_zh",
        name="Wiktionary 现代英汉词典 (Kaikki)",
        language_code="en",
        direction="英 → 中",
        description="12.9 万+ 持续更新的维基词典英汉词条，紧跟当代科技、AI、播客与网络新词，弥补传统词典时效不足。",
        source_label="Wiktionary 英汉",
        approx_size_mb=4.8,
        license="CC BY-SA 4.0",
        priority=2,
    ),
    DictPackSpec(
        id="oewn_en",
        name="Open English WordNet 2026 英英词典",
        language_code="en",
        direction="英 → 英",
        description="2026 版权威现代英英词网（16 万+ 词义与地道例句），已收录 LLM、smartphone、podcast 等现代词汇。",
        source_label="WordNet 2026",
        approx_size_mb=9.0,
        license="CC BY 4.0",
        priority=3,
    ),
    DictPackSpec(
        id="freedict_eng_zho",
        name="FreeDict 轻量英汉词典",
        language_code="en",
        direction="英 → 中",
        description="轻量极速开源英汉词典（1.9 万+ 核心词条，持续滚动更新），体积不足 1 MB、秒级安装。",
        source_label="FreeDict 英汉",
        approx_size_mb=0.8,
        license="GPL / CC",
        priority=4,
    ),
    DictPackSpec(
        id="wiktionary_es_zh",
        name="Wiktionary 现代西汉词典 (Kaikki)",
        language_code="es",
        direction="西 → 中",
        description="28.3 万+ 持续更新的维基词典西班牙语—中文词条，涵盖现代新词、短语、多义项与拉美/西班牙用法。",
        source_label="Wiktionary 西汉",
        approx_size_mb=5.9,
        license="CC BY-SA 4.0",
        priority=1,
    ),
    DictPackSpec(
        id="wiktionary_es_en",
        name="Wiktionary 全量西英词典 (Kaikki)",
        language_code="es",
        direction="西 → 英",
        description="海量西班牙语—英语离线词库，覆盖动词变位、短语、俚语与现代科技词汇，与西汉词典搭配秒出中英双解。",
        source_label="Wiktionary 西英",
        approx_size_mb=22.1,
        license="CC BY-SA 4.0",
        priority=2,
    ),
    DictPackSpec(
        id="freedict_spa_eng",
        name="FreeDict 西英轻量词典",
        language_code="es",
        direction="西 → 英",
        description="轻量开源西班牙语—英语离线核心词典（4,500+ 高频词），体积仅 0.2 MB。",
        source_label="FreeDict 西英",
        approx_size_mb=0.2,
        license="GPL / CC",
        priority=3,
    ),
)

PACK_BY_ID: dict[str, DictPackSpec] = {p.id: p for p in PACK_SPECS}

_STATE_LOCK = threading.Lock()
_DOWNLOAD_STATES: dict[str, dict[str, Any]] = {}
_ACTIVE_TASKS: dict[str, asyncio.Task[Any]] = {}
_RU_STRESS_TASK_ID = "__ru_stress_lexicon__"
_ZH_PACK_IDS_BY_LANG: dict[str, tuple[str, ...]] = {
    "ru": ("dabruks",),
    "en": ("ecdict", "wiktionary_en_zh", "freedict_eng_zho"),
    "es": ("wiktionary_es_zh",),
}


def dicts_dir() -> Path:
    env_dir = os.environ.get("SLUSHAY_DICTS_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
    else:
        db_env = os.environ.get("SLUSHAY_DB_PATH", "").strip()
        p = (Path(db_env).parent / "dicts") if db_env else (_DEFAULT_DATA_DIR / "dicts")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _bundled_dicts_dir() -> Path | None:
    env_dir = os.environ.get("SLUSHAY_BUNDLED_DICTS_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        if p.is_dir():
            return p
    return None


def pack_db_path(pack_id: str) -> Path:
    if pack_id == "openrussian":
        return get_gloss_db_path()
    user_path = dicts_dir() / f"{pack_id}.db"
    if user_path.exists():
        return user_path
    bundled = _bundled_dicts_dir()
    if bundled is not None:
        candidate = bundled / f"{pack_id}.db"
        if candidate.exists():
            return candidate
    return user_path


def normalize_lookup_key(text: str, language_code: str) -> str:
    cleaned = _COMBINING_ACUTE_RE.sub("", text or "").strip()
    cleaned = _WS_RE.sub(" ", cleaned).strip(" \t\r\n.,;:!?\"'()[]{}«»—–-¡¿")
    return cleaned.lower()


def _fold_ru_yo(norm: str) -> str:
    return norm.replace("ё", "е")


def _get_disabled_pack_ids() -> set[str]:
    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?",
                (_DISABLED_SETTING_KEY,),
            ).fetchone()
        if not row or not row["value_json"]:
            return set()
        raw = json.loads(row["value_json"])
        if isinstance(raw, list):
            return {str(x) for x in raw}
    except Exception:
        pass
    return set()


def set_pack_enabled(pack_id: str, enabled: bool) -> dict[str, Any]:
    if pack_id not in PACK_BY_ID:
        raise ValueError(f"未知词典包: {pack_id}")
    disabled = _get_disabled_pack_ids()
    if enabled:
        disabled.discard(pack_id)
    else:
        disabled.add(pack_id)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO main.app_settings (key, value_json)
               VALUES (?, ?)
               ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json""",
            (_DISABLED_SETTING_KEY, json.dumps(sorted(disabled))),
        )
    return get_pack_status(pack_id)


def _read_pack_meta(path: Path, builtin: bool = False) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            if builtin:
                cnt = conn.execute("SELECT COUNT(*) FROM lexicon_glosses").fetchone()[0]
                return {"entry_count": int(cnt), "version": "built-in"}
            rows = conn.execute("SELECT key, value FROM meta").fetchall()
            meta = {str(k): str(v) for k, v in rows}
            return {
                "entry_count": int(meta.get("entry_count") or 0),
                "version": meta.get("version", ""),
                "installed_at": meta.get("installed_at", ""),
            }
        finally:
            conn.close()
    except Exception:
        return {}


def get_pack_status(pack_id: str) -> dict[str, Any]:
    spec = PACK_BY_ID[pack_id]
    path = pack_db_path(pack_id)
    installed = path.exists() and path.stat().st_size > 0
    disabled = _get_disabled_pack_ids()
    with _STATE_LOCK:
        rt = dict(_DOWNLOAD_STATES.get(pack_id) or {})

    state = rt.get("state") or ("ready" if installed else "not_installed")
    if state in ("downloading", "indexing"):
        progress = int(rt.get("progress", 0))
        message = str(rt.get("message", ""))
    elif state == "error":
        progress = 0
        message = str(rt.get("message", "下载失败"))
    else:
        state = "ready" if installed else "not_installed"
        progress = 100 if installed else 0
        message = str(rt.get("message", ""))

    meta = _read_pack_meta(path, builtin=spec.builtin) if installed else {}
    disk_mb = round(path.stat().st_size / 1048576, 1) if installed else 0.0
    is_builtin = bool(spec.builtin and installed)
    if spec.builtin and not installed and state == "not_installed" and not message:
        message = "尚未构建本地词库，可点击下载安装或运行 backend/scripts/build_ru_stress_lexicon.py"

    return {
        "id": spec.id,
        "name": spec.name,
        "language_code": spec.language_code,
        "direction": spec.direction,
        "description": spec.description,
        "source_label": spec.source_label,
        "approx_size_mb": spec.approx_size_mb,
        "disk_size_mb": disk_mb,
        "license": spec.license,
        "builtin": is_builtin,
        "installed": installed,
        "enabled": (spec.id not in disabled) if installed else False,
        "entry_count": meta.get("entry_count", 0),
        "version": meta.get("version", ""),
        "installed_at": meta.get("installed_at", ""),
        "state": state,
        "progress": progress,
        "message": message,
    }


def list_packs(language_code: str | None = None) -> list[dict[str, Any]]:
    items = []
    for spec in PACK_SPECS:
        if language_code and spec.language_code != language_code:
            continue
        items.append(get_pack_status(spec.id))
    return items


def delete_pack(pack_id: str) -> dict[str, Any]:
    if pack_id not in PACK_BY_ID:
        raise ValueError(f"未知词典包: {pack_id}")
    spec = PACK_BY_ID[pack_id]
    if spec.builtin:
        raise ValueError("内置核心词库不支持删除，可点击停用")
    with _STATE_LOCK:
        task = _ACTIVE_TASKS.pop(pack_id, None)
        _DOWNLOAD_STATES.pop(pack_id, None)
    if task and not task.done():
        task.cancel()
    user_path = dicts_dir() / f"{pack_id}.db"
    if not user_path.exists() and pack_db_path(pack_id).exists():
        raise ValueError("随安装包预置的离线词库不支持删除，可点击停用")
    for p in (user_path, user_path.with_suffix(".db.tmp")):
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    return get_pack_status(pack_id)


def _set_rt(pack_id: str, state: str, progress: int, message: str = "") -> None:
    with _STATE_LOCK:
        _DOWNLOAD_STATES[pack_id] = {
            "state": state,
            "progress": max(0, min(100, int(progress))),
            "message": message,
        }


def _clean_dsl_text(raw: str) -> str:
    txt = raw.replace("\\[", "[").replace("\\]", "]").replace("\\(", "(").replace("\\)", ")")
    txt = _DSL_TAG_RE.sub("", txt)
    txt = _WS_RE.sub(" ", txt).strip()
    return txt


def parse_bkrs_dsl_entry(headword: str, body_lines: list[str]) -> dict[str, Any] | None:
    """Parse one BKRS/BRUKS Lingvo DSL entry into clean structured glosses, senses, and examples."""
    hw = _COMBINING_ACUTE_RE.sub("", headword).strip()
    if not hw or hw.startswith("#"):
        return None
    body = "\n".join(body_lines).strip()
    if not body:
        return None

    # Extract bilingual examples before stripping [*] blocks
    examples: list[str] = []
    for m in _DSL_EX_RE.finditer(body):
        ex = strip_pinyin(_clean_dsl_text(m.group(1)))
        if ex and ex not in examples:
            examples.append(ex[:180])
            if len(examples) >= _MAX_EXAMPLES:
                break

    # Cross-reference detection (e.g. "[p]см.[/p] [ref]да и всё тут[/ref]")
    refs = [_clean_dsl_text(m.group(1)) for m in _DSL_REF_RE.finditer(body)]
    refs = [r for r in refs if r]

    body_no_ex = _DSL_STAR_BLOCK_RE.sub("", body)
    body_no_ex = _DSL_EX_RE.sub("", body_no_ex)

    pos_tags: list[str] = []
    for m in _DSL_POS_RE.finditer(body_no_ex):
        p = _clean_dsl_text(m.group(1))
        if p and p not in pos_tags and len(p) <= 24:
            pos_tags.append(p)

    # Extract [m1]...[/m] sense chunks
    raw_chunks = _DSL_M_RE.findall(body_no_ex)
    if not raw_chunks:
        raw_chunks = [line.strip() for line in body_no_ex.splitlines() if line.strip()]

    senses: list[dict[str, Any]] = []
    zh_candidates: list[str] = []
    for chunk in raw_chunks:
        chunk_pos_m = _DSL_POS_RE.search(chunk)
        chunk_pos = _clean_dsl_text(chunk_pos_m.group(1)) if chunk_pos_m else ""
        cleaned = _clean_dsl_text(chunk)
        if not cleaned:
            continue
        # Remove leading sense numbering like "1) " or "I "
        cleaned_no_num = strip_pinyin(re.sub(r"^(?:\d+\)|[IVX]+\.)\s*", "", cleaned).strip())
        if not cleaned_no_num:
            continue
        # Pure cross-reference chunk: preserve as ref marker
        if re.match(r"^см\.?\s+", cleaned_no_num, re.I) and refs:
            continue
        if cleaned_no_num not in zh_candidates:
            zh_candidates.append(cleaned_no_num)
        if len(senses) < _MAX_SENSES:
            parts = [p.strip() for p in re.split(r"[;；]", cleaned_no_num) if p.strip()]
            senses.append({"pos": chunk_pos, "meanings": parts[:4] or [cleaned_no_num]})

    zh_summary = "；".join(zh_candidates[:3])
    if len(zh_summary) > 140:
        zh_summary = zh_summary[:137].rstrip("；;，, ") + "…"

    ref_target = refs[0] if (not zh_summary and refs) else ""
    if not zh_summary and not ref_target:
        return None

    return {
        "headword": hw,
        "norm": normalize_lookup_key(hw, "ru"),
        "norm_fold": _fold_ru_yo(normalize_lookup_key(hw, "ru")),
        "phonetic": "",
        "pos": ", ".join(pos_tags[:2]),
        "zh": zh_summary,
        "en": "",
        "ref": ref_target,
        "senses": senses[:_MAX_SENSES],
        "examples": examples[:_MAX_EXAMPLES],
    }


def parse_ecdict_row(row: dict[str, str]) -> dict[str, Any] | None:
    word = (row.get("word") or "").strip()
    if not word:
        return None
    trans = (row.get("translation") or "").replace("\\n", "\n").strip()
    defn = (row.get("definition") or "").replace("\\n", "\n").strip()
    if not trans and not defn:
        return None
    phonetic = (row.get("phonetic") or "").strip()
    if phonetic and not phonetic.startswith(("/", "[")):
        phonetic = f"/{phonetic}/"

    senses: list[dict[str, Any]] = []
    zh_lines: list[str] = []
    for line in trans.splitlines():
        ln = line.strip()
        if not ln:
            continue
        # Skip low-signal "[网络]" only if we already have standard senses
        if ln.startswith("[网络]") and zh_lines:
            continue
        m = re.match(r"^([a-zA-Z]+\.)\s*(.+)$", ln)
        if m:
            pos_str, meaning = m.group(1), m.group(2).strip()
            senses.append({"pos": pos_str, "meanings": [p.strip() for p in re.split(r"[;；]", meaning) if p.strip()][:4]})
            zh_lines.append(f"{pos_str} {meaning}")
        else:
            senses.append({"pos": "", "meanings": [p.strip() for p in re.split(r"[;；]", ln) if p.strip()][:4]})
            zh_lines.append(ln)
        if len(senses) >= _MAX_SENSES:
            break

    en_lines = [ln.strip() for ln in defn.splitlines() if ln.strip()]
    zh_summary = "；".join(zh_lines[:2])
    if len(zh_summary) > 140:
        zh_summary = zh_summary[:137].rstrip("；;，, ") + "…"
    en_summary = "; ".join(en_lines[:2])
    if len(en_summary) > 140:
        en_summary = en_summary[:137].rstrip(";, ") + "…"

    norm = normalize_lookup_key(word, "en")
    return {
        "headword": word,
        "norm": norm,
        "norm_fold": norm,
        "phonetic": phonetic,
        "pos": (row.get("pos") or "").strip()[:32],
        "zh": zh_summary,
        "en": en_summary,
        "ref": "",
        "senses": senses[:_MAX_SENSES],
        "examples": [],
    }


def _create_pack_db(tmp_path: Path) -> sqlite3.Connection:
    if tmp_path.exists():
        tmp_path.unlink()
    conn = sqlite3.connect(str(tmp_path))
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.executescript(
        """
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE entries (
            norm TEXT NOT NULL,
            norm_fold TEXT NOT NULL,
            headword TEXT NOT NULL,
            phonetic TEXT NOT NULL DEFAULT '',
            pos TEXT NOT NULL DEFAULT '',
            zh TEXT NOT NULL DEFAULT '',
            en TEXT NOT NULL DEFAULT '',
            ref TEXT NOT NULL DEFAULT '',
            senses_json TEXT NOT NULL DEFAULT '[]',
            examples_json TEXT NOT NULL DEFAULT '[]'
        );
        """
    )
    return conn


def _finalize_pack_db(conn: sqlite3.Connection, tmp_path: Path, final_path: Path, entry_count: int, version: str, source_url: str) -> None:
    conn.execute("CREATE INDEX idx_entries_norm ON entries(norm)")
    conn.execute("CREATE INDEX idx_entries_norm_fold ON entries(norm_fold)")
    conn.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        [
            ("entry_count", str(entry_count)),
            ("version", version),
            ("source_url", source_url),
            ("installed_at", utc_now()),
        ],
    )
    conn.commit()
    conn.close()
    os.replace(tmp_path, final_path)


def _get_proxy_url() -> str | None:
    try:
        with get_conn() as conn:
            row = conn.execute("SELECT value_json FROM app_settings WHERE key = 'youtube_proxy'").fetchone()
        if not row or not row["value_json"]:
            return None
        data = json.loads(row["value_json"])
        if isinstance(data, dict):
            return str(data.get("proxy") or data.get("youtube_proxy") or "").strip() or None
        return str(data).strip() or None
    except Exception:
        return None


def _http_client(timeout: float = 30.0) -> httpx.AsyncClient:
    proxy = _get_proxy_url()
    kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout, read=60.0),
        "follow_redirects": True,
        "headers": {"User-Agent": "Slushay/1.0 (+https://github.com/Vania-YUE/slushay)"},
    }
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.AsyncClient(**kwargs)


async def _download_to_file(url: str, dest: Path, pack_id: str, label: str, start_pct: int = 5, end_pct: int = 60) -> None:
    async with _http_client(timeout=25.0) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            done = 0
            with open(dest, "wb") as f:
                async for chunk in resp.aiter_bytes(65536):
                    f.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = start_pct + int((done / total) * (end_pct - start_pct))
                        _set_rt(pack_id, "downloading", pct, f"正在下载 {label} ({done / 1048576:.1f} / {total / 1048576:.1f} MB)")
                    else:
                        _set_rt(pack_id, "downloading", min(end_pct - 2, start_pct + int(done / 1048576)), f"正在下载 {label} ({done / 1048576:.1f} MB)")


async def _resolve_dabruks_url() -> tuple[str, str]:
    async with _http_client(timeout=15.0) as client:
        r = await client.get("https://bkrs.info/p47")
        r.raise_for_status()
        html = r.text
    m = re.search(r'href=["\']([^"\']*downloads/daily/dabruks_(\d+)\.gz)["\']', html, re.I)
    if m:
        rel, ver = m.group(1), f"daily-{m.group(2)}"
        url = rel if rel.startswith("http") else f"https://bkrs.info/{rel.lstrip('/')}"
        return url, ver
    m2 = re.search(r'href=["\']([^"\']*dsl_dabruks_(\d+)\.zip)["\']', html, re.I)
    if m2:
        rel, ver = m2.group(1), f"dsl-{m2.group(2)}"
        url = rel if rel.startswith("http") else f"https://bkrs.info/{rel.lstrip('/')}"
        return url, ver
    raise RuntimeError("未能从 bkrs.info/p47 解析到最新 БРуКС 俄汉词典下载地址")


async def _resolve_freedict_url(fd_name: str) -> tuple[str, str]:
    async with _http_client(timeout=15.0) as client:
        r = await client.get("https://freedict.org/freedict-database.json")
        r.raise_for_status()
        catalog = r.json()
    for item in catalog:
        if item.get("name") == fd_name:
            ver = str(item.get("edition") or item.get("date") or "latest")
            for rel in item.get("releases", []):
                if rel.get("platform") == "src" and rel.get("URL"):
                    return str(rel["URL"]), ver
    raise RuntimeError(f"未能从 FreeDict 目录找到 {fd_name} 词典包")


_KTY_R2_BASE = "https://pub-c3d38cca4dc2403b88934c56748f5144.r2.dev/releases/latest"
_OEWN_FALLBACK_URL = "https://github.com/globalwordnet/english-wordnet/releases/download/2026-edition/english-wordnet-2026-json.zip"


async def _resolve_kty_url(pair: str) -> tuple[str, str]:
    """Resolve latest Wiktionary-to-Yomitan (Kaikki) bilingual ZIP URL and revision."""
    src_code, tgt_code = pair.split("-", 1)
    r2_zip = f"{_KTY_R2_BASE}/kty-{pair}.zip"
    hf_index = f"https://huggingface.co/datasets/daxida/wty-release/resolve/main/latest/index/wty-{pair}-index.json"
    hf_zip = f"https://huggingface.co/datasets/daxida/wty-release/resolve/main/latest/dict/{src_code}/{tgt_code}/wty-{pair}.zip"
    async with _http_client(timeout=15.0) as client:
        try:
            hr = await client.head(r2_zip)
            if hr.status_code == 200:
                ver = str(hr.headers.get("last-modified") or "latest")[:24]
                return r2_zip, ver
        except Exception:
            pass
        try:
            r = await client.get(hf_index)
            if r.status_code == 200:
                meta = r.json()
                dl = str(meta.get("downloadUrl") or hf_zip).strip()
                ver = str(meta.get("revision") or "latest").strip()
                if dl:
                    return dl, ver
        except Exception:
            pass
    return r2_zip, "latest"


async def _resolve_oewn_url() -> tuple[str, str]:
    """Resolve latest Open English WordNet JSON ZIP release from GitHub (with 2026 fallback)."""
    async with _http_client(timeout=15.0) as client:
        try:
            r = await client.get("https://api.github.com/repos/globalwordnet/english-wordnet/releases/latest")
            if r.status_code == 200:
                data = r.json()
                tag = str(data.get("tag_name") or "2026-edition").strip()
                assets = data.get("assets") or []
                for a in assets:
                    name = str(a.get("name") or "").lower()
                    if name.startswith("english-wordnet-") and name.endswith("-json.zip") and "-plus-" not in name:
                        url = str(a.get("browser_download_url") or "").strip()
                        if url:
                            return url, tag
        except Exception:
            pass
    return _OEWN_FALLBACK_URL, "2026-edition"


def _compile_bkrs_dsl_stream(raw_file: Path, tmp_db: Path, final_db: Path, version: str, source_url: str, pack_id: str) -> int:
    conn = _create_pack_db(tmp_db)
    batch: list[tuple[Any, ...]] = []
    count = 0

    def _flush() -> None:
        nonlocal count
        if not batch:
            return
        conn.executemany(
            """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            batch,
        )
        count += len(batch)
        batch.clear()

    def _process_text_lines(lines_iter) -> None:
        headwords: list[str] = []
        body_lines: list[str] = []

        def _commit() -> None:
            if not headwords or not body_lines:
                headwords.clear()
                body_lines.clear()
                return
            for hw in headwords:
                parsed = parse_bkrs_dsl_entry(hw, body_lines)
                if parsed and parsed["norm"]:
                    batch.append(
                        (
                            parsed["norm"],
                            parsed["norm_fold"],
                            parsed["headword"],
                            parsed["phonetic"],
                            parsed["pos"],
                            parsed["zh"],
                            parsed["en"],
                            parsed["ref"],
                            json.dumps(parsed["senses"], ensure_ascii=False),
                            json.dumps(parsed["examples"], ensure_ascii=False),
                        )
                    )
                    if len(batch) >= 5000:
                        _flush()
                        _set_rt(pack_id, "indexing", min(92, 62 + count // 6000), f"正在构建本地索引（已收录 {count:,} 条）")
            headwords.clear()
            body_lines.clear()

        for raw_line in lines_iter:
            line = raw_line.rstrip("\r\n")
            if line.startswith("\ufeff"):
                line = line.lstrip("\ufeff")
            if not line.strip():
                _commit()
                continue
            if line.startswith("#") and not headwords:
                continue
            if line[0] in (" ", "\t"):
                body_lines.append(line)
            else:
                if body_lines:
                    _commit()
                headwords.append(line.strip())
        _commit()

    if raw_file.suffix.lower() == ".zip":
        with zipfile.ZipFile(raw_file, "r") as zf:
            dsl_names = [n for n in zf.namelist() if n.lower().endswith((".dsl", ".txt"))]
            if not dsl_names:
                raise RuntimeError("压缩包内未找到 DSL 词典文件")
            with zf.open(dsl_names[0], "r") as fp:
                raw_bytes = fp.read()
                encoding = "utf-16" if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8"
                _process_text_lines(io.StringIO(raw_bytes.decode(encoding, errors="ignore")))
    else:
        with gzip.open(raw_file, "rt", encoding="utf-8", errors="ignore") as fp:
            _process_text_lines(fp)

    _flush()
    _set_rt(pack_id, "indexing", 95, f"正在写入 SQLite 索引（共 {count:,} 条）")
    _finalize_pack_db(conn, tmp_db, final_db, count, version, source_url)
    return count


def _compile_ecdict_csv(raw_file: Path, tmp_db: Path, final_db: Path, version: str, source_url: str, pack_id: str) -> int:
    conn = _create_pack_db(tmp_db)
    batch: list[tuple[Any, ...]] = []
    count = 0

    def _flush() -> None:
        nonlocal count
        if not batch:
            return
        conn.executemany(
            """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            batch,
        )
        count += len(batch)
        batch.clear()

    with open(raw_file, "r", encoding="utf-8-sig", errors="ignore", newline="") as fp:
        reader = csv.DictReader(fp)
        for row in reader:
            parsed = parse_ecdict_row(row)
            if not parsed or not parsed["norm"]:
                continue
            batch.append(
                (
                    parsed["norm"],
                    parsed["norm_fold"],
                    parsed["headword"],
                    parsed["phonetic"],
                    parsed["pos"],
                    parsed["zh"],
                    parsed["en"],
                    parsed["ref"],
                    json.dumps(parsed["senses"], ensure_ascii=False),
                    "[]",
                )
            )
            if len(batch) >= 10000:
                _flush()
                _set_rt(pack_id, "indexing", min(92, 62 + count // 25000), f"正在构建 ECDICT 索引（已收录 {count:,} 条）")

    _flush()
    _set_rt(pack_id, "indexing", 95, f"正在写入 SQLite 索引（共 {count:,} 条）")
    _finalize_pack_db(conn, tmp_db, final_db, count, version, source_url)
    return count


def parse_freedict_tei_bytes(xml_bytes: bytes, language_code: str, target_field: str = "en") -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    context = ET.iterparse(io.BytesIO(xml_bytes), events=("end",))
    for _event, elem in context:
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag != "entry":
            continue
        orths: list[str] = []
        phonetic = ""
        pos_val = ""
        quotes: list[str] = []
        for child in elem.iter():
            ctag = child.tag.rsplit("}", 1)[-1]
            txt = (child.text or "").strip()
            if not txt:
                continue
            if ctag == "orth" and txt not in orths:
                orths.append(txt)
            elif ctag == "pron" and not phonetic:
                phonetic = txt
            elif ctag == "pos" and not pos_val:
                pos_val = txt
            elif ctag == "quote" and txt not in quotes:
                quotes.append(txt)
        if orths and quotes:
            sep = "；" if target_field == "zh" else "; "
            summary = sep.join(quotes[:5])
            if len(summary) > 150:
                summary = summary[:147].rstrip("；;, ") + "…"
            senses = [{"pos": pos_val, "meanings": quotes[:5]}]
            for hw in orths[:3]:
                norm = normalize_lookup_key(hw, language_code)
                if not norm:
                    continue
                results.append(
                    {
                        "headword": hw,
                        "norm": norm,
                        "norm_fold": _fold_ru_yo(norm) if language_code == "ru" else norm,
                        "phonetic": phonetic,
                        "pos": pos_val,
                        "zh": summary if target_field == "zh" else "",
                        "en": summary if target_field != "zh" else "",
                        "ref": "",
                        "senses": senses,
                        "examples": [],
                    }
                )
        elem.clear()
    return results


def _compile_freedict_tar(
    raw_file: Path,
    language_code: str,
    tmp_db: Path,
    final_db: Path,
    version: str,
    source_url: str,
    pack_id: str,
    target_field: str = "en",
) -> int:
    xml_bytes = b""
    with tarfile.open(raw_file, mode="r:*") as tf:
        for member in tf.getmembers():
            if member.isfile() and member.name.lower().endswith(".tei"):
                fp = tf.extractfile(member)
                if fp is not None:
                    xml_bytes = fp.read()
                    break
    if not xml_bytes:
        raise RuntimeError("FreeDict 压缩包内未找到 TEI 词典文件")

    _set_rt(pack_id, "indexing", 72, "正在解析 TEI 词条…")
    parsed_items = parse_freedict_tei_bytes(xml_bytes, language_code, target_field=target_field)
    conn = _create_pack_db(tmp_db)
    rows = [
        (
            it["norm"],
            it["norm_fold"],
            it["headword"],
            it["phonetic"],
            it["pos"],
            it["zh"],
            it["en"],
            it["ref"],
            json.dumps(it["senses"], ensure_ascii=False),
            "[]",
        )
        for it in parsed_items
    ]
    conn.executemany(
        """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    _set_rt(pack_id, "indexing", 95, f"正在写入索引（共 {len(rows):,} 条）")
    _finalize_pack_db(conn, tmp_db, final_db, len(rows), version, source_url)
    return len(rows)


_WIKI_LIST_PREFIX_RE = re.compile(
    r"^\s*[*#;:]+\s*(?:(?:名詞|名词|動詞|动词|形容詞|形容词|副詞|副词)\s*)?",
    re.MULTILINE,
)
_YOMITAN_POS_MAP = {
    "n": "n.",
    "v": "v.",
    "adj": "adj.",
    "adv": "adv.",
    "pron": "pron.",
    "prep": "prep.",
    "conj": "conj.",
    "intj": "intj.",
    "det": "det.",
    "num": "num.",
    "phr": "phr.",
    "name": "n.",
    "unknown": "",
}


def _extract_yomitan_glosses_and_examples(node: Any, glosses: list[str], examples: list[str], in_examples: bool = False) -> None:
    if node is None:
        return
    if isinstance(node, str):
        s = _WIKI_LIST_PREFIX_RE.sub(" ", node)
        s = _WS_RE.sub(" ", s).strip()
        if not s:
            return
        if in_examples:
            if len(examples) < _MAX_EXAMPLES and s not in examples and len(s) <= 180:
                examples.append(s)
        else:
            if len(glosses) < 6 and s not in glosses:
                glosses.append(s)
        return
    if isinstance(node, list):
        for child in node:
            _extract_yomitan_glosses_and_examples(child, glosses, examples, in_examples)
        return
    if isinstance(node, dict):
        data = node.get("data")
        content_kind = str(data.get("content") or "") if isinstance(data, dict) else ""
        if content_kind == "backlink":
            return
        if node.get("tag") == "details":
            if "example" in content_kind.lower():
                _extract_yomitan_glosses_and_examples(node.get("content"), glosses, examples, True)
            return
        if node.get("tag") == "summary":
            return
        if node.get("tag") == "li" and not in_examples:
            buf: list[str] = []
            _extract_yomitan_glosses_and_examples(node.get("content"), buf, examples, False)
            joined = " ".join(buf).strip()
            if joined and joined not in glosses and len(glosses) < 6:
                glosses.append(joined)
            return
        _extract_yomitan_glosses_and_examples(node.get("content"), glosses, examples, in_examples)


def parse_yomitan_term_entry(entry: list[Any], language_code: str, target_field: str) -> dict[str, Any] | None:
    if not isinstance(entry, list) or len(entry) < 6:
        return None
    headword = str(entry[0] or "").strip()
    if not headword:
        return None
    norm = normalize_lookup_key(headword, language_code)
    if not norm:
        return None
    raw_pos = str(entry[2] or entry[3] or "").strip().split()[0].lower() if (entry[2] or entry[3]) else ""
    pos_label = _YOMITAN_POS_MAP.get(raw_pos, raw_pos[:16])
    glosses: list[str] = []
    examples: list[str] = []
    for def_item in (entry[5] if isinstance(entry[5], list) else []):
        if isinstance(def_item, str):
            cleaned = _WS_RE.sub(" ", _WIKI_LIST_PREFIX_RE.sub(" ", def_item)).strip()
            if cleaned and cleaned not in glosses and len(glosses) < 6:
                glosses.append(cleaned)
        elif isinstance(def_item, dict):
            _extract_yomitan_glosses_and_examples(def_item.get("content"), glosses, examples, False)
    if not glosses:
        return None
    sep = "；" if target_field == "zh" else "; "
    summary = sep.join(glosses[:3])
    if len(summary) > 150:
        summary = summary[:147].rstrip("；;, ") + "…"
    return {
        "headword": headword,
        "norm": norm,
        "norm_fold": _fold_ru_yo(norm) if language_code == "ru" else norm,
        "phonetic": "",
        "pos": pos_label,
        "zh": summary if target_field == "zh" else "",
        "en": summary if target_field != "zh" else "",
        "ref": "",
        "senses": [{"pos": pos_label, "meanings": glosses[:4]}],
        "examples": examples[:_MAX_EXAMPLES],
    }


def _compile_yomitan_zip(
    raw_file: Path,
    language_code: str,
    target_field: str,
    tmp_db: Path,
    final_db: Path,
    version: str,
    source_url: str,
    pack_id: str,
) -> int:
    conn = _create_pack_db(tmp_db)
    batch: list[tuple[Any, ...]] = []
    count = 0

    def _flush() -> None:
        nonlocal count
        if not batch:
            return
        conn.executemany(
            """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            batch,
        )
        count += len(batch)
        batch.clear()

    with zipfile.ZipFile(raw_file, "r") as zf:
        if "index.json" in zf.namelist():
            try:
                idx_meta = json.loads(zf.read("index.json"))
                if isinstance(idx_meta, dict) and idx_meta.get("revision"):
                    version = str(idx_meta["revision"]).strip()
            except Exception:
                pass
        term_banks = sorted(n for n in zf.namelist() if n.startswith("term_bank_") and n.endswith(".json"))
        if not term_banks:
            raise RuntimeError("词典压缩包内未找到 term_bank_*.json 数据文件")
        for bi, tb_name in enumerate(term_banks):
            arr = json.loads(zf.read(tb_name))
            if not isinstance(arr, list):
                continue
            for item in arr:
                parsed = parse_yomitan_term_entry(item, language_code, target_field)
                if not parsed:
                    continue
                batch.append(
                    (
                        parsed["norm"],
                        parsed["norm_fold"],
                        parsed["headword"],
                        parsed["phonetic"],
                        parsed["pos"],
                        parsed["zh"],
                        parsed["en"],
                        parsed["ref"],
                        json.dumps(parsed["senses"], ensure_ascii=False),
                        json.dumps(parsed["examples"], ensure_ascii=False),
                    )
                )
                if len(batch) >= 10000:
                    _flush()
            pct = 62 + int(((bi + 1) / max(1, len(term_banks))) * 30)
            _set_rt(pack_id, "indexing", min(92, pct), f"正在构建 Wiktionary 索引（已收录 {count + len(batch):,} 条）")

    _flush()
    _set_rt(pack_id, "indexing", 95, f"正在写入 SQLite 索引（共 {count:,} 条）")
    _finalize_pack_db(conn, tmp_db, final_db, count, version, source_url)
    return count


_OEWN_POS_MAP = {"n": "n.", "v": "v.", "a": "adj.", "s": "adj.", "r": "adv."}


def _compile_oewn_zip(
    raw_file: Path,
    tmp_db: Path,
    final_db: Path,
    version: str,
    source_url: str,
    pack_id: str,
) -> int:
    """Compile Open English WordNet JSON ZIP (synsets + entry IPA) into local SQLite pack."""
    prons: dict[str, str] = {}
    agg: dict[str, dict[str, Any]] = {}

    with zipfile.ZipFile(raw_file, "r") as zf:
        json_files = [n for n in zf.namelist() if n.endswith(".json")]
        entry_files = [n for n in json_files if "/entries-" in n or n.startswith("entries-")]
        synset_files = [
            n
            for n in json_files
            if n not in entry_files and not n.endswith("frames.json")
        ]
        if not synset_files:
            raise RuntimeError("Open English WordNet 压缩包内未找到词网 JSON 文件")

        for ef in entry_files:
            try:
                data = json.loads(zf.read(ef))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for lemma_txt, pos_map in data.items():
                if not isinstance(pos_map, dict):
                    continue
                norm = normalize_lookup_key(lemma_txt, "en")
                if not norm or norm in prons:
                    continue
                for p_obj in pos_map.values():
                    if not isinstance(p_obj, dict):
                        continue
                    plist = p_obj.get("pronunciation") or []
                    for p in plist:
                        val = str(p.get("value") if isinstance(p, dict) else p or "").strip()
                        if val:
                            prons[norm] = f"/{val}/" if not val.startswith(("/", "[")) else val
                            break
                    if norm in prons:
                        break

        for si, sf in enumerate(synset_files):
            try:
                data = json.loads(zf.read(sf))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            for obj in data.values():
                if not isinstance(obj, dict):
                    continue
                defs = [str(d).strip() for d in (obj.get("definition") or []) if str(d).strip()]
                members = [str(m).strip() for m in (obj.get("members") or []) if str(m).strip()]
                if not defs or not members:
                    continue
                pos_label = _OEWN_POS_MAP.get(str(obj.get("partOfSpeech") or "").strip().lower(), "")
                raw_ex = obj.get("example") or []
                ex_list: list[str] = []
                for ex in raw_ex:
                    txt = str(ex.get("text") if isinstance(ex, dict) else ex or "").strip()
                    if txt and len(txt) <= 180:
                        ex_list.append(txt)
                def_txt = defs[0]
                for mem in members:
                    norm = normalize_lookup_key(mem, "en")
                    if not norm:
                        continue
                    rec = agg.get(norm)
                    if rec is None:
                        rec = {
                            "headword": mem,
                            "pos_senses": {},
                            "en_list": [],
                            "examples": [],
                        }
                        agg[norm] = rec
                    if def_txt not in rec["en_list"] and len(rec["en_list"]) < 4:
                        rec["en_list"].append(def_txt)
                    bucket = rec["pos_senses"].setdefault(pos_label, [])
                    if def_txt not in bucket and len(bucket) < 4:
                        bucket.append(def_txt)
                    for ex in ex_list:
                        if ex not in rec["examples"] and len(rec["examples"]) < _MAX_EXAMPLES:
                            rec["examples"].append(ex)
            pct = 62 + int(((si + 1) / max(1, len(synset_files))) * 28)
            _set_rt(pack_id, "indexing", min(90, pct), f"正在解析 WordNet 词网（已聚合 {len(agg):,} 词条）")

    conn = _create_pack_db(tmp_db)
    batch: list[tuple[Any, ...]] = []
    count = 0
    for norm, rec in agg.items():
        en_summary = "; ".join(rec["en_list"][:2])
        if len(en_summary) > 150:
            en_summary = en_summary[:147].rstrip(";, ") + "…"
        senses = [{"pos": k, "meanings": v[:4]} for k, v in list(rec["pos_senses"].items())[:_MAX_SENSES]]
        first_pos = next(iter(rec["pos_senses"].keys()), "")
        batch.append(
            (
                norm,
                norm,
                rec["headword"],
                prons.get(norm, ""),
                first_pos,
                "",
                en_summary,
                "",
                json.dumps(senses, ensure_ascii=False),
                json.dumps(rec["examples"][:_MAX_EXAMPLES], ensure_ascii=False),
            )
        )
        if len(batch) >= 10000:
            conn.executemany(
                """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                batch,
            )
            count += len(batch)
            batch.clear()
    if batch:
        conn.executemany(
            """INSERT INTO entries (norm, norm_fold, headword, phonetic, pos, zh, en, ref, senses_json, examples_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            batch,
        )
        count += len(batch)
    _set_rt(pack_id, "indexing", 95, f"正在写入 WordNet SQLite 索引（共 {count:,} 条）")
    _finalize_pack_db(conn, tmp_db, final_db, count, version, source_url)
    return count


async def _run_download_job(pack_id: str) -> None:
    spec = PACK_BY_ID[pack_id]
    final_db = dicts_dir() / f"{pack_id}.db"
    tmp_db = final_db.with_suffix(".db.tmp")
    raw_file: Path | None = None
    try:
        _set_rt(pack_id, "downloading", 2, f"正在获取 {spec.name} 最新下载地址…")
        if pack_id == "dabruks":
            url, version = await _resolve_dabruks_url()
            ext = ".zip" if url.lower().endswith(".zip") else ".gz"
            raw_file = dicts_dir() / f".dl_{pack_id}{ext}"
            await _download_to_file(url, raw_file, pack_id, spec.name, 5, 60)
            _set_rt(pack_id, "indexing", 62, "下载完成，正在构建本地 SQLite 词典索引…")
            count = await asyncio.to_thread(_compile_bkrs_dsl_stream, raw_file, tmp_db, final_db, version, url, pack_id)
        elif pack_id == "ecdict":
            url = "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv"
            version = "master"
            raw_file = dicts_dir() / f".dl_{pack_id}.csv"
            await _download_to_file(url, raw_file, pack_id, spec.name, 5, 60)
            _set_rt(pack_id, "indexing", 62, "下载完成，正在构建 ECDICT 索引…")
            count = await asyncio.to_thread(_compile_ecdict_csv, raw_file, tmp_db, final_db, version, url, pack_id)
        elif pack_id in ("freedict_rus_eng", "freedict_spa_eng", "freedict_eng_zho"):
            fd_map = {
                "freedict_rus_eng": ("rus-eng", "en"),
                "freedict_spa_eng": ("spa-eng", "en"),
                "freedict_eng_zho": ("eng-zho", "zh"),
            }
            fd_name, target_field = fd_map[pack_id]
            url, version = await _resolve_freedict_url(fd_name)
            raw_file = dicts_dir() / f".dl_{pack_id}.tar.xz"
            await _download_to_file(url, raw_file, pack_id, spec.name, 5, 65)
            _set_rt(pack_id, "indexing", 68, "下载完成，正在解析词条…")
            count = await asyncio.to_thread(
                _compile_freedict_tar, raw_file, spec.language_code, tmp_db, final_db, version, url, pack_id, target_field
            )
        elif pack_id in ("wiktionary_en_zh", "wiktionary_es_zh", "wiktionary_es_en"):
            kty_map = {
                "wiktionary_en_zh": ("en-zh", "zh"),
                "wiktionary_es_zh": ("es-zh", "zh"),
                "wiktionary_es_en": ("es-en", "en"),
            }
            pair, target_field = kty_map[pack_id]
            url, version = await _resolve_kty_url(pair)
            raw_file = dicts_dir() / f".dl_{pack_id}.zip"
            await _download_to_file(url, raw_file, pack_id, spec.name, 5, 60)
            _set_rt(pack_id, "indexing", 62, "下载完成，正在构建 Wiktionary 本地索引…")
            count = await asyncio.to_thread(
                _compile_yomitan_zip, raw_file, spec.language_code, target_field, tmp_db, final_db, version, url, pack_id
            )
        elif pack_id == "oewn_en":
            url, version = await _resolve_oewn_url()
            raw_file = dicts_dir() / f".dl_{pack_id}.zip"
            await _download_to_file(url, raw_file, pack_id, spec.name, 5, 60)
            _set_rt(pack_id, "indexing", 62, "下载完成，正在构建 WordNet 2026 本地索引…")
            count = await asyncio.to_thread(
                _compile_oewn_zip, raw_file, tmp_db, final_db, version, url, pack_id
            )
        elif pack_id == "openrussian":
            count = await _download_and_compile_openrussian(final_db, pack_id, spec.name)
        else:
            raise RuntimeError(f"词典包 {pack_id} 不支持在线下载")

        _set_rt(pack_id, "ready", 100, f"已就绪（{count:,} 条词条）")
    except asyncio.CancelledError:
        _set_rt(pack_id, "not_installed" if not final_db.exists() else "ready", 0, "已取消下载")
        raise
    except Exception as exc:
        _set_rt(pack_id, "error", 0, f"下载或构建失败：{exc}")
    finally:
        if raw_file and raw_file.exists():
            try:
                raw_file.unlink()
            except OSError:
                pass
        if tmp_db.exists():
            try:
                tmp_db.unlink()
            except OSError:
                pass
        with _STATE_LOCK:
            _ACTIVE_TASKS.pop(pack_id, None)


async def _download_and_compile_openrussian(final_db: Path, pack_id: str, name: str) -> int:
    base_url = "https://raw.githubusercontent.com/Badestrand/russian-dictionary/master/"
    raw_dir = final_db.parent / "lexicon_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parts = ("nouns", "verbs", "adjectives", "others")
    for idx, part in enumerate(parts):
        dst = raw_dir / f"{part}.csv"
        pct_lo = 5 + idx * 14
        pct_hi = pct_lo + 13
        await _download_to_file(base_url + dst.name, dst, pack_id, f"{name} ({dst.name})", pct_lo, pct_hi)
    _set_rt(pack_id, "indexing", 65, "下载完成，正在构建 OpenRussian 俄英释义索引…")

    def _build() -> int:
        tmp = final_db.with_suffix(".db.tmp")
        final_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(tmp))
        count = 0
        try:
            conn.executescript(
                """
                DROP TABLE IF EXISTS lexicon_glosses;
                CREATE TABLE lexicon_glosses(
                    normalized TEXT, lemma TEXT, accented TEXT, pos TEXT, translations_en TEXT
                );
                """
            )
            batch: list[tuple[str, str, str, str, str]] = []
            for part in parts:
                path = raw_dir / f"{part}.csv"
                with path.open(encoding="utf-8-sig", newline="") as fp:
                    reader = csv.DictReader(fp, delimiter="\t", quoting=csv.QUOTE_NONE)
                    for row in reader:
                        bare = (row.get("bare") or "").strip().lower()
                        en = (row.get("translations_en") or "").strip()
                        if not bare or not en:
                            continue
                        accented = (row.get("accented") or bare).strip().replace("'", "\u0301").replace("ё́", "ё")
                        batch.append((bare.replace("ё", "е"), bare, accented, part, en))
            conn.executemany("INSERT INTO lexicon_glosses VALUES (?,?,?,?,?)", batch)
            count = len(batch)
            conn.executescript(
                """
                CREATE INDEX idx_gloss_norm ON lexicon_glosses(normalized);
                CREATE INDEX idx_gloss_lemma ON lexicon_glosses(lemma);
                """
            )
            conn.commit()
        finally:
            conn.close()
        os.replace(tmp, final_db)
        return count

    cnt = await asyncio.to_thread(_build)
    _clear_openrussian_caches()
    return cnt


def _iter_openrussian_stress_forms(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        fieldnames = rows.fieldnames or []
        slots = [
            "accented",
            *fieldnames[{"verbs": 6, "nouns": 10}.get(path.stem, 4) :],
        ]
        for row in rows:
            bare = (row.get("bare") or "").strip().lower()
            if not bare:
                continue
            for slot in slots:
                value = (row.get(slot) or "") or (bare if slot == "accented" else "")
                for part in re.split("[,;]", value):
                    form = (
                        part.strip(" ()")
                        .lower()
                        .replace("'", "\u0301")
                        .replace("ё́", "ё")
                    )
                    if not form or form == "-":
                        continue
                    raw = form.replace("\u0301", "")
                    yield (
                        raw.replace("ё", "е"),
                        raw,
                        form,
                        bare,
                        path.stem,
                        slot,
                        f"{path.name}:{rows.line_num}",
                    )


def _iter_openrussian_glosses(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        for row in rows:
            bare = (row.get("bare") or "").strip().lower()
            en = (row.get("translations_en") or "").strip()
            if not bare or not en:
                continue
            accented = (
                (row.get("accented") or bare)
                .strip()
                .replace("'", "\u0301")
                .replace("ё́", "ё")
            )
            yield (bare.replace("ё", "е"), bare, accented, path.stem, en)


def _clear_openrussian_caches() -> None:
    try:
        stress_dictionary_cache.cache_clear()
        stress_candidates_cache.cache_clear()
        lookup_openrussian_gloss.cache_clear()
    except Exception:
        pass


def get_ru_stress_lexicon_status() -> dict[str, Any]:
    path = get_stress_lexicon_path()
    installed = path.exists() and path.stat().st_size > 0
    with _STATE_LOCK:
        rt = dict(_DOWNLOAD_STATES.get(_RU_STRESS_TASK_ID) or {})

    state = rt.get("state") or ("ready" if installed else "not_installed")
    if state in ("downloading", "indexing"):
        progress = int(rt.get("progress", 0))
        message = str(rt.get("message", ""))
    elif state == "error":
        progress = 0
        message = str(rt.get("message", "构建失败"))
    else:
        state = "ready" if installed else "not_installed"
        progress = 100 if installed else 0
        message = str(rt.get("message", ""))

    entry_count = 0
    disk_mb = 0.0
    if installed:
        disk_mb = round(path.stat().st_size / 1048576, 1)
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                entry_count = int(conn.execute("SELECT COUNT(*) FROM lexicon_forms").fetchone()[0])
            finally:
                conn.close()
        except Exception:
            entry_count = 0

    return {
        "installed": installed,
        "path_hint": "data/ru_stress_lexicon.db",
        "entry_count": entry_count,
        "disk_size_mb": disk_mb,
        "state": state,
        "progress": progress,
        "message": message or ("" if installed else "未检测到俄语重音词典，一键构建后可显示权威词典核实重音"),
    }


async def _run_ru_stress_lexicon_job() -> None:
    base_url = "https://raw.githubusercontent.com/Badestrand/russian-dictionary/master/"
    target_stress = get_db_path().parent / "ru_stress_lexicon.db"
    target_gloss = get_db_path().parent / "ru_gloss_lexicon.db"
    raw_dir = target_stress.parent / "lexicon_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parts = ("nouns", "verbs", "adjectives", "others")
    try:
        for idx, part in enumerate(parts):
            dst = raw_dir / f"{part}.csv"
            pct_lo = 5 + idx * 14
            pct_hi = pct_lo + 13
            if dst.exists() and dst.stat().st_size > 1024:
                try:
                    head = dst.read_bytes()[:32]
                except OSError:
                    head = b""
                if head.startswith(b"bare\taccented"):
                    _set_rt(_RU_STRESS_TASK_ID, "downloading", pct_hi, f"已复用本地 OpenRussian 词源 ({dst.name})")
                    continue
            await _download_to_file(base_url + dst.name, dst, _RU_STRESS_TASK_ID, f"OpenRussian 俄语重音词典 ({dst.name})", pct_lo, pct_hi)

        _set_rt(_RU_STRESS_TASK_ID, "indexing", 65, "词源已就绪，正在构建俄语重音与释义 SQLite 索引…")

        def _build() -> tuple[int, int]:
            import hashlib

            tmp_stress = target_stress.with_suffix(".building")
            db = sqlite3.connect(str(tmp_stress))
            try:
                db.executescript(
                    """
                    DROP TABLE IF EXISTS lexicon_meta;
                    DROP TABLE IF EXISTS lexicon_forms;
                    DROP TABLE IF EXISTS lexicon_glosses;
                    CREATE TABLE lexicon_meta(key TEXT PRIMARY KEY, value TEXT);
                    CREATE TABLE lexicon_forms(
                        normalized TEXT, surface_lower TEXT, stressed TEXT,
                        lemma TEXT, pos TEXT, slot TEXT, ref TEXT
                    );
                    CREATE TABLE lexicon_glosses(
                        normalized TEXT, lemma TEXT, accented TEXT, pos TEXT, translations_en TEXT
                    );
                    """
                )
                meta = {"source": base_url, "license": "OpenRussian CC BY-SA 4.0"}
                for part in parts:
                    p = raw_dir / f"{part}.csv"
                    meta[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
                    db.executemany("INSERT INTO lexicon_forms VALUES(?,?,?,?,?,?,?)", _iter_openrussian_stress_forms(p))
                    db.executemany("INSERT INTO lexicon_glosses VALUES(?,?,?,?,?)", _iter_openrussian_glosses(p))
                db.execute(
                    "INSERT INTO lexicon_forms VALUES(?,?,?,?,?,?,?)",
                    ("атлас", "атлас", "атла́с", "атлас", "nouns", "accented", "https://en.openrussian.org/ru/атлас#27321"),
                )
                db.executemany("INSERT INTO lexicon_meta VALUES(?,?)", meta.items())
                db.executescript(
                    """
                    CREATE INDEX idx_norm ON lexicon_forms(normalized);
                    CREATE INDEX idx_surface ON lexicon_forms(surface_lower);
                    CREATE INDEX idx_gloss_norm ON lexicon_glosses(normalized);
                    CREATE INDEX idx_gloss_lemma ON lexicon_glosses(lemma);
                    """
                )
                db.commit()
                form_cnt = int(db.execute("SELECT COUNT(*) FROM lexicon_forms").fetchone()[0])
                gloss_cnt = int(db.execute("SELECT COUNT(*) FROM lexicon_glosses").fetchone()[0])
            finally:
                db.close()
            os.replace(tmp_stress, target_stress)

            if not (target_gloss.exists() and target_gloss.stat().st_size > 0):
                tmp_gloss = target_gloss.with_suffix(".building")
                gdb = sqlite3.connect(str(tmp_gloss))
                try:
                    gdb.executescript(
                        """
                        DROP TABLE IF EXISTS lexicon_glosses;
                        CREATE TABLE lexicon_glosses(
                            normalized TEXT, lemma TEXT, accented TEXT, pos TEXT, translations_en TEXT
                        );
                        """
                    )
                    for part in parts:
                        p = raw_dir / f"{part}.csv"
                        gdb.executemany("INSERT INTO lexicon_glosses VALUES(?,?,?,?,?)", _iter_openrussian_glosses(p))
                    gdb.executescript(
                        """
                        CREATE INDEX idx_gloss_norm ON lexicon_glosses(normalized);
                        CREATE INDEX idx_gloss_lemma ON lexicon_glosses(lemma);
                        """
                    )
                    gdb.commit()
                finally:
                    gdb.close()
                os.replace(tmp_gloss, target_gloss)
            return form_cnt, gloss_cnt

        form_cnt, _ = await asyncio.to_thread(_build)
        _clear_openrussian_caches()
        _set_rt(_RU_STRESS_TASK_ID, "ready", 100, f"俄语重音词典已就绪（{form_cnt:,} 条词形）")
    except asyncio.CancelledError:
        _set_rt(_RU_STRESS_TASK_ID, "not_installed" if not target_stress.exists() else "ready", 0, "已取消构建")
        raise
    except Exception as exc:
        _set_rt(_RU_STRESS_TASK_ID, "error", 0, f"重音词典构建失败：{exc}")
    finally:
        with _STATE_LOCK:
            _ACTIVE_TASKS.pop(_RU_STRESS_TASK_ID, None)


def start_ru_stress_lexicon_build() -> dict[str, Any]:
    with _STATE_LOCK:
        existing = _ACTIVE_TASKS.get(_RU_STRESS_TASK_ID)
        if existing and not existing.done():
            return get_ru_stress_lexicon_status()
        _DOWNLOAD_STATES[_RU_STRESS_TASK_ID] = {
            "state": "downloading",
            "progress": 1,
            "message": "正在准备下载 OpenRussian 俄语重音词源…",
        }
        task = asyncio.create_task(_run_ru_stress_lexicon_job())
        _ACTIVE_TASKS[_RU_STRESS_TASK_ID] = task
    return get_ru_stress_lexicon_status()


def has_offline_zh_dict(language_code: str) -> bool:
    sl = language_code if language_code in ("ru", "en", "es") else "ru"
    disabled = _get_disabled_pack_ids()
    for pid in _ZH_PACK_IDS_BY_LANG.get(sl, ()):
        if pid in disabled:
            continue
        p = pack_db_path(pid)
        if p.exists() and p.stat().st_size > 0:
            return True
    return False


def has_any_offline_dict(language_code: str) -> bool:
    sl = language_code if language_code in ("ru", "en", "es") else "ru"
    disabled = _get_disabled_pack_ids()
    for spec in PACK_SPECS:
        if spec.language_code != sl or spec.id in disabled:
            continue
        p = pack_db_path(spec.id)
        if p.exists() and p.stat().st_size > 0:
            return True
    return False


def start_pack_download(pack_id: str) -> dict[str, Any]:
    if pack_id not in PACK_BY_ID:
        raise ValueError(f"未知词典包: {pack_id}")
    spec = PACK_BY_ID[pack_id]
    path = pack_db_path(pack_id)
    if spec.builtin and path.exists() and path.stat().st_size > 0:
        raise ValueError("该词典已内置，无需下载")
    with _STATE_LOCK:
        existing = _ACTIVE_TASKS.get(pack_id)
        if existing and not existing.done():
            return get_pack_status(pack_id)
        _DOWNLOAD_STATES[pack_id] = {"state": "downloading", "progress": 1, "message": "准备下载…"}
        task = asyncio.create_task(_run_download_job(pack_id))
        _ACTIVE_TASKS[pack_id] = task
    return get_pack_status(pack_id)


def _query_pack_db(db_path: Path, candidates: list[str], language_code: str) -> list[dict[str, Any]]:
    if not db_path.exists() or not candidates:
        return []
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            for cand in candidates:
                rows = conn.execute(
                    "SELECT headword, phonetic, pos, zh, en, ref, senses_json, examples_json FROM entries WHERE norm = ? LIMIT 4",
                    (cand,),
                ).fetchall()
                if not rows and language_code == "ru":
                    rows = conn.execute(
                        "SELECT headword, phonetic, pos, zh, en, ref, senses_json, examples_json FROM entries WHERE norm_fold = ? LIMIT 4",
                        (_fold_ru_yo(cand),),
                    ).fetchall()
                if rows:
                    out = [dict(r) for r in rows]
                    # Follow 1-hop cross-reference if primary entry is purely a "см." pointer
                    if not any(r.get("zh") or r.get("en") for r in out):
                        ref_target = next((r.get("ref") for r in out if r.get("ref")), "")
                        if ref_target:
                            ref_norm = normalize_lookup_key(ref_target, language_code)
                            ref_rows = conn.execute(
                                "SELECT headword, phonetic, pos, zh, en, ref, senses_json, examples_json FROM entries WHERE norm = ? LIMIT 3",
                                (ref_norm,),
                            ).fetchall()
                            if not ref_rows and language_code == "ru":
                                ref_rows = conn.execute(
                                    "SELECT headword, phonetic, pos, zh, en, ref, senses_json, examples_json FROM entries WHERE norm_fold = ? LIMIT 3",
                                    (_fold_ru_yo(ref_norm),),
                                ).fetchall()
                            if ref_rows:
                                return [dict(r) for r in ref_rows]
                    return out
        finally:
            conn.close()
    except Exception:
        return []
    return []


def _query_openrussian_builtin(candidates: list[str]) -> str:
    gloss_path = get_gloss_db_path()
    if not gloss_path.exists():
        return ""
    try:
        conn = sqlite3.connect(f"file:{gloss_path}?mode=ro", uri=True)
        try:
            for cand in candidates:
                if " " in cand:
                    continue
                clean = normalize_ru(cand, fold_yo=True)
                rows = conn.execute(
                    "SELECT translations_en FROM lexicon_glosses WHERE normalized = ? LIMIT 3",
                    (clean,),
                ).fetchall()
                if rows:
                    parts: list[str] = []
                    for (en_str,) in rows:
                        for item in str(en_str or "").split(";"):
                            s = item.strip()
                            if s and s not in parts:
                                parts.append(s)
                    if parts:
                        return "; ".join(parts[:4])
        finally:
            conn.close()
    except Exception:
        return ""
    return ""


def lookup_local_dictionaries(text: str, language_code: str, lemma: str = "") -> dict[str, Any] | None:
    """Fast (<2ms) lookup across all enabled installed local dictionary packs for `language_code`."""
    sl = language_code if language_code in ("ru", "en", "es") else "ru"
    disabled = _get_disabled_pack_ids()

    candidates: list[str] = []
    for raw in (text, lemma):
        norm = normalize_lookup_key(raw, sl)
        if norm and norm not in candidates:
            candidates.append(norm)
    if not candidates:
        return None

    zh = ""
    en = ""
    phonetic = ""
    senses: list[dict[str, Any]] = []
    examples: list[str] = []
    sources: list[str] = []
    pack_ids: list[str] = []

    specs = sorted(
        (p for p in PACK_SPECS if p.language_code == sl and p.id not in disabled),
        key=lambda p: p.priority,
    )

    for spec in specs:
        if spec.builtin and spec.id == "openrussian":
            or_en = _query_openrussian_builtin(candidates)
            if or_en:
                if not en:
                    en = or_en
                elif or_en.lower() != en.lower():
                    senses.append({"pos": "OpenRussian", "meanings": [x.strip() for x in or_en.split(";") if x.strip()][:4]})
                if spec.source_label not in sources:
                    sources.append(spec.source_label)
                pack_ids.append(spec.id)
            continue

        rows = _query_pack_db(pack_db_path(spec.id), candidates, sl)
        if not rows:
            continue

        hit_any = False
        for row in rows:
            r_zh = str(row.get("zh") or "").strip()
            if spec.id == "dabruks":
                # Packs installed before pinyin stripping still carry romanization; clean at read time.
                r_zh = strip_pinyin(r_zh)
            r_en = str(row.get("en") or "").strip()
            r_ph = str(row.get("phonetic") or "").strip()
            if r_zh and not zh:
                zh = r_zh
                hit_any = True
            if r_en and not en:
                en = r_en
                hit_any = True
            if r_ph and not phonetic:
                phonetic = r_ph
            try:
                r_senses = json.loads(row.get("senses_json") or "[]")
            except Exception:
                r_senses = []
            if spec.id == "dabruks":
                r_senses = _strip_senses_pinyin(r_senses)
            for s in r_senses:
                if isinstance(s, dict) and s.get("meanings") and len(senses) < _MAX_SENSES:
                    if s not in senses:
                        senses.append(s)
                        hit_any = True
            try:
                r_examples = json.loads(row.get("examples_json") or "[]")
            except Exception:
                r_examples = []
            for ex in r_examples:
                if not isinstance(ex, str):
                    continue
                ex = strip_pinyin(ex.strip()) if spec.id == "dabruks" else ex.strip()
                if ex and ex not in examples and len(examples) < _MAX_EXAMPLES:
                    examples.append(ex)

        if hit_any:
            if spec.source_label not in sources:
                sources.append(spec.source_label)
            pack_ids.append(spec.id)

    if not zh and not en:
        return None

    return {
        "zh": zh,
        "en": en,
        "phonetic": phonetic,
        "senses": senses[:_MAX_SENSES],
        "examples": examples[:_MAX_EXAMPLES],
        "sources": sources,
        "pack_ids": pack_ids,
        "has_downloaded_pack": any(not PACK_BY_ID[pid].builtin for pid in pack_ids if pid in PACK_BY_ID),
    }
