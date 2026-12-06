"""Unified, production-grade Fyers historical data service.

Replaces the raw Fyers client + indicator_service prefetch logic with:
- Bucket-aligned cache keys so identical requests hit the same Redis key
- Single-flight (SET NX EX lock) so only ONE worker calls Fyers per bucket
- Global Redis token-bucket rate limiter shared across all workers
- Circuit breaker that serves stale data when Fyers is rate-limited
- Proper 429/1015 handling (NO retries, immediate raise)
- Stale-while-revalidate fallback scanning previous buckets
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, List, Optional

try:
    import redis.asyncio as aioredis
    HAS_REDIS = True
except ImportError:  # pragma: no cover - redis is a declared dependency
    aioredis = None  # type: ignore[assignment]
    HAS_REDIS = False

from app.core.redis_client import get_redis
from app.core.circuit_breaker import RedisCircuitBreaker
from app.services.fyers_api import fyers_api_client
from app.utils.symbols import normalize_symbol, normalize_symbols

logger = logging.getLogger(__name__)

# Fyers resolution -> bucket seconds
RESOLUTION_SECONDS = {
    "1": 60,
    "2": 120,
    "3": 180,
    "5": 300,
    "10": 600,
    "15": 900,
    "20": 1200,
    "30": 1800,
    "45": 2700,
    "60": 3600,
    "120": 7200,
    "240": 14400,
    "D": 86400,
    "W": 604800,
    "MN": 2592000,
}

# UI interval -> Fyers resolution
INTERVAL_TO_RESOLUTION = {
    "1m": "1", "2m": "2", "3m": "3", "5m": "5", "10m": "10", "15m": "15",
    "20m": "20", "30m": "30", "45m": "45", "60m": "60", "1h": "60",
    "2h": "120", "4h": "240", "1d": "D", "d": "D",
    # Weekly / monthly aggregates are served by the same data endpoint.
    "1wk": "W", "1w": "W", "1W": "W", "week": "W",
    "1mo": "MN", "1M": "MN", "month": "MN",
}

# Tuning.  Rate limiting is centralised in fyers_api._wait_for_fyers_slot():
# ONE RedisRateLimiter at 4 req/s for every Fyers REST call.  This service does
# not add a second bucket, which would double-count tokens and halve throughput.
MIN_INTRADAY_CACHE_TTL = 60
DAILY_CACHE_TTL = 300
FAIL_THRESHOLD = 3           # consecutive failures before breaker opens
OPEN_SECS = 60               # how long breaker stays open
STALE_BUCKETS = 5            # previous buckets scanned for stale fallback
RATE_LIMIT_RETRY_AFTER = 30  # seconds advised to client on HTTP 429
CIRCUIT_OPEN_RETRY_AFTER = 60  # seconds advised to client on HTTP 503
AUTH_RETRY_AFTER = 300  # matches the REST client's auth-failure cooldown


def _cache_ttl(resolution: str) -> int:
    """Fresh-data TTL: >=60s intraday, >=5min for daily/weekly/monthly.

    Payloads stay in Redis for 3x this TTL so stale-while-revalidate can still
    find the previous bucket during a Fyers outage.
    """
    if resolution in {"D", "W", "MN"}:
        return DAILY_CACHE_TTL
    return max(MIN_INTRADAY_CACHE_TTL, RESOLUTION_SECONDS.get(resolution, 300) // 5)


class FyersRateLimit(Exception):
    """Raised when Fyers returns HTTP 429 / provider code 1015."""

    def __init__(self, message: str = "Fyers rate limit exceeded", retry_after: int = RATE_LIMIT_RETRY_AFTER):
        super().__init__(message)
        self.retry_after = retry_after


class CircuitOpen(Exception):
    """Raised when the circuit breaker is open and no stale data is available."""

    def __init__(self, message: str = "Circuit breaker open", retry_after: int = CIRCUIT_OPEN_RETRY_AFTER):
        super().__init__(message)
        self.retry_after = retry_after


class FyersAuthExpired(Exception):
    """Raised when Fyers rejects the token (HTTP 401 / expired credentials)."""

    def __init__(self, message: str = "Fyers token expired or invalid. Please re-login.", retry_after: int = AUTH_RETRY_AFTER):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class HistoryResult:
    candles: List[List[Any]]
    from_cache: bool = False
    stale: bool = False
    source: str = "fyers"


async def fetch_candles_from_yahoo(
    symbol: str,
    resolution: str,
    days: int,
    cache_key: Optional[str] = None,
    ttl: Optional[int] = None,
    redis: Optional[Any] = None,
) -> Optional[HistoryResult]:
    """Fetch OHLCV from Yahoo Finance when Fyers is rate-limited or down.

    The Yahoo chart API uses a blocking ``urllib`` call, so it runs in a worker
    thread.  Returned rows use the same ``[time, o, h, l, c, v]`` shape as Fyers
    candles, which keeps every downstream consumer (chart, indicators, AI
    scanner) unchanged.  A successful result is written to the normal candle
    cache, so subsequent polls hit neither Fyers nor Yahoo again.
    """
    try:
        from app.services.yfinance_data_service import (
            fetch_ohlcv,
            fyers_to_yahoo_symbol,
            resolution_to_yahoo_interval,
            yahoo_range_for_days,
        )

        yahoo_symbol = fyers_to_yahoo_symbol(symbol)
        interval = resolution_to_yahoo_interval(resolution)
        range_ = yahoo_range_for_days(interval, days)
        payload = await asyncio.to_thread(fetch_ohlcv, yahoo_symbol, interval, range_)

        rows: List[List[Any]] = []
        for candle in payload or []:
            values = [candle.get(k) for k in ("open", "high", "low", "close", "volume")]
            if any(v is None for v in values[:4]):
                continue
            rows.append([
                int(candle["time"]),
                *[float(v) for v in values[:4]],
                float(values[4] or 0),
            ])
        if not rows:
            return None
        rows.sort(key=lambda row: row[0])

        if redis is not None and cache_key and ttl:
            try:
                await redis.setex(
                    cache_key,
                    ttl * 3,
                    json.dumps({"candles": rows, "ts": int(time.time()), "source": "yahoo"}),
                )
            except Exception as exc:
                logger.warning("Yahoo fallback cache write failed: %s", exc)

        logger.info("Yahoo fallback supplied %d candles for %s (%s)", len(rows), symbol, yahoo_symbol)
        return HistoryResult(candles=rows, from_cache=False, source="yahoo")
    except Exception as exc:
        logger.warning("Yahoo Finance fallback failed for %s: %s", symbol, exc)
        return None


class FyersHistoryService:
    """Historical data service with caching, rate limit, and circuit breaker."""

    _instance: Optional["FyersHistoryService"] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if hasattr(self, "_initialized"):
            return
        self._initialized = True
        self._redis: Optional[aioredis.Redis] = None
        self._circuit_breaker: Optional[RedisCircuitBreaker] = None
        # No local rate limiter: fyers_api._wait_for_fyers_slot() is the single
        # global RedisRateLimiter for every Fyers REST call.

    async def _ensure_redis(self) -> Optional[aioredis.Redis]:
        if self._redis is None:
            self._redis = await get_redis()
            if self._redis is not None:
                self._circuit_breaker = RedisCircuitBreaker(self._redis, "fyers:history", FAIL_THRESHOLD, OPEN_SECS)
        return self._redis

    def _bucket_range(self, resolution: str, days: int) -> tuple:
        """Bucket-aligned (range_from, range_to) so identical requests hit the same cache key."""
        bucket_sec = RESOLUTION_SECONDS.get(resolution, 300)
        now = int(time.time())
        range_to = (now // bucket_sec) * bucket_sec
        range_from = range_to - days * 86400
        return range_from, range_to

    def _cache_key(self, symbol: str, resolution: str, range_from: int, range_to: int) -> str:
        """Deterministic Redis cache key per bucket."""
        return f"fyers:hist:{symbol}:{resolution}:{range_from}:{range_to}"

    async def _single_flight(self, key: str, ttl: int) -> bool:
        """SET NX EX lock: True when this caller is the single flight owner."""
        if self._redis is None:
            return True
        acquired = await self._redis.set(key + ":lock", "1", nx=True, ex=ttl)
        return bool(acquired)

    async def _wait_for_cache(self, key: str, timeout: float = 10.0) -> Optional[dict]:
        """Wait for another worker to populate the cache key (single-flight waiters)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            cached = await self._redis.get(key)
            if cached:
                return json.loads(cached)
            await asyncio.sleep(0.1)
        return None

    async def _get_stale(
        self,
        symbol: str,
        resolution: str,
        range_from: int,
        range_to: int,
        days: int,
        max_buckets: int = STALE_BUCKETS,
    ) -> Optional[HistoryResult]:
        """Scan previous buckets for any cached candles (stale-while-revalidate fallback)."""
        if self._redis is None:
            return None
        bucket_sec = RESOLUTION_SECONDS.get(resolution, 300)
        for i in range(1, max_buckets + 1):
            prev_to = range_to - i * bucket_sec
            prev_from = prev_to - days * 86400
            key = self._cache_key(symbol, resolution, prev_from, prev_to)
            cached = await self._redis.get(key)
            if cached:
                data = json.loads(cached)
                logger.warning("Serving stale history from previous bucket: %s", key)
                return HistoryResult(
                    candles=data.get("candles") or [],
                    from_cache=True,
                    stale=True,
                    source=data.get("source", "fyers"),
                )
        return None

    async def get_history(self, symbol: str, interval: str, days: int = 5) -> HistoryResult:
        """
        Fetch historical candles for `symbol` at `interval` over `days` lookback.

        Raises:
            FyersRateLimit: Fyers answered 429/1015 — caller should surface HTTP 429.
            FyersAuthExpired: Fyers rejected the token — caller should surface HTTP 401.
            CircuitOpen: breaker open and no stale data available — caller should surface HTTP 503.
        """
        # Type boundary: the cache key and the provider call both assume a str.
        symbol = normalize_symbol(symbol)
        resolution = INTERVAL_TO_RESOLUTION.get(interval.strip().lower())
        if not resolution:
            raise ValueError(f"Unsupported interval '{interval}'")

        redis = await self._ensure_redis()
        range_from, range_to = self._bucket_range(resolution, days)
        cache_key = self._cache_key(symbol, resolution, range_from, range_to)
        ttl = _cache_ttl(resolution)

        lock_key = cache_key + ":lock"

        # 1) Cache hit -> return immediately
        cached = None
        if redis is not None:
            cached = await redis.get(cache_key)
        if cached:
            data = json.loads(cached)
            return HistoryResult(
                candles=data.get("candles") or [],
                from_cache=True,
                source=data.get("source", "fyers"),
            )

        # 2) Circuit open -> serve stale if possible, else raise CircuitOpen
        breaker = self._circuit_breaker
        if breaker is not None and await breaker.is_open():
            stale = await self._get_stale(symbol, resolution, range_from, range_to, days)
            if stale is not None:
                return stale
            fallback = await fetch_candles_from_yahoo(
                symbol, resolution, days, cache_key, ttl, redis
            )
            if fallback is not None:
                return fallback
            raise CircuitOpen()

        # 3) Single-flight: only one worker calls Fyers for this bucket
        if redis is not None:
            acquired = await self._single_flight(lock_key, ttl * 3)
        else:
            acquired = True
        if not acquired and redis is not None:
            waited = await self._wait_for_cache(cache_key)
            if waited:
                return HistoryResult(
                    candles=waited.get("candles") or [],
                    from_cache=True,
                    source=waited.get("source", "fyers"),
                )
            acquired = True  # lock may have expired; proceed

        try:
            # 4) Call Fyers — NO retries on 429/1015 at this layer either.
            # The global 4 req/s limiter is awaited inside fyers_api_client.
            result = await fyers_api_client.get_history(symbol, resolution, range_from, range_to)

            if isinstance(result, dict) and result.get("status") == 429:
                raise FyersRateLimit(result.get("error") or "Too many requests", retry_after=RATE_LIMIT_RETRY_AFTER)

            # Auth failures previously fell through to an empty candle list and
            # never reached the breaker, so every polling client kept retrying.
            if isinstance(result, dict) and result.get("status") == 401:
                raise FyersAuthExpired(
                    result.get("error") or "Fyers token expired or invalid. Please re-login."
                )

            if isinstance(result, dict) and result.get("candles"):
                if breaker is not None:
                    await breaker.record_success()
                if redis is not None:
                    await redis.setex(
                        cache_key,
                        ttl * 3,
                        json.dumps({"candles": result["candles"], "ts": int(time.time()), "source": "fyers"}),
                    )
                return HistoryResult(candles=result["candles"])

            # Provider-level failure (502/504/etc.) -> fall back to Yahoo.
            if isinstance(result, dict) and result.get("error"):
                fallback = await fetch_candles_from_yahoo(
                    symbol, resolution, days, cache_key, ttl, redis
                )
                if fallback is not None:
                    return fallback

            # No candles (auth/empty/etc.) -> do not cache
            return HistoryResult(candles=[])

        except FyersAuthExpired:
            # Feed auth failures to the same breaker as rate limits so repeated
            # 401s are throttled instead of hammering Fyers on every poll.
            if breaker is not None:
                await breaker.record_failure("token-expired")
            logger.warning("Fyers auth failure for %s@%s", symbol, resolution)
            raise
        except FyersRateLimit:
            if breaker is not None:
                await breaker.record_failure()
            logger.warning("Fyers rate limit hit for %s@%s", symbol, resolution)
            if redis is not None:
                try:
                    await redis.delete(lock_key)
                except Exception:
                    pass
            # Stale-while-revalidate: serve last good data if any
            stale = await self._get_stale(symbol, resolution, range_from, range_to, days)
            if stale is not None:
                return stale
            # No stale Fyers data: fetch the same window from Yahoo so the chart
            # keeps working instead of showing a 429 to the user.
            fallback = await fetch_candles_from_yahoo(
                symbol, resolution, days, cache_key, ttl, redis
            )
            if fallback is not None:
                return fallback
            raise
        except Exception:
            if redis is not None:
                try:
                    await redis.delete(lock_key)
                except Exception:
                    pass
            # Network/timeout failures also fall back before surfacing an error.
            fallback = await fetch_candles_from_yahoo(
                symbol, resolution, days, cache_key, ttl, redis
            )
            if fallback is not None:
                return fallback
            raise

        finally:
            if redis is not None and acquired:
                try:
                    await redis.delete(lock_key)
                except Exception:
                    pass

    async def get_quotes(self, symbols: List[str]) -> dict:
        """Fetch live quotes with a separate small limiter + ~1s cache."""
        # ``to_fyers`` below calls ``.strip()``, so quote dicts must be
        # unwrapped before they reach it.
        symbols = normalize_symbols(symbols)
        if not symbols:
            return {}
        redis = await self._ensure_redis()
        if redis is None:
            return {}

        from app.core.symbol_map import to_fyers
        fyers_symbols = sorted(to_fyers(s) for s in symbols)
        cache_key = "fyers:quotes:" + ",".join(fyers_symbols)

        cached = await redis.get(cache_key)
        if cached:
            return json.loads(cached)

        if self._quotes_limiter is not None:
            got_token = await self._quotes_limiter.acquire(timeout=2.0)
            if not got_token:
                logger.warning("Quotes rate limiter timeout")
                return {}

        result = await fyers_api_client.get_quotes(symbols)
        if result:
            await redis.setex(cache_key, 1, json.dumps(result))
        return result


fyers_history_service = FyersHistoryService()
