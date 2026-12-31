from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.tenancy import ADMIN_ID, scope_connection

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT_DIR / "data" / "slushay.db"


def get_user_data_root() -> Path:
    override = os.environ.get("SLUSHAY_USER_DATA_DIR", "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data) / "Slushay"
        return Path.home() / ".slushay"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Slushay"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "slushay"


def resolve_db_path() -> tuple[Path, str]:
    raw = os.environ.get("SLUSHAY_DB_PATH", "").strip()
    if raw:
        p = Path(raw)
        return (p if p.is_absolute() else (ROOT_DIR / p)), "env"
    if os.environ.get("SLUSHAY_USER_DATA_DIR", "").strip():
        return get_user_data_root() / "data" / "slushay.db", "user_data"
    if (
        Path("/.dockerenv").exists()
        or os.environ.get("SLUSHAY_IN_DOCKER") == "1"
        or os.environ.get("PYTEST_CURRENT_TEST")
    ):
        return DEFAULT_DB_PATH, "repo_local"
    return get_user_data_root() / "data" / "slushay.db", "user_data"


def get_db_path() -> Path:
    return resolve_db_path()[0]


def get_db_instance_id(db_path: Path | None = None) -> str:
    path = db_path or get_db_path()
    real = os.path.normcase(os.path.realpath(str(path)))
    return hashlib.sha256(real.encode("utf-8")).hexdigest()[:16]


def checkpoint_db(db_path: Path | None = None) -> bool:
    path = db_path or get_db_path()
    if not path.exists():
        return False
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(path), timeout=10.0)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        return True
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def snapshot_db(db_path: Path | None = None, label: str = "manual") -> Path | None:
    path = db_path or get_db_path()
    if not path.exists():
        return None
    folder = path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    safe_label = "".join(c if c.isalnum() or c in "-_." else "_" for c in (label or "manual")).strip("_") or "manual"
    dest = folder / f"{path.stem}-{safe_label}-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    src = sqlite3.connect(str(path), timeout=30.0)
    dst = sqlite3.connect(str(dest), timeout=30.0)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup verification failed")
    except Exception:
        dst.close()
        src.close()
        dest.unlink(missing_ok=True)
        raise
    else:
        dst.close()
        src.close()
    return dest


