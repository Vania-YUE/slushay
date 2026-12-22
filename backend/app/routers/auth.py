import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from pwdlib import PasswordHash

from app.db import get_conn, seed_dictionaries, utc_now
from app.tenancy import ADMIN_ID, as_user, local_mode

router = APIRouter(prefix="/api/auth", tags=["auth"])
passwords = PasswordHash.recommended()
TOKEN_SECONDS = 86400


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
        try:
            if scheme.lower() != "bearer":
                raise ValueError
            claims = jwt.decode(token, signing_key(), algorithms=["HS256"], issuer="slushay",
                                options={"require": ["sub", "exp", "iat"]})
            uid = int(claims["sub"])
        except (jwt.InvalidTokenError, ValueError, TypeError):
            raise HTTPException(401, "需要有效的登录凭据", headers={"WWW-Authenticate": "Bearer"})
        if not 0 < uid < 2**63:
            raise HTTPException(401, "无效账号")
    with get_conn(system=True) as conn:
        row = conn.execute("SELECT id,username,role FROM users WHERE id=? AND is_active=1", (uid,)).fetchone()
    if not row:
        raise HTTPException(401, "账号不可用")
    return dict(row)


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
def login(payload: Credentials):
    if local_mode():
        raise HTTPException(403, "本地模式无需登录")
    with get_conn(system=True) as conn:
        row = conn.execute("SELECT * FROM users WHERE username=? AND is_active=1", (payload.username,)).fetchone()
    if not row or not row["password_hash"] or not passwords.verify(payload.password.get_secret_value(), row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": str(row["id"]), "iat": now, "iss": "slushay",
                        "exp": now + timedelta(seconds=TOKEN_SECONDS)}, signing_key(), algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "expires_in": TOKEN_SECONDS,
            "user": {k: row[k] for k in ("id", "username", "role")}}


@router.get("/me")
def me(user=Depends(current_user)):
    return user
