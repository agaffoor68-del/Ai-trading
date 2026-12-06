"""Shared async Redis client built from ``app.config.settings.REDIS_URL``.

One client is cached for the lifetime of the process; callers should ``await
get_redis()`` rather than constructing their own connections so every service
shares the same pool (important under multi-worker uvicorn where the *logical*
single source of truth still lives in Redis itself).
"""

from __future__ import annotations

import logging
from typing import Optional

try:
    import redis.asyncio as aioredis
    HAS_REDIS = True
except ImportError:  # pragma: no cover - redis is a declared dependency
    aioredis = None  # type: ignore[assignment]
    HAS_REDIS = False

from app.core.config import settings

logger = logging.getLogger(__name__)

_redis_client = None


async def get_redis():
    """Return the process-wide async Redis client, creating it on first use."""
    global _redis_client
    if _redis_client is None and HAS_REDIS:
        try:
            _redis_client = aioredis.from_url(
                settings.REDIS_URL, decode_responses=True
            )
            await _redis_client.ping()
        except Exception as exc:  # Redis may be down at startup; keep serving
            logger.warning("Redis unavailable at %s: %s", settings.REDIS_URL, exc)
            _redis_client = None
    return _redis_client


async def close_redis() -> None:
    """Close the cached client (call from app shutdown)."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.close()
        except Exception:
            pass
        _redis_client = None


# Backwards-friendly aliases used by older call sites.
get_redis_client = get_redis
