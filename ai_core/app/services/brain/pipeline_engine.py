"""Strict 5-stage AI research & execution pipeline.

The stages are sequential and unskippable.  A failure or a negative result in
any stage stops the pipeline immediately with ``NO_TRADE`` — no stage is ever
speculatively executed to "fill in" a missing answer.

    Stage 1  News & macro sentiment      (Grok)    -> -100..+100, <= -80 blocks LONG
    Stage 2  Yahoo + Fyers hybrid data   (Python)  -> one merged DataFrame, clean indicators
    Stage 3  168 -> 4-group consensus    (Grok)    -> regime + direction
    Stage 4  Trade plan + SL/RR checks   (Grok+Py)-> ATR stop, >= 1.5:1 R/R
    Stage 5  Execution                   (Python)  -> paper log or verified broker order

Every stage appends to ``stage_log`` with its decision, evidence and duration.
The whole log is printed to the console (INFO) so the News / Indicator / AI
reasoning at each step is observable, and it is returned to the UI as JSON.
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import pandas as pd

from app.core.datetime_utils import now_ist
from app.services.brain.decision_engine import NO_TRADE
from app.services.brain.execution_service import get_execution_service
from app.services.brain.news_service import get_news_service
from app.services.brain.pipeline_support import (
    MIN_RR,
    get_indicator_consensus,
    parse_sentiment,
    stage1_prompt,
    stage3_prompt,
    stage4_prompt,
    summarise_headlines,
    validate_trade_plan,
)
from app.services.brain.risk_engine import get_risk_engine
from app.services.data_service import get_hybrid_snapshot
from app.services.grok_service import get_grok_service
from app.services.indicators.series import ema as ema_indicator

logger = logging.getLogger(__name__)

STAGE_NAMES = (
    "news_sentiment",
    "market_data",
    "indicator_consensus",
    "trade_confirmation",
    "execution",
)

LONG = "LONG"
SHORT = "SHORT"


@dataclass
class StageResult:
    """One pipeline stage's observable trace."""

    stage: str
    status: str  # ok | blocked | failed | skipped
    detail: Dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "status": self.status,
            "detail": self.detail,
            "duration_ms": round(self.duration_ms, 1),
        }


@dataclass
class PipelineResult:
    decision_id: str
    symbol: str
    action: str
    final_direction: str
    stage_log: List[StageResult]
    no_trade_reason: Optional[str] = None
    news: Optional[Dict[str, Any]] = None
    consensus: Optional[Dict[str, Any]] = None
    regime: Optional[Dict[str, Any]] = None
    plan: Optional[Dict[str, Any]] = None
    validation: Optional[Dict[str, Any]] = None
    risk: Optional[Dict[str, Any]] = None
    execution: Optional[Dict[str, Any]] = None
    stopped_at: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "symbol": self.symbol,
            "action": self.action,
            "final_direction": self.final_direction,
            "has_trade": self.action != NO_TRADE,
            "no_trade_reason": self.no_trade_reason,
            "stopped_at": self.stopped_at,
            "stages": [s.as_dict() for s in self.stage_log],
            "news": self.news,
            "consensus": self.consensus,
            "regime": self.regime,
            "plan": self.plan,
            "validation": self.validation,
            "risk": self.risk,
            "execution": self.execution,
            "created_at": now_ist().isoformat(),
        }


