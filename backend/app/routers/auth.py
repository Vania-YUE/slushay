import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from pwdlib import PasswordHash

from app.db import get_conn, seed_dictionaries, utc_now
from app.schemas import LogoutRequest, RefreshTokenRequest
from app.tenancy import ADMIN_ID, as_user, local_mode

router = APIRouter(prefix="/api/auth", tags=["auth"])
passwords = PasswordHash.recommended()
TOKEN_SECONDS = 86400
REFRESH_TOKEN_DAYS = 30


def _access_ttl_seconds() -> int:
    raw = os.getenv("SLUSHAY_ACCESS_TTL_SECONDS", "").strip()
    if raw.isdigit() and int(raw) >= 60:
        return int(raw)
    return TOKEN_SECONDS


def _refresh_ttl_seconds() -> int:
    raw = os.getenv("SLUSHAY_REFRESH_TTL_DAYS", "").strip()
    if raw.isdigit() and 1 <= int(raw) <= 365:
        return int(raw) * 86400
    return REFRESH_TOKEN_DAYS * 86400


def _hash_refresh(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _issue_access_token(uid: int, now: datetime, token_version: int = 0) -> tuple[str, int]:
    ttl = _access_ttl_seconds()
    token = jwt.encode(
        {
            "sub": str(uid),
            "iat": now,
            "iss": "slushay",
            "jti": uuid4().hex,
            "tv": int(token_version),
            "exp": now + timedelta(seconds=ttl),
        },
        signing_key(),
        algorithm="HS256",
    )
    return token, ttl


def issue_media_token(uid: int, video_id: int, mode: str, ttl_sec: int = 7200) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(uid),
            "iat": now,
            "iss": "slushay",
            "purpose": "media",
            "vid": int(video_id),
            "mode": str(mode),
            "exp": now + timedelta(seconds=max(60, int(ttl_sec))),
        },
        signing_key(),
        algorithm="HS256",
    )


def _create_refresh_token(conn: sqlite3.Connection, uid: int, now: datetime, *, family_id: str | None = None, device_label: str = "") -> tuple[str, str, int]:
    raw = secrets.token_urlsafe(48)
    token_hash = _hash_refresh(raw)
    ttl = _refresh_ttl_seconds()
    now_iso = now.isoformat()
    exp_iso = (now + timedelta(seconds=ttl)).isoformat()
    fam = family_id or uuid4().hex
    conn.execute(
        """
        INSERT INTO refresh_tokens (user_id, token_hash, family_id, device_label, expires_at, revoked_at, replaced_by_hash, created_at, last_used_at)
        VALUES (?, ?, ?, ?, ?, NULL, '', ?, ?)
        """,
        (uid, token_hash, fam, (device_label or "")[:120], exp_iso, now_iso, now_iso),
    )
    return raw, token_hash, ttl


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,64}$")
    password: SecretStr = Field(min_length=10, max_length=256)


class Registration(Credentials):
    invite_code: SecretStr | None = None


def signing_key():
    key = os.getenv("SLUSHAY_JWT_SECRET", "")
    if len(key.encode()) < 32:
        raise RuntimeError("Set SLUSHAY_JWT_SECRET to a random secret of at least 32 bytes")
    return key


def bootstrap():
    if local_mode():
        return
    signing_key()
    with get_conn(system=True) as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id=?", (ADMIN_ID,)).fetchone()
        if not row["password_hash"]:
            password = os.getenv("SLUSHAY_ADMIN_PASSWORD", "")
            if not 10 <= len(password) <= 256:
                raise RuntimeError("Set SLUSHAY_ADMIN_PASSWORD for first multi-user startup (10–256 characters)")
            conn.execute("UPDATE users SET password_hash=? WHERE id=? AND password_hash IS NULL",
                         (passwords.hash(password), ADMIN_ID))


