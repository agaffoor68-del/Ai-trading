"use client";

import { useEffect, useMemo, useRef } from "react";
import {
  ColorType,
  LineStyle,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useAISignals, useCandles } from "@/lib/hooks";
import { Loader2, AlertCircle } from "lucide-react";

// Technical Analysis Panel with real indicators from backend
// Displays: RSI, MACD, EMA, SMA, VWAP, Bollinger Bands, Support/Resistance, Volume
//
// Charting: the project standard is lightweight-charts (same library as
// CandlestickChart.tsx). It is already a dependency, so nothing to install.

const RSI_PERIOD = 14;
const IST_OFFSET_SECONDS = 19800;

type Candle = {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

type RsiPoint = {
  time: UTCTimestamp;
  value: number;
};

type Macd = {
  macd: number | null;
  signal: number | null;
  histogram: number | null;
};

type BollingerBands = {
  upper: number | null;
  lower: number | null;
  middle: number | null;
  width: number | null;
};

type Indicators = {
  ready: boolean;
  rsi: number | null;
  macd: Macd;
  ema20: number | null;
  ema50: number | null;
  sma20: number | null;
  sma50: number | null;
  vwap: number | null;
  bb: BollingerBands;
  support: number | null;
  resistance: number | null;
  volume: number | null;
};

const EMPTY_MACD: Macd = { macd: null, signal: null, histogram: null };
const EMPTY_BB: BollingerBands = { upper: null, lower: null, middle: null, width: null };

/** Accepts both object candles and [time, o, h, l, c, v] arrays. */
function normalizeCandles(raw: unknown): Candle[] {
  if (!Array.isArray(raw)) return [];

  const out: Candle[] = [];

  raw.forEach((row: unknown, index: number) => {
    if (!row || typeof row !== "object") return;

    const record = row as Record<string, any>;
    const a: Record<string, any> = Array.isArray(row)
      ? { time: row[0], open: row[1], high: row[2], low: row[3], close: row[4], volume: row[5] }
      : record;

    let t = a.time ?? a.timestamp ?? a.t ?? a.datetime;
    if (typeof t === "string") t = Date.parse(t);

    let seconds = typeof t === "number" && Number.isFinite(t) ? t : index;
    if (seconds > 1e12) seconds = Math.floor(seconds / 1000); // ms -> s

    const close = Number(a.close ?? a.c);
    if (!Number.isFinite(close)) return;

    out.push({
      time: seconds,
      open: Number(a.open ?? a.o ?? close),
      high: Number(a.high ?? a.h ?? close),
      low: Number(a.low ?? a.l ?? close),
      close,
      volume: Number(a.volume ?? a.v ?? 0),
    });
  });

  return out.sort((x, y) => x.time - y.time);
}

/**
 * Wilder-smoothed RSI series, matching the backend `indicators/momentum.rsi`
 * (rma seeded with the simple mean). The chart line and the panel number must
 * come from the same math, otherwise the line reads 47.4 while the card reads
 * 55.2 for the same candles.
 */
function wilderRsiSeries(closes: number[], period: number = RSI_PERIOD): (number | null)[] {
  const out: (number | null)[] = new Array(closes.length).fill(null);
  if (closes.length < period + 1) return out;

  const gains: number[] = new Array(closes.length).fill(0);
  const losses: number[] = new Array(closes.length).fill(0);
  for (let i = 1; i < closes.length; i++) {
    const change = closes[i] - closes[i - 1];
    if (change > 0) gains[i] = change;
    else losses[i] = -change;
  }

  // Seed with the simple mean of the first `period` deltas (1..period).
  let sumGain = 0;
  let sumLoss = 0;
  for (let i = 1; i <= period; i++) {
    sumGain += gains[i];
    sumLoss += losses[i];
  }
  let avgGain = sumGain / period;
  let avgLoss = sumLoss / period;

  const toRsi = (g: number, l: number): number => {
    if (l === 0) return g === 0 ? 50 : 100;
    return 100 - 100 / (1 + g / l);
  };

  out[period] = toRsi(avgGain, avgLoss);

  for (let i = period + 1; i < closes.length; i++) {
    avgGain = (avgGain * (period - 1) + gains[i]) / period;
    avgLoss = (avgLoss * (period - 1) + losses[i]) / period;
    out[i] = toRsi(avgGain, avgLoss);
  }

  return out;
}

function calculateRSI(candles: Candle[], period = RSI_PERIOD): number | null {
  if (candles.length < period + 1) return null;

  const series = wilderRsiSeries(candles.map((c) => c.close), period);
  for (let i = series.length - 1; i >= 0; i--) {
    const value = series[i];
    if (value !== null && Number.isFinite(value)) return value;
  }
  return null;
}

function calculateEMA(candles: Candle[], period: number): number | null {
  if (candles.length < period) return null;

  const closes = candles.map((c) => c.close);
  const multiplier = 2 / (period + 1);

  let ema = closes.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < closes.length; i++) {
    ema = (closes[i] - ema) * multiplier + ema;
  }

  return ema;
}

