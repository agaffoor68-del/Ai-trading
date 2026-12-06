"""Background jobs for the AI Brain.

Runs as asyncio tasks inside the existing FastAPI process (no new queue
dependency).  Every loop is defensive: one failing iteration is logged and the
loop continues, and each job can be disabled by configuration.

Jobs:

* ``news_ingest_loop``     – pull India + global feeds on an interval.
* ``monitor_loop``         – check open positions against stop/target/limits.
* ``strategy_learning_loop`` – validate the newest candidate version.
* ``reconcile_loop``       – local vs broker position reconciliation.
* ``ai_scanner_loop``      – 15-minute market-aligned 5-stage AI pipeline scan.

Nothing here trades: the loops observe, learn and alert.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

import time
from datetime import timedelta

from app.core import market_time as mt
from app.core.config import settings
from app.core.datetime_utils import now_ist
from app.services.brain.decision_engine import get_decision_engine
from app.services.brain.execution_service import get_execution_service
from app.services.brain.learning_engine import get_learning_engine
from app.services.brain.news_service import get_news_service
from app.services.brain.risk_engine import get_risk_engine

logger = logging.getLogger(__name__)

NEWS_INTERVAL_SECONDS = 15 * 60
MONITOR_INTERVAL_SECONDS = 60
RECONCILE_INTERVAL_SECONDS = 15 * 60
LEARNING_INTERVAL_SECONDS = 60 * 60
AI_SCANNER_INTERVAL_SECONDS = 15 * 60  # 15 minutes, aligned to :00/:15/:30/:45
# NSE opens at 09:15 IST, already a 15-minute boundary. The first cycle of the
# day therefore starts at exactly 09:15 and continues 09:30, 09:45, 10:00...
MARKET_OPEN_MINUTE = 9 * 60 + 15

_tasks: List[asyncio.Task] = []
_started = False

# --- Mutex ------------------------------------------------------------------
# One scanner cycle at a time. A 15-minute cycle can take 1-2 minutes (Yahoo +
# Fyers + three Grok calls); if it overruns the next boundary that cycle is
# skipped rather than stacking concurrent API calls.
_scan_lock: Optional[asyncio.Lock] = None
_scan_lock_loop: Optional[asyncio.AbstractEventLoop] = None
_scan_running_since: Optional[str] = None
_skipped_cycles: int = 0
_last_cycle_start: Optional[str] = None


def get_scan_lock() -> asyncio.Lock:
    """Per-event-loop mutex, created lazily so tests can open fresh loops."""
    global _scan_lock, _scan_lock_loop
    loop = asyncio.get_running_loop()
    if _scan_lock is None or _scan_lock_loop is not loop:
        _scan_lock = asyncio.Lock()
        _scan_lock_loop = loop
    return _scan_lock


def scanner_is_locked() -> bool:
    """True while a 15-minute cycle is in progress."""
    return bool(_scan_lock and _scan_lock.locked())


def scan_lock_status() -> Dict[str, Any]:
    """Lock state for /ai/scanner/status (no awaiting, safe from sync callers)."""
    return {
        "locked": scanner_is_locked(),
        "running_since": _scan_running_since,
        "skipped_cycles": _skipped_cycles,
        "last_cycle_start": _last_cycle_start,
        "interval_seconds": AI_SCANNER_INTERVAL_SECONDS,
    }


def next_scan_at(now=None):
    """Next 15-minute boundary at or after ``now`` (IST-aware)."""
    now = now or now_ist()
    boundary = now.replace(second=0, microsecond=0)
    minute = (boundary.hour * 60 + boundary.minute) % 15
    if minute or now.second or now.microsecond:
        boundary += timedelta(minutes=15 - minute)
    return boundary


def seconds_until_next_scan(now=None) -> float:
    now = now or now_ist()
    return max(0.0, (next_scan_at(now) - now).total_seconds())

# Last completed AI-scanner payload, kept in-process so the frontend can always
# read the newest scan even when Redis is not connected.  Redis stays the shared
# cache; this is the fallback that stops the UI from showing "Last AI Scan: --"
# while the scanner is in fact running.
_last_scan_info: Optional[Dict[str, Any]] = None
_last_scan_error: Optional[str] = None


def get_last_scan_info() -> Optional[Dict[str, Any]]:
    """Newest scanner payload from this process (None before the first scan)."""
    return _last_scan_info


def get_last_scan_error() -> Optional[str]:
    """Reason the most recent scanner iteration failed, if it did."""
    return _last_scan_error


def _enabled(flag: str, default: bool = True) -> bool:
    return bool(getattr(settings, flag, default))


async def news_ingest_loop() -> None:
    """Refresh stored news.  Failures are logged, never raised."""
    while True:
        try:
            report = await get_news_service().ingest()
            logger.info(
                "News ingest: fetched=%s stored=%s dup=%s errors=%s",
                report.get("fetched"), report.get("stored"),
                report.get("duplicates"), len(report.get("errors") or []),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("News ingest loop iteration failed")
        await asyncio.sleep(NEWS_INTERVAL_SECONDS)


async def monitor_loop() -> None:
    """Position monitoring: stop/target proximity and risk usage alerts."""
    notifier = None
    try:
        if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID:
            from app.services.telegram_notifier import TelegramNotifier

            notifier = TelegramNotifier(settings.TELEGRAM_BOT_TOKEN, settings.TELEGRAM_CHAT_ID)
    except Exception:
        logger.debug("Telegram notifier unavailable", exc_info=True)

    while True:
        try:
            state = await get_decision_engine().monitor()
            for alert in state.get("alerts") or []:
                logger.warning("Position alert: %s", alert)
                if notifier is not None:
                    await notifier.send_message(
                        f"⚠️ {alert.get('type')}: {alert.get('symbol')} "
                        f"ltp={alert.get('ltp')} sl={alert.get('stop_loss')}"
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Monitor loop iteration failed")
        await asyncio.sleep(MONITOR_INTERVAL_SECONDS)


async def reconcile_loop() -> None:
    """Detect drift between local orders and broker positions."""
    while True:
        try:
            result = await get_execution_service().reconcile()
            if not result.get("matched"):
                logger.warning("Reconciliation discrepancies: %s", result.get("discrepancies"))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Reconcile loop iteration failed")
        await asyncio.sleep(RECONCILE_INTERVAL_SECONDS)


async def strategy_learning_loop() -> None:
    """Validate the newest draft candidate against real history."""
    while True:
        try:
            engine = get_learning_engine()
            pending = [
                v for v in engine.history(limit=10) if v.get("status") == "draft"
            ]
            for version in pending[:1]:
                params = version.get("params") or {}
                symbol = params.get("symbol")
                interval = params.get("interval", "1d")
                if not symbol:
                    continue
                candles = await engine.load_candles(symbol, interval, 800)
                if len(candles) < 120:
                    logger.info("Skipping validation for %s: only %s candles", version["version"], len(candles))
                    continue
                report = engine.validate(version["version"], symbol, interval, candles)
                logger.info(
                    "Strategy %s validated: promoted=%s reason=%s",
                    version["version"], report.get("promoted"), report.get("reason"),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Strategy learning loop iteration failed")
        await asyncio.sleep(LEARNING_INTERVAL_SECONDS)


def _pipeline_to_grok_decision(result: Any) -> Dict[str, Any]:
    """Shape the strict-pipeline result like the Grok payload the UI reads."""
    from app.services.brain.decision_engine import NO_TRADE

    data = result.as_dict()
    news = result.news or {}
    regime = result.regime or {}
    plan = result.plan or {}
    confidence = regime.get("probability") or 0
    try:
        confidence = float(confidence) / 100.0
    except (TypeError, ValueError):
        confidence = 0.0
    return {
        "action": "WAIT" if result.action == NO_TRADE else result.action,
        "decision": result.action,
        "final_direction": result.final_direction,
        "confidence": round(confidence, 2),
        "news_reason": str(news.get("reason") or ""),
        "technical_reason": str(regime.get("reason") or ""),
        "risk_reason": (
            f"Entry {plan.get('entry')}, SL {plan.get('stop_loss')}, "
            f"target {plan.get('target')}, R/R {plan.get('rr')}"
            if plan else ""
        ),
        "final_summary": (
            result.no_trade_reason
            if result.action == NO_TRADE
            else f"{result.final_direction} pipeline trade approved"
        ),
        "trigger_condition": str(plan.get("rationale") or ""),
        "pipeline_decision_id": result.decision_id,
        "pipeline_stages": data["stages"],
        "no_trade_reason": result.no_trade_reason,
    }


async def ai_scanner_loop() -> None:
    """
    15-minute, market-aligned AI Scanner: the full 5-stage pipeline.

    The loop wakes exactly on 15-minute boundaries (:00/:15/:30/:45) during
    market hours, so the first daily cycle is 09:15 IST and the rest are
    09:30, 09:45, 10:00, ... A mutex skips a boundary if the previous cycle is
    still running, preventing stacked Yahoo/Fyers/Grok calls.

    The finished payload is kept in-process and mirrored to Redis, so the UI's
    "Last AI Scan" updates only after the pipeline actually completes.
    """
    global _last_scan_info, _last_scan_error
    global _scan_running_since, _skipped_cycles, _last_cycle_start

    from app.core.market_calendar import MarketCalendar
    from app.services.brain.pipeline_engine import get_strict_pipeline

    market_cal = MarketCalendar()

    while True:
        try:
            now = now_ist()
            delay = seconds_until_next_scan(now)
            if not market_cal.is_market_open(now):
                # Poll at most once a minute so the 09:15 boundary is caught.
                await asyncio.sleep(min(delay or 60.0, 60.0))
                continue
            if delay > 0:
                # Sleep to the next exact 15-minute boundary.
                await asyncio.sleep(delay)
                continue

            cycle_at = now_ist()
            _last_cycle_start = cycle_at.isoformat()
            logger.info(
                ">>> Starting 15-Minute AI Scan for Cycle %s <<<",
                cycle_at.strftime("%H:%M:%S IST"),
            )

            lock = get_scan_lock()
            if lock.locked():
                _skipped_cycles += 1
                logger.warning(
                    "WARNING: Previous 15-min scan is still running. "
                    "Skipping this cycle to prevent API rate limit."
                )
                # Move past this boundary; otherwise the loop would re-check
                # the same locked boundary in a tight spin.
                await asyncio.sleep(1)
                continue

            await lock.acquire()
            _scan_running_since = cycle_at.isoformat()
            scan_start = time.perf_counter()
            try:
                result = await get_strict_pipeline().run(
                    symbol="NIFTY", user_id=None, interval="15m", mode="paper"
                )
                decision = result.action
                grok_decision = _pipeline_to_grok_decision(result)
                scan_duration = (time.perf_counter() - scan_start) * 1000

                scan_info = {
                    "last_scan": now_ist().isoformat(),
                    "next_scan": next_scan_at(now_ist()).isoformat(),
                    "cycle_start": cycle_at.isoformat(),
                    "signals": {
                        result.symbol: {
                            "action": decision,
                            "confidence": grok_decision["confidence"],
                            "trend": result.final_direction,
                        }
                    },
                    "grok_decision": grok_decision,
                    "scan_duration_ms": round(scan_duration, 1),
                    "pipeline_decision_id": result.decision_id,
                    "stages": grok_decision["pipeline_stages"],
                }

                # Publish to the process cache first so /ai/scanner/status has
                # data even when Redis is unavailable.
                _last_scan_info = scan_info
                _last_scan_error = None

                from app.services.redis_ws import redis_tick_store
                if redis_tick_store.is_connected():
                    try:
                        import json
                        await redis_tick_store._client.setex(
                            "ai_scanner:last_scan", 3600,
                            json.dumps(scan_info, default=str),
                        )
                    except Exception as e:
                        logger.debug("Failed to store scan info in Redis: %s", e)
                else:
                    logger.debug(
                        "Redis not connected; scanner payload served from process cache only"
                    )
            finally:
                lock.release()
                _scan_running_since = None

            elapsed = (time.perf_counter() - scan_start) * 1000
            logger.info(
                "<<< 15-Minute AI Scan Cycle %s finished in %.1fms | "
                "final decision: %s | direction: %s >>>",
                cycle_at.strftime("%H:%M:%S IST"), elapsed, decision,
                result.final_direction,
            )
            # Ensure we are past the boundary on the next iteration.
            await asyncio.sleep(1)

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _last_scan_error = f"{type(exc).__name__}: {exc}"
            logger.exception("15-minute AI Scanner cycle failed")
            await asyncio.sleep(1)


def start_background_jobs() -> List[str]:
    """Start enabled loops once.  Returns the started job names."""
    global _started
    if _started:
        return []
    started: List[str] = []
    candidates = {
        "news_ingest": (news_ingest_loop, _enabled("BRAIN_NEWS_INGEST_ENABLED", True)),
        "monitor": (monitor_loop, _enabled("BRAIN_MONITOR_ENABLED", True)),
        "reconcile": (reconcile_loop, _enabled("BRAIN_RECONCILE_ENABLED", True)),
        "strategy_learning": (
            strategy_learning_loop,
            _enabled("BRAIN_STRATEGY_LEARNING_ENABLED", False),
        ),
        "ai_scanner": (ai_scanner_loop, _enabled("BRAIN_AI_SCANNER_ENABLED", True)),
    }
    for name, (coro, enabled) in candidates.items():
        if not enabled:
            continue
        _tasks.append(asyncio.create_task(coro(), name=f"brain-{name}"))
        started.append(name)
    _started = True
    logger.info("AI Brain background jobs started: %s", started or "none")
    return started


async def stop_background_jobs() -> None:
    """Cancel every loop and wait briefly for clean shutdown."""
    global _started
    for task in _tasks:
        task.cancel()
    for task in _tasks:
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    _tasks.clear()
    _started = False
    logger.info("AI Brain background jobs stopped")


def job_status() -> Dict[str, Any]:
    return {
        "started": _started,
        "jobs": [
            {"name": task.get_name(), "done": task.done(), "cancelled": task.cancelled()}
            for task in _tasks
        ],
        "server_time": now_ist().isoformat(),
    }


__all__ = [
    "AI_SCANNER_INTERVAL_SECONDS",
    "MARKET_OPEN_MINUTE",
    "get_last_scan_error",
    "get_last_scan_info",
    "get_scan_lock",
    "job_status",
    "monitor_loop",
    "news_ingest_loop",
    "next_scan_at",
    "reconcile_loop",
    "scan_lock_status",
    "scanner_is_locked",
    "seconds_until_next_scan",
    "start_background_jobs",
    "stop_background_jobs",
    "strategy_learning_loop",
    "ai_scanner_loop",
]