class StrictPipeline:
    """Runs the five stages in order; never short-circuits forward."""

    def __init__(self, grok: Any = None) -> None:
        self.grok = grok or get_grok_service()

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _log_stage(stage: str, status: str, detail: Dict[str, Any], started: float) -> StageResult:
        entry = StageResult(
            stage=stage,
            status=status,
            detail=detail,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
        logger.info(
            "PIPELINE [%s] %s | %s | %.1fms",
            stage.upper(), status.upper(), detail, entry.duration_ms,
        )
        return entry

    async def _ask(self, prompt: Dict[str, str]) -> Optional[Dict[str, Any]]:
        """Call Grok with a two-message prompt and parse a JSON reply."""
        try:
            result = await self.grok.chat_completion(
                messages=[
                    {"role": "system", "content": prompt["system"]},
                    {"role": "user", "content": prompt["user"]},
                ],
                temperature=0.0,
                max_tokens=512,
                max_retries=1,
            )
        except Exception as exc:
            # A provider outage is a hard stop, never an exception that escapes
            # the pipeline and leaves a half-decided trade behind.
            logger.warning("Grok call raised: %s", exc)
            return None
        if not result.success or result.response is None:
            logger.warning("Grok call failed: %s", result.error)
            return None
        try:
            content = result.response.choices[0].message.content or ""
        except (IndexError, AttributeError):
            return None
        import json
        import re

        fenced = re.search(r"```(?:json)?\s*(.+?)```", content, re.S)
        text = fenced.group(1) if fenced else content
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _live_price(snapshot: Any) -> Optional[float]:
        value = getattr(snapshot, "spot_price", None)
        try:
            price = float(value)
        except (TypeError, ValueError):
            return None
        return price if math.isfinite(price) and price > 0 else None

    @staticmethod
    def _ema50_context(df: Any, live_price: Optional[float]) -> Dict[str, Any]:
        """The authoritative direction: live price vs 15m EMA 50."""
        out: Dict[str, Any] = {
            "ema50": None, "live_price": live_price, "direction": "NEUTRAL",
            "text": "EMA 50 unavailable",
        }
        if df is None or len(df) < 50:
            return out
        try:
            closes = [float(c) for c in df["close"].tolist()]
            series = ema_indicator(closes, 50)
            ema50 = next((v for v in reversed(series) if v is not None), None)
        except Exception as exc:
            logger.debug("EMA 50 calculation failed: %s", exc)
            ema50 = None
        if ema50 is None or live_price is None:
            return out
        direction = SHORT if live_price < ema50 else LONG if live_price > ema50 else "NEUTRAL"
        out.update({
            "ema50": round(ema50, 2),
            "direction": direction,
            "text": (
                f"live {live_price:.2f} is below 15m EMA 50 {ema50:.2f} -> BEARISH"
                if direction == SHORT else
                f"live {live_price:.2f} is above 15m EMA 50 {ema50:.2f} -> BULLISH"
            ),
        })
        return out

    @staticmethod
    def _atr(df: Any) -> Optional[float]:
        """Wilder-independent ATR(14) using pandas only (numpy is not declared)."""
        if df is None or len(df) < 15 or not {"high", "low", "close"}.issubset(df.columns):
            return None
        tail = df.tail(14).astype(float)
        high, low, close = tail["high"], tail["low"], tail["close"]
        prev = close.shift(1).fillna(close.iloc[0])
        tr = pd.concat(
            [high - low, (high - prev).abs(), (low - prev).abs()], axis=1
        ).max(axis=1)
        value = tr.mean()
        return float(value) if math.isfinite(value) else None

    # ------------------------------------------------------------------ main
    async def run(
        self,
        symbol: str,
        user_id: Optional[int] = None,
        interval: str = "15m",
        mode: str = "paper",
    ) -> PipelineResult:
        """Execute the pipeline and cache the result for the AI Radar checklist."""
        global _last_pipeline_result
        result = await self._run(symbol, user_id, interval, mode)
        _last_pipeline_result = result
        return result

    async def _run(
        self,
        symbol: str,
        user_id: Optional[int] = None,
        interval: str = "15m",
        mode: str = "paper",
    ) -> PipelineResult:
        decision_id = f"pipe_{uuid.uuid4().hex[:16]}"
        trace: List[StageResult] = []
        logger.info("=" * 78)
        logger.info("PIPELINE START %s | %s | %s | mode=%s", decision_id, symbol, interval, mode)
        logger.info("=" * 78)

        def stop(reason: str, stage: str) -> PipelineResult:
            logger.info("PIPELINE STOPPED at %s: %s", stage.upper(), reason)
            return PipelineResult(
                decision_id=decision_id, symbol=symbol, action=NO_TRADE,
                final_direction="NEUTRAL", stage_log=trace,
                no_trade_reason=reason, stopped_at=stage,
            )

        # ------------------------------------------------ Stage 1: news/macro
        t = time.perf_counter()
        news_service = get_news_service()
        try:
            items = news_service.recent(
                instruments=[symbol], hours=24, limit=20, user_id=user_id
            )
        except Exception as exc:
            logger.warning("News fetch failed: %s", exc)
            items = []
        headlines = summarise_headlines(items)
        sentiment: Dict[str, Any] = {"valid": False, "score": 0, "reason": "no API call"}
        if headlines:
            reply = await self._ask(stage1_prompt([symbol], headlines))
            if reply:
                sentiment = parse_sentiment(reply)
        trace.append(self._log_stage(
            "news_sentiment", "ok" if sentiment.get("valid") else "blocked",
            {"headlines": len(headlines), "sentiment": sentiment}, t,
        ))
        if not sentiment.get("valid"):
            return stop("stage1_news_sentiment_unavailable", "news_sentiment")

        news = {
            "headlines": headlines,
            "sentiment_score": sentiment["score"],
            "label": sentiment["label"],
            "reason": sentiment["reason"],
            "block_long": sentiment["block_long"],
        }

        # --------------------------------------------- Stage 2: hybrid data
        t = time.perf_counter()
        try:
            snapshot = await get_hybrid_snapshot(symbol)
            df = snapshot.dataframe
        except Exception as exc:
            trace.append(self._log_stage("market_data", "failed", {"error": str(exc)}, t))
            return stop(f"stage2_data_fetch_failed: {exc}", "market_data")
        live_price = self._live_price(snapshot)
        quality = snapshot.data_quality or {}
        if df is None or df.empty or live_price is None:
            trace.append(self._log_stage(
                "market_data", "blocked",
                {"candles": 0 if df is None else len(df), "live_price": live_price}, t,
            ))
            return stop("stage2_no_merged_data", "market_data")
        if len(df) < 50 or quality.get("score", 1.0) < 0.4:
            trace.append(self._log_stage(
                "market_data", "blocked",
                {"candles": len(df), "quality": quality, "reason": "stale_or_short_history"}, t,
            ))
            return stop("stage2_data_quality_below_floor", "market_data")
        # The RSI/indicator maths in data_service is finite-safe; confirm the
        # merged frame itself has no NaN before any indicator runs on it.
        if bool(df[["open", "high", "low", "close"]].isna().any().any()):
            trace.append(self._log_stage(
                "market_data", "blocked", {"reason": "NaN in OHLC"}, t,
            ))
            return stop("stage2_nan_in_merged_data", "market_data")
        ema_ctx = self._ema50_context(df, live_price)
        atr = self._atr(df)
        trace.append(self._log_stage(
            "market_data", "ok",
            {
                "source": f"Yahoo historical ({snapshot.historical_candles}) + "
                          f"Fyers live ({snapshot.live_candles})",
                "candles": len(df),
                "quality": quality.get("score"),
                "live_price": live_price,
                "ema50": ema_ctx["ema50"],
                "ema_trend": ema_ctx["direction"],
                "atr": None if atr is None else round(atr, 2),
            }, t,
        ))
        market_data = {
            "candles": len(df), "live_price": live_price,
            "ema50": ema_ctx["ema50"], "ema_trend": ema_ctx["direction"],
            "atr": atr, "quality": quality,
        }

        # ------------------------------------- Stage 3: indicator consensus
        t = time.perf_counter()
        consensus = get_indicator_consensus(df)
        if not consensus.get("available"):
            trace.append(self._log_stage(
                "indicator_consensus", "blocked", {"reason": consensus.get("reason")}, t,
            ))
            return stop(f"stage3_consensus_unavailable: {consensus.get('reason')}",
                        "indicator_consensus")
        regime_reply = await self._ask(
            stage3_prompt(consensus, ema_ctx["text"])
        )
        if not regime_reply:
            trace.append(self._log_stage(
                "indicator_consensus", "blocked", {"reason": "grok_unavailable"}, t,
            ))
            return stop("stage3_regime_model_unavailable", "indicator_consensus")

        regime_direction = str(regime_reply.get("direction") or "NEUTRAL").upper()
        if regime_direction not in (LONG, SHORT, "NEUTRAL", "BULLISH", "BEARISH"):
            regime_direction = "NEUTRAL"
        model_bias = LONG if regime_direction in ("BULLISH", "LONG") else \
                     SHORT if regime_direction in ("BEARISH", "SHORT") else "NEUTRAL"
        # The live-price EMA 50 check is authoritative and cannot be overridden
        # by a model that saw historical dominance.  This is the "Bullish bug" fix.
        if ema_ctx["direction"] in (LONG, SHORT):
            if model_bias != "NEUTRAL" and model_bias != ema_ctx["direction"]:
                logger.warning(
                    "Grok direction %s overridden by live EMA 50 -> %s",
                    model_bias, ema_ctx["direction"],
                )
            final_direction = ema_ctx["direction"]
        else:
            final_direction = model_bias
        probability = regime_reply.get("probability")
        try:
            probability = float(probability)
        except (TypeError, ValueError):
            probability = 0.0
        if final_direction == "NEUTRAL" or model_bias == "NEUTRAL" or probability < 50:
            trace.append(self._log_stage(
                "indicator_consensus", "blocked",
                {"regime": regime_reply.get("regime"), "model_bias": model_bias,
                 "ema_direction": ema_ctx["direction"], "probability": probability,
                 "reason": "directions_do_not_align"}, t,
            ))
            return stop("stage3_no_unified_direction", "indicator_consensus")
        if sentiment["block_long"] and final_direction == LONG:
            trace.append(self._log_stage(
                "indicator_consensus", "blocked",
                {"reason": "macro sentiment <= -80 blocks LONG", "score": sentiment["score"]}, t,
            ))
            return stop("stage3_extreme_bearish_news_blocks_long", "indicator_consensus")

        trace.append(self._log_stage(
            "indicator_consensus", "ok",
            {
                "groups": consensus["groups"],
                "regime": regime_reply.get("regime"),
                "model_direction": model_bias,
                "live_ema_direction": ema_ctx["direction"],
                "final_direction": final_direction,
                "probability": probability,
                "reason": regime_reply.get("reason"),
            }, t,
        ))
        regime = {
            "regime": regime_reply.get("regime"),
            "probability": probability,
            "reason": regime_reply.get("reason"),
            "model_direction": model_bias,
            "final_direction": final_direction,
            "ema_50": ema_ctx["ema50"],
        }

        # --------------------------------- Stage 4: plan + Python validation
        t = time.perf_counter()
        atr_stop = round(1.5 * atr, 2) if atr and atr > 0 else round(live_price * 0.01, 2)
        plan_reply = await self._ask(stage4_prompt(
            symbol, final_direction, live_price, ema_ctx["ema50"], atr, atr_stop,
        ))
        if not plan_reply:
            trace.append(self._log_stage(
                "trade_confirmation", "failed", {"reason": "grok_unavailable"}, t,
            ))
            return stop("stage4_trade_plan_unavailable", "trade_confirmation")
        validation = validate_trade_plan(
            plan_reply, final_direction, live_price, atr, MIN_RR,
        )
        if not validation["valid"]:
            trace.append(self._log_stage(
                "trade_confirmation", "blocked",
                {"plan": plan_reply, "reasons": validation["reasons"]}, t,
            ))
            return stop("stage4_invalid_trade_geometry: " + "; ".join(validation["reasons"]),
                        "trade_confirmation")
        trace.append(self._log_stage(
            "trade_confirmation", "ok",
            {"plan": plan_reply, "validation": validation}, t,
        ))
        plan = {
            "entry": validation["entry"],
            "stop_loss": validation["stop_loss"],
            "target": validation["target"],
            "rr": validation["rr"],
            "rationale": str(plan_reply.get("rationale") or "")[:400],
        }

        # ------------------------------------------------ Stage 5: execution
        t = time.perf_counter()
        proposal = {
            "decision_id": decision_id,
            "symbol": symbol,
            "side": "BUY" if final_direction == LONG else "SELL",
            "mode": mode,
            "quantity": 1,
            "price": plan["entry"],
            "stop_loss": plan["stop_loss"],
            "target": plan["target"],
            "product_type": "INTRADAY",
            "order_type": "MARKET",
            "strategy_name": "strict_5_stage_pipeline",
            "strategy_version": "v1",
            "risk_reward": plan["rr"],
            "client_order_id": f"{decision_id}-{uuid.uuid4().hex[:8]}",
        }
        risk = get_risk_engine().validate_order(
            user_id, proposal,
            market={"quote": {"ltp": live_price}, "symbol": symbol},
        )
        if not risk.allowed:
            trace.append(self._log_stage(
                "execution", "blocked", {"risk": risk.to_dict()}, t,
            ))
            return PipelineResult(
                decision_id=decision_id, symbol=symbol, action=NO_TRADE,
                final_direction=final_direction, stage_log=trace,
                no_trade_reason="stage5_risk_engine_denied", stopped_at="execution",
                news=news, consensus=consensus, regime=regime, plan=plan,
                validation=validation, risk=risk.to_dict(),
            )
        execution = await get_execution_service().submit(
            proposal=proposal, risk_decision=risk.to_dict(),
            mode=mode, paper=(mode != "live"),
        )
        trace.append(self._log_stage(
            "execution", "ok" if execution.get("accepted") else "blocked",
            {"mode": mode, "result": execution}, t,
        ))
        logger.info(
            "PIPELINE COMPLETE %s | %s | entry=%s sl=%s target=%s RR=%s",
            decision_id, final_direction, plan["entry"], plan["stop_loss"],
            plan["target"], plan["rr"],
        )
        return PipelineResult(
            decision_id=decision_id, symbol=symbol, action=final_direction,
            final_direction=final_direction, stage_log=trace, news=news,
            consensus=consensus, regime=regime, plan=plan,
            validation=validation, risk=risk.to_dict(), execution=execution,
        )


_pipeline: Optional[StrictPipeline] = None
_last_pipeline_result: Optional[PipelineResult] = None


def get_strict_pipeline() -> StrictPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = StrictPipeline()
    return _pipeline


def get_last_pipeline_result() -> Optional[Dict[str, Any]]:
    """Most recent pipeline run, for the AI Radar stage checklist."""
    return _last_pipeline_result.as_dict() if _last_pipeline_result else None


__all__ = [
    "LONG", "SHORT", "STAGE_NAMES", "PipelineResult", "StageResult",
    "StrictPipeline", "get_last_pipeline_result", "get_strict_pipeline",
]
