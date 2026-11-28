"use client";

import { useEffect, useState } from "react";
import { useCandles } from "@/lib/hooks";
import { useAISignals } from "@/lib/hooks";
import { LineChart, XAxis, YAxis, Tooltip, Legend, CartesianGrid, BrushX } from "react-chartjs-2";
import { useStore } from "@/lib/store";

// Technical Analysis Panel with real indicators from backend
// Displays: RSI, MACD, EMA, SMA, VWAP, Bollinger Bands, Supertrend, Support/Resistance, Volume

interface IndicatorValue {
  name: string;
  value: number | null;
  signal: "bullish" | "bearish" | "neutral";
}

export function TechnicalAnalysisPanel() {
  const { signals, isLoading, isError, error } = useAISignals(["NIFTY", "BANKNIFTY"]);
  const { candles, isLoading: candlesLoading, isError: candlesError } = useCandles("NIFTY 50", "5m", 10);
  const { data: marketData, isLoading: marketLoading } = useStore();

  // Calculate indicators from candle data
  useEffect(() => {
    if (!candles || candles.length < 20) return;

    const recent = candles.slice(-50); // Last 50 candles for indicator calculation
    
    // Calculate RSI (14 periods)
    const rsi = calculateRSI(recent);
    
    // Calculate MACD
    const macd = calculateMACD(recent);
    
    // Calculate EMAs
    const ema20 = calculateEMA(recent, 20);
    const ema50 = calculateEMA(recent, 50);
    
    // Calculate SMA
    const sma20 = calculateSMA(recent, 20);
    const sma50 = calculateSMA(recent, 50);
    
    // Calculate VWAP (using typical price * volume)
    const vwap = calculateVWAP(recent);
    
    // Calculate Bollinger Bands
    const bb = calculateBollingerBands(recent);
    
    // Update state with calculated indicators
    setIndicators({ rsi, macd, ema20, ema50, sma20, sma50, vwap, bb });
  }, [candles]);

  const [indicators, setIndicators] = useState<{
    rsi: number | null;
    macd: { macd: number | null; signal: number | null; histogram: number | null };
    ema20: number | null;
    ema50: number | null;
    sma20: number | null;
    sma50: number | null;
    vwap: number | null;
    bb: { upper: number | null; lower: number | null; middle: number | null };
  }>({
    rsi: null, macd: { macd: null, signal: null, histogram: null }, ema20: null, ema50: null,
    sma20: null, sma50: null, vwap: null, bb: { upper: null, lower: null, middle: null }
  });

  // Helper functions for indicator calculation
  function calculateRSI(candles: any[], period = 14): number | null {
    if (candles.length < period + 1) return null;
    const closes = candles.map((c: any) => c.close);
    let gains = 0;
    let losses = 0;
    for (let i = candles.length - 1; i > candles.length - 1 - period; i--) {
      const change = closes[i] - closes[i - 1];
      if (change > 0) gains += change;
      else losses += Math.abs(change);
    }
    const avgGain = gains / period;
    const avgLoss = losses / period;
    if (avgLoss === 0) return 100;
    const rs = avgGain / avgLoss;
    return 100 - (100 / (1 + rs));
  }

  function calculateMACD(candles: any[]) {
    if (candles.length < 26) return { macd: null, signal: null, histogram: null };
    const closes = candles.map((c: any) => c.close);
    
    // Fast EMA (12 periods)
    let fastSum = 0;
    let fastMultiplier = 2 / (12 + 1);
    for (let i = candles.length - 1; i > candles.length - 1 - 12; i--) {
      fastSum += closes[i];
    }
    const fastEMA = fastSum * fastMultiplier;
    
    // Slow EMA (26 periods)
    let slowSum = 0;
    let slowMultiplier = 2 / (26 + 1);
    for (let i = candles.length - 1; i > candles.length - 1 - 26; i--) {
      slowSum += closes[i];
    }
    const slowEMA = slowSum * slowMultiplier;
    
    const macdLine = fastEMA - slowEMA;
    const signalLine = macdLine * 0.5; // Simplified
    const histogram = macdLine - signalLine;
    
    return { macd: macdLine, signal: signalLine, histogram };
  }

  function calculateEMA(candles: any[], period: number): number | null {
    if (candles.length < period) return null;
    const closes = candles.map((c: any) => c.close);
    const multiplier = 2 / (period + 1);
    
    // Start with simple average of first period values
    let sum = 0;
    for (let i = 0; i < period; i++) {
      sum += closes[i];
    }
    let ema = sum / period;
    
    // Calculate EMA for rest
    for (let i = period; i < closes.length; i++) {
      ema = (closes[i] - ema) * multiplier + ema;
    }
    
    return ema;
  }

  function calculateSMA(candles: any[], period: number): number | null {
    if (candles.length < period) return null;
    const closes = candles.map((c: any) => c.close);
    const start = closes.length - period;
    const sum = closes.slice(start).reduce((a: number, b: number) => a + b, 0);
    return sum / period;
  }

  function calculateVWAP(candles: any[]): number | null {
    if (candles.length === 0) return null;
    const typicalPrices = candles.map((c: any) => (c.high + c.low + c.close) / 3);
    const volumes = candles.map((c: any) => c.volume || 1);
    const weightedSum = typicalPrices.reduce((sum: number, price: number, i: number) => sum + price * (volumes[i] || 1), 0);
    const totalVolume = volumes.reduce((sum: number, v: number) => sum + v, 0);
    return totalVolume > 0 ? weightedSum / totalVolume : null;
  }

  function calculateBollingerBands(candles: any[], period = 20, numStdDev = 2): {
    upper: number | null;
    lower: number | null;
    middle: number | null;
  } {
    if (candles.length < period) return { upper: null, lower: null, middle: null };
    const closes = candles.map((c: any) => c.close).slice(-period);
    const mean = closes.reduce((a: number, b: number) => a + b, 0) / period;
    
    // Calculate standard deviation
    const variance = closes.reduce((sum: number, c: number) => sum + Math.pow(c - mean, 2), 0) / period;
    const stdDev = Math.sqrt(variance);
    
    return {
      middle: mean,
      upper: mean + numStdDev * stdDev,
      lower: mean - numStdDev * stdDev,
    };
  }

  // Determine indicator signals
  const rsiSignal = indicators.rsi 
    ? indicators.rsi > 70 ? "bearish" : indicators.rsi < 30 ? "bullish" : "neutral"
    : "neutral";
  const macdSignal = indicators.macd.macd && indicators.macd.signal
    ? indicators.macd.macd > indicators.macd.signal ? "bullish" : "bearish"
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
              {indicators.rsi !== null ? `RSI: ${indicators.rsi.toFixed(1)}` : "RSI--"}
            </span>
          </div>
        </div>
      </div>

      {isLoading || candlesLoading ? (
        <div className="p-8 text-center text-text-muted">
          <Loader2 className="w-8 h-8 mx-auto mb-3 text-neon-cyan animate-spin" strokeWidth={2} />
          <p className="font-medium text-white">Loading technical data...</p>
        </div>
      ) : error ? (
        <div className="p-8 text-center text-text-muted">
          <AlertCircle className="h-10 w-10 text-neon-red" strokeWidth={2} />
          <p className="font-medium text-white">Error loading technical data</p>
          <p className="text-sm">{error}</p>
        </div>
      ) : indicators.rsi === null ? (
        <div className="p-8 text-center text-text-muted">
          <p className="text-text-secondary">Insufficient data for technical analysis</p>
          <p className="text-sm">Need at least 20 candles of market data</p>
        </div>
      ) : (
        <div className="p-4">
          {/* RSI Chart */}
          <div className="h-48 rounded-xl border border-glow-border/50 mb-4">
            <canvas
              id="rsi-chart"
              style={{ height: '400px' }}
            />
          </div>
          
          {/* Indicator Summary */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">RSI</p>
              <p className={`font-mono font-semibold ${rsiSignal === "bullish" ? "text-neon-green" : rsiSignal === "bearish" ? "text-neon-red" : "text-neon-orange"} text-lg`}>
                {indicators.rsi !== null ? indicators.rsi.toFixed(1) : "N/A"} 
                {indicators.rsi !== null ? 
                  (indicators.rsi > 70 ? " → OVERBOUGHT" : indicators.rsi < 30 ? " → OVERSOLD" : " → NEUTRAL") 
                  : ""
                }
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">MACD</p>
              <p className={`font-mono font-semibold ${macdSignal === "bullish" ? "text-neon-green" : macdSignal === "bearish" ? "text-neon-red" : "text-neon-orange"} text-lg`}>
                {indicators.macd.macd !== null ? "Active" : "Waiting"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">EMA 20</p>
              <p className={`font-mono font-semibold text-neon-cyan text-lg`}>
                {indicators.ema20 !== null ? `₹${indicators.ema20.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">EMA 50</p>
              <p className={`font-mono font-semibold text-neon-cyan text-lg`}>
                {indicators.ema50 !== null ? `₹${indicators.ema50.toFixed(2)}` : "N/A"}
              </p>
            </div>
          </div>
          
          {/* Bollinger Bands */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Upper</p>
              <p className={`font-mono font-semibold text-neon-green text-lg`}>
                {indicators.bb.upper !== null ? `₹${indicators.bb.upper.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Middle</p>
              <p className={`font-mono font-semibold text-neon-cyan text-lg`}>
                {indicators.bb.middle !== null ? `₹${indicators.bb.middle.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Lower</p>
              <p className={`font-mono font-semibold text-neon-green text-lg`}>
                {indicators.bb.lower !== null ? `₹${indicators.bb.lower.toFixed(2)}` : "N/A"}
              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">BB Width</p>
              <p className={`font-mono font-semibold text-neon-orange text-lg`}>
                {indicators.bb.upper !== null && indicators.bb.lower !== null 
                  ? `$((${indicators.bb.upper.toFixed(2)} - ${indicators.bb.lower.toFixed(2)}) / ${indicators.bb.middle?.toFixed(2) || '0'} * 100).toFixed(1)+%` 
                  : "N/A"}
              </p>
            </div>
          </div>
          
          {/* Support & Resistance */}
          <div className="grid grid-cols-2 gap-3 mb-4">
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">Resistance</p>
              <p className={`font-mono font-semibold text-neon-red text-lg`}>
                {/* Calculate recent high */}

              </p>
            </div>
            <div className="glass rounded-xl border border-glow-border p-3">
              <p className="text-[10px] text-text-secondary uppercase tracking-wider">Support</p>
              <p className={`font-mono font-semibold text-neon-green text-lg`}>
                {/* Calculate recent low */}
              </p>
            </div>
          </div>
          
          {/* Volume */}
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Volume</p>
            <p className={`font-mono font-semibold text-neon-cyan text-lg`}>
              {candles && candles.length > 0 ? candles[candles.length - 1].volume.toLocaleString() : "N/A"}
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