def lookup(request: Request):
    claims: dict | None = None
    if local_mode():
        host = request.url.hostname
        peer = request.client.host if request.client else None
        origin = request.headers.get("origin")
        if origin and origin not in {f"http://{h}:{p}" for h in ("localhost", "127.0.0.1", "[::1]")
                                     for p in (5173, 8765, request.url.port)}:
            raise HTTPException(403, "请从本机页面访问")
        if (host not in {"localhost", "127.0.0.1", "::1", "testserver"}
                or peer not in {"127.0.0.1", "::1", "testclient"}
                or any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host",
                                                       "cf-connecting-ip", "tailscale-user-login"))):
            raise HTTPException(403, "本地模式仅允许本机直连")
        uid = ADMIN_ID
    else:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        media_token = (request.query_params.get("mt") or "").strip()
        is_media_route = (
            request.method in ("GET", "HEAD")
            and request.url.path.startswith("/api/videos/")
            and request.url.path.endswith("/media")
        )
        try:
            if scheme.lower() == "bearer" and token:
                claims = jwt.decode(token, signing_key(), algorithms=["HS256"], issuer="slushay",
                                    options={"require": ["sub", "exp", "iat"]})
                if claims.get("purpose") == "media":
                    raise ValueError("media token cannot be used as bearer")
                uid = int(claims["sub"])
            elif is_media_route and media_token:
                claims = jwt.decode(media_token, signing_key(), algorithms=["HS256"], issuer="slushay",
                                    options={"require": ["sub", "exp", "iat", "purpose", "vid", "mode"]})
                if claims.get("purpose") != "media":
                    raise ValueError("invalid media token purpose")
                parts = request.url.path.strip("/").split("/")
                req_vid = int(parts[2]) if len(parts) == 4 else -1
                req_mode = (request.query_params.get("mode") or "audio").strip()
                if int(claims["vid"]) != req_vid or str(claims["mode"]) != req_mode:
                    raise ValueError("media token scope mismatch")
                uid = int(claims["sub"])
            else:
                raise ValueError
        except (jwt.InvalidTokenError, ValueError, TypeError):
            raise HTTPException(401, "需要有效的登录凭据", headers={"WWW-Authenticate": "Bearer"})
        if not 0 < uid < 2**63:
            raise HTTPException(401, "无效账号")
    with get_conn(system=True) as conn:
        row = conn.execute(
            "SELECT id, username, role, token_version FROM users WHERE id=? AND is_active=1",
            (uid,),
        ).fetchone()
        if not row:
            raise HTTPException(401, "账号不可用")
        if claims is not None and claims.get("purpose") != "media":
            if int(claims.get("tv", 0)) != int(row["token_version"]):
                raise HTTPException(401, "登录态已失效，请重新登录", headers={"WWW-Authenticate": "Bearer"})
            jti = str(claims.get("jti") or "").strip()
            if jti and conn.execute("SELECT 1 FROM revoked_access_tokens WHERE jti = ?", (jti,)).fetchone():
                raise HTTPException(401, "登录态已注销，请重新登录", headers={"WWW-Authenticate": "Bearer"})
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


async def current_user(user=Depends(lookup)):
    with as_user(user["id"]):
        yield user


def admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "仅管理员可操作")


@router.post("/register", status_code=201)
def register(payload: Registration):
    mode = os.getenv("SLUSHAY_REGISTRATION", "invite")
    if local_mode() or mode not in {"open", "invite"}:
        raise HTTPException(403, "注册已关闭")
    if mode == "invite":
        expected = os.getenv("SLUSHAY_INVITE_CODE", "")
        actual = payload.invite_code.get_secret_value() if payload.invite_code else ""
        if not expected or not secrets.compare_digest(actual.encode(), expected.encode()):
            raise HTTPException(403, "邀请码无效")
    hashed = passwords.hash(payload.password.get_secret_value())
    with get_conn(system=True) as conn:
        try:
            uid = conn.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",
                               (payload.username, hashed, utc_now())).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "用户名已注册")
        seed_dictionaries(conn, uid)
    return {"id": uid, "username": payload.username, "role": "user"}


@router.post("/login")
def login(payload: Credentials, request: Request):
    if local_mode():
        raise HTTPException(403, "本地模式无需登录")
    with get_conn(system=True) as conn:
        row = conn.execute("SELECT * FROM users WHERE username=? AND is_active=1", (payload.username,)).fetchone()
        if not row or not row["password_hash"] or not passwords.verify(payload.password.get_secret_value(), row["password_hash"]):
            raise HTTPException(401, "用户名或密码错误")
        now = datetime.now(timezone.utc)
        token, access_ttl = _issue_access_token(row["id"], now, int(row["token_version"] or 0))
        device_label = (request.headers.get("x-device-label") or request.headers.get("user-agent") or "")[:120]
        refresh_token, _, refresh_ttl = _create_refresh_token(conn, row["id"], now, device_label=device_label)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": access_ttl,
        "refresh_token": refresh_token,
        "refresh_expires_in": refresh_ttl,
        "user": {k: row[k] for k in ("id", "username", "role")},
    }