function calculateSMA(candles: Candle[], period: number): number | null {
  if (candles.length < period) return null;

  const closes = candles.slice(-period).map((c) => c.close);
  return closes.reduce((a, b) => a + b, 0) / period;
}

function calculateVWAP(candles: Candle[]): number | null {
  if (candles.length === 0) return null;

  let weighted = 0;
  let total = 0;

  for (const candle of candles) {
    const typical = (candle.high + candle.low + candle.close) / 3;
    const volume = Number.isFinite(candle.volume) && candle.volume > 0 ? candle.volume : 1;
    weighted += typical * volume;
    total += volume;
  }

  return total > 0 ? weighted / total : null;
}

function calculateBollingerBands(
  candles: Candle[],
  period = 20,
  numStdDev = 2
): BollingerBands {
  if (candles.length < period) return EMPTY_BB;

  const closes = candles.slice(-period).map((c) => c.close);
  const mean = closes.reduce((a, b) => a + b, 0) / period;
  const variance = closes.reduce((sum, c) => sum + (c - mean) ** 2, 0) / period;
  const stdDev = Math.sqrt(variance);

  const upper = mean + numStdDev * stdDev;
  const lower = mean - numStdDev * stdDev;

  return {
    middle: mean,
    upper,
    lower,
    width: mean !== 0 ? ((upper - lower) / mean) * 100 : null,
  };
}

function emaSeries(values: number[], period: number): number[] {
  const multiplier = 2 / (period + 1);
  const out: number[] = [];
  let ema = values[0] ?? 0;

  values.forEach((value, index) => {
    ema = index === 0 ? value : (value - ema) * multiplier + ema;
    out.push(ema);
  });

  return out;
}

function calculateMACD(candles: Candle[]): Macd {
  if (candles.length < 26) return EMPTY_MACD;

  const closes = candles.map((c) => c.close);
  const fast = emaSeries(closes, 12);
  const slow = emaSeries(closes, 26);
  const macdLine = closes.map((_, i) => fast[i] - slow[i]);
  const signalLine = emaSeries(macdLine, 9);

  const last = closes.length - 1;

  return {
    macd: macdLine[last],
    signal: signalLine[last],
    histogram: macdLine[last] - signalLine[last],
  };
}

function computeIndicators(candles: Candle[]): Indicators {
  const recent = candles.slice(-50);
  const ready = recent.length >= 20;
  const last = candles[candles.length - 1];

  return {
    ready,
    rsi: ready ? calculateRSI(recent) : null,
    macd: ready ? calculateMACD(recent) : EMPTY_MACD,
    ema20: ready ? calculateEMA(recent, 20) : null,
    ema50: calculateEMA(recent, 50),
    sma20: ready ? calculateSMA(recent, 20) : null,
    sma50: calculateSMA(recent, 50),
    vwap: ready ? calculateVWAP(recent) : null,
    bb: ready ? calculateBollingerBands(recent) : EMPTY_BB,
    support: recent.length > 0 ? Math.min(...recent.map((c) => c.low)) : null,
    resistance: recent.length > 0 ? Math.max(...recent.map((c) => c.high)) : null,
    volume: last && Number.isFinite(last.volume) ? last.volume : null,
  };
}

