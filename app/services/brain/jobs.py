"""Background jobs for the AI Brain.

Runs as asyncio tasks inside the existing FastAPI process (no new queue
dependency).  Every loop is defensive: one failing iteration is logged and the
loop continues, and each job can be disabled by configuration.

Jobs:

* ``news_ingest_loop``     – pull India + global feeds on an interval.
* ``monitor_loop``         – check open positions against stop/target/limits.
* ``strategy_learning_loop`` – validate the newest candidate version.
* ``reconcile_loop``       – local vs broker position reconciliation.
* ``ai_scanner_loop``      – 5-minute hybrid data scan + Grok AI decision.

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
from app.services.data_service import scan_all_symbols, build_grok_payload
from app.services.grok_service import get_grok_service

logger = logging.getLogger(__name__)

NEWS_INTERVAL_SECONDS = 15 * 60
MONITOR_INTERVAL_SECONDS = 60
RECONCILE_INTERVAL_SECONDS = 15 * 60
LEARNING_INTERVAL_SECONDS = 60 * 60
AI_SCANNER_INTERVAL_SECONDS = 5 * 60  # 5 minutes

_tasks: List[asyncio.Task] = []
_started = False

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


async def ai_scanner_loop() -> None:
    """
    5-minute AI Scanner: Hybrid data scan + Grok AI decision.
    
    Runs every 5 minutes during market hours.
    1. Fetch hybrid data (Yahoo historical + Fyers live) for all symbols
    2. Calculate vectorized indicators
    3. Run local strategy engine
    4. Build compressed payload for Grok
    5. Call Grok AI for final decision
    6. Store decision + broadcast to frontend

    The result is always kept in-process (``_last_scan_info``) and additionally
    mirrored to Redis when available, so a missing Redis never leaves the UI
    stuck on "Awaiting first scan".
    """
    global _last_scan_info, _last_scan_error
    grok_service = get_grok_service()
    
    while True:
        try:
            # Check if market is open
            from app.core.market_calendar import MarketCalendar
            from app.core.datetime_utils import now_ist
            
            market_cal = MarketCalendar()
            now = now_ist()
            
            if not market_cal.is_market_open(now):
                # Market closed - sleep until next check
                logger.debug("Market closed, AI scanner sleeping")
                await asyncio.sleep(AI_SCANNER_INTERVAL_SECONDS)
                continue
            
            scan_start = time.perf_counter()
            logger.info(">>> AI Scanner: Starting 5-minute scan <<<")
            
            # 1. Scan all symbols with hybrid data + local strategy
            signals = await scan_all_symbols()
            
            # 2. Fetch latest news for context
            news_service = get_news_service()
            news_report = await news_service.ingest()
            news_items = news_report.get("items", [])[:10]  # Top 10 news
            
            # 3. Build Grok payload
            grok_payload = build_grok_payload(signals, news_items)
            
            # 4. Call Grok AI for final decision
            grok_result = await grok_service.analyze_market(grok_payload)
            
            # 5. Store/broadcast results
            scan_duration = (time.perf_counter() - scan_start) * 1000
            logger.info(
                "AI Scanner completed in %.1fms: %s signals, Grok decision: %s",
                scan_duration, len(signals), grok_result.get("action", "UNKNOWN")
            )
            
            scan_info = {
                "last_scan": now_ist().isoformat(),
                "next_scan": (now_ist() + timedelta(seconds=AI_SCANNER_INTERVAL_SECONDS)).isoformat(),
                "signals": {k: v.to_dict() for k, v in signals.items()},
                "grok_decision": grok_result,
                "scan_duration_ms": round(scan_duration, 1),
            }

            # Publish to the process cache first so /ai/scanner/status has data
            # even when Redis is unavailable.
            _last_scan_info = scan_info
            _last_scan_error = None

            from app.services.redis_ws import redis_tick_store
            if redis_tick_store.is_connected():
                try:
                    import json
                    await redis_tick_store._client.setex(
                        "ai_scanner:last_scan", 3600, json.dumps(scan_info, default=str)
                    )
                except Exception as e:
                    logger.debug("Failed to store scan info in Redis: %s", e)
            else:
                logger.debug("Redis not connected; scanner payload served from process cache only")
            
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Keep the reason so the status endpoint can explain an empty scan
            # instead of silently serving defaults forever.
            _last_scan_error = f"{type(exc).__name__}: {exc}"
            logger.exception("AI Scanner loop iteration failed")
        
        # Sleep for the 5-minute scanner interval.
        await asyncio.sleep(AI_SCANNER_INTERVAL_SECONDS)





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
    "job_status",
    "monitor_loop",
    "news_ingest_loop",
    "reconcile_loop",
    "start_background_jobs",
    "stop_background_jobs",
    "strategy_learning_loop",
    "ai_scanner_loop",
    "AI_SCANNER_INTERVAL_SECONDS",
    "get_last_scan_info",
    "get_last_scan_error",
]
