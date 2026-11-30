"""Shared, Redis-backed token-bucket rate limiter.

The limiter is implemented as a single Lua script so the bucket state lives in
Redis and is therefore shared across every uvicorn/gunicorn worker instead of
being per-process (which would multiply the effective rate by N workers).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Atomic token bucket. Returns 0 when a token was consumed, otherwise the
# number of milliseconds the caller should wait before retrying.
_TOKEN_BUCKET_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local refill = tonumber(ARGV[3])
local state = redis.call('HMGET', key, 'tokens', 'updated')
local tokens = tonumber(state[1])
local updated = tonumber(state[2])
if tokens == nil then tokens = capacity end
if updated == nil then updated = now end
tokens = math.min(capacity, tokens + math.max(0, now - updated) * refill)
if tokens >= 1 then
    redis.call('HMSET', key, 'tokens', tokens - 1, 'updated', now)
    redis.call('EXPIRE', key, 10)
    return 0
end
local wait = (1 - tokens) / refill
redis.call('HMSET', key, 'tokens', tokens, 'updated', now)
redis.call('EXPIRE', key, 10)
return math.ceil(wait * 1000)
"""


class RedisRateLimiter:
    """Token bucket shared across processes via Redis.

    ``rate_per_sec`` is the sustained rate, ``burst`` the bucket capacity.
    ``acquire(timeout)`` returns True once a token is consumed, False if it
    could not be acquired within ``timeout`` seconds.
    """

    def __init__(self, redis: Any, name: str, rate_per_sec: float, burst: int):
        self.redis = redis
        self.name = name
        self.rate_per_sec = float(rate_per_sec)
        self.burst = int(burst)
        self.key = f"ratelimit:{name}"

    async def acquire(self, timeout: float = 5.0) -> bool:
        if self.redis is None:
            # No Redis: fail open rather than deadlock the request.
            return True
        deadline = time.monotonic() + float(timeout)
        while True:
            try:
                wait_ms = await self.redis.eval(
                    _TOKEN_BUCKET_SCRIPT,
                    1,
                    self.key,
                    time.time(),
                    self.burst,
                    self.rate_per_sec,
                )
            except Exception as exc:
                logger.warning("Redis rate limiter unavailable: %s", exc)
                return True
            wait_ms = int(wait_ms or 0)
            if wait_ms <= 0:
                return True
            if time.monotonic() + (wait_ms / 1000.0) > deadline:
                return False
            await asyncio.sleep(min(wait_ms / 1000.0, 0.1))