function buildRsiSeries(candles: Candle[]): RsiPoint[] {
  if (candles.length < RSI_PERIOD + 1) return [];

  const closes = candles.map((c) => c.close);
  const values = wilderRsiSeries(closes, RSI_PERIOD);
  const points: RsiPoint[] = [];

  for (let i = RSI_PERIOD; i < closes.length; i++) {
    const value = values[i];
    if (value === null) continue;

    points.push({
      time: (candles[i].time + IST_OFFSET_SECONDS) as UTCTimestamp,
      value,
    });
  }

  // lightweight-charts requires strictly ascending, unique times
  const seen = new Set<number>();
  return points.filter((point) => {
    const time = point.time as number;
    if (seen.has(time)) return false;
    seen.add(time);
    return true;
  });
}

/**
 * RSI line chart. Rendered only once candle data is ready, so its mount effect
 * always has a sized container to attach to.
 */
function RsiChart({ data }: { data: RsiPoint[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Line"> | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const chart = createChart(container, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "rgba(0,0,0,0)" },
        textColor: "#9CA3AF",
        fontSize: 10,
      },
      grid: {
        vertLines: { color: "rgba(255,255,255,0.04)" },
        horzLines: { color: "rgba(255,255,255,0.04)" },
      },
      rightPriceScale: {
        borderColor: "rgba(255,255,255,0.1)",
        scaleMargins: { top: 0.15, bottom: 0.15 },
      },
      timeScale: {
        borderColor: "rgba(255,255,255,0.1)",
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: { mode: 1 },
      handleScale: false,
      handleScroll: false,
    });

    const series = chart.addLineSeries({
      color: "#22d3ee",
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: true,
      crosshairMarkerVisible: true,
    });

    // Overbought / oversold reference lines
    series.createPriceLine({
      price: 70,
      color: "rgba(255,0,60,0.45)",
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: false,
      title: "",
    });
    series.createPriceLine({
      price: 30,
      color: "rgba(0,255,102,0.45)",
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: false,
      title: "",
    });

    chartRef.current = chart;
    seriesRef.current = series;

    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!seriesRef.current) return;
    seriesRef.current.setData(data);
    chartRef.current?.timeScale().fitContent();
  }, [data]);

  return <div ref={containerRef} className="h-full w-full" />;
}

