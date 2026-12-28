from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.tenancy import ADMIN_ID, scope_connection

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


def _open(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    conn = _open(db_path)
    try:
        scope_connection(conn, PRIVATE_TABLES)
        return conn
    except Exception:
        conn.close()
        raise


@contextmanager
def get_conn(db_path: Path | None = None, *, system: bool = False) -> Iterator[sqlite3.Connection]:
    conn = _open(db_path) if system else connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT,
    role TEXT NOT NULL DEFAULT 'user',
    is_active INTEGER NOT NULL DEFAULT 1,
    token_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revoked_access_tokens (
    jti TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    revoked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revoked_access_tokens_exp ON revoked_access_tokens(expires_at);
CREATE TABLE IF NOT EXISTS user_quotas (
    user_id INTEGER NOT NULL REFERENCES users(id),
    usage_date TEXT NOT NULL,
    service TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    reserved INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    PRIMARY KEY(user_id, usage_date, service)
);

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
    updated_at TEXT NOT NULL,
    caption_state TEXT NOT NULL DEFAULT '',
    caption_message TEXT NOT NULL DEFAULT '',
    caption_job TEXT NOT NULL DEFAULT '',
    pipeline_stage TEXT NOT NULL DEFAULT '',
    verification_level TEXT NOT NULL DEFAULT '',
    word_timing_source TEXT NOT NULL DEFAULT '',
    caption_error_code TEXT NOT NULL DEFAULT '',
    caption_started_at TEXT NOT NULL DEFAULT '',
    caption_heartbeat_at TEXT NOT NULL DEFAULT '',
    caption_attempt_count INTEGER NOT NULL DEFAULT 0,
    caption_diagnostics_json TEXT NOT NULL DEFAULT '{}',
    pipeline_progress INTEGER NOT NULL DEFAULT 0,
    word_timing_coverage REAL NOT NULL DEFAULT 0,
    language_code TEXT NOT NULL DEFAULT 'ru',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    source_platform TEXT NOT NULL DEFAULT 'youtube',
    source_id TEXT NOT NULL DEFAULT '',
    source_meta_json TEXT NOT NULL DEFAULT '{}',
    visibility TEXT NOT NULL DEFAULT 'private',
    topic_slug TEXT NOT NULL DEFAULT '',
    cefr_level TEXT NOT NULL DEFAULT '',
    catalog_order INTEGER NOT NULL DEFAULT 0,
    published_at TEXT NOT NULL DEFAULT '',
    media_audio_key TEXT NOT NULL DEFAULT '',
    media_video_key TEXT NOT NULL DEFAULT '',
    cover_key TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS catalog_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language_code TEXT NOT NULL,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT '',
    accent_color TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(language_code, slug)
);

CREATE TABLE IF NOT EXISTS user_lesson_state (
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    last_position_ms INTEGER NOT NULL DEFAULT 0,
    playback_rate REAL NOT NULL DEFAULT 1.0,
    subtitle_offset_ms INTEGER NOT NULL DEFAULT 0,
    lead_ms INTEGER NOT NULL DEFAULT 0,
    lag_ms INTEGER NOT NULL DEFAULT 0,
    in_shelf INTEGER NOT NULL DEFAULT 0,
    last_opened_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);

CREATE TABLE IF NOT EXISTS user_sentence_marks (
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    sentence_id INTEGER NOT NULL REFERENCES sentences(id) ON DELETE CASCADE,
    bookmarked INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, sentence_id)
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    family_id TEXT NOT NULL,
    device_label TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    replaced_by_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id, revoked_at);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_family ON refresh_tokens(family_id);

