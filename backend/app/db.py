from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT_DIR / "data" / "slushay.db"


def get_db_path() -> Path:
    raw = os.environ.get("SLUSHAY_DB_PATH", "").strip()
    if not raw:
        return DEFAULT_DB_PATH
    p = Path(raw)
    return p if p.is_absolute() else (ROOT_DIR / p)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT DEFAULT '',
    duration_ms INTEGER DEFAULT 0,
    thumbnail_url TEXT DEFAULT '',
    last_position_ms INTEGER DEFAULT 0,
    playback_rate REAL DEFAULT 1.0,
    subtitle_offset_ms INTEGER DEFAULT 0,
    lead_ms INTEGER DEFAULT 0,
    lag_ms INTEGER DEFAULT 0,
    embed_status TEXT DEFAULT 'unknown',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_cues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    track_lang TEXT NOT NULL DEFAULT 'ru',
    cue_index INTEGER NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    raw_text TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'srt',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_raw_cues_video_lang ON raw_cues(video_id, track_lang, cue_index);

CREATE TABLE IF NOT EXISTS sentences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    seq_index INTEGER NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    text_ru TEXT NOT NULL,
    text_ru_stressed TEXT DEFAULT '',
    text_zh TEXT DEFAULT '',
    text_en TEXT DEFAULT '',
    raw_cue_ids_json TEXT NOT NULL DEFAULT '[]',
    is_edited INTEGER NOT NULL DEFAULT 0,
    original_text_ru TEXT NOT NULL,
    original_start_ms INTEGER NOT NULL,
    original_end_ms INTEGER NOT NULL,
    bookmarked INTEGER NOT NULL DEFAULT 0,
    note TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sentences_video_seq ON sentences(video_id, seq_index);

CREATE TABLE IF NOT EXISTS lemmas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma TEXT NOT NULL,
    normalized TEXT NOT NULL,
    pos TEXT DEFAULT '',
    gender TEXT DEFAULT '',
    aspect TEXT DEFAULT '',
    animacy TEXT DEFAULT '',
    stressed_form TEXT DEFAULT '',
    mastery_status TEXT NOT NULL DEFAULT 'New',
    gloss_zh TEXT DEFAULT '',
    gloss_en TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(lemma, pos)
);
CREATE INDEX IF NOT EXISTS idx_lemmas_normalized ON lemmas(normalized);

CREATE TABLE IF NOT EXISTS word_forms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma_id INTEGER REFERENCES lemmas(id) ON DELETE SET NULL,
    surface TEXT NOT NULL,
    normalized TEXT NOT NULL,
    stressed_form TEXT DEFAULT '',
    stress_confidence TEXT NOT NULL DEFAULT 'unknown',
    pos TEXT DEFAULT '',
    case_tag TEXT DEFAULT '',
    number_tag TEXT DEFAULT '',
    gender_tag TEXT DEFAULT '',
    tense_tag TEXT DEFAULT '',
    person_tag TEXT DEFAULT '',
    aspect_tag TEXT DEFAULT '',
    reflexive INTEGER NOT NULL DEFAULT 0,
    morph_tags_json TEXT NOT NULL DEFAULT '{}',
    candidates_json TEXT NOT NULL DEFAULT '[]',
    is_ambiguous INTEGER NOT NULL DEFAULT 0,
    UNIQUE(normalized, lemma_id, pos, case_tag, number_tag, tense_tag, person_tag)
);
CREATE INDEX IF NOT EXISTS idx_word_forms_normalized ON word_forms(normalized);
CREATE INDEX IF NOT EXISTS idx_word_forms_lemma ON word_forms(lemma_id);

