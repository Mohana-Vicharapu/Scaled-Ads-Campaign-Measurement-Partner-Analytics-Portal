# backend/app/core/security.py
import hashlib
import hmac
import time
import uuid

from fastapi import Header, HTTPException

from app.core.config import settings
from app.core.db import get_cursor, redis_client

SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return 1
"""


def hash_api_key(raw_key: str) -> str:
    return hmac.new(
        settings.api_key_pepper.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def enforce_sliding_rate_limit(tenant_id: int) -> None:
    now_ms = int(time.time() * 1000)
    allowed = redis_client.eval(
        SLIDING_WINDOW_LUA,
        1,
        f"ratelimit:sw:{tenant_id}",
        now_ms,
        60_000,
        settings.rate_limit_per_min,
        f"{now_ms}:{uuid.uuid4().hex}",
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Sliding-window rate limit exceeded",
            headers={"Retry-After": "60"},
        )


def authenticate_tenant(x_api_key: str = Header(..., min_length=16)) -> dict:
    key_hash = hash_api_key(x_api_key)
    with get_cursor() as cur:
        cur.execute(
            """SELECT advertiser_id, account_name, key_hash
               FROM advertisers
               WHERE key_hash = %s AND is_active = TRUE""",
            (key_hash,),
        )
        tenant = cur.fetchone()

    if not tenant or not hmac.compare_digest(tenant["key_hash"], key_hash):
        raise HTTPException(status_code=401, detail="Unauthorized tenant credentials")

    enforce_sliding_rate_limit(tenant["advertiser_id"])
    return {"advertiser_id": tenant["advertiser_id"], "account_name": tenant["account_name"]}