CREATE TABLE IF NOT EXISTS raw_cues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    track_lang TEXT NOT NULL DEFAULT 'ru',
    cue_index INTEGER NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    raw_text TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'srt',
    created_at TEXT NOT NULL,
    words_json TEXT NOT NULL DEFAULT '[]',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_raw_cues_video_lang ON raw_cues(user_id, video_id, track_lang, cue_index);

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
    note TEXT DEFAULT '',
    timing_source TEXT NOT NULL DEFAULT '',
    translation_state TEXT NOT NULL DEFAULT '',
    segmentation_source TEXT NOT NULL DEFAULT '',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_sentences_video_seq ON sentences(user_id, video_id, seq_index);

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
    language_code TEXT NOT NULL DEFAULT 'ru',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    UNIQUE(user_id, language_code, lemma, pos)
);
CREATE INDEX IF NOT EXISTS idx_lemmas_normalized ON lemmas(user_id, normalized);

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
    language_code TEXT NOT NULL DEFAULT 'ru',
    stress_source TEXT NOT NULL DEFAULT '',
    stress_source_ref TEXT NOT NULL DEFAULT '',
    stress_positions_json TEXT NOT NULL DEFAULT '[]',
    stress_alternatives_json TEXT NOT NULL DEFAULT '[]',
    stress_conflict TEXT NOT NULL DEFAULT '',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    UNIQUE(user_id, normalized, lemma_id, pos, case_tag, number_tag, tense_tag, person_tag)
);
CREATE INDEX IF NOT EXISTS idx_word_forms_normalized ON word_forms(user_id, normalized);
CREATE INDEX IF NOT EXISTS idx_word_forms_lemma ON word_forms(user_id, lemma_id);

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
    is_punctuation INTEGER NOT NULL DEFAULT 0,
    start_ms INTEGER,
    end_ms INTEGER,
    timing_source TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0,
    stressed_surface TEXT NOT NULL DEFAULT '',
    stress_confidence TEXT NOT NULL DEFAULT '',
    stress_source TEXT NOT NULL DEFAULT '',
    stress_source_ref TEXT NOT NULL DEFAULT '',
    stress_positions_json TEXT NOT NULL DEFAULT '[]',
    stress_alternatives_json TEXT NOT NULL DEFAULT '[]',
    stress_conflict TEXT NOT NULL DEFAULT '',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS idx_tokens_sentence ON token_occurrences(user_id, sentence_id, token_index);
CREATE INDEX IF NOT EXISTS idx_tokens_lemma ON token_occurrences(user_id, lemma_id);
CREATE INDEX IF NOT EXISTS idx_tokens_video ON token_occurrences(user_id, video_id);

CREATE TABLE IF NOT EXISTS senses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma_id INTEGER NOT NULL REFERENCES lemmas(id) ON DELETE CASCADE,
    meaning_zh TEXT DEFAULT '',
    meaning_en TEXT DEFAULT '',
    register TEXT DEFAULT 'neutral',
    example_ru TEXT DEFAULT '',
    source TEXT DEFAULT 'local',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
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
    created_at TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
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
    updated_at TEXT NOT NULL,
    language_code TEXT NOT NULL DEFAULT 'ru',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    source_platform TEXT NOT NULL DEFAULT 'youtube',
    source_id TEXT NOT NULL DEFAULT '',
    source_meta_json TEXT NOT NULL DEFAULT '{}',
    visibility TEXT NOT NULL DEFAULT 'private',
    topic_slug TEXT NOT NULL DEFAULT '',
    cefr_level TEXT NOT NULL DEFAULT '',
    catalog_order INTEGER NOT NULL DEFAULT 0,
    published_at TEXT NOT NULL DEFAULT '',
    media_audio_key TEXT NOT NULL DEFAULT '',
    media_video_key TEXT NOT NULL DEFAULT '',
    cover_key TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS catalog_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    language_code TEXT NOT NULL,
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT '',
    accent_color TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(language_code, slug)
);

CREATE TABLE IF NOT EXISTS user_lesson_state (
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    last_position_ms INTEGER NOT NULL DEFAULT 0,
    playback_rate REAL NOT NULL DEFAULT 1.0,
    subtitle_offset_ms INTEGER NOT NULL DEFAULT 0,
    lead_ms INTEGER NOT NULL DEFAULT 0,
    lag_ms INTEGER NOT NULL DEFAULT 0,
    in_shelf INTEGER NOT NULL DEFAULT 0,
    last_opened_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);

CREATE TABLE IF NOT EXISTS user_sentence_marks (
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    sentence_id INTEGER NOT NULL REFERENCES sentences(id) ON DELETE CASCADE,
    bookmarked INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, sentence_id)
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    family_id TEXT NOT NULL,
    device_label TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    replaced_by_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id, revoked_at);
