"""
Phase 2: Core FastAPI Application

Non-Negotiable Rules:
1. DATA SOURCE: Fyers API v3 ONLY (historical, quotes, WebSocket)
2. EXECUTION: Kotak Neo ONLY (Phase 2)
3. AI: Grok API ONLY for financial news (Phase 3)
4. TIMEZONE: IST (Asia/Kolkata) ONLY
5. WEBSOCKETS: websockets==8.1 + wsproto (Render crash prevention)
6. DATABASE: PostgreSQL ONLY (No SQLite)
"""

import logging
import asyncio
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.database import SessionLocal, Instrument, init_db
from app.core.models import User, Subscription, FyersToken  # noqa: F401 - register models with Base.metadata
from app.core import brain_models  # noqa: F401 - register AI Brain tables with Base.metadata
from app.core import strategy_models  # noqa: F401 - register Strategy Builder table
from app.core.time_sync import time_syncer
from app.core.auth import seed_admin_user
from app.api.v1.endpoints.fyers_auth import router as fyers_router
from app.api.v1.endpoints.market import router as market_router
from app.api.v1.endpoints.options_chain import router as options_chain_router
from app.api.v1.endpoints.auth import router as auth_router, get_current_user_info, MeResponse
from app.api.v1.endpoints.admin import router as admin_router
from app.api.v1.endpoints.backtest import router as backtest_router
from app.api.v1.endpoints.indicators import router as indicators_router
from app.api.v1.endpoints.intelligence import router as intelligence_router
from app.services.brain import learning_engine
from app.api.v1.endpoints.brain import router as brain_router
from app.api.v1.endpoints.brain_risk import router as brain_risk_router
from app.api.v1.endpoints.strategies import router as strategies_router
from app.services.symbol_master import SymbolMasterDownloader
from app.services.redis_ws import redis_tick_store
from app.services.fyers_websocket import start_fyers_websocket, stop_fyers_websocket, get_fyers_ws_status
from app.api.v1.endpoints.websocket import (
    router as websocket_router,
    connection_manager as live_data_connection_manager,
    broadcast_tick as broadcast_live_tick,
)
from app.services.fyers_token import get_fyers_token, get_fyers_token_status
from app.services.fyers_auth_state import (
    get_fyers_auth_state,
    mark_fyers_auth_invalid,
    mark_fyers_auth_valid,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

app = FastAPI(
    title="Autonomous Options Trading Platform - Phase 2",
    version="2.0.0",
    description="Authentication & Admin System - Fyers API v3 ONLY for data, Kotak Neo for execution",
)


@app.exception_handler(HTTPException)
async def handle_http_exception(request: Request, exc: HTTPException):
    """Normalize Fyers auth failures for the market quotes and candles APIs."""
    market_token_routes = {"/api/v1/market/quotes", "/api/v1/market/candles"}
    if request.url.path in market_token_routes and exc.status_code == 401:
        detail = exc.detail
        if isinstance(detail, dict):
            code = detail.get("code")
            message = str(detail.get("message", detail.get("error", "")))
        else:
            code, message = None, str(detail)
        normalized_message = message.lower()
        is_fyers_token_error = (
            code in {"FYERS_NOT_CONNECTED", "FYERS_TOKEN_EXPIRED"}
            or ("fyers" in normalized_message and any(word in normalized_message for word in ("token", "authenticated", "expired", "invalid")))
        )
        if is_fyers_token_error:
            return JSONResponse(status_code=401, content={"error": "Fyers token expired", "code": 401}, headers=exc.headers)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


origins = [
    "https://ai-trading-9fkt.vercel.app",
    "https://ai-trading-9qoa.onrender.com",
    "http://localhost:3000",
    "http://127.0.0.1:3000"
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex="https://.*\\.vercel\\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*", "Authorization", "Content-Type"],
)

