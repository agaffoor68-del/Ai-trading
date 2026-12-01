"""Indicator consensus: turn 150+ raw indicator values into a compact briefing.

Sending every indicator value to the model is both expensive (token overflow)
and unreliable (the model starts inventing relationships between unrelated
numbers). Instead this module aggregates the registry into the five groups a
discretionary trader actually reads — Trend, Momentum, Volatility, Volume,
Support/Resistance — scores each group, and renders a short text block for the
prompt.

Design rules:

* **Volatility has no direction.** ATR and band width describe the *size* of the
  expected move, so the volatility group reports a regime (expanding/contracting,
  high/normal/low) and never votes BUY or SELL.
* **Strength gauges are not price levels.** ADX, DMI and Aroon live on a 0..100
  pane; comparing their value to price is meaningless. They are read from their
  own sub-series (``+DI`` vs ``-DI``, ``aroon_up`` vs ``aroon_down``) for
  direction, and their level becomes conviction.
* **Nothing is invented.** Values come from the indicator engine, and a group
  with no usable reading is reported as unavailable rather than scored neutral.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.core.datetime_utils import now_ist
from app.services.brain.indicator_intelligence import (
    BEARISH,
    BULLISH,
    NEUTRAL,
    IndicatorSignal,
    classify,
)
from app.services.indicators import REGISTRY, get_engine

__all__ = [
    "CATEGORY_GROUPS",
    "CategoryConsensus",
    "build_indicator_context",
    "build_indicator_context_for",
    "consensus_prompt_block",
    "grade_indicators",
    "summarise_graded",
]

# The groups the briefing reports, mapped to the registry's ``category`` field.
# ``levels`` is the registry's name for support/resistance.
CATEGORY_GROUPS: Dict[str, Dict[str, Any]] = {
    "trend": {
        "label": "TREND",
        "categories": ("trend",),
        "question": "Is price being carried up, down, or chopping sideways?",
    },
    "momentum": {
        "label": "MOMENTUM",
        "categories": ("momentum",),
        "question": "Is the move accelerating, exhausting, or diverging?",
    },
    "volatility": {
        "label": "VOLATILITY",
        "categories": ("volatility",),
        "question": "How large is the expected move, and is it expanding?",
    },
    "volume": {
        "label": "VOLUME",
        "categories": ("volume",),
        "question": "Is participation confirming the price move?",
    },
    "levels": {
        "label": "SUPPORT/RESISTANCE",
        "categories": ("levels",),
        "question": "Where is price likely to react?",
    },
    "other": {
        "label": "STRUCTURE/STATISTICS/OPTIONS",
        "categories": ("structure", "statistics", "options"),
        "question": "Do market structure, statistics and derivatives agree?",
    },
}

# Groups that never carry a BUY/SELL vote.
NON_DIRECTIONAL_GROUPS = frozenset({"volatility"})

# Trend-category indicators whose scalar value is NOT a price level.
# ``classify`` falls back to comparing value with close for these, which is
# meaningless (e.g. supertrend's scalar is a -1/+1 direction flag), so their
# reading is derived from the indicator's own sub-series instead.
STRENGTH_GAUGES = frozenset(
    {"adx", "dmi", "aroon", "aroon_oscillator", "choppiness", "supertrend", "vortex"}
)

# Indicators worth naming even when they are not the strongest contributor,
# because a trader looks for them by name.
MARQUEE = (
    "rsi", "ema", "sma", "macd", "adx", "supertrend", "stochastic", "cci",
    "williams_r", "mfi", "atr", "atr_percent", "bollinger", "bollinger_bandwidth",
    "keltner", "obv", "vwap", "relative_volume", "pivot_points",
)

# A group is only called directional when the net score clears this band;
# everything inside it is genuinely mixed and must be reported as such.
_BIAS_BAND = 0.15

_MAX_NOTE_INDICATORS = 5
_VOL_WINDOW = 60


@dataclass
class CategoryConsensus:
    """Directional summary of one indicator group."""

    key: str
    label: str
    question: str
    score: float = 0.0          # -1.0 (fully bearish) .. +1.0 (fully bullish)
    bias: str = "neutral"       # bullish | bearish | neutral | n/a
    strength: float = 0.0       # mean conviction of contributing indicators
    bullish: int = 0
    bearish: int = 0
    neutral: int = 0
    unavailable: int = 0
    evaluated: int = 0
    leaders: List[Dict[str, Any]] = field(default_factory=list)
    conflicts: List[Dict[str, Any]] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)
    directional_group: bool = True

    @property
    def directional(self) -> int:
        return self.bullish + self.bearish

    def as_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "question": self.question,
            "score": round(self.score, 3),
            "bias": self.bias,
            "strength": round(self.strength, 3),
            "bullish": self.bullish,
            "bearish": self.bearish,
            "neutral": self.neutral,
            "unavailable": self.unavailable,
            "evaluated": self.evaluated,
            "directional_group": self.directional_group,
            "leaders": self.leaders,
            "conflicts": self.conflicts,
            "state": self.state,
        }

    def render(self) -> str:
        """One compact block for the prompt."""
        if self.evaluated == 0 or (self.directional == 0 and not self.state):
            return (
                f"{self.label}: no usable readings "
                f"({self.unavailable} unavailable) — treat as unknown, not neutral."
            )

        if not self.directional_group:
            return self._render_non_directional()

        named = ", ".join(
            f"{item['id']}={_fmt(item['value'])} ({item['direction']})"
            for item in self.leaders[:_MAX_NOTE_INDICATORS]
        )
        head = (
            f"{self.label}: {self.bias.upper()} (score {self.score:+.2f}, "
            f"{self.bullish} bullish / {self.bearish} bearish / "
            f"{self.neutral} neutral of {self.evaluated} evaluated, "
            f"conviction {self.strength:.2f})"
        )
        if named:
            head += f"\n  key: {named}"
        if self.conflicts:
            clash = ", ".join(
                f"{item['id']} ({item['direction']})" for item in self.conflicts[:3]
            )
            head += f"\n  contradicts: {clash}"
        return head

    def _render_non_directional(self) -> str:
        state = self.state or {}
        regime = (state.get("regime") or "unknown").upper()
        expanding = state.get("expanding")
        mood = "expanding" if expanding else "contracting/flat"
        bits = []
        if state.get("atr_percent") is not None:
            bits.append(
                f"ATR% {state['atr_percent']:.2f} vs median "
                f"{state.get('atr_percent_median', 0):.2f} "
                f"(p{int((state.get('atr_percent_percentile') or 0) * 100)})"
            )
        if state.get("bandwidth_pct") is not None:
            bits.append(
                f"band width {state['bandwidth_pct']:.2f}% vs median "
                f"{state.get('bandwidth_pct_median', 0):.2f}%"
            )
        head = (
            f"{self.label}: {regime} and {mood} — NON-DIRECTIONAL, "
            f"do not read this as bullish or bearish."
        )
        if bits:
            head += "\n  " + "; ".join(bits)
        band_note = ", ".join(
            f"{item['id']} ({item['direction']})"
            for item in self.leaders[:3]
        )
        if band_note:
            head += f"\n  price vs band mid-lines: {band_note}"
        return head


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number) >= 1000:
        return f"{number:,.0f}"
    if abs(number) >= 100:
        return f"{number:.1f}"
    return f"{number:.3f}".rstrip("0").rstrip(".")


def _bias_from_score(score: float) -> str:
    if score > _BIAS_BAND:
        return "bullish"
    if score < -_BIAS_BAND:
        return "bearish"
    return "neutral"


def _group_for(category: str) -> str:
    for key, spec in CATEGORY_GROUPS.items():
        if category in spec["categories"]:
            return key
    return "other"


def _series_tail(result: Optional[Dict[str, Any]], names: Sequence[str]) -> List[float]:
    """Numeric tail of the first matching series in an engine result."""
    series = (result or {}).get("series") or {}
    for name in names:
        values = series.get(name)
        if not isinstance(values, list):
            continue
        numbers = [
            float(v) for v in values
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        ]
        if numbers:
            return numbers
    return []


def _pct_rank(history: Sequence[float], value: float) -> float:
    if not history:
        return 0.0
    return sum(1 for item in history if item <= value) / len(history)


# ---------------------------------------------------------------------------
# Strength gauges
# ---------------------------------------------------------------------------
def _gauge_reading(
    indicator_id: str, result: Optional[Dict[str, Any]]
) -> Optional[Tuple[str, float, str, Optional[float]]]:
    """Direction/strength/note/display-value for a trend gauge.

    Returns ``(direction, strength, note, display_value)`` where
    ``display_value`` overrides the signal's scalar (supertrend's scalar is a
    direction flag, not a price). ``None`` means "use the generic classifier".
    """
    if indicator_id not in STRENGTH_GAUGES:
        return None

    def last(*names: str) -> Optional[float]:
        for name in names:
            tail = _series_tail(result, (name,))
            if tail:
                return tail[-1]
        return None

    if indicator_id in {"adx", "dmi"}:
        plus = last("plus_di")
        minus = last("minus_di")
        adx = last("adx")
        if plus is None or minus is None:
            return None
        gap = plus - minus
        direction = BULLISH if gap > 1 else BEARISH if gap < -1 else NEUTRAL
        level = adx if adx is not None else abs(gap)
        # ADX below 20 is a non-trend; 40+ is a strong trend.
        strength = max(0.0, min(1.0, (level - 15.0) / 25.0)) if direction != NEUTRAL else 0.0
        note = f"+DI {plus:.1f} vs -DI {minus:.1f}"
        if adx is not None:
            note += f" (ADX {adx:.1f})"
        return direction, strength, note, adx if adx is not None else abs(gap)

    if indicator_id == "aroon":
        up = last("aroon_up")
        down = last("aroon_down")
        if up is None or down is None:
            return None
        gap = up - down
        direction = BULLISH if gap > 5 else BEARISH if gap < -5 else NEUTRAL
        return direction, max(0.0, min(1.0, abs(gap) / 100.0)), f"aroon up {up:.0f} vs down {down:.0f}", gap

    if indicator_id == "aroon_oscillator":
        value = last("aroon_oscillator", "value")
        if value is None:
            return None
        # -100..+100 zero-centred: sign is the direction, magnitude the strength.
        direction = BULLISH if value > 20 else BEARISH if value < -20 else NEUTRAL
        return direction, max(0.0, min(1.0, abs(value) / 100.0)), f"aroon oscillator {value:.0f}", value

    if indicator_id == "choppiness":
        value = last("choppiness", "value")
        if value is None:
            return None
        # High choppiness means "no trend": report neutral with zero conviction
        # rather than pretending it is a directional call.
        return NEUTRAL, 0.0, f"choppiness {value:.1f} (high = no trend)", value

    if indicator_id == "supertrend":
        # ``supertrend`` is the ATR band (a price); ``direction`` is -1/+1.
        # Grading the -1 as a price level is what made a downtrend read bullish.
        direction_value = last("direction")
        band = last("supertrend")
        if direction_value is None:
            return None
        direction = BULLISH if direction_value > 0 else BEARISH
        note = "supertrend " + ("up" if direction_value > 0 else "down")
        return direction, 0.6, note, band if band is not None else direction_value

    if indicator_id == "vortex":
        plus = last("vi_plus")
        minus = last("vi_minus")
        if plus is None or minus is None:
            return None
        gap = plus - minus
        direction = BULLISH if gap > 0.02 else BEARISH if gap < -0.02 else NEUTRAL
        return direction, max(0.0, min(1.0, abs(gap) * 5)), f"VI+ {plus:.2f} vs VI- {minus:.2f}", gap

    return None


# ---------------------------------------------------------------------------
# Volatility state
# ---------------------------------------------------------------------------
def _volatility_state(computed: Dict[str, Any]) -> Dict[str, Any]:
    """Describe volatility as a regime, never as a direction."""
    state: Dict[str, Any] = {}
    sources = (
        ("atr_percent", ("atr_percent", "atr_pct")),
        ("bandwidth_pct", ("bandwidth", "bollinger_bandwidth")),
    )
    percentiles: List[float] = []
    expanding_flags: List[bool] = []

    for label, names in sources:
        series = _series_tail(computed.get("atr_percent" if label == "atr_percent" else "bollinger_bandwidth"), names)
        if len(series) < 10:
            continue
        latest = series[-1]
        history = series[-_VOL_WINDOW:-1] or series[:-1]
        ordered = sorted(history)
        median = ordered[len(ordered) // 2]
        rank = _pct_rank(history, latest)
        expanding = latest > median * 1.05
        percentiles.append(rank)
        expanding_flags.append(expanding)
        state[label] = round(latest, 4)
        state[f"{label}_median"] = round(median, 4)
        state[f"{label}_percentile"] = round(rank, 2)
        state[f"{label}_expanding"] = expanding

    if state:
        top = max(percentiles) if percentiles else 0.0
        state["regime"] = "high" if top >= 0.8 else "low" if top <= 0.2 else "normal"
        state["expanding"] = any(expanding_flags)
    return state


# ---------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------
def grade_indicators(
    candles: Sequence[Dict[str, Any]],
    timeframe: str,
    indicator_ids: Optional[Iterable[str]] = None,
    *,
    computed: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, IndicatorSignal], Dict[str, Any]]:
    """Grade every requested indicator; returns ``(signals, raw results)``.

    Pass ``computed`` when the caller already ran the engine over the same
    candles, to avoid recomputing 169 indicators. The gauge overrides still
    apply, so grading has a single implementation.
    """
    engine = get_engine()
    wanted = list(indicator_ids) if indicator_ids else list(REGISTRY)

    if computed is None:
        computed = {}
        for indicator_id in wanted:
            if indicator_id not in REGISTRY:
                continue
            try:
                computed[indicator_id] = engine.calculate(indicator_id, candles)
            except Exception:  # one broken indicator must not hide the other 168
                continue

    # Price-level rules need the live close and an ATR-scaled yardstick; without
    # them every level reads "close unavailable" and scores zero.
    context: Dict[str, Any] = {}
    if candles:
        context["close"] = candles[-1].get("close")
    atr_tail = _series_tail(computed.get("atr"), ("atr",))
    if atr_tail:
        context["atr"] = atr_tail[-1]

    graded: Dict[str, IndicatorSignal] = {}
    for indicator_id, result in computed.items():
        signal = classify(
            indicator_id=indicator_id,
            result=result,
            timeframe=timeframe,
            context=context,
        )
        reading = _gauge_reading(indicator_id, result)
        if reading is not None:
            direction, strength, note, display_value = reading
            signal = replace(
                signal,
                direction=direction,
                strength=strength,
                note=note,
                contributes=direction != NEUTRAL,
                value=display_value if display_value is not None else signal.value,
                status="ok" if (display_value is not None or signal.value is not None) else signal.status,
            )
        graded[indicator_id] = signal
    return graded, computed


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------
def _leader_payload(signal: IndicatorSignal) -> Dict[str, Any]:
    return {
        "id": signal.id,
        "name": signal.name,
        "value": None if signal.value is None else round(signal.value, 4),
        "direction": signal.direction,
        "strength": round(signal.strength, 3),
        "note": signal.note,
    }


def _summarise(
    key: str,
    signals: Sequence[IndicatorSignal],
    state: Optional[Dict[str, Any]] = None,
) -> CategoryConsensus:
    """Score one group from its graded signals."""
    spec = CATEGORY_GROUPS[key]
    consensus = CategoryConsensus(
        key=key,
        label=spec["label"],
        question=spec["question"],
        directional_group=key not in NON_DIRECTIONAL_GROUPS,
        state=state or {},
    )

    bull_weight = 0.0
    bear_weight = 0.0
    strength_total = 0.0

    for signal in signals:
        consensus.evaluated += 1
        if signal.status != "ok" or signal.value is None:
            consensus.unavailable += 1
            continue
        if signal.direction == BULLISH:
            consensus.bullish += 1
            bull_weight += max(signal.strength, 0.05)
            strength_total += signal.strength
        elif signal.direction == BEARISH:
            consensus.bearish += 1
            bear_weight += max(signal.strength, 0.05)
            strength_total += signal.strength
        else:
            consensus.neutral += 1

    usable = [s for s in signals if s.status == "ok" and s.value is not None]
    contrib = [s for s in usable if s.direction in (BULLISH, BEARISH)]
    contrib.sort(key=lambda s: s.strength, reverse=True)
    consensus.leaders = [_leader_payload(s) for s in contrib[:_MAX_NOTE_INDICATORS]]

    if not consensus.directional_group:
        # Volatility: keep the values, drop the vote entirely.
        consensus.score = 0.0
        consensus.bias = "n/a"
        consensus.strength = 0.0
        if not consensus.leaders:
            consensus.leaders = [
                _leader_payload(s) for s in usable if s.id in MARQUEE
            ][:_MAX_NOTE_INDICATORS]
        return consensus

    directional = consensus.directional
    if directional:
        total_weight = bull_weight + bear_weight
        consensus.score = (bull_weight - bear_weight) / total_weight if total_weight else 0.0
        consensus.strength = strength_total / directional
    consensus.bias = _bias_from_score(consensus.score)

    if directional and consensus.bias in (BULLISH, BEARISH):
        opposite = BEARISH if consensus.bias == "bullish" else BULLISH
        consensus.conflicts = [
            _leader_payload(s)
            for s in contrib
            if s.direction == opposite and s.strength >= 0.25
        ][:3]

    if not consensus.leaders:
        consensus.leaders = [
            _leader_payload(s) for s in usable if s.id in MARQUEE
        ][:_MAX_NOTE_INDICATORS]

    return consensus


def _overall(groups: Sequence[CategoryConsensus]) -> Dict[str, Any]:
    """Combine the directional groups into one verdict.

    Each group contributes in proportion to how many indicators actually voted,
    so a 40-reading group cannot outvote a decisive 8-reading one purely by
    being large. Volatility is excluded: it has no direction.
    """
    voting = [g for g in groups if g.directional_group and g.directional]
    if not voting:
        return {
            "score": 0.0,
            "bias": "unknown",
            "agreement": 0.0,
            "contributors": 0,
            "dominant_group": None,
            "dominant_score": 0.0,
            "conflicting_groups": [],
        }

    total_votes = sum(g.directional for g in voting)
    score = sum(g.score * g.directional for g in voting) / total_votes
    bull = sum(g.bullish for g in voting)
    bear = sum(g.bearish for g in voting)
    agreement = max(bull, bear) / max(1, bull + bear)
    bias = _bias_from_score(score)

    dominant = max(voting, key=lambda g: abs(g.score) * g.directional)
    conflicting = [
        g.label for g in voting
        if g.bias in (BULLISH, BEARISH) and bias in (BULLISH, BEARISH) and g.bias != bias
    ]

    return {
        "score": round(score, 3),
        "bias": bias,
        "agreement": round(agreement, 3),
        "contributors": total_votes,
        "dominant_group": dominant.label,
        "dominant_score": round(dominant.score, 3),
        "conflicting_groups": conflicting,
    }


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------
def build_indicator_context(
    symbol: Optional[str] = None,
    interval: str = "15m",
    *,
    candles: Optional[Sequence[Dict[str, Any]]] = None,
    snapshot: Optional[Dict[str, Any]] = None,
    indicator_ids: Optional[Iterable[str]] = None,
    graded: Optional[Dict[str, IndicatorSignal]] = None,
    computed: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Aggregate every indicator into a scored, prompt-ready consensus.

    ``candles`` or ``snapshot`` may be supplied when the caller already has
    them (the decision engine does, so no extra provider call is made). Callers
    that only hold a symbol should use ``build_indicator_context_for``.

    Pass ``graded``/``computed`` to reuse work the caller already did.

    Returns per-group scores, an overall verdict and a ``summary`` block ready
    to paste into a prompt. It never raises: a missing feed produces
    ``available: False`` with an explicit reason.
    """
    if snapshot is not None:
        symbol = symbol or snapshot.get("symbol")
        interval = interval or snapshot.get("interval") or "15m"
        candles = candles or snapshot.get("candles") or []
    symbol = symbol or "UNKNOWN"

    if not candles:
        return {
            "symbol": symbol,
            "interval": interval,
            "available": False,
            "reason": "candles required: pass candles= or snapshot=",
            "categories": {},
            "overall": {"bias": "unknown", "score": 0.0, "agreement": 0.0,
                        "contributors": 0, "dominant_group": None,
                        "dominant_score": 0.0, "conflicting_groups": []},
            "summary": (
                f"INDICATOR DATA: unavailable for {symbol} {interval} "
                "(no candles supplied)."
            ),
        }

    candles = list(candles or [])
    if graded is None:
        graded, computed = grade_indicators(
            candles, interval, indicator_ids, computed=computed
        )
    computed = computed or {}
    return summarise_graded(graded, computed, symbol, interval, len(candles))