CREATE INDEX IF NOT EXISTS idx_refresh_tokens_family ON refresh_tokens(family_id);
CREATE INDEX IF NOT EXISTS idx_corpus_lemma ON corpus_items(user_id, lemma_id);
CREATE INDEX IF NOT EXISTS idx_corpus_normalized ON corpus_items(user_id, normalized);

CREATE TABLE IF NOT EXISTS learning_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'New',
    confidence INTEGER NOT NULL DEFAULT 0,
    exposure_count INTEGER NOT NULL DEFAULT 0,
    last_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    UNIQUE(user_id, target_type, target_id)
);

CREATE TABLE IF NOT EXISTS review_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    learning_record_id INTEGER NOT NULL REFERENCES learning_records(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL,
    interval_days REAL NOT NULL DEFAULT 1.0,
    ease_factor REAL NOT NULL DEFAULT 2.5,
    reviewed_at TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS translation_cache (
    cache_key TEXT NOT NULL,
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
    created_at TEXT NOT NULL,
    source_lang TEXT NOT NULL DEFAULT 'ru',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    PRIMARY KEY (user_id, cache_key)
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
    created_at TEXT NOT NULL,
    service TEXT NOT NULL DEFAULT 'translation',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS dictionary_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url_template TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'external',
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    language_code TEXT NOT NULL DEFAULT 'ru',
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    UNIQUE(user_id, language_code, name)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS stress_cache (
    cache_key TEXT NOT NULL,
    surface TEXT NOT NULL,
    lemma TEXT DEFAULT '',
    context_hash TEXT DEFAULT '',
    lexicon_version TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    PRIMARY KEY (user_id, cache_key)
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
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    UNIQUE(user_id, normalized_surface, lemma, context_hash)
);
CREATE INDEX IF NOT EXISTS idx_stress_overrides_norm ON stress_overrides(user_id, normalized_surface, lemma);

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
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id),
    PRIMARY KEY (user_id, youtube_id, language_code)
);

CREATE TABLE IF NOT EXISTS study_activity_days (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
    study_date TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    video_id INTEGER NOT NULL DEFAULT 0,
    video_title TEXT NOT NULL DEFAULT '',
    language_code TEXT NOT NULL DEFAULT 'ru',
    last_position_ms INTEGER NOT NULL DEFAULT 0,
    hit_count INTEGER NOT NULL DEFAULT 1,
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    UNIQUE(user_id, study_date, activity_type, video_id)
);
CREATE INDEX IF NOT EXISTS idx_study_activity_user_date
    ON study_activity_days(user_id, study_date DESC, last_at DESC);