CREATE TABLE IF NOT EXISTS token_occurrences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sentence_id INTEGER NOT NULL REFERENCES sentences(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    token_index INTEGER NOT NULL,
    surface TEXT NOT NULL,
    normalized TEXT NOT NULL,
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL,
    word_form_id INTEGER REFERENCES word_forms(id) ON DELETE SET NULL,
    lemma_id INTEGER REFERENCES lemmas(id) ON DELETE SET NULL,
    is_punctuation INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tokens_sentence ON token_occurrences(sentence_id, token_index);
CREATE INDEX IF NOT EXISTS idx_tokens_lemma ON token_occurrences(lemma_id);
CREATE INDEX IF NOT EXISTS idx_tokens_video ON token_occurrences(video_id);

CREATE TABLE IF NOT EXISTS senses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma_id INTEGER NOT NULL REFERENCES lemmas(id) ON DELETE CASCADE,
    meaning_zh TEXT DEFAULT '',
    meaning_en TEXT DEFAULT '',
    register TEXT DEFAULT 'neutral',
    example_ru TEXT DEFAULT '',
    source TEXT DEFAULT 'local'
);

CREATE TABLE IF NOT EXISTS phrases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text_ru TEXT NOT NULL,
    normalized TEXT NOT NULL,
    meaning_zh TEXT DEFAULT '',
    meaning_en TEXT DEFAULT '',
    collocation_note TEXT DEFAULT '',
    context_sentence_id INTEGER REFERENCES sentences(id) ON DELETE SET NULL,
    video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    start_ms INTEGER DEFAULT 0,
    mastery_status TEXT NOT NULL DEFAULT 'New',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corpus_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type TEXT NOT NULL DEFAULT 'word',
    text_ru TEXT NOT NULL,
    normalized TEXT NOT NULL,
    lemma_id INTEGER REFERENCES lemmas(id) ON DELETE SET NULL,
    lemma_text TEXT DEFAULT '',
    word_form_text TEXT DEFAULT '',
    meaning_zh TEXT DEFAULT '',
    meaning_en TEXT DEFAULT '',
    sentence_id INTEGER REFERENCES sentences(id) ON DELETE SET NULL,
    sentence_text TEXT DEFAULT '',
    context_before TEXT DEFAULT '',
    context_after TEXT DEFAULT '',
    video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    video_title TEXT DEFAULT '',
    timestamp_ms INTEGER DEFAULT 0,
    mastery_status TEXT NOT NULL DEFAULT 'Learning',
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_corpus_lemma ON corpus_items(lemma_id);
CREATE INDEX IF NOT EXISTS idx_corpus_normalized ON corpus_items(normalized);

CREATE TABLE IF NOT EXISTS learning_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'New',
    confidence INTEGER NOT NULL DEFAULT 0,
    exposure_count INTEGER NOT NULL DEFAULT 0,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(target_type, target_id)
);

