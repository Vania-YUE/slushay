"""Daily reservations are committed before network I/O. Charge the original day."""
import os
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import HTTPException

from app.db import get_conn
from app.tenancy import local_mode, user_id


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def limit(service):
    return max(0, int(os.getenv("SLUSHAY_AI_DAILY_TOKENS", "50000") if service == "translation"
                      else os.getenv("SLUSHAY_ASR_DAILY_SECONDS", "1800")))


def quota():
    day = today()
    with get_conn(system=True) as conn:
        rows = {r["service"]: r for r in conn.execute(
            "SELECT * FROM user_quotas WHERE user_id=? AND usage_date=?", (user_id(), day))}
    result = {"date": day, "timezone": "UTC+08:00"}
    for kind in ("translation", "asr"):
        row = rows.get(kind, {})
        used, reserved = (row["used"], row["reserved"]) if row else (0, 0)
        result[kind] = {"used": used, "reserved": reserved, "limit": limit(kind),
                        "remaining": max(0, limit(kind) - used - reserved)}
    return result


@contextmanager
def reserve(service, amount, *, minimum=None):
    key = (user_id(), today(), service)
    with get_conn(system=True) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO user_quotas(user_id,usage_date,service) VALUES(?,?,?)", key)
        busy = conn.execute("SELECT used+reserved FROM user_quotas WHERE user_id=? AND usage_date=? AND service=?",
                            key).fetchone()[0]
        hold = min(amount, limit(service) - busy)
        if hold < (minimum or amount) or hold <= 0:
            raise HTTPException(429, "今日站长额度不足，可使用个人 Key 或免费服务")
        conn.execute("UPDATE user_quotas SET reserved=reserved+? WHERE user_id=? AND usage_date=? AND service=?",
                     (hold, *key))
    ticket = {"reserved": hold, "used": 0}
    try:
        yield ticket
    finally:
        with get_conn(system=True) as conn:
            conn.execute("""UPDATE user_quotas SET reserved=reserved-?, used=used+?
                            WHERE user_id=? AND usage_date=? AND service=?""", (hold, ticket["used"], *key))


def check_endpoint(url):
    if local_mode():
        return
    # In a hosted installation a user cannot direct server requests to arbitrary hosts.
    allowed = os.getenv("SLUSHAY_BYOK_BASE_URLS", "https://api.openai.com/v1")
    if url.rstrip("/") not in {u.strip().rstrip("/") for u in allowed.split(",")} or urlsplit(url).scheme != "https":
        raise HTTPException(400, "此接口未列入站点允许的 BYOK 地址")


def resolve_provider(service, provider_id=None):
    with get_conn() as conn:
        if provider_id is not None:
            row = conn.execute("SELECT * FROM ai_providers WHERE id=? AND service=?", (provider_id, service)).fetchone()
            if not row:
                raise HTTPException(404, "服务不存在")
        else:
            row = conn.execute("""SELECT * FROM ai_providers WHERE service=?
                ORDER BY (api_key!='') DESC, is_default DESC, id LIMIT 1""", (service,)).fetchone()
    if row and (row["api_key"] or (local_mode() and urlsplit(row["base_url"]).hostname in
                                   {"localhost", "127.0.0.1", "::1"})):
        check_endpoint(row["base_url"])
        return dict(row)
    # Bind the site's key, URL and model together. Never mix in a user's URL or prompt.
    prefix = "SLUSHAY_AI" if service == "translation" else "SLUSHAY_ASR"
    key = os.getenv(prefix + "_API_KEY", "").strip()
    url = os.getenv(prefix + "_BASE_URL", "https://api.openai.com/v1" if key else "").strip()
    if url and (key or (local_mode() and urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"})):
        return {"id": "env", "name": "Site", "api_key": key, "base_url": url.rstrip("/"),
                "model": os.getenv(prefix + "_MODEL", "gpt-4o-mini" if service == "translation" else "whisper-1"),
                "temperature": 0.2, "timeout_sec": 30, "max_concurrency": 3}
    return None


@asynccontextmanager
async def post_chat(client, provider, url, headers, body):
    async def send():
        response = await client.post(url, headers=headers, json=body)
        response.raise_for_status()
        return response.json()

    if provider["id"] != "env" or not provider["api_key"]:
        yield await send()
        return
    # Conservative UTF-8 byte bound plus chat framing. Cap output at remaining quota.
    prompt = 64 + sum(len(m["content"].encode()) for m in body["messages"])
    with reserve("translation", prompt + 4096, minimum=prompt + 1) as ticket:
        body["max_tokens"] = ticket["reserved"] - prompt
        data = await send()
        yield data
        usage = data.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        total = usage.get("total_tokens") or sum(n for n in (usage.get("prompt_tokens"),
                usage.get("completion_tokens")) if type(n) is int and n > 0)
        ticket["used"] = total if type(total) is int and total > 0 else ticket["reserved"]