"""

DEFAULT_DICTIONARIES = [
    ("大BKRS (俄汉)", "https://bkrs.info/slovo.php?ch={word}", "external", 1, 1, "ru"),
    ("DeepL 翻译", "https://www.deepl.com/translator#ru/zh-hans/{word}", "external", 1, 2, "ru"),
    ("Грамота.ру", "https://gramota.ru/poisk?query={word}&mode=slovari", "external", 1, 3, "ru"),
    ("Викисловарь", "https://ru.wiktionary.org/wiki/{word}", "external", 1, 4, "ru"),
    ("Мультитран", "https://www.multitran.com/m.exe?s={word}&l1=2&l2=1", "external", 1, 5, "ru"),
    ("Reverso Context", "https://context.reverso.net/translation/russian-english/{word}", "external", 1, 6, "ru"),
    ("OpenRussian", "https://en.openrussian.org/ru/{word}", "external", 1, 7, "ru"),
    ("Академос (РАН)", "https://orfo.ruslang.ru/search/word?search={word}", "external", 1, 8, "ru"),
    ("DeepL 翻译", "https://www.deepl.com/translator#es/zh-hans/{word}", "external", 1, 1, "es"),
    ("RAE / DLE", "https://dle.rae.es/{word}", "external", 1, 2, "es"),
    ("WordReference", "https://www.wordreference.com/es/en/translation.asp?spen={word}", "external", 1, 3, "es"),
    ("SpanishDict", "https://www.spanishdict.com/translate/{word}", "external", 1, 4, "es"),
    ("Wikcionario", "https://es.wiktionary.org/wiki/{word}", "external", 1, 5, "es"),
    ("Reverso Context (ES)", "https://context.reverso.net/translation/spanish-english/{word}", "external", 1, 6, "es"),
    ("DeepL 翻译", "https://www.deepl.com/translator#en/zh-hans/{word}", "external", 1, 1, "en"),
    ("Cambridge Dictionary", "https://dictionary.cambridge.org/dictionary/english-chinese-simplified/{word}", "external", 1, 2, "en"),
    ("Oxford Learner's", "https://www.oxfordlearnersdictionaries.com/definition/english/{word}", "external", 1, 3, "en"),
    ("Collins Dictionary", "https://www.collinsdictionary.com/dictionary/english/{word}", "external", 1, 4, "en"),
    ("Longman (LDOCE)", "https://www.ldoceonline.com/dictionary/{word}", "external", 1, 5, "en"),
    ("Merriam-Webster", "https://www.merriam-webster.com/dictionary/{word}", "external", 1, 6, "en"),
    ("有道词典", "https://dict.youdao.com/result?word={word}&lang=en", "external", 1, 7, "en"),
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
    "study_activity_days",
]


PRIVATE_TABLES = BACKUP_TABLES + OPTIONAL_BACKUP_TABLES + [
    "ai_providers",
    "stress_cache",
    "caption_cache",
    "user_lesson_state",
    "user_sentence_marks",
]
SCHEMA_VERSION = 3

DEFAULT_CATALOG_TOPICS = [
    ("news", "新闻时事", "国内外新闻播报、时事评论与真实语速精听", "newspaper", "#4f8cff", 1),
    ("daily", "日常对话", "高频生活场景、街头采访与地道口语表达", "message-circle", "#38b2ac", 2),
    ("film", "影视访谈", "电影片段、人物访谈与纪录片精听", "film", "#a78bfa", 3),
    ("culture", "文学文化", "文学朗读、历史人文与深度专题", "book-open", "#f59e0b", 4),
    ("podcast", "播客电台", "自然聊播、双人对话与慢速/常速电台", "radio", "#ec4899", 5),
    ("exam", "考级备考", "分级别真题听力、高频词块与专项强化", "graduation-cap", "#10b981", 6),
]

VIDEO_V3_COLUMNS: list[tuple[str, str]] = [
    ("source_platform", "TEXT NOT NULL DEFAULT 'youtube'"),
    ("source_id", "TEXT NOT NULL DEFAULT ''"),
    ("source_meta_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("visibility", "TEXT NOT NULL DEFAULT 'private'"),
    ("topic_slug", "TEXT NOT NULL DEFAULT ''"),
    ("cefr_level", "TEXT NOT NULL DEFAULT ''"),
    ("catalog_order", "INTEGER NOT NULL DEFAULT 0"),
    ("published_at", "TEXT NOT NULL DEFAULT ''"),
    ("media_audio_key", "TEXT NOT NULL DEFAULT ''"),
    ("media_video_key", "TEXT NOT NULL DEFAULT ''"),
    ("cover_key", "TEXT NOT NULL DEFAULT ''"),
]

CATALOG_REF_TABLES = {"corpus_items", "phrases", "user_lesson_state", "user_sentence_marks"}


def seed_catalog_topics(conn: sqlite3.Connection) -> None:
    now = utc_now()
    rows = [
        (lang, slug, name, desc, icon, color, order, 1, now, now)
        for lang in ("ru", "es", "en")
        for slug, name, desc, icon, color, order in DEFAULT_CATALOG_TOPICS
    ]
    conn.executemany(
        """INSERT OR IGNORE INTO main.catalog_topics
        (language_code, slug, name, description, icon, accent_color, sort_order, is_active, created_at, updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""",
        rows,
    )


def seed_dictionaries(conn, uid):
    conn.executemany(
        """INSERT OR IGNORE INTO main.dictionary_sources
        (name,url_template,kind,enabled,sort_order,language_code,user_id) VALUES (?,?,?,?,?,?,?)""",
        [(*row, uid) for row in DEFAULT_DICTIONARIES],
    )


def _install_owner_triggers(conn: sqlite3.Connection, tables: list[str]) -> None:
    for table in tables:
        if not any(conn.execute(f"PRAGMA index_info({idx['name']})").fetchone()["name"] == "user_id"
                   for idx in conn.execute(f"PRAGMA index_list({table})")):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_owner ON {table}(user_id)")
        # A plain FK only proves existence. Check ownership too, including nullable
        # references whose ON DELETE SET NULL must leave the child's owner intact.
        checks = []
        allow_catalog = table in CATALOG_REF_TABLES
        for fk in conn.execute(f"PRAGMA foreign_key_list({table})"):
            parent, col = fk["table"], fk["from"]
            if parent == "users":
                continue
            if allow_catalog and parent == "videos":
                checks.append(
                    f"(NEW.{col} IS NOT NULL AND NOT EXISTS "
                    f"(SELECT 1 FROM videos WHERE id=NEW.{col} AND (user_id=NEW.user_id OR visibility='catalog')))"
                )
            elif allow_catalog and parent == "sentences":
                checks.append(
                    f"(NEW.{col} IS NOT NULL AND NOT EXISTS "
                    f"(SELECT 1 FROM sentences s JOIN videos v ON v.id=s.video_id "
                    f"WHERE s.id=NEW.{col} AND (s.user_id=NEW.user_id OR v.visibility='catalog')))"
                )
            else:
                checks.append(
                    f"(NEW.{col} IS NOT NULL AND NOT EXISTS "
                    f"(SELECT 1 FROM {parent} WHERE id=NEW.{col} AND user_id=NEW.user_id))"
                )
        if table == "user_sentence_marks":
            checks.append(
                "(NOT EXISTS (SELECT 1 FROM sentences s WHERE s.id=NEW.sentence_id AND s.video_id=NEW.video_id))"
            )
        if table == "learning_records":
            for kind, parent in (("lemma", "lemmas"), ("corpus", "corpus_items")):
                checks.append(f"(NEW.target_type='{kind}' AND NOT EXISTS "
                              f"(SELECT 1 FROM {parent} WHERE id=NEW.target_id AND user_id=NEW.user_id))")
        for event in ("INSERT", "UPDATE"):
            conn.execute(f"DROP TRIGGER IF EXISTS {table}_owner_{event}")
            conditions = checks + (["NEW.user_id<>OLD.user_id"] if event == "UPDATE" else [])
            if conditions:
                conn.execute(f"""CREATE TRIGGER {table}_owner_{event} BEFORE {event} ON {table}
                    WHEN {" OR ".join(conditions)}
                    BEGIN SELECT RAISE(ABORT, 'Invalid owner reference'); END""")


def _owner_constraints(conn):
    _install_owner_triggers(conn, PRIVATE_TABLES)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_source ON videos(user_id,language_code,youtube_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_visibility_lang ON videos(visibility,language_code,topic_slug,catalog_order)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_platform_source ON videos(user_id,source_platform,source_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lemmas_lang_norm ON lemmas(user_id,language_code,normalized)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_corpus_lang ON corpus_items(user_id,language_code)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dict_lang ON dictionary_sources(user_id,language_code,enabled)")


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(videos)")}
    for col_name, col_def in VIDEO_V3_COLUMNS:
        if col_name not in existing_cols:
            conn.execute(f"ALTER TABLE videos ADD COLUMN {col_name} {col_def}")
    conn.execute(
        """
        UPDATE videos
        SET source_platform = CASE WHEN COALESCE(source_platform, '') = '' THEN 'youtube' ELSE source_platform END,
            source_id = CASE WHEN COALESCE(source_id, '') = '' THEN youtube_id ELSE source_id END
        """
    )
    v3_tables_sql = [
        """
        CREATE TABLE IF NOT EXISTS catalog_topics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            language_code TEXT NOT NULL,
            slug TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            icon TEXT NOT NULL DEFAULT '',
            accent_color TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(language_code, slug)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_lesson_state (
            user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            last_position_ms INTEGER NOT NULL DEFAULT 0,
            playback_rate REAL NOT NULL DEFAULT 1.0,
            subtitle_offset_ms INTEGER NOT NULL DEFAULT 0,
            lead_ms INTEGER NOT NULL DEFAULT 0,
            lag_ms INTEGER NOT NULL DEFAULT 0,
            in_shelf INTEGER NOT NULL DEFAULT 0,
            last_opened_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, video_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_sentence_marks (
            user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            sentence_id INTEGER NOT NULL REFERENCES sentences(id) ON DELETE CASCADE,
            bookmarked INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, sentence_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS refresh_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            family_id TEXT NOT NULL,
            device_label TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL,
            revoked_at TEXT,
            replaced_by_hash TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            last_used_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_refresh_tokens_user ON refresh_tokens(user_id, revoked_at)",
        "CREATE INDEX IF NOT EXISTS idx_refresh_tokens_family ON refresh_tokens(family_id)",
        "CREATE INDEX IF NOT EXISTS idx_videos_visibility_lang ON videos(visibility,language_code,topic_slug,catalog_order)",
        "CREATE INDEX IF NOT EXISTS idx_videos_platform_source ON videos(user_id,source_platform,source_id)",
    ]
    for stmt in v3_tables_sql:
        conn.execute(stmt)
    _install_owner_triggers(conn, sorted(CATALOG_REF_TABLES))
    seed_catalog_topics(conn)
    if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("v2->v3 migration integrity check failed")
    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _migrate(conn):
    existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "users" in existing:
        raise RuntimeError("Unknown users schema, migration stopped")
    legacy = [t for t in PRIVATE_TABLES if t in existing]
    high_water = dict(conn.execute("SELECT name,seq FROM sqlite_sequence")) if "sqlite_sequence" in existing else {}
    for table in legacy:
        conn.execute(f"ALTER TABLE {table} RENAME TO old_{table}")
        for idx in conn.execute(f"PRAGMA index_list(old_{table})").fetchall():
            if idx["origin"] == "c":
                name = idx["name"].replace('"', '""')
                conn.execute(f'DROP INDEX "{name}"')
    # executescript commits an open transaction. Keep all DDL and data copies atomic.
    for stmt in SCHEMA_SQL.split(";"):
        if stmt.strip():
            conn.execute(stmt)
    conn.execute("INSERT INTO users(id,username,role,created_at) VALUES (?, 'admin','admin',?)",
                 (ADMIN_ID, utc_now()))
    for table in legacy:
        cols = [r["name"] for r in conn.execute(f"PRAGMA table_info(old_{table})")]
        allowed = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")} - {"user_id"}
        if not set(cols) <= allowed:
            raise RuntimeError(f"Unexpected columns in {table}")
        names = ",".join(cols)
        conn.execute(f"INSERT INTO {table} ({names},user_id) SELECT {names},? FROM old_{table}", (ADMIN_ID,))
        if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != conn.execute(
            f"SELECT count(*) FROM old_{table}"
        ).fetchone()[0]:
            raise RuntimeError(f"Migration count mismatch: {table}")
        conn.execute(f"DROP TABLE old_{table}")
        if table in high_water:
            conn.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name=?", (high_water[table], table))
    if "videos" in legacy:
        conn.execute(
            """
            UPDATE videos
            SET source_platform = CASE WHEN COALESCE(source_platform, '') = '' THEN 'youtube' ELSE source_platform END,
                source_id = CASE WHEN COALESCE(source_id, '') = '' THEN youtube_id ELSE source_id END
            """
        )
    _owner_constraints(conn)
    if "dictionary_sources" not in existing:
        seed_dictionaries(conn, ADMIN_ID)
    seed_catalog_topics(conn)
    if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("Migration integrity check failed")
    conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


FK_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_raw_cues_video_fk ON raw_cues(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_raw_cues_video_cue ON raw_cues(video_id, cue_index, id)",
    "CREATE INDEX IF NOT EXISTS idx_sentences_video_fk ON sentences(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_sentences_video_seq_id ON sentences(video_id, seq_index, id)",
    "CREATE INDEX IF NOT EXISTS idx_tokens_sentence_fk ON token_occurrences(sentence_id)",
    "CREATE INDEX IF NOT EXISTS idx_tokens_video_fk ON token_occurrences(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_tokens_video_sent_idx ON token_occurrences(video_id, sentence_id, token_index)",
    "CREATE INDEX IF NOT EXISTS idx_phrases_video_fk ON phrases(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_phrases_sentence_fk ON phrases(context_sentence_id)",
    "CREATE INDEX IF NOT EXISTS idx_corpus_video_fk ON corpus_items(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_corpus_sentence_fk ON corpus_items(sentence_id)",
    "CREATE INDEX IF NOT EXISTS idx_user_lesson_state_video_fk ON user_lesson_state(video_id)",
    "CREATE INDEX IF NOT EXISTS idx_user_sentence_marks_video_fk ON user_sentence_marks(video_id)",
)


def _ensure_fk_indexes(conn: sqlite3.Connection) -> None:
    """Ensure leading-column foreign-key indexes exist so ON DELETE CASCADE / SET NULL
    never degrades into O(sentences * tokens) full table scans when deleting a video."""
    for sql in FK_INDEX_SQL:
        conn.execute(sql)


def _ensure_auth_revocation_schema(conn: sqlite3.Connection) -> None:
    """Idempotently ensure users.token_version and revoked_access_tokens exist on existing DBs."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if cols and "token_version" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_access_tokens (
            jti TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            revoked_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_revoked_access_tokens_exp ON revoked_access_tokens(expires_at)")


def _ensure_study_activity_schema(conn: sqlite3.Connection) -> None:
    """Idempotently ensure study_activity_days exists on existing DBs."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_activity_days (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL DEFAULT (current_user_id()) REFERENCES users(id) ON DELETE CASCADE,
            study_date TEXT NOT NULL,
            activity_type TEXT NOT NULL,
            video_id INTEGER NOT NULL DEFAULT 0,
            video_title TEXT NOT NULL DEFAULT '',
            language_code TEXT NOT NULL DEFAULT 'ru',
            last_position_ms INTEGER NOT NULL DEFAULT 0,
            hit_count INTEGER NOT NULL DEFAULT 1,
            first_at TEXT NOT NULL,
            last_at TEXT NOT NULL,
            UNIQUE(user_id, study_date, activity_type, video_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_study_activity_user_date ON study_activity_days(user_id, study_date DESC, last_at DESC)"
    )


def local_date_str(iso_ts: str | None = None, *, fallback_today: bool = True) -> str:
    """Convert an ISO timestamp (or current wall clock) to real local YYYY-MM-DD."""
    if iso_ts:
        raw = str(iso_ts).strip()
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            return raw
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone().strftime("%Y-%m-%d")
        except ValueError:
            pass
    if not fallback_today:
        return ""
    return datetime.now().astimezone().strftime("%Y-%m-%d")


def record_study_activity(
    conn: sqlite3.Connection,
    *,
    activity_type: str,
    video_id: int | None = None,
    video_title: str = "",
    language_code: str = "ru",
    last_position_ms: int = 0,
    study_date: str | None = None,
) -> None:
    """Upsert a daily learning footprint row (video_watch / corpus_add / corpus_review)."""
    day = local_date_str(study_date) if study_date else local_date_str()
    now = utc_now()
    vid = int(video_id or 0)
    pos = max(0, int(last_position_ms or 0))
    title = str(video_title or "").strip()[:240]
    lang = str(language_code or "ru").strip() or "ru"
    conn.execute(
        """
        INSERT INTO main.study_activity_days (
            study_date, activity_type, video_id, video_title, language_code,
            last_position_ms, hit_count, first_at, last_at
        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
        ON CONFLICT(user_id, study_date, activity_type, video_id) DO UPDATE SET
            video_title = CASE WHEN excluded.video_title <> '' THEN excluded.video_title ELSE study_activity_days.video_title END,
            language_code = CASE WHEN excluded.language_code <> '' THEN excluded.language_code ELSE study_activity_days.language_code END,
            last_position_ms = CASE WHEN excluded.last_position_ms > 0 THEN excluded.last_position_ms ELSE study_activity_days.last_position_ms END,
            hit_count = study_activity_days.hit_count + 1,
            last_at = excluded.last_at
        """,
        (day, activity_type, vid, title, lang, pos, now, now),
    )


def init_db(db_path: Path | None = None) -> None:
    path = db_path or get_db_path()
    with get_conn(path, system=True) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("Unsupported database version")
        if version == SCHEMA_VERSION:
            _ensure_fk_indexes(conn)
            _ensure_auth_revocation_schema(conn)
            _ensure_study_activity_schema(conn)
            return
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            folder = path.parent / "backups"
            folder.mkdir(exist_ok=True)
            dest = folder / f"{path.stem}-pre-v{SCHEMA_VERSION}-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
            backup = sqlite3.connect(dest)
            try:
                conn.backup(backup)
                if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("Backup verification failed")
            finally:
                backup.close()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("PRAGMA user_version").fetchone()[0]
        if current == 0:
            _migrate(conn)
        elif current == 2:
            _migrate_v2_to_v3(conn)
        elif current != SCHEMA_VERSION:
            raise RuntimeError(f"Unsupported database migration path from v{current}")
        _ensure_fk_indexes(conn)
        _ensure_auth_revocation_schema(conn)
        _ensure_study_activity_schema(conn)

def export_backup(db_path: Path | None = None) -> dict[str, Any]:
    with get_conn(db_path) as conn:
        conn.execute("BEGIN")
        tables = {}
        for table in BACKUP_TABLES + OPTIONAL_BACKUP_TABLES:
            # System proxy credentials and private service keys are never portable.
            rows = [] if table == "app_settings" else conn.execute(f"SELECT * FROM {table}")
            tables[table] = [{k: row[k] for k in row.keys() if k != "user_id"} for row in rows]
        return {"schema_version": 1, "exported_at": utc_now(), "tables": tables}


def restore_backup(payload: dict[str, Any], db_path: Path | None = None) -> dict[str, int]:
    tables = payload.get("tables")
    order = BACKUP_TABLES + OPTIONAL_BACKUP_TABLES
    if (payload.get("schema_version") != 1 or not isinstance(tables, dict)
            or not set(BACKUP_TABLES) <= set(tables) <= set(order)):
        raise ValueError("备份不完整或版本不兼容，原数据已保留")
    ids = {}
    counts = {}
    with get_conn(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for table in reversed(order):
            if table != "app_settings" and table in tables:
                conn.execute(f"DELETE FROM main.{table} WHERE user_id=current_user_id()")
        for table in order:
            if table not in tables:
                continue
            rows = tables[table]
            if not isinstance(rows, list):
                raise ValueError(f"无效的备份表 {table}")
            if table == "app_settings":
                counts[table] = 0
                continue
            allowed = {c["name"] for c in conn.execute(f"PRAGMA main.table_info({table})")}
            refs = {r["from"]: r["table"] for r in conn.execute(f"PRAGMA main.foreign_key_list({table})")
                    if r["from"] != "user_id"}
            ids[table] = {}
            counts[table] = len(rows)
            for original in rows:
                if not isinstance(original, dict) or not original or not set(original) <= allowed:
                    raise ValueError(f"无效的备份表 {table}")
                row = original.copy()
                row.pop("user_id", None)
                old = row.pop("id", None)
                if "id" in allowed and (type(old) is not int or old in ids[table]):
                    raise ValueError("备份主键错误")
                for key, parent in refs.items():
                    if row.get(key) is not None:
                        old_ref = row[key]
                        if old_ref in ids.get(parent, {}):
                            row[key] = ids[parent][old_ref]
                        elif table in CATALOG_REF_TABLES and parent == "videos" and conn.execute(
                            "SELECT 1 FROM main.videos WHERE id=? AND visibility='catalog'", (old_ref,)
                        ).fetchone():
                            row[key] = old_ref
                        elif table in CATALOG_REF_TABLES and parent == "sentences" and conn.execute(
                            "SELECT 1 FROM main.sentences s JOIN main.videos v ON v.id=s.video_id WHERE s.id=? AND v.visibility='catalog'",
                            (old_ref,),
                        ).fetchone():
                            row[key] = old_ref
                        else:
                            row[key] = ids[parent][old_ref]
                if table == "sentences":
                    cues = json.loads(row.get("raw_cue_ids_json", "[]"))
                    row["raw_cue_ids_json"] = json.dumps([ids["raw_cues"][i] for i in cues])
                if table == "learning_records":
                    parent = {"lemma": "lemmas", "corpus": "corpus_items"}[row["target_type"]]
                    row["target_id"] = ids[parent][row["target_id"]]
                if table == "videos":
                    row["caption_job"] = ""
                cols = ",".join(row)
                params = ",".join("?" for _ in row)
                cur = conn.execute(f"INSERT INTO main.{table} ({cols}) VALUES ({params})", tuple(row.values()))
                if old is not None:
                    ids[table][old] = cur.lastrowid
    return counts
