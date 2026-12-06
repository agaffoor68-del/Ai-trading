"""Token expiry must reach the history circuit breaker and surface as HTTP 401."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.circuit_breaker import RedisCircuitBreaker
from app.services import fyers_history_service as hs


class _RecordingBreaker:
    def __init__(self):
        self.failures = []
        self.successes = 0
        self.open = False

    async def is_open(self):
        return self.open

    async def record_failure(self, reason=""):
        self.failures.append(reason)

    async def record_success(self):
        self.successes += 1


class _CounterRedis:
    """Minimal async Redis for the real breaker's OPEN sentinel logic."""

    def __init__(self):
        self.value = None

    async def get(self, key):
        return self.value

    async def set(self, key, value, ex=None):
        self.value = str(value)

    async def eval(self, script, numkeys, key, threshold, open_secs):
        count = int(self.value or 0) + 1
        if count >= int(threshold):
            await self.set(key, "OPEN")
            return 0
        await self.set(key, count)
        return 1


def _service(monkeypatch, breaker, result):
    async def _no_redis():
        return None

    async def _auth_result(*args, **kwargs):
        return result

    service = hs.FyersHistoryService()
    monkeypatch.setattr(service, "_ensure_redis", _no_redis)
    monkeypatch.setattr(service, "_circuit_breaker", breaker)
    monkeypatch.setattr(hs.fyers_api_client, "get_history", _auth_result)
    return service


def test_auth_expiry_records_failure_and_raises(monkeypatch):
    breaker = _RecordingBreaker()
    service = _service(
        monkeypatch,
        breaker,
        {"error": "Fyers token expired or invalid. Please re-login.", "status": 401},
    )

    with pytest.raises(hs.FyersAuthExpired) as exc:
        asyncio.run(service.get_history("NSE:NIFTY50-INDEX", "5m", 1))

    assert "token" in str(exc.value).lower()
    assert breaker.failures == ["token-expired"]
    assert breaker.successes == 0


def test_open_breaker_blocks_before_calling_fyers(monkeypatch):
    breaker = RedisCircuitBreaker(_CounterRedis(), "fyers:history", 2, 60)
    calls = []

    async def _auth_result(*args, **kwargs):
        calls.append(args)
        return {"error": "Fyers token expired", "status": 401}

    async def _no_redis():
        return None

    async def _no_yahoo(*args, **kwargs):
        # Isolate the breaker assertion from the new Yahoo fallback (which is
        # covered separately in test_candles_rate_limit_fallback.py).
        return None

    service = hs.FyersHistoryService()
    monkeypatch.setattr(service, "_ensure_redis", _no_redis)
    monkeypatch.setattr(service, "_circuit_breaker", breaker)
    monkeypatch.setattr(hs, "fetch_candles_from_yahoo", _no_yahoo)
    monkeypatch.setattr(hs.fyers_api_client, "get_history", _auth_result)

    for _ in range(2):
        with pytest.raises(hs.FyersAuthExpired):
            asyncio.run(service.get_history("NSE:NIFTY50-INDEX", "5m", 1))

    assert asyncio.run(breaker.is_open()) is True
    assert len(calls) == 2

    with pytest.raises(hs.CircuitOpen):
        asyncio.run(service.get_history("NSE:NIFTY50-INDEX", "5m", 1))
    assert len(calls) == 2, "no upstream call while the breaker is open"
