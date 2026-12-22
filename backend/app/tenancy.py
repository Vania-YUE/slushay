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
