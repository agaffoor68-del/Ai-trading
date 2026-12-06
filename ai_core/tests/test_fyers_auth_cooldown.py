"""Tests for graceful Fyers token-expiry handling.

A single 401 must not turn into hundreds of upstream calls: after an auth
failure every Fyers REST call pauses until the cooldown expires, and a
successful reconnect clears it immediately.  No test performs a real request.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _Response:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def json(self, content_type=None):
        return self._payload

    async def text(self):
        return str(self._payload)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params})
        return self.responses.pop(0) if self.responses else _Response(200, {})


def _client(monkeypatch, session):
    from app.services import fyers_api

    monkeypatch.setattr(fyers_api.redis_tick_store, "is_connected", lambda: False)

    async def _no_wait():
        return None

    monkeypatch.setattr(fyers_api, "_wait_for_fyers_slot", _no_wait)

    async def _get_session():
        return session

    client = fyers_api.FyersAPIClient()
    monkeypatch.setattr(client, "_get_auth_header", lambda: "CLIENT:token")
    monkeypatch.setattr(client, "_get_session", _get_session)
    asyncio.run(fyers_api.clear_auth_cooldown())
    return client, fyers_api, session


def test_history_401_stops_further_calls_until_cooldown_cleared(monkeypatch):
    client, api, session = _client(
        monkeypatch,
        _Session([_Response(401, {"code": 401, "message": "token expired"})]),
    )

    first = asyncio.run(client.get_history("NSE:NIFTY50-INDEX", "5", 1, 2))
    assert first.get("status") == 401
    assert len(session.calls) == 1

    second = asyncio.run(client.get_history("NSE:NIFTY50-INDEX", "5", 1, 2))
    assert second.get("status") == 401
    assert len(session.calls) == 1, "cooldown must prevent another upstream call"

    asyncio.run(api.clear_auth_cooldown())
    session.responses.append(_Response(200, {"s": "ok", "candles": []}))
    asyncio.run(client.get_history("NSE:NIFTY50-INDEX", "5", 1, 2))
    assert len(session.calls) == 2, "reconnect must clear the cooldown"


def test_quotes_401_marks_cooldown_and_returns_401_status(monkeypatch):
    client, api, session = _client(
        monkeypatch,
        _Session([_Response(401, {"code": 401, "message": "token expired"})]),
    )

    result = asyncio.run(client.get_quotes(["NSE:NIFTY50-INDEX"]))
    assert result.get("status") == 401
    assert len(session.calls) == 1

    asyncio.run(client.get_quotes(["NSE:NIFTYBANK-INDEX"]))
    assert len(session.calls) == 1


def test_profile_401_marks_cooldown(monkeypatch):
    client, api, session = _client(
        monkeypatch,
        _Session([_Response(401, {"code": 401, "message": "token expired"})]),
    )
    monkeypatch.setattr(api.settings, "FYERS_CLIENT_ID", "CLIENT", raising=False)

    assert asyncio.run(client.get_profile("token")) == {}
    assert asyncio.run(api.is_auth_cooldown_active()) is True

    asyncio.run(client.get_history("NSE:NIFTY50-INDEX", "5", 1, 2))
    assert len(session.calls) == 1
