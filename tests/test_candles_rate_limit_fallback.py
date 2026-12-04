"""Regression tests for Fyers 429 handling: cache TTLs, the single global
4 req/s RedisRateLimiter, and the Yahoo Finance fallback.

No test performs a real network call.
"""

from __future__ import annotations

import asyncio
import inspect
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _RateRedis:
    """Records token-bucket eval calls and replays wait times in ms."""

    def __init__(self, waits):
        self.calls = []
        self.waits = list(waits)

    async def eval(self, script, nkeys, key, now, burst, rate):
        self.calls.append((key, burst, rate))
        return self.waits.pop(0) if self.waits else 0


# --------------------------------------------------------------------------- #
# 1. Aggressive cache TTLs
# --------------------------------------------------------------------------- #
def test_cache_ttls_meet_requirement():
    from app.services.fyers_history_service import _cache_ttl

    assert _cache_ttl("5") >= 60       # 5-minute interval
    assert _cache_ttl("1") >= 60
    assert _cache_ttl("D") >= 300      # 1-day interval -> 5 minutes
    assert _cache_ttl("W") >= 300


# --------------------------------------------------------------------------- #
# 2. Fyers -> Yahoo symbol / interval mapping
# --------------------------------------------------------------------------- #
def test_fyers_to_yahoo_symbol_mapping():
    from app.services.yfinance_data_service import fyers_to_yahoo_symbol

    assert fyers_to_yahoo_symbol("NSE:NIFTY50-INDEX") == "^NSEI"
    assert fyers_to_yahoo_symbol("NSE:NIFTYBANK-INDEX") == "^NSEBANK"
    assert fyers_to_yahoo_symbol("BSE:SENSEX-INDEX") == "^BSESN"
    assert fyers_to_yahoo_symbol("NSE:RELIANCE-EQ") == "RELIANCE.NS"
    assert fyers_to_yahoo_symbol("BSE:TCS-EQ") == "TCS.BO"


def test_interval_and_range_mapping():
    from app.services.yfinance_data_service import (
        resolution_to_yahoo_interval,
        yahoo_range_for_days,
    )

    assert resolution_to_yahoo_interval("5") == "5m"
    assert resolution_to_yahoo_interval("D") == "1d"
    # Yahoo only allows 5m data for the last 60 days: clamp longer lookbacks.
    assert yahoo_range_for_days("5m", 100) == "60d"
    assert yahoo_range_for_days("1d", 5) == "max"


# --------------------------------------------------------------------------- #
# 3. Global limiter intercepts EVERY Fyers REST call
# --------------------------------------------------------------------------- #
def test_global_limiter_constants():
    from app.core.rate_limiter import (
        FYERS_GLOBAL_BURST,
        FYERS_GLOBAL_LIMITER_NAME,
        FYERS_GLOBAL_RATE_PER_SEC,
    )

    assert FYERS_GLOBAL_RATE_PER_SEC == 4.0
    assert FYERS_GLOBAL_BURST == 4
    assert FYERS_GLOBAL_LIMITER_NAME == "fyers:api"


def test_every_rest_method_waits_for_the_global_slot():
    from app.services import fyers_api

    source = inspect.getsource(fyers_api.FyersAPIClient)
    # get_history, get_quotes and get_profile all await the same gate.
    assert source.count("await _wait_for_fyers_slot()") >= 3


def test_wait_for_slot_uses_redis_rate_limiter_and_waits(monkeypatch):
    from app.core import rate_limiter
    from app.services import fyers_api

    fake = _RateRedis([100, 0])  # one 100ms wait, then a token
    sleeps = []

    async def _get_redis():
        return fake

    async def _sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(fyers_api, "get_redis", _get_redis)
    monkeypatch.setattr(fyers_api, "_fyers_limiter", None)
    monkeypatch.setattr(fyers_api, "_fyers_limiter_client", None)
    monkeypatch.setattr(rate_limiter.asyncio, "sleep", _sleep)

    # Must NOT raise: the limiter waits for a slot instead of producing a 429.
    asyncio.run(fyers_api._wait_for_fyers_slot())

    assert fake.calls, "RedisRateLimiter.eval was never called"
    assert all(call == ("ratelimit:fyers:api", 4, 4.0) for call in fake.calls)
    assert sleeps, "the caller should have waited for the token bucket"


# --------------------------------------------------------------------------- #
# 4. Yahoo fallback
# --------------------------------------------------------------------------- #
def test_yahoo_fallback_returns_fyers_shaped_rows(monkeypatch):
    from app.services import fyers_history_service as hs
    from app.services import yfinance_data_service as yf

    seen = {}

    def _fake_fetch(symbol, interval, range_):
        seen.update(symbol=symbol, interval=interval, range=range_)
        return [
            {"time": 200, "open": 2, "high": 3, "low": 1, "close": 2.5, "volume": 20},
            {"time": 100, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10},
        ]

    monkeypatch.setattr(yf, "fetch_ohlcv", _fake_fetch)

    result = asyncio.run(hs.fetch_candles_from_yahoo("NSE:NIFTY50-INDEX", "5", 1))

    assert result is not None
    assert result.source == "yahoo"
    assert seen == {"symbol": "^NSEI", "interval": "5m", "range": "1d"}
    assert result.candles == [
        [100, 1.0, 2.0, 0.5, 1.5, 10.0],
        [200, 2.0, 3.0, 1.0, 2.5, 20.0],
    ]


def test_service_falls_back_on_429(monkeypatch):
    from app.services import fyers_history_service as hs

    async def _no_redis():
        return None

    async def _rate_limited(*args, **kwargs):
        return {"status": 429, "error": "Standard plan limit of 5 requests/second"}

    async def _yahoo(symbol, resolution, days, *args, **kwargs):
        return hs.HistoryResult(candles=[[100, 1, 2, 0.5, 1.5, 10]], source="yahoo")

    service = hs.FyersHistoryService()
    monkeypatch.setattr(service, "_ensure_redis", _no_redis)
    monkeypatch.setattr(service, "_circuit_breaker", None)
    monkeypatch.setattr(hs.fyers_api_client, "get_history", _rate_limited)
    monkeypatch.setattr(hs, "fetch_candles_from_yahoo", _yahoo)

    result = asyncio.run(service.get_history("NSE:NIFTY50-INDEX", "5m", 1))
    assert result.source == "yahoo"
    assert result.candles == [[100, 1, 2, 0.5, 1.5, 10]]


def test_candles_route_returns_yahoo_data_instead_of_429(monkeypatch):
    from app.api.v1.endpoints import market
    from app.services import fyers_history_service as hs

    async def _rate_limited(*args, **kwargs):
        raise hs.FyersRateLimit("Standard plan limit of 5 requests/second")

    async def _yahoo(symbol, resolution, days):
        return hs.HistoryResult(candles=[[100, 1, 2, 0.5, 1.5, 10]], source="yahoo")

    monkeypatch.setattr(market.fyers_history_service, "get_history", _rate_limited)
    monkeypatch.setattr(market, "fetch_candles_from_yahoo", _yahoo)

    response = asyncio.run(market.get_candles("NSE:NIFTY50-INDEX", "5m", 1))

    assert response["source"] == "yahoo"
    assert response["candles"] == [
        {"time": 100, "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10}
    ]