CREATE TABLE IF NOT EXISTS review_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    learning_record_id INTEGER NOT NULL REFERENCES learning_records(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL,
    interval_days REAL NOT NULL DEFAULT 1.0,
    ease_factor REAL NOT NULL DEFAULT 2.5,
    reviewed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS translation_cache (
    cache_key TEXT PRIMARY KEY,
    source_text TEXT NOT NULL,
    lemma TEXT DEFAULT '',
    context_hash TEXT DEFAULT '',
    target_lang TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    translation_type TEXT NOT NULL,
    result_json TEXT NOT NULL,
    token_usage_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL,
    temperature REAL NOT NULL DEFAULT 0.2,
    system_prompt TEXT DEFAULT '',
    timeout_sec INTEGER NOT NULL DEFAULT 30,
    max_concurrency INTEGER NOT NULL DEFAULT 3,
    budget_limit_usd REAL NOT NULL DEFAULT 5.0,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dictionary_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    url_template TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'external',
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stress_cache (
    cache_key TEXT PRIMARY KEY,
    surface TEXT NOT NULL,
    lemma TEXT DEFAULT '',
    context_hash TEXT DEFAULT '',
    lexicon_version TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stress_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    normalized_surface TEXT NOT NULL,
    lemma TEXT NOT NULL DEFAULT '',
    context_hash TEXT NOT NULL DEFAULT '',
    stressed_form TEXT NOT NULL,
    stress_positions_json TEXT NOT NULL DEFAULT '[]',
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(normalized_surface, lemma, context_hash)
);
CREATE INDEX IF NOT EXISTS idx_stress_overrides_norm ON stress_overrides(normalized_surface, lemma);

CREATE TABLE IF NOT EXISTS caption_cache (
    youtube_id TEXT NOT NULL,
    language_code TEXT NOT NULL,
    track_lang TEXT NOT NULL DEFAULT '',
    is_generated INTEGER,
    extractor_level TEXT NOT NULL DEFAULT '',
    title TEXT DEFAULT '',
    channel TEXT DEFAULT '',
    duration_ms INTEGER DEFAULT 0,
    raw_cues_json TEXT NOT NULL DEFAULT '[]',
    words_json TEXT NOT NULL DEFAULT '[]',
    aux_zh_json TEXT NOT NULL DEFAULT '[]',
    aux_en_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (youtube_id, language_code)
);
"""

DEFAULT_DICTIONARIES = [
    ("Грамота.ру", "https://gramota.ru/poisk?query={word}&mode=slovari", "external", 1, 1, "ru"),
    ("Викисловарь", "https://ru.wiktionary.org/wiki/{word}", "external", 1, 2, "ru"),
    ("Мультитран", "https://www.multitran.com/m.exe?s={word}&l1=2&l2=1", "external", 1, 3, "ru"),
    ("Reverso Context", "https://context.reverso.net/translation/russian-english/{word}", "external", 1, 4, "ru"),
    ("OpenRussian", "https://en.openrussian.org/ru/{word}", "external", 1, 5, "ru"),
    ("Академос (РАН)", "https://orfo.ruslang.ru/search/word?search={word}", "external", 1, 6, "ru"),
    ("RAE / DLE", "https://dle.rae.es/{word}", "external", 1, 1, "es"),
    ("WordReference", "https://www.wordreference.com/es/en/translation.asp?spen={word}", "external", 1, 2, "es"),
    ("SpanishDict", "https://www.spanishdict.com/translate/{word}", "external", 1, 3, "es"),
    ("Wikcionario", "https://es.wiktionary.org/wiki/{word}", "external", 1, 4, "es"),
    ("Reverso Context (ES)", "https://context.reverso.net/translation/spanish-english/{word}", "external", 1, 5, "es"),
    ("Cambridge Dictionary", "https://dictionary.cambridge.org/dictionary/english-chinese-simplified/{word}", "external", 1, 1, "en"),
    ("Oxford Learner's", "https://www.oxfordlearnersdictionaries.com/definition/english/{word}", "external", 1, 2, "en"),
    ("Collins Dictionary", "https://www.collinsdictionary.com/dictionary/english/{word}", "external", 1, 3, "en"),
    ("Longman (LDOCE)", "https://www.ldoceonline.com/dictionary/{word}", "external", 1, 4, "en"),
    ("Merriam-Webster", "https://www.merriam-webster.com/dictionary/{word}", "external", 1, 5, "en"),
    ("有道词典", "https://dict.youdao.com/result?word={word}&lang=en", "external", 1, 6, "en"),
]

BACKUP_TABLES = [
    "videos",
    "raw_cues",
    "sentences",
    "lemmas",
    "word_forms",
    "token_occurrences",
    "senses",
    "phrases",
    "corpus_items",
    "learning_records",
    "review_records",
    "translation_cache",
    "dictionary_sources",
    "app_settings",
]

OPTIONAL_BACKUP_TABLES = [
    "stress_overrides",
]


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(SCHEMA_SQL)
        for name in ('caption_state','caption_message','caption_job','pipeline_stage','verification_level','word_timing_source','caption_error_code','caption_started_at','caption_heartbeat_at'):
            _ensure_column(conn, "videos", name, "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "videos", "caption_attempt_count", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "videos", "caption_diagnostics_json", "TEXT NOT NULL DEFAULT '{}'")
        _ensure_column(conn, "videos", "pipeline_progress", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "videos", "word_timing_coverage", "REAL NOT NULL DEFAULT 0")
        _ensure_column(conn, "sentences", "timing_source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "sentences", "translation_state", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "start_ms", "INTEGER")
        _ensure_column(conn, "token_occurrences", "end_ms", "INTEGER")
        _ensure_column(conn, "token_occurrences", "timing_source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "confidence", "REAL NOT NULL DEFAULT 0")
        # Non-destructive incremental V2.1 migrations (existing data defaults safely to 'ru')
        _ensure_column(conn, "videos", "language_code", "TEXT NOT NULL DEFAULT 'ru'")
        _ensure_column(conn, "lemmas", "language_code", "TEXT NOT NULL DEFAULT 'ru'")
        _ensure_column(conn, "word_forms", "language_code", "TEXT NOT NULL DEFAULT 'ru'")
        _ensure_column(conn, "corpus_items", "language_code", "TEXT NOT NULL DEFAULT 'ru'")
        _ensure_column(conn, "translation_cache", "source_lang", "TEXT NOT NULL DEFAULT 'ru'")
        _ensure_column(conn, "dictionary_sources", "language_code", "TEXT NOT NULL DEFAULT 'ru'")
        # Non-destructive semantic segmentation & dictionary-verified Russian stress columns
        _ensure_column(conn, "raw_cues", "words_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "sentences", "segmentation_source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "word_forms", "stress_source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "word_forms", "stress_source_ref", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "word_forms", "stress_positions_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "word_forms", "stress_alternatives_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "word_forms", "stress_conflict", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "stressed_surface", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "stress_confidence", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "stress_source", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "stress_source_ref", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "token_occurrences", "stress_positions_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "token_occurrences", "stress_alternatives_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "token_occurrences", "stress_conflict", "TEXT NOT NULL DEFAULT ''")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_lang ON videos(language_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lemmas_lang_norm ON lemmas(language_code, normalized)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_corpus_lang ON corpus_items(language_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_dict_lang ON dictionary_sources(language_code, enabled)")

        conn.execute("UPDATE sentences SET text_zh='' WHERE text_zh='[未配置 AI Key · 本地占位] ' || text_ru")
        conn.execute("UPDATE sentences SET text_en='' WHERE text_en='[No AI Key · Local Placeholder] ' || text_ru")
        for name, url_template, kind, enabled, sort_order, lang_code in DEFAULT_DICTIONARIES:
            conn.execute(
                """
                INSERT OR IGNORE INTO dictionary_sources (name, url_template, kind, enabled, sort_order, language_code)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, url_template, kind, enabled, sort_order, lang_code),
            )


