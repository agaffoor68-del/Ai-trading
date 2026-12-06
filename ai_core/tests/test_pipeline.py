"""Tests for the strict 5-stage research & execution pipeline."""

from __future__ import annotations

import asyncio
import types
from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd

from app.services.brain.pipeline_engine import StrictPipeline
from app.services.brain.pipeline_support import (
    get_indicator_consensus,
    parse_sentiment,
    stage1_prompt,
    stage3_prompt,
    stage4_prompt,
    summarise_headlines,
    validate_trade_plan,
)


# --------------------------------------------------------------------- helpers
class _Resp:
    def __init__(self, text: str):
        self.choices = [types.SimpleNamespace(message=types.SimpleNamespace(content=text))]


class _Call:
    def __init__(self, text: str):
        self.success = True
        self.response = _Resp(text)
        self.error = None


class _FakeGrok:
    """Returns a stage-specific JSON reply based on the prompt text."""

    def __init__(self, sentiment=20, direction="BEARISH", plan=None):
        self.sentiment = sentiment
        self.direction = direction
        self.plan = plan or {
            "entry": 25680, "stop_loss": 25720, "target": 25590,
            "rr": 2.25, "rationale": "ATR stop",
        }

    async def chat_completion(self, messages, **kwargs):
        user = messages[1]["content"]
        if "macro sentiment" in user:
            return _Call('{"sentiment_score": %d, "reason": "dovish RBI"}' % self.sentiment)
        if "market regime" in user:
            return _Call(
                '{"regime": "Trending Down", "direction": "%s", '
                '"probability": 72, "reason": "EMA rollover"}' % self.direction
            )
        if "trade plan" in user:
            import json

            return _Call(json.dumps(self.plan))
        return _Call("{}")


def _candles(n=80):
    np.random.seed(3)
    close = 25700 + np.cumsum(np.random.randn(n) * 12)
    return pd.DataFrame({
        "ts": np.arange(n) * 900,
        "open": close - np.random.rand(n) * 5,
        "high": close + np.random.rand(n) * 8,
        "low": close - np.random.rand(n) * 8,
        "close": close,
        "volume": np.random.randint(100, 1000, n),
    })


def _snapshot():
    return types.SimpleNamespace(
        symbol="NIFTY", spot_price=25680.0,
        historical_candles=60, live_candles=1,
        data_quality={"score": 0.95}, dataframe=_candles(),
    )


def _falling_snapshot():
    """A series declining from 26000 to ~25680: live price sits below EMA 50."""
    n = 80
    close = 26000.0 - np.arange(n) * 4.0
    df = pd.DataFrame({
        "ts": np.arange(n) * 900,
        "open": close + 1.0,
        "high": close + 8.0,
        "low": close - 8.0,
        "close": close,
        "volume": np.full(n, 1000),
    })
    return types.SimpleNamespace(
        symbol="NIFTY", spot_price=25680.0,
        historical_candles=60, live_candles=1,
        data_quality={"score": 0.95}, dataframe=df,
    )


_NEWS = types.SimpleNamespace(
    recent=lambda **kw: [
        {"headline": "RBI keeps repo rate unchanged", "impact": "high"},
        {"headline": "Fed signals pause", "impact": "high"},
    ]
)


def _patches(grok, news=_NEWS, snapshot=None):
    return (
        patch("app.services.brain.pipeline_engine.get_news_service", return_value=news),
        patch("app.services.brain.pipeline_engine.get_hybrid_snapshot",
              AsyncMock(return_value=snapshot or _snapshot())),
    )


# ------------------------------------------------------------------- pure units
def test_stage1_prompt_contains_exact_score_range():
    prompt = stage1_prompt(["NIFTY"], ["RBI cuts repo rate"])
    assert "-100 (Extreme Bearish)" in prompt["user"]
    assert "+100 (Extreme Bullish)" in prompt["user"]
    assert "RBI cuts repo rate" in prompt["user"]


def test_sentiment_extreme_bearish_blocks_long():
    result = parse_sentiment({"sentiment_score": -80, "reason": "selloff"})
    assert result["valid"] and result["block_long"] is True
    assert parse_sentiment({"sentiment_score": -79})["block_long"] is False
    assert parse_sentiment({"sentiment_score": 200})["score"] == 100


def test_stage3_and_stage4_prompts():
    assert "market regime" in stage3_prompt({"summary": "x"}, "below EMA")["user"]
    p4 = stage4_prompt("NIFTY", "SHORT", 25680, 25800, 25.0, 37.5)
    assert "SHORT" in p4["user"] and "1.5:1" in p4["user"]