def _norm_realpath(path: Path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def _video_identity_key(row: sqlite3.Row | dict[str, Any], cols: set[str]) -> tuple[str, str, str]:
    lang = str(row["language_code"] or "ru").strip().lower() if "language_code" in cols else "ru"
    platform = (str(row["source_platform"] or "youtube").strip().lower() if "source_platform" in cols else "youtube") or "youtube"
    source_id = (str(row["source_id"] or "").strip() if "source_id" in cols else "") or str(row["youtube_id"] or "").strip()
    return (platform, source_id, lang)


def _summarize_local_db(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "videos" not in tables:
            return None
        v_cols = {r["name"] for r in conn.execute("PRAGMA table_info(videos)")}
        rows = conn.execute("SELECT * FROM videos").fetchall()
        keys: set[tuple[str, str, str]] = set()
        non_fixture_keys: set[tuple[str, str, str]] = set()
        for r in rows:
            k = _video_identity_key(r, v_cols)
            keys.add(k)
            if (r["channel"] or "") != "Слушай Built-in Fixture":
                non_fixture_keys.add(k)
        corpus_count = (
            int(conn.execute("SELECT COUNT(*) FROM corpus_items").fetchone()[0])
            if "corpus_items" in tables
            else 0
        )
        st = path.stat()
        return {
            "path": str(path.resolve()),
            "video_count": len(rows),
            "non_fixture_video_count": len(non_fixture_keys),
            "corpus_count": corpus_count,
            "size_bytes": st.st_size,
            "updated_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            "_video_keys": keys,
            "_non_fixture_keys": non_fixture_keys,
        }
    except sqlite3.Error:
        return None
    finally:
        if conn is not None:
            conn.close()


def _copy_sqlite_atomic(src_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst_path.parent / f".{dst_path.name}.adopt.{os.getpid()}.tmp"
    src = sqlite3.connect(str(src_path), timeout=30.0)
    dst = sqlite3.connect(str(tmp_path), timeout=30.0)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite backup verification failed")
        dst.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except Exception:
        dst.close()
        src.close()
        tmp_path.unlink(missing_ok=True)
        raise
    else:
        dst.close()
        src.close()
    for suffix in ("-wal", "-shm"):
        stale = dst_path.parent / (dst_path.name + suffix)
        stale.unlink(missing_ok=True)
    os.replace(str(tmp_path), str(dst_path))


def _auto_adopt_legacy_repo_db(target_path: Path) -> bool:
    """When switching to the canonical user data DB, auto-adopt an existing repo-local DB
    if the user DB does not exist yet or contains no user-created content."""
    if _norm_realpath(target_path) == _norm_realpath(DEFAULT_DB_PATH):
        return False
    legacy = _summarize_local_db(DEFAULT_DB_PATH)
    if not legacy or (legacy["non_fixture_video_count"] == 0 and legacy["corpus_count"] == 0):
        return False
    if target_path.exists():
        current = _summarize_local_db(target_path)
        if current and (current["non_fixture_video_count"] > 0 or current["corpus_count"] > 0):
            return False
        snapshot_db(target_path, label="pre-adopt")
    _copy_sqlite_atomic(DEFAULT_DB_PATH, target_path)
    return True


def ensure_daily_snapshot(db_path: Path | None = None, keep_days: int = 5) -> Path | None:
    path = db_path or get_db_path()
    summary = _summarize_local_db(path)
    if not summary or (summary["video_count"] == 0 and summary["corpus_count"] == 0):
        return None
    folder = path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"auto-{datetime.now():%Y%m%d}.db"
    if dest.exists():
        return None
    _copy_sqlite_atomic(path, dest)
    autos = sorted(folder.glob("auto-*.db"), key=lambda p: p.name, reverse=True)
    for stale in autos[max(1, keep_days):]:
        stale.unlink(missing_ok=True)
    return dest


def detect_alternate_local_dbs(active_db: Path | None = None) -> list[dict[str, Any]]:
    active = active_db or get_db_path()
    active_norm = _norm_realpath(active)
    active_summary = _summarize_local_db(active)
    active_keys = active_summary["_video_keys"] if active_summary else set()

    candidates = [
        DEFAULT_DB_PATH,
        DEFAULT_DB_PATH.parent / "desktop-copy.db",
        get_user_data_root() / "data" / "slushay.db",
    ]
    seen = {active_norm}
    results: list[dict[str, Any]] = []
    for cand in candidates:
        if not cand.is_file():
            continue
        norm = _norm_realpath(cand)
        if norm in seen:
            continue
        seen.add(norm)
        info = _summarize_local_db(cand)
        if not info or (info["video_count"] == 0 and info["corpus_count"] == 0):
            continue
        missing = len(info["_non_fixture_keys"] - active_keys)
        results.append(
            {
                "path": info["path"],
                "video_count": info["video_count"],
                "non_fixture_video_count": info["non_fixture_video_count"],
                "missing_video_count": missing,
                "corpus_count": info["corpus_count"],
                "size_bytes": info["size_bytes"],
                "updated_at": info["updated_at"],
            }
        )
    results.sort(key=lambda r: (r["missing_video_count"], r["video_count"]), reverse=True)
    return results


def merge_local_db(source_path: Path, target_path: Path | None = None) -> dict[str, Any]:
    """Non-destructively merge videos, subtitles, lemmas, corpus, notes, and overrides
    from another local Slushay SQLite database into target_path."""
    target = target_path or get_db_path()
    if not source_path.is_file():
        raise ValueError("源数据库文件不存在")
    if _norm_realpath(source_path) == _norm_realpath(target):
        raise ValueError("源数据库与当前数据库相同")

    backup = snapshot_db(target, label="pre-merge") if target.exists() else None

    src = sqlite3.connect(f"file:{source_path.resolve()}?mode=ro", uri=True, timeout=30.0)
    src.row_factory = sqlite3.Row
    try:
        src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "videos" not in src_tables:
            raise ValueError("源文件不是有效的 Slushay 数据库")

        imported_videos = 0
        skipped_videos = 0
        imported_corpus = 0

        with get_conn(target) as dst:
            dst.execute("BEGIN IMMEDIATE")
            existing_videos = dst.execute("SELECT * FROM videos").fetchall()
            dst_v_cols = {c["name"] for c in dst.execute("PRAGMA main.table_info(videos)")}
            existing_keys = {_video_identity_key(r, dst_v_cols) for r in existing_videos}
            existing_fixture_titles = {
                (r["title"], r["language_code"])
                for r in existing_videos
                if (r["channel"] or "") == "Слушай Built-in Fixture"
            }

            def _cols(conn_obj: sqlite3.Connection, table: str, main_prefix: bool = False) -> set[str]:
                prefix = "main." if main_prefix else ""
                return {c["name"] for c in conn_obj.execute(f"PRAGMA {prefix}table_info({table})")}

            # 1. Videos
            src_v_cols = _cols(src, "videos")
            common_v_cols = sorted((src_v_cols & dst_v_cols) - {"id", "user_id"})
            vid_map: dict[int, int] = {}
            for row in src.execute("SELECT * FROM videos ORDER BY id").fetchall():
                key = _video_identity_key(row, src_v_cols)
                is_fixture = (row["channel"] or "") == "Слушай Built-in Fixture"
                lang = (row["language_code"] if "language_code" in src_v_cols else "ru") or "ru"
                if key in existing_keys or (is_fixture and (row["title"], lang) in existing_fixture_titles):
                    skipped_videos += 1
                    continue
                vals = []
                for col in common_v_cols:
                    val = row[col]
                    if col == "caption_job":
                        val = ""
                    elif col == "source_platform" and not val:
                        val = "youtube"
                    elif col == "source_id" and not val:
                        val = row["youtube_id"]
                    vals.append(val)
                placeholders = ",".join("?" for _ in common_v_cols)
                cur = dst.execute(
                    f"INSERT INTO main.videos ({','.join(common_v_cols)}) VALUES ({placeholders})",
                    vals,
                )
                vid_map[int(row["id"])] = int(cur.lastrowid)
                existing_keys.add(key)
                imported_videos += 1

            # 2. Lemmas (dedupe by (language_code, lemma, pos))
            lemma_map: dict[int, int] = {}
            if "lemmas" in src_tables:
                src_l_cols = _cols(src, "lemmas")
                dst_l_cols = _cols(dst, "lemmas", main_prefix=True)
                common_l_cols = sorted((src_l_cols & dst_l_cols) - {"id", "user_id"})
                existing_lemmas = {
                    (r["language_code"], r["lemma"], r["pos"] or ""): int(r["id"])
                    for r in dst.execute("SELECT id, language_code, lemma, pos FROM lemmas").fetchall()
                }
                for row in src.execute("SELECT * FROM lemmas ORDER BY id").fetchall():
                    lang = (row["language_code"] if "language_code" in src_l_cols else "ru") or "ru"
                    lk = (lang, row["lemma"], row["pos"] or "")
                    if lk in existing_lemmas:
                        lemma_map[int(row["id"])] = existing_lemmas[lk]
                        continue
                    placeholders = ",".join("?" for _ in common_l_cols)
                    cur = dst.execute(
                        f"INSERT INTO main.lemmas ({','.join(common_l_cols)}) VALUES ({placeholders})",
                        [row[c] for c in common_l_cols],
                    )
                    new_id = int(cur.lastrowid)
                    lemma_map[int(row["id"])] = new_id
                    existing_lemmas[lk] = new_id

                    if "senses" in src_tables:
                        src_s_cols = _cols(src, "senses")
                        dst_s_cols = _cols(dst, "senses", main_prefix=True)
                        common_s_cols = sorted((src_s_cols & dst_s_cols) - {"id", "user_id"})
                        s_placeholders = ",".join("?" for _ in common_s_cols)
                        for srow in src.execute("SELECT * FROM senses WHERE lemma_id = ?", (row["id"],)).fetchall():
                            svals = [new_id if c == "lemma_id" else srow[c] for c in common_s_cols]
                            dst.execute(
                                f"INSERT INTO main.senses ({','.join(common_s_cols)}) VALUES ({s_placeholders})",
                                svals,
                            )

            # 3. Word forms
            wf_map: dict[int, int] = {}
            if "word_forms" in src_tables:
                src_wf_cols = _cols(src, "word_forms")
                dst_wf_cols = _cols(dst, "word_forms", main_prefix=True)
                common_wf_cols = sorted((src_wf_cols & dst_wf_cols) - {"id", "user_id"})
                wf_placeholders = ",".join("?" for _ in common_wf_cols)
                existing_wfs = {
                    (r["normalized"], r["lemma_id"], r["pos"] or "", r["case_tag"] or "",
                     r["number_tag"] or "", r["tense_tag"] or "", r["person_tag"] or ""): int(r["id"])
                    for r in dst.execute(
                        "SELECT id, normalized, lemma_id, pos, case_tag, number_tag, tense_tag, person_tag FROM word_forms"
                    ).fetchall()
                }
                for row in src.execute("SELECT * FROM word_forms ORDER BY id").fetchall():
                    mapped_lemma = lemma_map.get(int(row["lemma_id"])) if row["lemma_id"] is not None else None
                    wfk = (
                        row["normalized"],
                        mapped_lemma,
                        row["pos"] or "",
                        row["case_tag"] or "",
                        row["number_tag"] or "",
                        row["tense_tag"] or "",
                        row["person_tag"] or "",
                    )
                    if wfk in existing_wfs:
                        wf_map[int(row["id"])] = existing_wfs[wfk]
                        continue
                    wvals = [mapped_lemma if c == "lemma_id" else row[c] for c in common_wf_cols]
                    cur = dst.execute(
                        f"INSERT INTO main.word_forms ({','.join(common_wf_cols)}) VALUES ({wf_placeholders})",
                        wvals,
                    )
                    new_id = int(cur.lastrowid)
                    wf_map[int(row["id"])] = new_id
                    existing_wfs[wfk] = new_id

            # 4. Raw cues, sentences, tokens, phrases, lesson state & marks for imported videos
            cue_map: dict[int, int] = {}
            sent_map: dict[int, int] = {}
            if vid_map:
                old_vids = tuple(vid_map.keys())
                in_clause = ",".join("?" for _ in old_vids)

                if "raw_cues" in src_tables:
                    src_rc_cols = _cols(src, "raw_cues")
                    dst_rc_cols = _cols(dst, "raw_cues", main_prefix=True)
                    common_rc_cols = sorted((src_rc_cols & dst_rc_cols) - {"id", "user_id"})
                    rc_placeholders = ",".join("?" for _ in common_rc_cols)
                    for row in src.execute(f"SELECT * FROM raw_cues WHERE video_id IN ({in_clause}) ORDER BY id", old_vids).fetchall():
                        vals = [vid_map[int(row["video_id"])] if c == "video_id" else row[c] for c in common_rc_cols]
                        cur = dst.execute(
                            f"INSERT INTO main.raw_cues ({','.join(common_rc_cols)}) VALUES ({rc_placeholders})",
                            vals,
                        )
                        cue_map[int(row["id"])] = int(cur.lastrowid)

                if "sentences" in src_tables:
                    src_sn_cols = _cols(src, "sentences")
                    dst_sn_cols = _cols(dst, "sentences", main_prefix=True)
                    common_sn_cols = sorted((src_sn_cols & dst_sn_cols) - {"id", "user_id"})
                    sn_placeholders = ",".join("?" for _ in common_sn_cols)
                    for row in src.execute(f"SELECT * FROM sentences WHERE video_id IN ({in_clause}) ORDER BY id", old_vids).fetchall():
                        vals = []
                        for c in common_sn_cols:
                            if c == "video_id":
                                vals.append(vid_map[int(row["video_id"])])
                            elif c == "raw_cue_ids_json":
                                try:
                                    cids = json.loads(row[c] or "[]")
                                    vals.append(json.dumps([cue_map[i] for i in cids if i in cue_map]))
                                except Exception:
                                    vals.append("[]")
                            else:
                                vals.append(row[c])
                        cur = dst.execute(
                            f"INSERT INTO main.sentences ({','.join(common_sn_cols)}) VALUES ({sn_placeholders})",
                            vals,
                        )
                        sent_map[int(row["id"])] = int(cur.lastrowid)

                if "token_occurrences" in src_tables and sent_map:
                    src_tk_cols = _cols(src, "token_occurrences")
                    dst_tk_cols = _cols(dst, "token_occurrences", main_prefix=True)
                    common_tk_cols = sorted((src_tk_cols & dst_tk_cols) - {"id", "user_id"})
                    tk_placeholders = ",".join("?" for _ in common_tk_cols)
                    for row in src.execute(f"SELECT * FROM token_occurrences WHERE video_id IN ({in_clause}) ORDER BY id", old_vids).fetchall():
                        new_sid = sent_map.get(int(row["sentence_id"]))
                        if new_sid is None:
                            continue
                        vals = []
                        for c in common_tk_cols:
                            if c == "video_id":
                                vals.append(vid_map[int(row["video_id"])])
                            elif c == "sentence_id":
                                vals.append(new_sid)
                            elif c == "lemma_id":
                                vals.append(lemma_map.get(int(row[c])) if row[c] is not None else None)
                            elif c == "word_form_id":
                                vals.append(wf_map.get(int(row[c])) if row[c] is not None else None)
                            else:
                                vals.append(row[c])
                        dst.execute(
                            f"INSERT INTO main.token_occurrences ({','.join(common_tk_cols)}) VALUES ({tk_placeholders})",
                            vals,
                        )

                if "phrases" in src_tables:
                    src_ph_cols = _cols(src, "phrases")
                    dst_ph_cols = _cols(dst, "phrases", main_prefix=True)
                    common_ph_cols = sorted((src_ph_cols & dst_ph_cols) - {"id", "user_id"})
                    ph_placeholders = ",".join("?" for _ in common_ph_cols)
                    for row in src.execute(f"SELECT * FROM phrases WHERE video_id IN ({in_clause}) ORDER BY id", old_vids).fetchall():
                        vals = []
                        for c in common_ph_cols:
                            if c == "video_id":
                                vals.append(vid_map[int(row["video_id"])])
                            elif c == "context_sentence_id":
                                vals.append(sent_map.get(int(row[c])) if row[c] is not None else None)
                            else:
                                vals.append(row[c])
                        dst.execute(
                            f"INSERT INTO main.phrases ({','.join(common_ph_cols)}) VALUES ({ph_placeholders})",
                            vals,
                        )

                if "user_lesson_state" in src_tables:
                    src_uls_cols = _cols(src, "user_lesson_state")
                    dst_uls_cols = _cols(dst, "user_lesson_state", main_prefix=True)
                    common_uls_cols = sorted((src_uls_cols & dst_uls_cols) - {"user_id"})
                    uls_placeholders = ",".join("?" for _ in common_uls_cols)
                    for row in src.execute(f"SELECT * FROM user_lesson_state WHERE video_id IN ({in_clause})", old_vids).fetchall():
                        vals = [vid_map[int(row["video_id"])] if c == "video_id" else row[c] for c in common_uls_cols]
                        dst.execute(
                            f"INSERT OR IGNORE INTO main.user_lesson_state ({','.join(common_uls_cols)}) VALUES ({uls_placeholders})",
                            vals,
                        )

                if "user_sentence_marks" in src_tables and sent_map:
                    src_usm_cols = _cols(src, "user_sentence_marks")
                    dst_usm_cols = _cols(dst, "user_sentence_marks", main_prefix=True)
                    common_usm_cols = sorted((src_usm_cols & dst_usm_cols) - {"user_id"})
                    usm_placeholders = ",".join("?" for _ in common_usm_cols)
                    for row in src.execute(f"SELECT * FROM user_sentence_marks WHERE video_id IN ({in_clause})", old_vids).fetchall():
                        new_sid = sent_map.get(int(row["sentence_id"]))
                        if new_sid is None:
                            continue
                        vals = [
                            vid_map[int(row["video_id"])] if c == "video_id"
                            else new_sid if c == "sentence_id"
                            else row[c]
                            for c in common_usm_cols
                        ]
                        dst.execute(
                            f"INSERT OR IGNORE INTO main.user_sentence_marks ({','.join(common_usm_cols)}) VALUES ({usm_placeholders})",
                            vals,
                        )

            # 5. Corpus items (merge all missing user vocabulary/notes)
            if "corpus_items" in src_tables:
                src_ci_cols = _cols(src, "corpus_items")
                dst_ci_cols = _cols(dst, "corpus_items", main_prefix=True)
                common_ci_cols = sorted((src_ci_cols & dst_ci_cols) - {"id", "user_id"})
                ci_placeholders = ",".join("?" for _ in common_ci_cols)
                existing_corpus = {
                    (r["language_code"], r["item_type"], r["normalized"], r["text_ru"], r["sentence_text"] or "")
                    for r in dst.execute("SELECT language_code, item_type, normalized, text_ru, sentence_text FROM corpus_items").fetchall()
                }
                for row in src.execute("SELECT * FROM corpus_items ORDER BY id").fetchall():
                    lang = (row["language_code"] if "language_code" in src_ci_cols else "ru") or "ru"
                    ck = (lang, row["item_type"], row["normalized"], row["text_ru"], row["sentence_text"] or "")
                    if ck in existing_corpus:
                        continue
                    vals = []
                    for c in common_ci_cols:
                        if c == "video_id":
                            vals.append(vid_map.get(int(row[c])) if row[c] is not None else None)
                        elif c == "sentence_id":
                            vals.append(sent_map.get(int(row[c])) if row[c] is not None else None)
                        elif c == "lemma_id":
                            vals.append(lemma_map.get(int(row[c])) if row[c] is not None else None)
                        else:
                            vals.append(row[c])
                    dst.execute(
                        f"INSERT INTO main.corpus_items ({','.join(common_ci_cols)}) VALUES ({ci_placeholders})",
                        vals,
                    )
                    existing_corpus.add(ck)
                    imported_corpus += 1

            # 6. Stress overrides, translation cache, and study activity days (INSERT OR IGNORE)
            for opt_table in ("stress_overrides", "translation_cache", "study_activity_days"):
                if opt_table in src_tables:
                    sc = _cols(src, opt_table)
                    dc = _cols(dst, opt_table, main_prefix=True)
                    common = sorted((sc & dc) - {"id", "user_id"})
                    if not common:
                        continue
                    ph = ",".join("?" for _ in common)
                    for row in src.execute(f"SELECT * FROM {opt_table}").fetchall():
                        vals = [
                            (vid_map.get(int(row[c]), 0) if int(row[c] or 0) > 0 else 0)
                            if opt_table == "study_activity_days" and c == "video_id"
                            else row[c]
                            for c in common
                        ]
                        dst.execute(
                            f"INSERT OR IGNORE INTO main.{opt_table} ({','.join(common)}) VALUES ({ph})",
                            vals,
                        )
    finally:
        src.close()

    checkpoint_db(target)
    return {
        "imported_videos": imported_videos,
        "skipped_videos": skipped_videos,
        "imported_corpus": imported_corpus,
        "backup_path": str(backup) if backup else "",
    }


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
    "user_lesson_state",
    "user_sentence_marks",
]


PRIVATE_TABLES = BACKUP_TABLES + OPTIONAL_BACKUP_TABLES + [
    "ai_providers",
    "stress_cache",
    "caption_cache",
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
    if db_path is None:
        path, mode = resolve_db_path()
        if mode == "user_data" and not os.environ.get("SLUSHAY_DB_PATH", "").strip():
            _auto_adopt_legacy_repo_db(path)
    else:
        path = db_path
    with get_conn(path, system=True) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("Unsupported database version")
        if version == SCHEMA_VERSION:
            conn.execute("PRAGMA journal_mode=WAL")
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
    path = db_path or get_db_path()
    if path.exists():
        with get_conn(path, system=True) as check_conn:
            has_data = check_conn.execute(
                "SELECT 1 FROM main.videos UNION ALL SELECT 1 FROM main.corpus_items LIMIT 1"
            ).fetchone()
        if has_data:
            snapshot_db(path, label="pre-restore")
    ids = {}
    counts = {}
    with get_conn(path) as conn:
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
            table_info = list(conn.execute(f"PRAGMA main.table_info({table})"))
            allowed = {c["name"] for c in table_info}
            refs = {r["from"]: r["table"] for r in conn.execute(f"PRAGMA main.foreign_key_list({table})")
                    if r["from"] != "user_id"}
            ids[table] = {}
            restored_count = 0
            for original in rows:
                if not isinstance(original, dict) or not original or not set(original) <= allowed:
                    raise ValueError(f"无效的备份表 {table}")
                row = original.copy()
                row.pop("user_id", None)
                old = row.pop("id", None)
                if "id" in allowed and (type(old) is not int or old in ids[table]):
                    raise ValueError("备份主键错误")
                skip_row = False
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
                        elif table in ("user_lesson_state", "user_sentence_marks") and not conn.execute(
                            f"SELECT 1 FROM main.{parent} WHERE id=?", (old_ref,)
                        ).fetchone():
                            skip_row = True
                            break
                        else:
                            row[key] = ids[parent][old_ref]
                if skip_row:
                    continue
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
                restored_count += 1
                if old is not None:
                    ids[table][old] = cur.lastrowid
            counts[table] = restored_count
    checkpoint_db(path)
    return counts