export function TechnicalAnalysisPanel() {
  const { signals, isLoading, isError, error } = useAISignals(["NIFTY", "BANKNIFTY"]);
  const {
    candles,
    isLoading: candlesLoading,
    isError: candlesError,
    error: candlesErrorText,
  } = useCandles("NIFTY 50", "5m", 10);

  const normalized = useMemo(() => normalizeCandles(candles), [candles]);
  const indicators = useMemo(() => computeIndicators(normalized), [normalized]);
  const rsiSeries = useMemo(() => buildRsiSeries(normalized), [normalized]);

  // Use backend RSI from AI signals for perfect sync with AISignalCard
  const backendSignal = signals[0];
  const backendRsi = backendSignal?.rsi ?? null;
  const backendEmaTrend = backendSignal?.ema_trend ?? "NEUTRAL";

  const errorMessage = error || candlesErrorText || null;
  const hasError = Boolean(isError || candlesError);

  // Determine indicator signals using backend RSI for consistency
  const rsiSignal: "bullish" | "bearish" | "neutral" =
    backendRsi === null
      ? "neutral"
      : backendRsi > 70
        ? "bearish"
        : backendRsi < 30
          ? "bullish"
          : "neutral";

  const macdSignal: "bullish" | "bearish" | "neutral" =
    indicators.macd.macd !== null && indicators.macd.signal !== null
      ? indicators.macd.macd > indicators.macd.signal
        ? "bullish"
        : "bearish"
      : "neutral";

  return (
    <section className="glass rounded-2xl border border-glow-border overflow-hidden h-full">
      <div className="p-4 border-b border-glow-border bg-card-bg/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-neon-cyan" strokeWidth={2} />
            <span className="font-semibold text-white">Technical Analysis</span>
          </div>
          <div className="flex items-center gap-2 text-sm text-text-muted">
            <span className="px-2 py-0.5 rounded bg-card-bg text-text-secondary">
              {backendRsi !== null ? `RSI: ${backendRsi.toFixed(1)}` : "RSI--"}
            </span>
          </div>
        </div>
      </div>

      {isLoading || candlesLoading ? (
        <div className="p-8 text-center text-text-muted">
          <Loader2 className="w-8 h-8 mx-auto mb-3 text-neon-cyan animate-spin" strokeWidth={2} />
          <p className="font-medium text-white">Loading technical data...</p>
        </div>
      ) : hasError ? (
        <div className="p-8 text-center text-text-muted">
          <AlertCircle className="h-10 w-10 text-neon-red" strokeWidth={2} />
          <p className="font-medium text-white">Error loading technical data</p>
          <p className="text-sm">{errorMessage}</p>
        </div>
      ) : !indicators.ready ? (
        <div className="p-8 text-center text-text-muted">
          <p className="text-text-secondary">Insufficient data for technical analysis</p>
          <p className="text-sm">Need at least 20 candles of market data</p>
        </div>
      ) : (
        <div className="p-4">
          {/* RSI Chart */}
          <div className="h-48 rounded-xl border border-glow-border/50 mb-4 overflow-hidden">
            <RsiChart data={rsiSeries} />
          </div>

          {/* Indicator Summary */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">RSI</p>
              <p className={`font-mono font-semibold ${rsiSignal === "bullish" ? "text-neon-green" : rsiSignal === "bearish" ? "text-neon-red" : "text-neon-orange"} text-lg`}>
                {backendRsi !== null ? backendRsi.toFixed(1) : "N/A"}
                {backendRsi !== null
                  ? backendRsi > 70
                    ? " → OVERBOUGHT"
                    : backendRsi < 30
                      ? " → OVERSOLD"
                      : " → NEUTRAL"
                  : ""}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">MACD</p>
              <p className={`font-mono font-semibold ${macdSignal === "bullish" ? "text-neon-green" : macdSignal === "bearish" ? "text-neon-red" : "text-neon-orange"} text-lg`}>
                {indicators.macd.macd !== null ? "Active" : "Waiting"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">EMA Trend</p>
              <p className={`font-mono font-semibold ${backendEmaTrend === "BULLISH" ? "text-neon-green" : backendEmaTrend === "BEARISH" ? "text-neon-red" : "text-neon-orange"} text-lg`}>
                {backendEmaTrend}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">EMA 20</p>
              <p className="font-mono font-semibold text-neon-cyan text-lg">
                {indicators.ema20 !== null ? `₹${indicators.ema20.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">EMA 50</p>
              <p className="font-mono font-semibold text-neon-cyan text-lg">
                {indicators.ema50 !== null ? `₹${indicators.ema50.toFixed(2)}` : "N/A"}
              </p>
            </div>
          </div>

          {/* Bollinger Bands */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Upper</p>
              <p className="font-mono font-semibold text-neon-green text-lg">
                {indicators.bb.upper !== null ? `₹${indicators.bb.upper.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Middle</p>
              <p className="font-mono font-semibold text-neon-cyan text-lg">
                {indicators.bb.middle !== null ? `₹${indicators.bb.middle.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Lower</p>
              <p className="font-mono font-semibold text-neon-green text-lg">
                {indicators.bb.lower !== null ? `₹${indicators.bb.lower.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Width</p>
              <p className="font-mono font-semibold text-neon-orange text-lg">
                {indicators.bb.width !== null ? `${indicators.bb.width.toFixed(1)}%` : "N/A"}
              </p>
            </div>
          </div>

          {/* Support & Resistance */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">Resistance</p>
              <p className="font-mono font-semibold text-neon-red text-lg">
                {indicators.resistance !== null ? `₹${indicators.resistance.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">Support</p>
              <p className="font-mono font-semibold text-neon-green text-lg">
                {indicators.support !== null ? `₹${indicators.support.toFixed(2)}` : "N/A"}
              </p>
            </div>
          </div>

          {/* Volume */}
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Volume</p>
            <p className="font-mono font-semibold text-neon-cyan text-lg">
              {indicators.volume !== null ? indicators.volume.toLocaleString("en-IN") : "N/A"}
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
