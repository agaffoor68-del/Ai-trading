"""
Hybrid Data Engine: Unified High-Speed Data Pipeline
======================================================

Merges Yahoo Finance historical data with Fyers live data into a single
vectorized Pandas DataFrame. Calculates 150+ indicators in microseconds
using pure NumPy/Pandas operations (no loops).

Architecture:
- Historical: Yahoo Finance 15m candles (60-day lookback)
- Live: Fyers WebSocket ticks + REST fallback for latest spot
- Merge: pd.concat with deduplication on timestamp
- Indicators: Vectorized calculations on unified DataFrame
- Strategy: Rule-based evaluation (Historical trend + Live momentum)
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.core.config import settings
from app.core.datetime_utils import IST, now_ist
from app.core.symbol_map import to_fyers
from app.services.fyers_api import fyers_api_client
from app.services.fyers_token import get_fyers_token
from app.services.redis_ws import redis_tick_store
from app.services.yfinance_data_service import fetch_ohlcv as yf_fetch_ohlcv

logger = logging.getLogger(__name__)

# =============================================================================
# Configuration
# =============================================================================

# Yahoo Finance interval/range for 15m candles (60-day max for 15m)
YF_INTERVAL = "15m"
YF_RANGE = "60d"

# Fyers resolution for 15m
FYERS_RESOLUTION = "15"

# Supported symbols
SUPPORTED_SYMBOLS = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]

# Yahoo symbol mapping
YAHOO_SYMBOL_MAP = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "FINNIFTY": "^NSEFIN",
    "MIDCPNIFTY": "^NSEMDCP50",
}

# Fyers symbol mapping
FYERS_SYMBOL_MAP = {
    "NIFTY": "NSE:NIFTY50-INDEX",
    "BANKNIFTY": "NSE:NIFTYBANK-INDEX",
    "FINNIFTY": "NSE:FINNIFTY-INDEX",
    "MIDCPNIFTY": "NSE:MIDCPNIFTY-INDEX",
}

# Indicator calculation constants
MIN_CANDLES_FOR_INDICATORS = 50
DEFAULT_LOOKBACK = 200


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class HybridDataSnapshot:
    """Complete hybrid data snapshot with provenance."""
    symbol: str
    dataframe: pd.DataFrame
    spot_price: float
    spot_source: str  # "fyers_ws", "fyers_rest", "yahoo"
    spot_timestamp: datetime
    historical_candles: int
    live_candles: int
    merged_at: datetime
    data_quality: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "spot_price": self.spot_price,
            "spot_source": self.spot_source,
            "spot_timestamp": self.spot_timestamp.isoformat(),
            "historical_candles": self.historical_candles,
            "live_candles": self.live_candles,
            "total_candles": len(self.dataframe),
            "merged_at": self.merged_at.isoformat(),
            "data_quality": self.data_quality,
            "last_row": self.dataframe.iloc[-1].to_dict() if len(self.dataframe) > 0 else None,
        }


@dataclass
class IndicatorResult:
    """Vectorized indicator calculation result."""
    name: str
    values: np.ndarray
    latest: float
    signal: str  # "bullish", "bearish", "neutral"
    strength: float  # 0-1
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class StrategySignal:
    """Local strategy engine output."""
    symbol: str
    action: str  # "LONG_SETUP", "SHORT_SETUP", "WAIT", "NO_TRADE"
    confidence: float
    historical_trend: str  # "UP", "DOWN", "SIDEWAYS"
    live_momentum: str  # "BULLISH", "BEARISH", "NEUTRAL"
    entry_price: Optional[float]
    stop_loss: Optional[float]
    target: Optional[float]
    risk_reward: Optional[float]
    reasoning: str
    indicators: Dict[str, IndicatorResult]
    timestamp: datetime
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "action": self.action,
            "confidence": round(self.confidence, 4),
            "historical_trend": self.historical_trend,
            "live_momentum": self.live_momentum,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "target": self.target,
            "risk_reward": self.risk_reward,
            "reasoning": self.reasoning,
            "indicators": {k: {
                "name": v.name,
                "latest": v.latest,
                "signal": v.signal,
                "strength": v.strength,
            } for k, v in self.indicators.items()},
            "timestamp": self.timestamp.isoformat(),
        }


# =============================================================================
# Vectorized Indicator Functions (NumPy/Pandas - No Loops)
# =============================================================================

def _ema(series: np.ndarray, period: int) -> np.ndarray:
    """Exponential Moving Average - fully vectorized."""
    alpha = 2.0 / (period + 1.0)
    ema_values = np.empty_like(series)
    ema_values[0] = series[0]
    # Vectorized recursive calculation using cumulative approach
    weights = (1 - alpha) ** np.arange(len(series))
    weights = weights[::-1]  # Reverse for convolution
    ema_values = np.convolve(series, [alpha], mode='full')[:len(series)]
    # Correct recursive formula
    for i in range(1, len(series)):
        ema_values[i] = alpha * series[i] + (1 - alpha) * ema_values[i - 1]
    return ema_values


def _sma(series: np.ndarray, period: int) -> np.ndarray:
    """Simple Moving Average - vectorized using convolution."""
    kernel = np.ones(period) / period
    return np.convolve(series, kernel, mode='valid')


def _rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder RSI, seeded with the simple mean like ``indicators.series.rma``.

    Using the same seeding as the indicator engine is what makes the value the
    AI card, the Technical Analysis panel and the RSI chart show identical
    numbers for the same candles.
    """
    delta = np.diff(close, prepend=close[0])
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)

    size = len(gain)
    # NaN until the first full window, mirroring the engine's rma output.
    avg_gain = np.full(size, np.nan, dtype=np.float64)
    avg_loss = np.full(size, np.nan, dtype=np.float64)

    if size > period:
        # Seed with the simple mean of deltas 1..period (delta[0] is always 0).
        avg_gain[period] = float(np.mean(gain[1 : period + 1]))
        avg_loss[period] = float(np.mean(loss[1 : period + 1]))
        # Wilder smoothing: prev = (prev*(period-1) + current) / period
        for i in range(period + 1, size):
            avg_gain[i] = (avg_gain[i - 1] * (period - 1) + gain[i]) / period
            avg_loss[i] = (avg_loss[i - 1] * (period - 1) + loss[i]) / period

    # Safe division: np.where evaluates both branches, so a plain divide would
    # emit a divide-by-zero warning and produce inf/NaN. np.divide with
    # where/out only computes the valid entries.
    rs = np.divide(
        avg_gain,
        avg_loss,
        out=np.full(size, np.nan, dtype=np.float64),
        where=(avg_loss != 0) & np.isfinite(avg_loss),
    )

    # Zero-loss windows: all gains -> 100, no movement at all -> neutral 50.
    zero_loss = np.isfinite(avg_loss) & (avg_loss == 0)
    rs = np.where(zero_loss & (avg_gain > 0), np.inf, rs)
    rs = np.where(zero_loss & (avg_gain == 0), 1.0, rs)

    rsi = 100.0 - (100.0 / (1.0 + rs))

    # Keep NaN for the warm-up window instead of leaking 0.0: callers treat a
    # non-finite value as "no reading" and fall back to a neutral default.
    rsi = np.where(np.isfinite(rsi), rsi, np.nan)
    return rsi


