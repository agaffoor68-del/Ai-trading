"""Redis-backed circuit breaker for Fyers history calls.

After ``fail_threshold`` consecutive failures the breaker opens for ``open_secs``
seconds during which it serves *stale* cached values from previous buckets or raises
``CircuitOpen``. State is stored in Redis (single source of truth) so the breaker is
shared across all uvicorn/gunicorn workers/processes.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# Sentinel stored while the breaker is in its open/cooldown window.  A plain
# counter cannot represent "open": the previous implementation reset the key
# to '0' when it opened, so is_open() could never see the threshold again.
_OPEN_VALUE = "OPEN"

# Atomic failure counter with open window:
#   - KEYS[1] = breaker key
#   - ARGV[1] = fail_threshold
#   - ARGV[2] = open_secs
# Returns 1 when the circuit is still CLOSED (failure recorded),
#          0 when the circuit should OPEN.
_CIRCUIT_BREAKER_SCRIPT = """
local key = KEYS[1]
local state = redis.call('GET', key)
if state == 'OPEN' then
    return 0
end
local fail_count = tonumber(state or '0') + 1
if fail_count >= tonumber(ARGV[1]) then
    redis.call('SET', key, 'OPEN', 'EX', tonumber(ARGV[2]))
    return 0
end
redis.call('SET', key, fail_count, 'EX', tonumber(ARGV[2]))
return 1
"""


class RedisCircuitBreaker:
    """Circuit breaker whose state lives in Redis."""

    def __init__(self, redis: Any, name: str, fail_threshold: int, open_secs: int):
        self.redis = redis
        self.name = name
        self.fail_threshold = int(fail_threshold)
        self.open_secs = int(open_secs)
        self.key = f"circuit:{name}"

    async def is_open(self) -> bool:
        """True when the failure counter reached the threshold within the open window."""
        try:
            # The redis-py asyncio client returns a coroutine here.  The old
            # code omitted ``await``, so int() raised TypeError, the broad
            # except hid it and the breaker never opened (plus a
            # "coroutine was never awaited" RuntimeWarning on every call).
            val = await self.redis.get(self.key)
        except Exception:
            # Fail open: never block traffic on a Redis hiccup.
            return False
        if isinstance(val, (bytes, bytearray)):
            val = val.decode("utf-8", "replace")
        if val == _OPEN_VALUE:
            return True
        try:
            return int(val or 0) >= self.fail_threshold
        except (TypeError, ValueError):
            return False

    async def record_failure(self, reason: str = "") -> None:
        """Record a consecutive failure; opens the circuit when the threshold is hit."""
        try:
            opened = await self.redis.eval(
                _CIRCUIT_BREAKER_SCRIPT,
                1,
                self.key,
                float(self.fail_threshold),
                float(self.open_secs),
            )
            if not opened:
                suffix = f" ({reason})" if reason else ""
                logger.warning(
                    "Circuit breaker '%s' OPENED after %s failures%s",
                    self.name,
                    self.fail_threshold,
                    suffix,
                )
        except Exception as exc:
            # Fail open on infra errors: never take the whole platform down.
            logger.warning("Circuit breaker eval failed for '%s': %s", self.name, exc)

    async def record_success(self) -> None:
        """Reset the consecutive failure counter after a successful call."""
        try:
            await self.redis.set(self.key, "0", ex=self.open_secs)
        except Exception as exc:
            logger.warning("Circuit breaker reset failed for '%s': %s", self.name, exc)


# Backwards-friendly alias.
redis_circuit_breaker = RedisCircuitBreaker
