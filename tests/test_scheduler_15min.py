"""Tests for the market-aligned 15-minute scanner and its mutex."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.services.brain import jobs
from app.services.brain.jobs import (
    AI_SCANNER_INTERVAL_SECONDS,
    get_scan_lock,
    next_scan_at,
    scan_lock_status,
    seconds_until_next_scan,
)


def _ist(h, m, s=0):
    from app.core.datetime_utils import IST

    return datetime(2026, 1, 5, h, m, s, tzinfo=IST)


def test_interval_is_15_minutes():
    assert AI_SCANNER_INTERVAL_SECONDS == 900


def test_next_scan_aligns_to_15_minute_boundaries():
    assert next_scan_at(_ist(9, 7)).strftime("%H:%M") == "09:15"
    assert next_scan_at(_ist(9, 15)).strftime("%H:%M") == "09:15"
    assert next_scan_at(_ist(9, 16)).strftime("%H:%M") == "09:30"
    assert next_scan_at(_ist(9, 45)).strftime("%H:%M") == "09:45"
    assert next_scan_at(_ist(10, 0)).strftime("%H:%M") == "10:00"
    # End of the session rolls to the next boundary, not a 5-minute grid.
    assert next_scan_at(_ist(23, 50)).strftime("%H:%M") == "00:00"


def test_seconds_until_next_scan_never_exceeds_900():
    for h, m in [(9, 15), (9, 16), (9, 29), (9, 45), (13, 7)]:
        now = _ist(h, m, 30)
        remaining = seconds_until_next_scan(now)
        assert 0 <= remaining <= 900
        assert next_scan_at(now) - now == timedelta(seconds=remaining)


def test_scan_mutex_blocks_second_holder():
    async def go():
        lock = get_scan_lock()
        assert not lock.locked()
        await lock.acquire()
        assert lock.locked()
        assert scan_lock_status()["locked"] is True
        # Same loop returns the same lock instance.
        assert get_scan_lock() is lock
        lock.release()
        assert not lock.locked()
        return True

    assert asyncio.run(go()) is True


def test_status_endpoint_reports_15_minute_interval():
    from app.main import app

    client = TestClient(app)
    response = client.get("/api/v1/market/ai/scanner/status")
    assert response.status_code == 200
    data = response.json()
    assert data["scan_interval_seconds"] == 900
    assert 0 <= data["time_to_next_seconds"] <= 900
    assert "lock" in data and "skipped_cycles" in data["lock"]