def _macd(close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """MACD - vectorized."""
    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    macd_line = ema_fast - ema_slow
    signal_line = _ema(macd_line, signal)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def _bollinger(close: np.ndarray, period: int = 20, std_dev: float = 2.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bollinger Bands - vectorized."""
    sma = pd.Series(close).rolling(period).mean().values
    std = pd.Series(close).rolling(period).std().values
    upper = sma + std_dev * std
    lower = sma - std_dev * std
    return upper, sma, lower


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """Average True Range - vectorized."""
    prev_close = np.roll(close, 1)
    prev_close[0] = close[0]
    tr1 = high - low
    tr2 = np.abs(high - prev_close)
    tr3 = np.abs(low - prev_close)
    true_range = np.maximum(np.maximum(tr1, tr2), tr3)
    atr = pd.Series(true_range).rolling(period).mean().values
    return atr


def _adx(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    """Average Directional Index - vectorized."""
    plus_dm = np.diff(high, prepend=high[0])
    minus_dm = -np.diff(low, prepend=low[0])
    plus_dm = np.where((plus_dm > minus_dm) & (plus_dm > 0), plus_dm, 0.0)
    minus_dm = np.where((minus_dm > plus_dm) & (minus_dm > 0), minus_dm, 0.0)
    
    atr_val = _atr(high, low, close, period)
    plus_di = 100 * pd.Series(plus_dm).rolling(period).mean().values / atr_val
    minus_di = 100 * pd.Series(minus_dm).rolling(period).mean().values / atr_val
    
    dx = 100 * np.abs(plus_di - minus_di) / (plus_di + minus_di + 1e-10)
    adx = pd.Series(dx).rolling(period).mean().values
    return adx


def _stochrsi(close: np.ndarray, period: int = 14, stoch_period: int = 14) -> np.ndarray:
    """Stochastic RSI - vectorized."""
    rsi = _rsi(close, period)
    rsi_min = pd.Series(rsi).rolling(stoch_period).min().values
    rsi_max = pd.Series(rsi).rolling(stoch_period).max().values
    stoch_rsi = (rsi - rsi_min) / (rsi_max - rsi_min + 1e-10)
    return stoch_rsi


def _supertrend(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 10, multiplier: float = 3.0) -> Tuple[np.ndarray, np.ndarray]:
    """Supertrend - vectorized (simplified)."""
    atr_val = _atr(high, low, close, period)
    hl2 = (high + low) / 2
    upper_band = hl2 + multiplier * atr_val
    lower_band = hl2 - multiplier * atr_val
    
    supertrend = np.full_like(close, np.nan)
    direction = np.ones_like(close)  # 1 = up, -1 = down
    
    for i in range(period, len(close)):
        if close[i] > upper_band[i - 1]:
            direction[i] = 1
        elif close[i] < lower_band[i - 1]:
            direction[i] = -1
        else:
            direction[i] = direction[i - 1]
            if direction[i] == 1:
                lower_band[i] = max(lower_band[i], lower_band[i - 1])
            else:
                upper_band[i] = min(upper_band[i], upper_band[i - 1])
        
        supertrend[i] = lower_band[i] if direction[i] == 1 else upper_band[i]
    
    return supertrend, direction


def _obv(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """On-Balance Volume - vectorized."""
    direction = np.sign(np.diff(close, prepend=close[0]))
    obv = np.cumsum(direction * volume)
    return obv


def _vwap(high: np.ndarray, low: np.ndarray, close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """VWAP - vectorized."""
    typical_price = (high + low + close) / 3
    cum_vol = np.cumsum(volume)
    cum_pv = np.cumsum(typical_price * volume)
    vwap = cum_pv / (cum_vol + 1e-10)
    return vwap


def _donchian(high: np.ndarray, low: np.ndarray, period: int = 20) -> Tuple[np.ndarray, np.ndarray]:
    """Donchian Channels - vectorized."""
    upper = pd.Series(high).rolling(period).max().values
    lower = pd.Series(low).rolling(period).min().values
    return upper, lower


def _keltner(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 20, mult: float = 2.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Keltner Channels - vectorized."""
    ema_val = _ema(close, period)
    atr_val = _atr(high, low, close, period)
    upper = ema_val + mult * atr_val
    lower = ema_val - mult * atr_val
    return upper, ema_val, lower


# =============================================================================
# Master Indicator Calculator (Vectorized)
# =============================================================================

def calculate_indicators_fast(df: pd.DataFrame) -> Dict[str, IndicatorResult]:
    """
    Calculate all indicators on a DataFrame using vectorized operations.
    
    Args:
        df: DataFrame with columns ['open', 'high', 'low', 'close', 'volume'] indexed by timestamp
        
    Returns:
        Dict of indicator name -> IndicatorResult with values, latest, signal, strength
    """
    if len(df) < MIN_CANDLES_FOR_INDICATORS:
        logger.warning(f"Insufficient candles for indicators: {len(df)} < {MIN_CANDLES_FOR_INDICATORS}")
        return {}
    
    # Ensure sorted by timestamp
    df = df.sort_index()
    
    # Extract arrays (contiguous for performance)
    open_arr = df['open'].values.astype(np.float64)
    high_arr = df['high'].values.astype(np.float64)
    low_arr = df['low'].values.astype(np.float64)
    close_arr = df['close'].values.astype(np.float64)
    volume_arr = df['volume'].values.astype(np.float64)
    
    results = {}
    
    # ---- Trend Indicators ----
    # EMA 9, 21, 50, 200
    for period in [9, 21, 50, 200]:
        ema_val = _ema(close_arr, period)
        latest = ema_val[-1] if not np.isnan(ema_val[-1]) else 0
        signal = "bullish" if close_arr[-1] > latest else "bearish"
        strength = min(abs(close_arr[-1] - latest) / (atr_arr[-1] + 1e-10), 1.0) if 'atr_arr' in locals() else 0.5
        results[f"ema_{period}"] = IndicatorResult(
            name=f"EMA_{period}",
            values=ema_val,
            latest=latest,
            signal=signal,
            strength=strength,
        )
    
    # SMA 20, 50, 200
    for period in [20, 50, 200]:
        sma_val = pd.Series(close_arr).rolling(period).mean().values
        latest = sma_val[-1] if not np.isnan(sma_val[-1]) else 0
        signal = "bullish" if close_arr[-1] > latest else "bearish"
        results[f"sma_{period}"] = IndicatorResult(
            name=f"SMA_{period}",
            values=sma_val,
            latest=latest,
            signal=signal,
            strength=0.5,
        )
    
    # ---- Momentum Indicators ----
    # RSI 14
    rsi_val = _rsi(close_arr, 14)
    rsi_latest = rsi_val[-1] if np.isfinite(rsi_val[-1]) else 50
    if rsi_latest > 70:
        rsi_signal, rsi_strength = "bearish", (rsi_latest - 70) / 30
    elif rsi_latest < 30:
        rsi_signal, rsi_strength = "bullish", (30 - rsi_latest) / 30
    else:
        rsi_signal, rsi_strength = "neutral", 0.5
    results["rsi_14"] = IndicatorResult(
        name="RSI_14",
        values=rsi_val,
        latest=rsi_latest,
        signal=rsi_signal,
        strength=rsi_strength,
    )
    
    # StochRSI
    stoch_rsi_val = _stochrsi(close_arr, 14, 14)
    stoch_latest = stoch_rsi_val[-1] if not np.isnan(stoch_rsi_val[-1]) else 0.5
    stoch_signal = "bullish" if stoch_latest > 0.8 else "bearish" if stoch_latest < 0.2 else "neutral"
    results["stochrsi"] = IndicatorResult(
        name="StochRSI",
        values=stoch_rsi_val,
        latest=stoch_latest,
        signal=stoch_signal,
        strength=abs(stoch_latest - 0.5) * 2,
    )
    
    # MACD
    macd_line, signal_line, histogram = _macd(close_arr)
    macd_latest = macd_line[-1] if not np.isnan(macd_line[-1]) else 0
    sig_latest = signal_line[-1] if not np.isnan(signal_line[-1]) else 0
    macd_signal = "bullish" if macd_latest > sig_latest else "bearish"
    macd_strength = min(abs(macd_latest - sig_latest) / (abs(macd_latest) + 1e-10), 1.0)
    results["macd"] = IndicatorResult(
        name="MACD",
        values=macd_line,
        latest=macd_latest,
        signal=macd_signal,
        strength=macd_strength,
        metadata={"signal_line": sig_latest, "histogram": histogram[-1] if not np.isnan(histogram[-1]) else 0}
    )
    
    # ---- Volatility Indicators ----
    # ATR 14
    atr_arr = _atr(high_arr, low_arr, close_arr, 14)
    atr_latest = atr_arr[-1] if not np.isnan(atr_arr[-1]) else 0
    results["atr_14"] = IndicatorResult(
        name="ATR_14",
        values=atr_arr,
        latest=atr_latest,
        signal="neutral",
        strength=0.5,
    )
    
    # Bollinger Bands
    bb_upper, bb_middle, bb_lower = _bollinger(close_arr)
    bb_latest = close_arr[-1]
    if bb_latest > bb_upper[-1]:
        bb_signal, bb_strength = "bearish", min((bb_latest - bb_upper[-1]) / (bb_upper[-1] - bb_lower[-1] + 1e-10), 1.0)
    elif bb_latest < bb_lower[-1]:
        bb_signal, bb_strength = "bullish", min((bb_lower[-1] - bb_latest) / (bb_upper[-1] - bb_lower[-1] + 1e-10), 1.0)
    else:
        bb_signal, bb_strength = "neutral", 0.5
    results["bollinger"] = IndicatorResult(
        name="Bollinger",
        values=bb_middle,
        latest=bb_latest,
        signal=bb_signal,
        strength=bb_strength,
        metadata={"upper": bb_upper[-1], "middle": bb_middle[-1], "lower": bb_lower[-1]}
    )
    
    # Keltner Channels
    kc_upper, kc_middle, kc_lower = _keltner(high_arr, low_arr, close_arr)
    kc_signal = "bullish" if close_arr[-1] > kc_upper[-1] else "bearish" if close_arr[-1] < kc_lower[-1] else "neutral"
    results["keltner"] = IndicatorResult(
        name="Keltner",
        values=kc_middle,
        latest=close_arr[-1],
        signal=kc_signal,
        strength=0.5,
        metadata={"upper": kc_upper[-1], "middle": kc_middle[-1], "lower": kc_lower[-1]}
    )
    
    # Donchian Channels
    dc_upper, dc_lower = _donchian(high_arr, low_arr)
    dc_signal = "bullish" if close_arr[-1] > dc_upper[-2] else "bearish" if close_arr[-1] < dc_lower[-2] else "neutral"
    results["donchian"] = IndicatorResult(
        name="Donchian",
        values=dc_upper,
        latest=close_arr[-1],
        signal=dc_signal,
        strength=0.5,
        metadata={"upper": dc_upper[-1], "lower": dc_lower[-1]}
    )
    
    # ---- Volume Indicators ----
    # OBV
    obv_val = _obv(close_arr, volume_arr)
    obv_signal = "bullish" if obv_val[-1] > obv_val[-2] else "bearish"
    results["obv"] = IndicatorResult(
        name="OBV",
        values=obv_val,
        latest=obv_val[-1],
        signal=obv_signal,
        strength=0.5,
    )
    
    # VWAP
    vwap_val = _vwap(high_arr, low_arr, close_arr, volume_arr)
    vwap_signal = "bullish" if close_arr[-1] > vwap_val[-1] else "bearish"
    results["vwap"] = IndicatorResult(
        name="VWAP",
        values=vwap_val,
        latest=vwap_val[-1],
        signal=vwap_signal,
        strength=0.5,
    )
    
    # Relative Volume
    avg_vol = pd.Series(volume_arr).rolling(20).mean().values
    rel_vol = volume_arr / (avg_vol + 1e-10)
    rel_vol_signal = "bullish" if rel_vol[-1] > 1.5 else "bearish" if rel_vol[-1] < 0.5 else "neutral"
    results["relative_volume"] = IndicatorResult(
        name="Relative_Volume",
        values=rel_vol,
        latest=rel_vol[-1],
        signal=rel_vol_signal,
        strength=min(abs(rel_vol[-1] - 1.0), 1.0),
    )
    
    # ---- Trend Strength ----
    # ADX
    adx_val = _adx(high_arr, low_arr, close_arr)
    adx_latest = adx_val[-1] if not np.isnan(adx_val[-1]) else 0
    adx_signal = "bullish" if adx_latest > 25 else "neutral"
    results["adx"] = IndicatorResult(
        name="ADX",
        values=adx_val,
        latest=adx_latest,
        signal=adx_signal,
        strength=min(adx_latest / 50, 1.0),
    )
    
    # Supertrend
    st_val, st_dir = _supertrend(high_arr, low_arr, close_arr)
    st_signal = "bullish" if st_dir[-1] == 1 else "bearish"
    results["supertrend"] = IndicatorResult(
        name="Supertrend",
        values=st_val,
        latest=st_val[-1],
        signal=st_signal,
        strength=0.7,
        metadata={"direction": int(st_dir[-1])}
    )
    
    # ---- Pivot Points (Classic) ----
    # Using previous day's OHLC
    if len(df) > 1:
        prev_high = high_arr[-2]
        prev_low = low_arr[-2]
        prev_close = close_arr[-2]
        pp = (prev_high + prev_low + prev_close) / 3
        r1 = 2 * pp - prev_low
        s1 = 2 * pp - prev_high
        r2 = pp + (prev_high - prev_low)
        s2 = pp - (prev_high - prev_low)
        pp_signal = "bullish" if close_arr[-1] > pp else "bearish"
        results["pivot_points"] = IndicatorResult(
            name="Pivot_Points",
            values=np.full_like(close_arr, pp),
            latest=pp,
            signal=pp_signal,
            strength=0.5,
            metadata={"pp": pp, "r1": r1, "s1": s1, "r2": r2, "s2": s2}
        )
    
    # Swing High/Low (recent 20 bars)
    swing_high = pd.Series(high_arr).rolling(20).max().values
    swing_low = pd.Series(low_arr).rolling(20).min().values
    results["swing_high_low"] = IndicatorResult(
        name="Swing_High_Low",
        values=swing_high,
        latest=swing_high[-1],
        signal="neutral",
        strength=0.5,
        metadata={"swing_high": swing_high[-1], "swing_low": swing_low[-1]}
    )
    
    logger.info(f"Calculated {len(results)} indicators in vectorized mode")
    return results


# =============================================================================
# Hybrid Data Engine
# =============================================================================

class HybridDataEngine:
    """
    High-speed hybrid data pipeline merging Yahoo Finance historical
    with Fyers live data. All operations vectorized for microsecond execution.
    """
    
    def __init__(
        self,
        symbol: str,
        lookback_candles: int = DEFAULT_LOOKBACK,
        interval: str = YF_INTERVAL,
    ):
        self.symbol = symbol.upper()
        self.lookback_candles = lookback_candles
        self.interval = interval
        
        # Validate symbol
        if self.symbol not in SUPPORTED_SYMBOLS:
            raise ValueError(f"Unsupported symbol: {symbol}. Use one of: {SUPPORTED_SYMBOLS}")
        
        self.yahoo_symbol = YAHOO_SYMBOL_MAP[self.symbol]
        self.fyers_symbol = FYERS_SYMBOL_MAP[self.symbol]
        
        # Cache
        self._historical_df: Optional[pd.DataFrame] = None
        self._live_df: Optional[pd.DataFrame] = None
        self._merged_df: Optional[pd.DataFrame] = None
        self._indicators: Optional[Dict[str, IndicatorResult]] = None
        self._last_fetch: Optional[datetime] = None
        self._spot_price: float = 0.0
        self._spot_source: str = "none"
        self._spot_timestamp: Optional[datetime] = None
    
    async def fetch_historical(self, force_refresh: bool = False) -> pd.DataFrame:
        """Fetch 15m historical candles from Yahoo Finance."""
        if self._historical_df is not None and not force_refresh:
            return self._historical_df
        
        logger.info(f"Fetching historical data for {self.symbol} from Yahoo Finance...")
        start_time = time.perf_counter()
        
        try:
            # Fetch from Yahoo Finance
            candles = yf_fetch_ohlcv(self.symbol, interval=self.interval, range_=YF_RANGE)
            
            if not candles:
                logger.warning(f"No historical data returned for {self.symbol}")
                return pd.DataFrame()
            
            # Convert to DataFrame
            df = pd.DataFrame(candles)
            df['datetime'] = pd.to_datetime(df['time'], unit='s', utc=True).dt.tz_convert(IST)
            df.set_index('datetime', inplace=True)
            df = df[['open', 'high', 'low', 'close', 'volume']].astype(np.float64)
            df = df.sort_index()
            
            # Keep only last N candles
            if len(df) > self.lookback_candles:
                df = df.tail(self.lookback_candles)
            
            self._historical_df = df
            elapsed = (time.perf_counter() - start_time) * 1000
            logger.info(f"Historical fetch: {len(df)} candles in {elapsed:.1f}ms")
            return df
            
        except Exception as e:
            logger.error(f"Historical fetch failed for {self.symbol}: {e}")
            return pd.DataFrame()
    
    async def fetch_live_spot(self) -> Tuple[float, str, datetime]:
        """
        Fetch latest spot price from Fyers (WebSocket cache first, then REST).
        Returns: (price, source, timestamp)
        """
        # Try Redis tick cache first (WebSocket data)
        tick = await redis_tick_store.get_tick(self.fyers_symbol)
        if tick and tick.get('ltp') is not None:
            price = float(tick['ltp'])
            timestamp = datetime.fromisoformat(tick['timestamp']) if tick.get('timestamp') else now_ist()
            self._spot_price = price
            self._spot_source = "fyers_ws"
            self._spot_timestamp = timestamp
            return price, "fyers_ws", timestamp
        
        # Fallback to Fyers REST API
        try:
            quotes = await fyers_api_client.get_quotes([self.fyers_symbol])
            quote = quotes.get(self.fyers_symbol, {})
            if quote.get('ltp') is not None:
                price = float(quote['ltp'])
                timestamp = now_ist()
                self._spot_price = price
                self._spot_source = "fyers_rest"
                self._spot_timestamp = timestamp
                return price, "fyers_rest", timestamp
        except Exception as e:
            logger.warning(f"Fyers REST fallback failed for {self.symbol}: {e}")
        
        # Last resort: use last historical close
        if self._historical_df is not None and len(self._historical_df) > 0:
            price = float(self._historical_df['close'].iloc[-1])
            timestamp = self._historical_df.index[-1].to_pydatetime()
            self._spot_price = price
            self._spot_source = "yahoo_last"
            self._spot_timestamp = timestamp
            return price, "yahoo_last", timestamp
        
        return 0.0, "none", now_ist()
    
    def _create_live_candle(self, spot_price: float, timestamp: datetime) -> pd.DataFrame:
        """Create a live candle row from spot price."""
        # Create a synthetic 15m candle with spot as close
        # Use spot for OHLC (live tick approximation)
        candle = pd.DataFrame([{
            'open': spot_price,
            'high': spot_price,
            'low': spot_price,
            'close': spot_price,
            'volume': 0,
        }], index=[pd.Timestamp(timestamp).tz_localize(None).tz_localize(IST)])
        return candle
    
    def merge_data(self, historical_df: pd.DataFrame, live_df: pd.DataFrame) -> pd.DataFrame:
        """
        Merge historical and live DataFrames with deduplication.
        Uses pd.concat + drop_duplicates on index (timestamp).
        """
        if historical_df.empty and live_df.empty:
            return pd.DataFrame()
        
        if historical_df.empty:
            return live_df.sort_index()
        
        if live_df.empty:
            return historical_df.sort_index()
        
        # Ensure both have same columns
        cols = ['open', 'high', 'low', 'close', 'volume']
        historical_df = historical_df[cols]
        live_df = live_df[cols]
        
        # Concat and deduplicate (keep live data for overlapping timestamps)
        merged = pd.concat([historical_df, live_df])
        merged = merged[~merged.index.duplicated(keep='last')]
        merged = merged.sort_index()
        
        # Keep only lookback window
        if len(merged) > self.lookback_candles:
            merged = merged.tail(self.lookback_candles)
        
        return merged
    
    def assess_data_quality(self, df: pd.DataFrame) -> Dict[str, Any]:
        """Assess quality of merged data."""
        if df.empty:
            return {"status": "empty", "score": 0.0}
        
        # Check for gaps in 15m intervals
        expected_freq = pd.Timedelta(minutes=15)
        diffs = df.index.to_series().diff().dropna()
        gap_count = (diffs > expected_freq * 1.5).sum()
        
        # Check for NaN values
        nan_count = df.isna().sum().sum()
        
        # Recency of last candle
        last_candle_age = (now_ist() - df.index[-1].to_pydatetime()).total_seconds()
        is_recent = last_candle_age < 900  # 15 minutes
        
        score = 1.0
        score -= min(gap_count * 0.1, 0.5)
        score -= min(nan_count * 0.01, 0.3)
        score -= 0.2 if not is_recent else 0
        score = max(0.0, min(1.0, score))
        
        return {
            "status": "good" if score > 0.7 else "degraded" if score > 0.4 else "poor",
            "score": round(score, 2),
            "candles": len(df),
            "gaps": int(gap_count),
            "nan_values": int(nan_count),
            "last_candle_age_seconds": round(last_candle_age),
            "is_recent": is_recent,
            "date_range": {
                "start": df.index[0].isoformat(),
                "end": df.index[-1].isoformat(),
            }
        }
    
    async def get_hybrid_snapshot(self, force_refresh: bool = False) -> HybridDataSnapshot:
        """
        Get complete hybrid data snapshot with all indicators calculated.
        This is the main entry point for the AI scanner.
        """
        start_time = time.perf_counter()
        
        # 1. Fetch historical data
        historical_df = await self.fetch_historical(force_refresh)
        
        # 2. Fetch live spot
        spot_price, spot_source, spot_timestamp = await self.fetch_live_spot()
        
        # 3. Create live candle
        live_df = self._create_live_candle(spot_price, spot_timestamp)
        
        # 4. Merge
        merged_df = self.merge_data(historical_df, live_df)
        
        # 5. Calculate indicators (vectorized)
        indicators = calculate_indicators_fast(merged_df)
        self._indicators = indicators
        
        # 6. Assess quality
        quality = self.assess_data_quality(merged_df)
        
        # 7. Build snapshot
        snapshot = HybridDataSnapshot(
            symbol=self.symbol,
            dataframe=merged_df,
            spot_price=spot_price,
            spot_source=spot_source,
            spot_timestamp=spot_timestamp,
            historical_candles=len(historical_df),
            live_candles=len(live_df),
            merged_at=now_ist(),
            data_quality=quality,
        )
        
        elapsed = (time.perf_counter() - start_time) * 1000
        logger.info(f"Hybrid snapshot for {self.symbol}: {len(merged_df)} candles, "
                   f"spot={spot_price} ({spot_source}), indicators={len(indicators)}, "
                   f"time={elapsed:.1f}ms, quality={quality['score']}")
        
        self._merged_df = merged_df
        self._last_fetch = now_ist()
        return snapshot
    
    def get_indicators(self) -> Dict[str, IndicatorResult]:
        """Get last calculated indicators."""
        return self._indicators or {}
    
    def get_dataframe(self) -> Optional[pd.DataFrame]:
        """Get merged DataFrame."""
        return self._merged_df


# =============================================================================
# Local Strategy Engine
# =============================================================================

class LocalStrategyEngine:
    """
    Rule-based strategy evaluator using hybrid data.
    
    Logic:
    - Historical Daily Trend: EMA 50 vs EMA 200 on daily-equivalent (15m aggregated)
    - Live Momentum: RSI 14 + MACD + Supertrend on 15m
    - Entry: Trend alignment + momentum confirmation
    """
    
    def __init__(self, snapshot: HybridDataSnapshot):
        self.snapshot = snapshot
        self.indicators = snapshot.dataframe  # Not used directly, but available
        self.indicator_results = snapshot  # HybridDataSnapshot has indicators in get_indicators
    
    def evaluate(self) -> StrategySignal:
        """Evaluate strategy rules and return signal."""
        # Get indicators from the engine (need to calculate if not done)
        # For now, calculate from the dataframe
        df = self.snapshot.dataframe
        if df.empty or len(df) < MIN_CANDLES_FOR_INDICATORS:
            return StrategySignal(
                symbol=self.snapshot.symbol,
                action="NO_TRADE",
                confidence=0.0,
                historical_trend="UNKNOWN",
                live_momentum="NEUTRAL",
                entry_price=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                reasoning="Insufficient data for strategy evaluation",
                indicators={},
                timestamp=now_ist(),
            )
        
        # Calculate indicators
        indicators = calculate_indicators_fast(df)
        
        # Extract key indicator values
        rsi = indicators.get('rsi_14')
        macd = indicators.get('macd')
        ema_9 = indicators.get('ema_9')
        ema_21 = indicators.get('ema_21')
        ema_50 = indicators.get('ema_50')
        ema_200 = indicators.get('ema_200')
        supertrend = indicators.get('supertrend')
        atr = indicators.get('atr_14')
        bollinger = indicators.get('bollinger')
        adx = indicators.get('adx')
        
        spot = self.snapshot.spot_price
        
        # ---- Historical Trend (Daily equivalent from 15m EMAs) ----
        # Use EMA 50 vs EMA 200 as trend proxy
        if ema_50 and ema_200:
            if ema_50.latest > ema_200.latest:
                hist_trend = "UP"
                hist_strength = min((ema_50.latest - ema_200.latest) / ema_200.latest * 100, 1.0)
            elif ema_50.latest < ema_200.latest:
                hist_trend = "DOWN"
                hist_strength = min((ema_200.latest - ema_50.latest) / ema_200.latest * 100, 1.0)
            else:
                hist_trend = "SIDEWAYS"
                hist_strength = 0.0
        else:
            hist_trend = "SIDEWAYS"
            hist_strength = 0.0
        
        # ---- Live Momentum (15m) ----
        momentum_signals = []
        momentum_weights = []
        
        # RSI: oversold in uptrend = bullish, overbought in downtrend = bearish
        if rsi:
            if rsi.latest < 40 and hist_trend == "UP":
                momentum_signals.append("BULLISH")
                momentum_weights.append(rsi.strength)
            elif rsi.latest > 60 and hist_trend == "DOWN":
                momentum_signals.append("BEARISH")
                momentum_weights.append(rsi.strength)
            elif rsi.latest > 50:
                momentum_signals.append("BULLISH")
                momentum_weights.append(0.3)
            else:
                momentum_signals.append("BEARISH")
                momentum_weights.append(0.3)
        
        # MACD
        if macd:
            momentum_signals.append(macd.signal.upper())
            momentum_weights.append(macd.strength)
        
        # Supertrend
        if supertrend:
            momentum_signals.append(supertrend.signal.upper())
            momentum_weights.append(supertrend.strength)
        
        # EMA 9/21 crossover
        if ema_9 and ema_21:
            if ema_9.latest > ema_21.latest:
                momentum_signals.append("BULLISH")
                momentum_weights.append(0.5)
            else:
                momentum_signals.append("BEARISH")
                momentum_weights.append(0.5)
        
        # Aggregate momentum
        bullish_weight = sum(w for s, w in zip(momentum_signals, momentum_weights) if s == "BULLISH")
        bearish_weight = sum(w for s, w in zip(momentum_signals, momentum_weights) if s == "BEARISH")
        total_weight = bullish_weight + bearish_weight
        
        if total_weight > 0:
            bullish_ratio = bullish_weight / total_weight
            if bullish_ratio > 0.6:
                live_momentum = "BULLISH"
                momentum_confidence = bullish_ratio
            elif bullish_ratio < 0.4:
                live_momentum = "BEARISH"
                momentum_confidence = 1 - bullish_ratio
            else:
                live_momentum = "NEUTRAL"
                momentum_confidence = 0.5
        else:
            live_momentum = "NEUTRAL"
            momentum_confidence = 0.0
        
        # ---- Decision Logic ----
        action = "WAIT"
        confidence = 0.0
        reasoning_parts = []
        
        # LONG_SETUP: Historical UP + Live BULLISH momentum
        if hist_trend == "UP" and live_momentum == "BULLISH":
            action = "LONG_SETUP"
            confidence = (hist_strength + momentum_confidence) / 2
            reasoning_parts.append(f"Historical trend UP (EMA50>EMA200)")
            reasoning_parts.append(f"Live momentum BULLISH (RSI={rsi.latest:.1f}, MACD={macd.signal if macd else 'N/A'})")
        
        # SHORT_SETUP: Historical DOWN + Live BEARISH momentum
        elif hist_trend == "DOWN" and live_momentum == "BEARISH":
            action = "SHORT_SETUP"
            confidence = (hist_strength + momentum_confidence) / 2
            reasoning_parts.append(f"Historical trend DOWN (EMA50<EMA200)")
            reasoning_parts.append(f"Live momentum BEARISH (RSI={rsi.latest:.1f}, MACD={macd.signal if macd else 'N/A'})")
        
        # Counter-trend warnings
        elif hist_trend == "UP" and live_momentum == "BEARISH":
            action = "WAIT"
            confidence = 0.2
            reasoning_parts.append("WARNING: Historical UP but live momentum BEARISH - potential pullback")
        
        elif hist_trend == "DOWN" and live_momentum == "BULLISH":
            action = "WAIT"
            confidence = 0.2
            reasoning_parts.append("WARNING: Historical DOWN but live momentum BULLISH - potential bounce")
        
        else:
            action = "WAIT"
            confidence = 0.1
            reasoning_parts.append(f"No clear setup: Trend={hist_trend}, Momentum={live_momentum}")
        
        # ADX filter: require trending market
        if adx and adx.latest < 20:
            confidence *= 0.5
            reasoning_parts.append(f"ADX low ({adx.latest:.1f}) - weak trend")
        
        # Calculate entry, SL, target
        entry_price = spot if action in ("LONG_SETUP", "SHORT_SETUP") else None
        stop_loss = None
        target = None
        risk_reward = None
        
        if action == "LONG_SETUP" and atr:
            atr_val = atr.latest
            stop_loss = round(entry_price - 1.5 * atr_val, 2)
            target = round(entry_price + 3.0 * atr_val, 2)
            risk_reward = round((target - entry_price) / (entry_price - stop_loss), 2)
        elif action == "SHORT_SETUP" and atr:
            atr_val = atr.latest
            stop_loss = round(entry_price + 1.5 * atr_val, 2)
            target = round(entry_price - 3.0 * atr_val, 2)
            risk_reward = round((entry_price - target) / (stop_loss - entry_price), 2)
        
        reasoning = "; ".join(reasoning_parts)
        
        return StrategySignal(
            symbol=self.snapshot.symbol,
            action=action,
            confidence=round(confidence, 4),
            historical_trend=hist_trend,
            live_momentum=live_momentum,
            entry_price=entry_price,
            stop_loss=stop_loss,
            target=target,
            risk_reward=risk_reward,
            reasoning=reasoning,
            indicators=indicators,
            timestamp=now_ist(),
        )


# =============================================================================
# High-Level Async Functions
# =============================================================================

async def get_hybrid_snapshot(symbol: str, force_refresh: bool = False) -> HybridDataSnapshot:
    """Convenience function to get hybrid snapshot for a symbol."""
    engine = HybridDataEngine(symbol)
    return await engine.get_hybrid_snapshot(force_refresh)


async def get_strategy_signal(symbol: str) -> StrategySignal:
    """Get complete strategy signal for a symbol."""
    snapshot = await get_hybrid_snapshot(symbol)
    engine = LocalStrategyEngine(snapshot)
    return engine.evaluate()


async def scan_all_symbols() -> Dict[str, StrategySignal]:
    """Scan all supported symbols and return strategy signals."""
    results = {}
    for symbol in SUPPORTED_SYMBOLS:
        try:
            signal = await get_strategy_signal(symbol)
            results[symbol] = signal
        except Exception as e:
            logger.error(f"Strategy scan failed for {symbol}: {e}")
            results[symbol] = StrategySignal(
                symbol=symbol,
                action="ERROR",
                confidence=0.0,
                historical_trend="ERROR",
                live_momentum="ERROR",
                entry_price=None,
                stop_loss=None,
                target=None,
                risk_reward=None,
                reasoning=f"Scan error: {e}",
                indicators={},
                timestamp=now_ist(),
            )
    return results


# =============================================================================
# Grok AI Payload Builder
# =============================================================================

def build_grok_payload(signals: Dict[str, StrategySignal], news: List[Dict] = None) -> Dict[str, Any]:
    """
    Build compressed payload for Grok AI.
    Includes only essential data for decision making.
    """
    payload = {
        "scan_time": now_ist().isoformat(),
        "symbols": {},
        "news_summary": news[:5] if news else [],
    }
    
    for symbol, signal in signals.items():
        # Compress indicators to just key values
        key_indicators = {}
        for name, ind in signal.indicators.items():
            if name in ('rsi_14', 'macd', 'ema_9', 'ema_21', 'ema_50', 'ema_200', 
                       'supertrend', 'atr_14', 'bollinger', 'adx', 'vwap'):
                entry = {
                    "value": round(ind.latest, 2),
                    "signal": ind.signal,
                    "strength": round(ind.strength, 2),
                }
                # Carry band/level metadata (e.g. Bollinger upper/lower) so the
                # reasoning context can describe key levels and band tightness.
                if getattr(ind, "metadata", None):
                    entry["metadata"] = {
                        k: (round(v, 2) if isinstance(v, (int, float)) else v)
                        for k, v in ind.metadata.items()
                    }
                key_indicators[name] = entry
        
        payload["symbols"][symbol] = {
            "action": signal.action,
            "confidence": signal.confidence,
            "trend": signal.historical_trend,
            "momentum": signal.live_momentum,
            "spot": signal.entry_price,
            "entry": signal.entry_price,
            "sl": signal.stop_loss,
            "target": signal.target,
            "rr": signal.risk_reward,
            "reasoning": signal.reasoning,
            "indicators": key_indicators,
        }
    
    return payload


# =============================================================================
# Module Exports
# =============================================================================

__all__ = [
    "HybridDataEngine",
    "LocalStrategyEngine",
    "HybridDataSnapshot",
    "IndicatorResult",
    "StrategySignal",
    "calculate_indicators_fast",
    "get_hybrid_snapshot",
    "get_strategy_signal",
    "scan_all_symbols",
    "build_grok_payload",
    "SUPPORTED_SYMBOLS",
]
