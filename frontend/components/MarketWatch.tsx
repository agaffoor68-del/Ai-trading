"use client";

import { motion } from "framer-motion";
import { TrendingUp, TrendingDown, Minus, Wifi, AlertCircle } from "lucide-react";
import { useMarketQuotes, formatFyersSymbol, SERVER_WAKING_MESSAGE } from "@/lib/hooks";

interface DisplayItem {
  symbol: string;
  name: string;
  price: number | null;
  change: number | null;
  changePercent: number | null;
  updatedAt?: string;
  priceSource: "live" | "stale" | "none";
}

const MARKET_SYMBOLS = [
  { symbol: "NIFTY 50", requestSymbol: "NSE:NIFTY50-INDEX" },
  { symbol: "BANKNIFTY", requestSymbol: "NSE:NIFTYBANK-INDEX" },
  { symbol: "HDFC BANK", requestSymbol: "NSE:HDFCBANK-EQ" },
  { symbol: "RELIANCE", requestSymbol: "NSE:RELIANCE-EQ" },
  { symbol: "TCS", requestSymbol: "NSE:TCS-EQ" },
];

export function MarketWatch() {
  const symbols = MARKET_SYMBOLS.map(({ requestSymbol }) => requestSymbol);
  const { quotes, response, isLoading, isError, error, isFyersNotConnected, isFyersConnected, isServerWakingUp: wakingUp, mutate } = useMarketQuotes(symbols);
  const displayItems: DisplayItem[] = MARKET_SYMBOLS.map(({ symbol, requestSymbol }) => {
    const quote = quotes[requestSymbol] ?? quotes[formatFyersSymbol(symbol)] ?? Object.values(quotes).find((item) => item.symbol === requestSymbol || item.symbol === symbol);
    const price = quote?.ltp;
    if (typeof price !== "number") return { symbol, name: symbol, price: null, change: null, changePercent: null, priceSource: "none" };
    const updatedAt = quote.updated_at;
    const stale = updatedAt ? Date.now() - new Date(updatedAt).getTime() > 60000 : false;
    const positive = (quote.change ?? 0) >= 0;
    const TrendIcon = price === null ? Minus : positive ? TrendingUp : TrendingDown;
    return { symbol, name: symbol, price, change: typeof quote.change === "number" ? quote.change : 0, changePercent: typeof quote.change_percent === "number" ? quote.change_percent : typeof quote.changePercent === "number" ? quote.changePercent : 0, updatedAt, priceSource: stale ? "stale" : "live" };
  });

  const hasAnyPrice = displayItems.some((item) => item.price !== null);

  return (
    <motion.section
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
      className="glass rounded-2xl border border-glow-border overflow-hidden h-full"
    >
      <div className="p-4 border-b border-glow-border bg-card-bg/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-neon-cyan" strokeWidth={2} />
            <span className="font-semibold text-white">Market Watch</span>
          </div>
          <div className="flex items-center gap-2 text-sm text-text-muted">
            {isFyersConnected ? ("LIVE") : (!hasAnyPrice && <AlertCircle className="w-4 h-4 text-neon-orange" />)}
            {isFyersNotConnected && (
              <a href="/broker-connect" className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-neon-cyan to-neon-purple px-3 py-1.5 font-bold text-true-black transition-all duration-300 shadow-glow-cyan hover:opacity-90">
                <Wifi className="h-3.5 w-3.5" strokeWidth={2} />Connect Fyers
              </a>
            )}
            {wakingUp && (
              <span className="text-[10px] px-2 py-0.5 rounded bg-neon-orange/20 text-neon-orange font-medium animate-pulse">LOADING</span>
            )}
          </div>
        </div>
      </div>
      {!hasAnyPrice && !isFyersConnected && !isFyersNotConnected && !wakingUp ? (
        <div className="p-8 text-center text-text-muted">
          <AlertCircle className="h-12 w-12 text-neon-orange mx-auto mb-4" />
          <p className="font-medium text-white">No market data available</p>
          <p className="text-sm">Connect Fyers to display live quotes</p>
        </div>
      ) : (
        <div className="flex-1 divide-y divide-glow-border/50 p-3">
          {displayItems.map((item) => {
            const positive = (item.change ?? 0) >= 0;
            const TrendIcon = item.price === null ? Minus : positive ? TrendingUp : TrendingDown;
            return (
              <div
                key={item.symbol}
                className="flex items-center justify-between rounded-xl px-3 py-3 hover:bg-card-bg/50 transition-colors"
              >
                <div className="flex items-center gap-3">
                  <p className="font-medium text-white">{item.symbol}</p>
                  <p className="text-[10px] text-text-muted">{item.name}</p>
                </div>
                <div className="text-right">
                  {item.price !== null ? (
                    <>
                      <p className="font-mono font-semibold text-white">₹{item.price.toLocaleString()}</p>
                      <p className={`flex items-center justify-end gap-1 text-xs ${positive ? "text-neon-green" : "text-neon-red"}">
                        {positive ? (
                          <TrendIcon className="h-3 w-3" />
                        ) : (
                          <TrendIcon className="h-3 w-3" />
                        )}{item.changePercent?.toFixed(2)}% <span>({positive ? "+" : ""}₹{item.change?.toFixed(2)})</span>
                      </p>}
                      : (
                        <span className="text-sm text-text-muted">No live data</span>
                      )
                    </>
                  ) : (
                    <span className="text-sm text-text-muted">No live data</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {(!hasAnyPrice || hasAnyPrice) && <div className="border-t border-glow-border p-3 text-center text-sm text-text-muted">{hasAnyPrice ? "Data last updated: " + new Date().toLocaleTimeString() : "Data unavailable. No live market quotes returned."}</div>}
    </motion.section>
  );
}
