"""A connection belongs to one user. No implicit administrator in multi-user mode."""
from contextlib import contextmanager
from contextvars import ContextVar
import os

ADMIN_ID = 1
_owner = ContextVar("owner", default=None)


def local_mode():
    mode = os.getenv("SLUSHAY_AUTH_MODE", "local")
    if mode not in {"local", "multi"}:
        raise RuntimeError("SLUSHAY_AUTH_MODE must be local or multi")
    return mode == "local"


def user_id() -> int:
    uid = _owner.get()
    if uid is None:
        if not local_mode():
            raise RuntimeError("User context required")
        return ADMIN_ID
    return uid


@contextmanager
def as_user(uid: int):
    if type(uid) is not int or uid < 1:
        raise ValueError("Invalid owner")
    token = _owner.set(uid)
    try:
        yield
    finally:
        _owner.reset(token)


def run_owned(uid, func, *args):
    with as_user(uid):
        return func(*args)


def scope_connection(conn, tables):
    uid = user_id()
    conn.create_function("current_user_id", 0, lambda: uid, deterministic=True)
    # Legacy single-user scripts use unqualified DML. Only allow it on single-account DBs.
    if _owner.get() is None and local_mode() and not conn.execute(
        "SELECT 1 FROM users WHERE id<>?", (ADMIN_ID,)
    ).fetchone():
        return
    # Unqualified reads (including nested queries) always go through these views.
    # DML explicitly targets main.* for lastrowid, RETURNING and UPSERT semantics.
    for table in tables:
        conn.execute(f"CREATE TEMP VIEW {table} AS SELECT * FROM main.{table} WHERE user_id=current_user_id()")


def fetch_accessible_video(conn, video_id: int):
    """Return a video row from main.videos iff owned by current user or published to catalog.

    Returns (row, is_owner, is_catalog) or (None, False, False).
    """
    uid = user_id()
    row = conn.execute(
        "SELECT * FROM main.videos WHERE id = ? AND (user_id = ? OR visibility = 'catalog')",
        (video_id, uid),
    ).fetchone()
    if not row:
        return None, False, False
    is_owner = int(row["user_id"]) == uid
    is_catalog = (row["visibility"] or "private") == "catalog"
    return row, is_owner, is_catalog


def can_read_video(conn, video_id: int) -> bool:
    row, _, _ = fetch_accessible_video(conn, video_id)
    return row is not None


def fetch_accessible_sentence(conn, sentence_id: int):
    """Return a sentence row from main.sentences iff its video is owned by current user or catalog.

    Returns (row, is_owner, is_catalog) or (None, False, False).
    """
    uid = user_id()
    row = conn.execute(
        """
        SELECT s.*, v.user_id AS video_owner_id, v.visibility AS video_visibility, v.language_code AS video_language_code
        FROM main.sentences s
        JOIN main.videos v ON v.id = s.video_id
        WHERE s.id = ? AND (v.user_id = ? OR v.visibility = 'catalog')
        """,
        (sentence_id, uid),
    ).fetchone()
    if not row:
        return None, False, False
    is_owner = int(row["video_owner_id"]) == uid
    is_catalog = (row["video_visibility"] or "private") == "catalog"
    return row, is_owner, is_catalog