def test_trade_plan_geometry_validation():
    ok = validate_trade_plan(
        {"entry": 25680, "stop_loss": 25720, "target": 25590},
        "SHORT", 25680, 25.0,
    )
    assert ok["valid"] and ok["rr"] == 2.25
    bad_sl = validate_trade_plan(
        {"entry": 25680, "stop_loss": 25600, "target": 25500},
        "SHORT", 25680, 25.0,
    )
    assert not bad_sl["valid"] and "SHORT requires stop > entry > target" in bad_sl["reasons"]
    low_rr = validate_trade_plan(
        {"entry": 25680, "stop_loss": 25720, "target": 25650},
        "SHORT", 25680, 25.0,
    )
    assert not low_rr["valid"] and any("R/R" in r for r in low_rr["reasons"])


def test_consensus_groups_into_four_buckets():
    result = get_indicator_consensus(_candles())
    assert result["available"]
    assert set(result["groups"]) == {"trend", "momentum", "volatility", "volume"}
    assert result["evaluated"] > 0
    assert "nan" not in str(result["summary"]).lower()
    for group in result["groups"].values():
        assert group["bullish_pct"] + group["bearish_pct"] == 100.0


def test_consensus_rejects_empty_frame():
    assert get_indicator_consensus(pd.DataFrame())["available"] is False


def test_summarise_headlines_prioritises_macro():
    items = [
        {"headline": "Random local item", "impact": "low"},
        {"headline": "RBI policy statement", "impact": "high"},
    ]
    assert summarise_headlines(items)[0].startswith("RBI")


# ------------------------------------------------------------------ engine flow
def test_stage1_failure_stops_pipeline():
    class _NoGrok:
        async def chat_completion(self, *a, **k):
            raise RuntimeError("unavailable")

    async def go():
        p1, p2 = _patches(_NoGrok())
        with p1, p2:
            return await StrictPipeline(grok=_NoGrok()).run("NIFTY")

    result = asyncio.run(go())
    assert result.action == "NO_TRADE"
    assert result.stopped_at == "news_sentiment"
    assert len(result.stage_log) == 1
    assert result.execution is None


def test_extreme_bearish_news_blocks_long():
    grok = _FakeGrok(sentiment=-90, direction="BULLISH")

    async def go():
        p1, p2 = _patches(grok)
        with p1, p2:
            return await StrictPipeline(grok=grok).run("NIFTY")

    result = asyncio.run(go())
    assert result.action == "NO_TRADE"
    assert result.stopped_at == "indicator_consensus"
    assert "blocks_long" in result.no_trade_reason


def test_live_ema_overrides_bullish_model_direction():
    # Live price 25680 is below the 15m EMA 50 in this falling series, so the
    # model's BULLISH answer must be overridden to SHORT (the "Bullish bug").
    grok = _FakeGrok(direction="BULLISH")
    risk = types.SimpleNamespace(allowed=True, to_dict=lambda: {"allowed": True})
    exec_service = types.SimpleNamespace(
        submit=AsyncMock(return_value={"accepted": True, "status": "filled"})
    )

    async def go():
        p1, p2 = _patches(grok, snapshot=_falling_snapshot())
        with p1, p2, \
             patch("app.services.brain.pipeline_engine.get_risk_engine",
                   return_value=types.SimpleNamespace(validate_order=lambda *a, **k: risk)), \
             patch("app.services.brain.pipeline_engine.get_execution_service",
                   return_value=exec_service):
            return await StrictPipeline(grok=grok).run("NIFTY")

    result = asyncio.run(go())
    assert result.final_direction == "SHORT"
    assert result.action == "SHORT"
    assert [s.stage for s in result.stage_log] == [
        "news_sentiment", "market_data", "indicator_consensus",
        "trade_confirmation", "execution",
    ]
    assert all(s.status == "ok" for s in result.stage_log)


def test_invalid_trade_plan_stops_before_execution():
    grok = _FakeGrok(plan={
        "entry": 25680, "stop_loss": 25600, "target": 25500,
        "rr": 2.0, "rationale": "bad stop",
    })

    async def go():
        p1, p2 = _patches(grok, snapshot=_falling_snapshot())
        with p1, p2:
            return await StrictPipeline(grok=grok).run("NIFTY")

    result = asyncio.run(go())
    assert result.action == "NO_TRADE"
    assert result.stopped_at == "trade_confirmation"
    assert result.execution is None
    assert [s.stage for s in result.stage_log][-1] == "trade_confirmation"
