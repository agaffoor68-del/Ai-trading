"use client";

import { motion } from "framer-motion";
import { Activity, TrendingUp, Wifi, WifiOff, RefreshCw, AlertCircle } from "lucide-react";
import { useMarketQuotes } from "@/lib/hooks";

const DEFAULT_SYMBOLS = ["NSE:NIFTY50-INDEX", "NSE:NIFTYBANK-INDEX", "NSE:FINNIFTY-INDEX", "NSE:MIDCPNIFTY-INDEX"];

// Friendly names for the indices we show by default.
const DISPLAY_NAMES: Record<string, string> = {
  "NSE:NIFTY50-INDEX": "NIFTY 50",
  "NSE:NIFTYBANK-INDEX": "BANKNIFTY",
  "NSE:FINNIFTY-INDEX": "FINNIFTY",
  "NSE:MIDCPNIFTY-INDEX": "MIDCPNIFTY",
};

function formatNumber(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function MarketWatch() {
  const { quotes, isLoading, isError, error, mutate } = useMarketQuotes(DEFAULT_SYMBOLS);

  const rows = DEFAULT_SYMBOLS.map((symbol) => {
    const quote = (quotes as Record<string, any>)?.[symbol];
    return {
      symbol,
      name: DISPLAY_NAMES[symbol] ?? symbol,
      ltp: quote?.ltp ?? null,
      change: quote?.change ?? null,
      changePercent: quote?.change_percent ?? quote?.changePercent ?? null,
      source: quote?.source ?? null,
    };
  });

  const hasData = rows.some((row) => row.ltp !== null);

  return (
    <motion.section
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="h-full flex flex-col"
    >
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Activity className="w-5 h-5 text-neon-cyan" strokeWidth={2.5} />
          <h3 className="font-semibold text-white">Market Watch</h3>
        </div>
        <button
          type="button"
          onClick={() => mutate()}
          className="p-1.5 rounded-lg hover:bg-white/10 text-neon-cyan/80 hover:text-neon-cyan transition-colors"
          aria-label="Refresh market watch"
        >
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      {isLoading && !hasData && (
        <div className="flex-1 space-y-2">
          {DEFAULT_SYMBOLS.map((symbol) => (
            <div key={symbol} className="animate-pulse flex items-center justify-between p-3 rounded-xl bg-white/5">
              <div className="h-4 w-24 bg-white/10 rounded" />
              <div className="h-4 w-20 bg-white/10 rounded" />
            </div>
          ))}
        </div>
      )}

      {isError && !hasData && (
        <div className="flex-1 flex flex-col items-center justify-center text-center gap-2 text-white/70">
          <AlertCircle className="w-8 h-8 text-neon-red/80" />
          <p className="text-sm font-medium text-white">Data unavailable</p>
          <p className="text-xs text-white/60 max-w-[240px]">
            {typeof error === "string" ? error : "Could not fetch live quotes. Check Fyers connection."}
          </p>
        </div>
      )}

      {!isLoading && !isError && !hasData && (
        <div className="flex-1 flex flex-col items-center justify-center text-center gap-2 text-white/70">
          <WifiOff className="w-8 h-8 text-white/40" />
          <p className="text-sm font-medium text-white">No symbols in watchlist</p>
          <p className="text-xs text-white/60">Default indices will appear once Fyers is connected.</p>
        </div>
      )}

      {hasData && (
        <div className="flex-1 space-y-2 overflow-y-auto">
          {rows.map((row) => {
            const positive = typeof row.change === "number" && row.change > 0;
            const negative = typeof row.change === "number" && row.change < 0;
            const color = positive ? "text-neon-green" : negative ? "text-neon-red" : "text-white/80";
            const sign = positive ? "+" : "";
            return (
              <div
                key={row.symbol}
                className="flex items-center justify-between p-3 rounded-xl bg-white/5 hover:bg-white/10 transition-colors"
              >
                <div className="flex flex-col">
                  <span className="text-sm font-semibold text-white">{row.name}</span>
                  <span className="text-[10px] text-white/50">{row.symbol}</span>
                </div>
                <div className="flex flex-col items-end">
                  <span className="font-mono font-bold text-white">{formatNumber(row.ltp, 2)}</span>
                  <span className={`text-xs font-mono ${color}`}>
                    {sign}{formatNumber(row.change, 2)} ({sign}{formatNumber(row.changePercent, 2)}%)
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </motion.section>
  );
}