def summarise_graded(
    graded: Dict[str, IndicatorSignal],
    computed: Dict[str, Any],
    symbol: str,
    interval: str,
    candle_count: int,
) -> Dict[str, Any]:
    """Build the consensus dict from already-graded signals."""
    buckets: Dict[str, List[IndicatorSignal]] = {key: [] for key in CATEGORY_GROUPS}
    for signal in graded.values():
        buckets[_group_for(signal.category)].append(signal)

    vol_state = _volatility_state(computed)
    consensus: Dict[str, CategoryConsensus] = {}
    for key, signals in buckets.items():
        if not signals:
            continue
        consensus[key] = _summarise(
            key, signals, state=vol_state if key == "volatility" else None
        )

    values = {
        key: round(signal.value, 4)
        for key, signal in graded.items()
        if signal.value is not None
    }

    context: Dict[str, Any] = {
        "symbol": symbol,
        "interval": interval,
        "available": bool(values),
        "generated_at": now_ist().isoformat(),
        "candles": candle_count,
        "indicators_evaluated": len(graded),
        "indicators_with_values": len(values),
        "categories": {key: item.as_dict() for key, item in consensus.items()},
        "overall": _overall(list(consensus.values())),
        "volatility_state": vol_state,
        "key_values": {key: values[key] for key in MARQUEE if key in values},
        "values": values,
        "source": "indicator_engine",
    }
    if not values:
        context["reason"] = "no indicator produced a value"
    context["summary"] = consensus_prompt_block(context)
    return context