@router.post("/refresh")
def refresh(payload: RefreshTokenRequest, request: Request):
    if local_mode():
        raise HTTPException(403, "本地模式无需刷新令牌")
    raw = payload.refresh_token.get_secret_value()
    token_hash = _hash_refresh(raw)
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    with get_conn(system=True) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM refresh_tokens WHERE token_hash = ?", (token_hash,)).fetchone()
        if not row:
            raise HTTPException(401, "无效的刷新令牌", headers={"WWW-Authenticate": "Bearer"})
        if row["revoked_at"] is not None:
            # Reuse of an already-rotated/revoked refresh token compromises the entire family.
            conn.execute(
                "UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (now_iso, row["family_id"]),
            )
            conn.commit()
            raise HTTPException(401, "刷新令牌已失效，请重新登录", headers={"WWW-Authenticate": "Bearer"})
        try:
            exp_dt = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            exp_dt = now - timedelta(seconds=1)
        if exp_dt <= now:
            conn.execute("UPDATE refresh_tokens SET revoked_at = ? WHERE id = ?", (now_iso, row["id"]))
            conn.commit()
            raise HTTPException(401, "刷新令牌已过期，请重新登录", headers={"WWW-Authenticate": "Bearer"})
        user = conn.execute("SELECT id, username, role, token_version FROM users WHERE id = ? AND is_active = 1", (row["user_id"],)).fetchone()
        if not user:
            conn.execute(
                "UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE family_id = ?",
                (now_iso, row["family_id"]),
            )
            conn.commit()
            raise HTTPException(401, "账号不可用", headers={"WWW-Authenticate": "Bearer"})
        device_label = (payload.device_label or row["device_label"] or request.headers.get("x-device-label") or "")[:120]
        new_raw, new_hash, refresh_ttl = _create_refresh_token(
            conn, user["id"], now, family_id=row["family_id"], device_label=device_label
        )
        conn.execute(
            "UPDATE refresh_tokens SET revoked_at = ?, replaced_by_hash = ?, last_used_at = ? WHERE id = ?",
            (now_iso, new_hash, now_iso, row["id"]),
        )
        access_token, access_ttl = _issue_access_token(user["id"], now, int(user["token_version"] or 0))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": access_ttl,
        "refresh_token": new_raw,
        "refresh_expires_in": refresh_ttl,
        "user": {k: user[k] for k in ("id", "username", "role")},
    }


@router.post("/logout")
def logout(request: Request, payload: LogoutRequest | None = None):
    if local_mode():
        return {"ok": True, "revoked": 0}
    body = payload or LogoutRequest()
    now_iso = utc_now()
    uid: int | None = None
    bearer_jti = ""
    bearer_exp_iso = ""
    scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and bearer:
        try:
            claims = jwt.decode(
                bearer,
                signing_key(),
                algorithms=["HS256"],
                issuer="slushay",
                options={"require": ["sub", "exp", "iat"]},
            )
            uid = int(claims["sub"])
            bearer_jti = str(claims.get("jti") or "").strip()
            exp_ts = claims.get("exp")
            if exp_ts is not None:
                bearer_exp_iso = datetime.fromtimestamp(float(exp_ts), tz=timezone.utc).isoformat()
        except (jwt.InvalidTokenError, ValueError, TypeError):
            uid = None

    revoked = 0
    access_revoked = False
    with get_conn(system=True) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM revoked_access_tokens WHERE expires_at <= ?", (now_iso,))
        if uid is not None and bearer_jti:
            cur_acc = conn.execute(
                "INSERT OR IGNORE INTO revoked_access_tokens (jti, user_id, expires_at, revoked_at) VALUES (?, ?, ?, ?)",
                (bearer_jti, uid, bearer_exp_iso or now_iso, now_iso),
            )
            access_revoked = cur_acc.rowcount > 0
        if body.refresh_token is not None:
            th = _hash_refresh(body.refresh_token.get_secret_value())
            row = conn.execute("SELECT id, user_id, family_id FROM refresh_tokens WHERE token_hash = ?", (th,)).fetchone()
            if row:
                if uid is None:
                    uid = int(row["user_id"])
                if body.all_devices:
                    cur = conn.execute(
                        "UPDATE refresh_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                        (now_iso, row["user_id"]),
                    )
                    revoked += cur.rowcount
                else:
                    cur = conn.execute(
                        "UPDATE refresh_tokens SET revoked_at = ? WHERE family_id = ? AND revoked_at IS NULL",
                        (now_iso, row["family_id"]),
                    )
                    revoked += cur.rowcount
        elif body.all_devices:
            if uid is None:
                raise HTTPException(401, "需要有效的登录凭据", headers={"WWW-Authenticate": "Bearer"})
            cur = conn.execute(
                "UPDATE refresh_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now_iso, uid),
            )
            revoked += cur.rowcount
        if body.all_devices and uid is not None:
            conn.execute("UPDATE users SET token_version = token_version + 1 WHERE id = ?", (uid,))
    if revoked == 0 and access_revoked and body.refresh_token is None and not body.all_devices:
        revoked = 1
    return {"ok": True, "revoked": revoked}


@router.get("/me")
def me(user=Depends(current_user)):
    return user
