"""Tests for the Redis-backed circuit breaker.

These tests use a small in-memory stand-in for the async Redis client so no
Redis server is required.  They pin the behaviour that broke in production:
``is_open`` must actually await the Redis GET and must report an open circuit
during the cooldown window.
"""

from __future__ import annotations

import asyncio
import gc
import sys
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.circuit_breaker import RedisCircuitBreaker


class FakeRedis:
    """Async Redis stand-in that executes the breaker's Lua logic faithfully."""

    def __init__(self):
        self.store = {}
        self.fail = False
        self.now = time.monotonic()

    def _live(self, key):
        entry = self.store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and self.now >= expires_at:
            del self.store[key]
            return None
        return value

    async def get(self, key):
        if self.fail:
            raise RuntimeError("redis down")
        return self._live(key)

    async def set(self, key, value, ex=None):
        self.store[key] = (str(value), self.now + ex if ex else None)

    async def delete(self, key):
        self.store.pop(key, None)

    async def eval(self, script, numkeys, key, threshold, open_secs):
        if self.fail:
            raise RuntimeError("redis down")
        threshold, open_secs = int(threshold), float(open_secs)
        state = self._live(key)
        if state == "OPEN":
            return 0
        count = int(state or 0) + 1
        if count >= threshold:
            await self.set(key, "OPEN", ex=open_secs)
            return 0
        await self.set(key, count, ex=open_secs)
        return 1


def _breaker(redis, threshold=3, open_secs=60):
    return RedisCircuitBreaker(redis, "test", threshold, open_secs)


def test_is_open_awaits_redis_get():
    """The un-awaited coroutine produced a RuntimeWarning and always returned False."""
    redis = FakeRedis()
    breaker = _breaker(redis)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert asyncio.run(breaker.is_open()) is False
        gc.collect()

    assert not [w for w in caught if "never awaited" in str(w.message)]


def test_is_open_reports_open_after_threshold_failures():
    redis = FakeRedis()
    breaker = _breaker(redis, threshold=3)

    for _ in range(2):
        asyncio.run(breaker.record_failure())
        assert asyncio.run(breaker.is_open()) is False

    asyncio.run(breaker.record_failure())
    assert asyncio.run(breaker.is_open()) is True


def test_record_success_closes_the_breaker():
    redis = FakeRedis()
    breaker = _breaker(redis, threshold=2)

    for _ in range(2):
        asyncio.run(breaker.record_failure())
    assert asyncio.run(breaker.is_open()) is True

    asyncio.run(breaker.record_success())
    assert asyncio.run(breaker.is_open()) is False


def test_breaker_recloses_after_open_window():
    redis = FakeRedis()
    breaker = _breaker(redis, threshold=1, open_secs=1)

    asyncio.run(breaker.record_failure())
    assert asyncio.run(breaker.is_open()) is True

    redis.now += 2
    assert asyncio.run(breaker.is_open()) is False


def test_is_open_fails_open_on_redis_error():
    redis = FakeRedis()
    redis.fail = True
    breaker = _breaker(redis)

    assert asyncio.run(breaker.is_open()) is False


def test_is_open_accepts_bytes_from_redis():
    redis = FakeRedis()
    redis.store["circuit:test"] = (b"OPEN", None)
    breaker = _breaker(redis)

    assert asyncio.run(breaker.is_open()) is True