async def build_indicator_context_for(
    symbol: str,
    interval: str = "15m",
    *,
    limit: int = 200,
    indicator_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Fetch candles for ``symbol`` over the provider, then build the consensus.

    This is the ``build_indicator_context(symbol)`` entry point for callers that
    do not already hold candles. Market data still comes from the configured
    provider — a failed feed yields ``available: False``, never a fabricated
    reading.
    """
    from app.services import indicator_service

    try:
        candles = await indicator_service.fetch_candles(symbol, interval, limit)
    except Exception as exc:  # noqa: BLE001 - report, never raise
        return _unavailable(symbol, interval, f"candle retrieval failed: {exc}")

    if not candles:
        return _unavailable(symbol, interval, "provider returned no candles")

    return build_indicator_context(
        symbol=symbol,
        interval=interval,
        candles=candles,
        indicator_ids=indicator_ids,
    )


def _unavailable(symbol: str, interval: str, reason: str) -> Dict[str, Any]:
    return {
        "symbol": symbol,
        "interval": interval,
        "available": False,
        "reason": reason,
        "categories": {},
        "overall": {"bias": "unknown", "score": 0.0, "agreement": 0.0,
                    "contributors": 0, "dominant_group": None,
                    "dominant_score": 0.0, "conflicting_groups": []},
        "summary": f"INDICATOR DATA: unavailable for {symbol} {interval} ({reason}).",
    }


def consensus_prompt_block(context: Dict[str, Any]) -> str:
    """Render the INDICATOR DATA section used in the model prompt."""
    if not context.get("available"):
        return (
            f"INDICATOR DATA: unavailable for {context.get('symbol')} "
            f"{context.get('interval')} ({context.get('reason', 'no values')})."
        )

    lines = [
        f"INDICATOR DATA for {context['symbol']} ({context['interval']}, "
        f"{context['candles']} candles, {context['indicators_with_values']} of "
        f"{context['indicators_evaluated']} indicators produced a value):",
    ]
    for key in CATEGORY_GROUPS:
        item = context["categories"].get(key)
        if not item:
            continue
        lines.append(
            CategoryConsensus(
                key=key,
                label=item["label"],
                question=item["question"],
                score=item["score"],
                bias=item["bias"],
                strength=item["strength"],
                bullish=item["bullish"],
                bearish=item["bearish"],
                neutral=item["neutral"],
                unavailable=item["unavailable"],
                evaluated=item["evaluated"],
                leaders=item["leaders"],
                conflicts=item["conflicts"],
                state=item.get("state") or {},
                directional_group=item.get("directional_group", True),
            ).render()
        )

    overall = context["overall"]
    lines.append(
        f"OVERALL CONSENSUS: {overall['bias'].upper()} "
        f"(net score {overall['score']:+.2f}, agreement {overall['agreement']:.2f} "
        f"across {overall['contributors']} directional readings)"
    )
    if overall.get("dominant_group"):
        lines.append(
            f"STRONGEST GROUP: {overall['dominant_group']} "
            f"({overall['dominant_score']:+.2f})"
        )
    if overall.get("conflicting_groups"):
        lines.append(
            "GROUPS DISAGREEING WITH THE OVERALL BIAS: "
            + ", ".join(overall["conflicting_groups"])
        )
    return "\n".join(lines)