app.include_router(fyers_router, prefix="/api/v1/fyers", tags=["fyers-auth"])
# Register the corrected chain endpoint before market_router, which also has a
# legacy /options/chain alias. Starlette dispatches the first matching route.
app.include_router(options_chain_router, prefix="/api/v1/market", tags=["market-data"])
app.include_router(market_router, prefix="/api/v1/market", tags=["market-data"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
app.add_api_route("/api/auth/me", get_current_user_info, methods=["GET"], response_model=MeResponse, tags=["auth"])
app.include_router(admin_router, prefix="/api/v1/admin", tags=["admin"])
app.include_router(backtest_router, prefix="/api/v1", tags=["backtest"])
app.include_router(indicators_router, prefix="/api/v1/indicators", tags=["indicators"])
app.include_router(intelligence_router, prefix="/api/v1/intelligence", tags=["intelligence"])
app.include_router(websocket_router)

# Initialise the learning engine (creates the SQLite schema if needed).
_ = learning_engine.bootstrap_learning_db()
app.include_router(strategies_router, prefix="/api/v1/strategies", tags=["strategies"])
# AI Brain (Grok autonomous decision engine) + its independent risk controls.
app.include_router(brain_router, prefix="/api/v1/brain", tags=["ai-brain"])
app.include_router(brain_risk_router, prefix="/api/v1/brain/risk", tags=["ai-brain-risk"])


@app.get("/", tags=["root"])
@app.head("/", tags=["root"])
async def root():
    return {
        "message": "Autonomous Options Trading Platform - Phase 2", "version": "2.0.0", "status": "running", "phase": 2,
        "modules": ["core_setup", "fyers_auth", "redis_cache", "fyers_websocket", "auth", "admin", "ai_brain"],
        "data_source": "Fyers API v3 ONLY", "execution": "Kotak Neo (Phase 2)", "ai": "Grok API (Phase 3)",
        "database": "PostgreSQL", "timezone": "IST (Asia/Kolkata)",
        "ai_brain": {"enabled": settings.BRAIN_ENABLED, "autonomous": False, "live_adapter": settings.LIVE_BROKER_ADAPTER_ENABLED},
    }


@app.get("/health", tags=["root"])
@app.head("/health", tags=["root"])
async def health_check():
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        redis_connected = redis_tick_store.is_connected()
        return {"status": "healthy", "database": "connected", "redis_connected": redis_connected, "timezone": "IST", "ntp_synced": time_syncer.is_synced}
    except Exception as e:
        logger.error("Health check error: %s", e)
        return {"status": "unhealthy", "database": "disconnected", "redis_connected": False}, 500


fyers_ws_manager = None
symbol_sync_task: asyncio.Task | None = None


def _should_sync_symbols() -> bool:
    """Detect a corrupt/old-format cached master that needs a forced re-sync.

    Normal restarts are covered by the 24-hour cache check in
    ``SymbolMasterDownloader.load_all_if_stale``.  This guard only forces a
    download when cached rows are structurally unusable (legacy symbol format
    or no active contract with a valid future expiry).
    """
    try:
        db = SessionLocal()
        try:
            # Check for the old broken symbol pattern (e.g. NIFTY26D0117600CE).
            # If ANY row matches, the DB still holds the pre-fix format and
            # we must re-sync.
            old_format_count = db.query(Instrument).filter(
                Instrument.is_active == 1,
                Instrument.symbol.like("%D0%"),
            ).count()
            if old_format_count > 0:
                logger.warning(
                    "Detected %d rows with the old broken symbol format "
                    "(e.g. NIFTY26D0117600CE). Forcing symbol master re-sync.",
                    old_format_count,
                )
                return True

            # Also re-sync if there are no active option rows with a valid
            # expiry at all (the NULL-expiry case).
            today = date.today()
            with_expiry = db.query(Instrument).filter(
                Instrument.is_active == 1,
                Instrument.expiry.is_not(None),
                Instrument.expiry >= datetime.combine(today, time.min),
            ).count()
            return with_expiry == 0
        finally:
            db.close()
    except Exception:
        return True


async def sync_symbols_and_start_websocket():
    global fyers_ws_manager
    try:
        # A full 88k-row download blocks readiness for ~3 minutes.  Reuse the
        # cached table when it was synced recently; only force a refresh when
        # the cached rows are detected as corrupt/old-format.
        needs_repair = _should_sync_symbols()
        downloader = SymbolMasterDownloader()
        try:
            total_instruments = await downloader.load_all_if_stale(force=needs_repair)
        finally:
            await downloader.close()
        if total_instruments is None:
            logger.info("Symbol master cache reused; startup not blocked by sync")
        else:
            logger.info("Fyers Symbol Master sync complete: %s instruments loaded", total_instruments)
    except Exception:
        logger.exception("Fyers Symbol Master background sync failed")
    try:
        token = get_fyers_token()
        token_status = get_fyers_token_status()
        if not token or not token_status.get("valid", True):
            # Daily 06:30 IST expiry: do not even attempt the WebSocket.  The
            # global state is read by /api/v1/fyers/status so the frontend can
            # show the reconnect button without a storm of SDK errors.
            reason = token_status.get("message") or "Fyers token expired or missing"
            mark_fyers_auth_invalid(reason)
            logger.warning("Fyers WebSocket skipped: %s (reconnect required)", reason)
            return
        client_id = settings.FYERS_CLIENT_ID
        if not client_id:
            try:
                from app.api.v1.endpoints.fyers_auth import restore_fyers_credentials
                if restore_fyers_credentials():
                    client_id = settings.FYERS_CLIENT_ID
            except Exception as error:
                logger.warning("Could not restore Fyers credentials: %s", error)
        if not client_id:
            logger.warning("FYERS_CLIENT_ID not configured - WebSocket not started")
            return
        db = SessionLocal()
        try:
            symbols = db.query(Instrument.symbol).filter(Instrument.is_active == 1, Instrument.instrument_type.in_(["0", "10", "13", "INDEX", "EQ", "EQUITY"])).limit(50).all()
            symbol_list = [row[0] for row in symbols]
        finally:
            db.close()
        success = await start_fyers_websocket(client_id, token, symbol_list)
        if success:
            mark_fyers_auth_valid()
            logger.info("Fyers WebSocket manager started (official SDK)")
        else:
            mark_fyers_auth_invalid("Fyers WebSocket manager failed to start - check token validity")
            logger.warning("Fyers WebSocket manager failed to start - check token validity")
    except Exception:
        logger.exception("Fyers WebSocket startup error")


@app.get("/api/fyers/ws-status", tags=["market-data"])
@app.head("/api/fyers/ws-status", tags=["market-data"])
async def fyers_ws_status():
    ws_status = get_fyers_ws_status()
    ws_status["redis_connected"] = redis_tick_store.is_connected()
    ws_status["frontend_clients"] = live_data_connection_manager.connection_count()
    return ws_status


@app.get("/api/fyers/status", tags=["fyers-auth"])
async def fyers_status():
    """Get current Fyers and Kotak connection status."""
    from app.services.fyers_api import fyers_api_client
    token = get_fyers_token()
    fyers_connected = fyers_valid = False
    fyers_message = "No Fyers token found"
    if token:
        try:
            token_status = get_fyers_token_status()
            if token_status.get("valid", False):
                profile = await fyers_api_client.get_profile(token)
                if profile:
                    fyers_connected = fyers_valid = True
                    fyers_message = "Fyers connected and token valid"
                else:
                    fyers_message = "Token validation failed"
            else:
                fyers_message = token_status.get("message", "Token expired")
        except Exception as error:
            fyers_message = f"Token validation error: {error}"
    kotak_configured = bool(settings.KOTAK_CONSUMER_KEY and settings.KOTAK_CONSUMER_SECRET)
    kotak_connected = False
    kotak_message = "Configured (session not verified)" if kotak_configured else "Not configured"
    from app.core.market_calendar import MarketCalendar
    from app.core.datetime_utils import now_ist
    market_cal = MarketCalendar()
    now = now_ist()
    market_status = {"is_open": market_cal.is_market_open(now), "is_trading_day": market_cal.is_trading_day(now.date()), "time_to_close_minutes": market_cal.time_to_close(now)}
    auth_state = get_fyers_auth_state()
    return {
        "fyers": {"connected": fyers_connected, "valid": fyers_valid, "message": fyers_message, **auth_state},
        "kotak": {"configured": kotak_configured, "connected": kotak_connected, "message": kotak_message},
        "market": market_status,
        **auth_state,
    }


@app.get("/api/market/status", tags=["market-data"])
async def market_status():
    """Get current market status."""
    from app.core.market_calendar import MarketCalendar
    from app.core.datetime_utils import now_ist
    market_cal = MarketCalendar()
    now = now_ist()
    return {"is_open": market_cal.is_market_open(now), "is_trading_day": market_cal.is_trading_day(now.date()), "time_to_close_minutes": market_cal.time_to_close(now), "timezone": "Asia/Kolkata"}


@app.on_event("startup")
async def startup_event():
    logger.info(">>> Phase 2: Core Setup Starting Up <<<")
    init_db()
    logger.info("PostgreSQL tables initialized (including fyers_tokens)")
    try:
        seed_admin_user()
    except Exception as error:
        logger.error("Admin seeder error: %s", error)
    try:
        result = await time_syncer.sync()
        if result.synced:
            logger.info("NTP synced: %s | offset=%ss | drift=%ss", result.server, result.offset_seconds, result.drift_seconds)
        else:
            logger.warning("NTP sync failed: %s", result.error)
    except Exception as error:
        logger.error("NTP sync error: %s", error)
    try:
        logger.info("Starting Redis connection manager...")
        await redis_tick_store.start()
        if redis_tick_store.is_connected():
            logger.info("Redis connected successfully")
        else:
            logger.warning("Redis not connected at startup - will retry in background")
    except Exception as error:
        logger.error("Failed to start Redis manager: %s", error)
    try:
        try:
            from app.api.v1.endpoints.fyers_auth import restore_fyers_credentials
            restore_fyers_credentials()
        except Exception as error:
            logger.warning("Could not restore Fyers credentials at startup: %s", error)
        token = get_fyers_token()
        token_status = get_fyers_token_status()
        if token:
            logger.info("Fyers token loaded from PostgreSQL (length: %s)", len(token))
            try:
                from app.services.fyers_api import fyers_api_client
                profile = await fyers_api_client.get_profile(token)
                if profile:
                    logger.info("Fyers token validated - User: %s", profile.get("name", "Unknown"))
                    mark_fyers_auth_valid()
                else:
                    mark_fyers_auth_invalid("Fyers token validation failed - profile API returned no data")
                    logger.warning("Fyers token validation failed - profile API returned no data")
            except Exception as error:
                mark_fyers_auth_invalid(f"Fyers token validation error: {error}")
                logger.warning("Fyers token validation error: %s", error)
        else:
            reason = token_status.get("message") or "No Fyers token found"
            mark_fyers_auth_invalid(reason)
            logger.warning("No Fyers token found - market data will be unavailable until login")
    except Exception as error:
        logger.error("Fyers token load error: %s", error)
    global symbol_sync_task
    symbol_sync_task = asyncio.create_task(sync_symbols_and_start_websocket(), name="fyers-symbol-sync-and-websocket")
    if settings.BRAIN_ENABLED:
        try:
            from app.services.brain.jobs import start_background_jobs

            started = start_background_jobs()
            logger.info(">>> AI Brain background jobs: %s <<<", started or "none")
        except Exception as error:
            logger.error("AI Brain jobs failed to start: %s", error)
    logger.info(">>> Phase 2 Startup Complete; symbol sync running in background <<<")


@app.on_event("shutdown")
async def shutdown_event():
    global fyers_ws_manager, symbol_sync_task
    logger.info(">>> Phase 2 Shutting Down <<<")
    if symbol_sync_task and not symbol_sync_task.done():
        symbol_sync_task.cancel()
        try:
            await symbol_sync_task
        except asyncio.CancelledError:
            pass
    await stop_fyers_websocket()
    logger.info("Fyers WebSocket manager stopped")
    try:
        from app.services.brain.jobs import stop_background_jobs

        await stop_background_jobs()
    except Exception as error:
        logger.error("Error stopping AI Brain jobs: %s", error)
    try:
        await redis_tick_store.stop()
        logger.info("Redis connection manager stopped")
    except Exception as error:
        logger.error("Error stopping Redis connection manager: %s", error)
    async with live_data_connection_manager._lock:
        for ws in list(live_data_connection_manager.active_connections):
            try:
                await ws.close(code=1001, reason="Server shutting down")
            except Exception:
                pass
        live_data_connection_manager.active_connections.clear()


@app.get("/info", tags=["debug"])
async def app_info():
    return {
        "app_name": "Autonomous Options Trading Platform", "version": "2.0.0", "phase": 2,
        "backend": "FastAPI + Python", "database": "PostgreSQL (No SQLite)", "data_source": "Fyers API v3 ONLY",
        "execution": "Kotak Neo (Phase 2)", "ai": "Grok API (Phase 3)", "timezone": "IST (Asia/Kolkata)",
        "websockets": "Fyers WS -> /ws/live-data broadcast (wsproto server)", "ntp_synced": time_syncer.is_synced,
        "auth": "JWT + passlib (bcrypt)", "admin_seeder": "agaffoor68@gmail.com",
    }
