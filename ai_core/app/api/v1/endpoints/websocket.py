"""
WebSocket Connection Manager and /ws/live-data endpoint.

Bridges Fyers WebSocket ticks to connected frontend clients in real time:

    Fyers WebSocket -> FyersWebSocketManager -> _broadcast_tick
        -> ConnectionManager.broadcast_json -> Frontend /ws/live-data clients

Payload format sent to frontend clients:
    {
      "type": "TICK_UPDATE",
      "data": {
        "NSE:NIFTY50-INDEX": {
          "lp": 25605.45,
          "ch": -287.8,
          "chp": -1.11,
          "ltp": 25605.45,
          "change": -287.8,
          "change_percent": -1.11,
          "volume": 0,
          "bid": 0.0,
          "ask": 0.0,
          "source": "fyers_ws",
          "updated_at": "2026-04-12T10:30:00+05:30"
        }
      }
    }

Also supports client -> server messages:
    - {"action": "ping"} -> {"type": "PONG", "timestamp": "..."}
    - {"action": "subscribe", "symbols": ["NSE:NIFTY50-INDEX", ...]}
    - {"action": "unsubscribe", "symbols": [...]}
"""

import asyncio
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.auth import decode_access_token

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

router = APIRouter(tags=["live-data"])


class ConnectionManager:
    """Tracks active frontend WebSocket connections and broadcasts tick updates."""

    def __init__(self):
        self.active_connections: list[WebSocket] = []
        self._lock = asyncio.Lock()
        self._last_broadcast_at: Optional[float] = None
        self._broadcast_count: int = 0

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.active_connections.append(websocket)
        logger.info("Frontend WS client connected (total=%d)", len(self.active_connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            if websocket in self.active_connections:
                self.active_connections.remove(websocket)
        logger.info("Frontend WS client disconnected (remaining=%d)", len(self.active_connections))

    async def broadcast_json(self, payload: dict) -> None:
        """Send a JSON payload to every connected client, dropping dead sockets."""
        if not self.active_connections:
            return
        message = json.dumps(payload, default=str)
        async with self._lock:
            connections = list(self.active_connections)
        stale: list[WebSocket] = []
        for connection in connections:
            try:
                await connection.send_text(message)
            except Exception as send_error:
                logger.debug("WS send failed, dropping client: %s", send_error)
                stale.append(connection)
        if stale:
            async with self._lock:
                for connection in stale:
                    if connection in self.active_connections:
                        self.active_connections.remove(connection)
        self._last_broadcast_at = asyncio.get_running_loop().time()
        self._broadcast_count += 1

    def connection_count(self) -> int:
        return len(self.active_connections)


connection_manager = ConnectionManager()


async def broadcast_tick(tick: dict) -> None:
    """Broadcast a single Fyers tick dict to all connected frontend clients."""
    try:
        symbol = tick.get("symbol")
        if not symbol:
            return
        ltp = tick.get("ltp")
        if ltp is None:
            return
        ohlc = tick.get("ohlc") if isinstance(tick.get("ohlc"), dict) else {}
        ts = tick.get("timestamp")
        updated_at = ts.isoformat() if isinstance(ts, datetime) else (
            str(ts) if ts else datetime.now(IST).isoformat()
        )
        tick_payload = {
            "lp": ltp,
            "ch": tick.get("change", 0.0),
            "chp": tick.get("change_percent", 0.0),
            "ltp": ltp,
            "change": tick.get("change", 0.0),
            "change_percent": tick.get("change_percent", 0.0),
            "open": ohlc.get("open", 0.0),
            "high": ohlc.get("high", 0.0),
            "low": ohlc.get("low", 0.0),
            "close": ohlc.get("close", 0.0),
            "volume": tick.get("volume", 0),
            "bid": tick.get("bid", 0.0),
            "ask": tick.get("ask", 0.0),
            "source": "fyers_ws",
            "updated_at": updated_at,
        }
        await connection_manager.broadcast_json(
            {
                "type": "TICK_UPDATE",
                "data": {symbol: tick_payload},
            }
        )
    except Exception as error:
        logger.debug("broadcast_tick error (non-fatal): %s", error)


def _extract_ws_token(websocket: WebSocket) -> Optional[str]:
    """Extract access_token from Authorization header or query param."""
    auth_header = websocket.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    token = websocket.query_params.get("token")
    if token:
        return token.strip()
    return None


@router.websocket("/ws/live-data")
async def live_data_websocket(websocket: WebSocket) -> None:
    """
    FastAPI WebSocket endpoint for streaming live market ticks to frontend.

    Authentication:
        Pass JWT access_token via:
        - Authorization: Bearer <token> header, OR
        - ?token=<token> query parameter (needed because browsers cannot set
          custom headers on WebSocket handshake).

    After connecting, the client receives TICK_UPDATE messages automatically
    whenever the Fyers WebSocket receives a tick.
    """
    token = _extract_ws_token(websocket)
    if not token:
        await websocket.close(code=4401, reason="Missing access token")
        return

    payload = decode_access_token(token)
    if not payload or not payload.get("sub"):
        await websocket.close(code=4401, reason="Invalid or expired token")
        return

    await connection_manager.connect(websocket)
    try:
        # Send initial snapshot of cached ticks from Redis if available
        try:
            from app.services.redis_ws import redis_tick_store

            if redis_tick_store.is_connected():
                all_ticks = await redis_tick_store.get_all_ticks()
                if all_ticks:
                    snapshot = {}
                    for sym, cached in all_ticks.items():
                        if cached and cached.get("ltp") is not None:
                            ts = cached.get("timestamp") or cached.get("updated_at")
                            ohlc = cached.get("ohlc") if isinstance(cached.get("ohlc"), dict) else {}
                            snapshot[sym] = {
                                "lp": cached.get("ltp"),
                                "ch": cached.get("change", 0.0),
                                "chp": cached.get("change_percent", 0.0),
                                "ltp": cached.get("ltp"),
                                "change": cached.get("change", 0.0),
                                "change_percent": cached.get("change_percent", 0.0),
                                "open": ohlc.get("open", 0.0),
                                "high": ohlc.get("high", 0.0),
                                "low": ohlc.get("low", 0.0),
                                "close": ohlc.get("close", 0.0),
                                "volume": cached.get("volume", 0),
                                "bid": cached.get("bid", 0.0),
                                "ask": cached.get("ask", 0.0),
                                "source": "redis_snapshot",
                                "updated_at": str(ts) if ts else None,
                            }
                    if snapshot:
                        await websocket.send_text(
                            json.dumps(
                                {"type": "SNAPSHOT", "data": snapshot},
                                default=str,
                            )
                        )
        except Exception as snap_error:
            logger.debug("WS snapshot send failed (non-fatal): %s", snap_error)

        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            msg_type = msg.get("type") or msg.get("action")
            if msg_type == "ping":
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "PONG",
                            "timestamp": datetime.now(IST).isoformat(),
                        }
                    )
                )
            elif msg_type in ("subscribe", "unsubscribe"):
                # Acknowledged; backend broadcasts all subscribed Fyers symbols.
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "SUBSCRIPTION_ACK",
                            "action": msg_type,
                            "symbols": msg.get("symbols", []),
                        }
                    )
                )
    except WebSocketDisconnect:
        await connection_manager.disconnect(websocket)
    except Exception as ws_error:
        logger.warning("WS live-data error: %s", ws_error)
        await connection_manager.disconnect(websocket)
        try:
            await websocket.close(code=1011, reason="Internal error")
        except Exception:
            pass