def export_backup(db_path: Path | None = None) -> dict[str, Any]:
    with get_conn(db_path) as conn:
        data: dict[str, Any] = {
            "schema_version": 1,
            "exported_at": utc_now(),
            "tables": {},
        }
        for table in BACKUP_TABLES + OPTIONAL_BACKUP_TABLES:
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            data["tables"][table] = [dict(r) for r in rows]
        return data


def restore_backup(payload: dict[str, Any], db_path: Path | None = None) -> dict[str, int]:
    if "tables" not in payload or not isinstance(payload["tables"], dict):
        raise ValueError("Invalid backup payload: missing 'tables'")
    required_tables = set(BACKUP_TABLES)
    allowed_tables = required_tables | set(OPTIONAL_BACKUP_TABLES)
    provided_tables = set(payload["tables"])
    if payload.get("schema_version") != 1 or not required_tables.issubset(provided_tables) or not provided_tables.issubset(allowed_tables):
        raise ValueError("备份不完整或版本不兼容，原数据已保留")
    restore_order = [t for t in (BACKUP_TABLES + OPTIONAL_BACKUP_TABLES) if t in provided_tables]
    counts: dict[str, int] = {}
    with get_conn(db_path) as conn:
        for table in restore_order:
            rows = payload["tables"][table]
            allowed = {col["name"] for col in conn.execute(f"PRAGMA table_info({table})")}
            if not isinstance(rows, list) or any(not isinstance(row, dict) or not row or
                    not set(row).issubset(allowed) or row.keys() != rows[0].keys() for row in rows):
                raise ValueError(f"无效的备份表 {table}")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("PRAGMA defer_foreign_keys = ON;")
        try:
            for table in reversed(restore_order):
                conn.execute(f"DELETE FROM {table}")
            for table in restore_order:
                rows = payload["tables"].get(table, [])
                if not isinstance(rows, list) or not rows:
                    counts[table] = 0
                    continue
                cols = list(rows[0].keys())
                placeholders = ", ".join(["?"] * len(cols))
                col_list = ", ".join(cols)
                sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"
                for row in rows:
                    conn.execute(sql, [row.get(c) for c in cols])
                counts[table] = len(rows)
        finally:
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("备份关联数据不完整")
    return counts
