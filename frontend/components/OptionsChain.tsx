"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertCircle, Loader2, RefreshCw } from "lucide-react";
import { api } from "@/lib/api-client";

interface ChainRow {
  strike_price: number;
  call_ltp: number | null;
  call_symbol: string | null;
  put_ltp: number | null;
  put_symbol: string | null;
  is_atm: boolean;
}

const SYMBOLS = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"];

export function OptionsChain() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [expiry, setExpiry] = useState("");
  const [strikeCount, setStrikeCount] = useState(10);
  const [refreshKey, setRefreshKey] = useState(0);
  const [rows, setRows] = useState<ChainRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchChain() {
      setLoading(true);
      setError(null);

      try {
        const payload = await api.getOptionChain(symbol, expiry || undefined, strikeCount);
        if (!Array.isArray(payload)) {
          throw new Error("Options chain API returned an invalid response.");
        }
        if (!cancelled) setRows(payload as ChainRow[]);
      } catch (err) {
        if (!cancelled) {
          setRows([]);
          setError(err instanceof Error ? err.message : "Failed to load options chain.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void fetchChain();
    return () => { cancelled = true; };
  }, [symbol, expiry, strikeCount, refreshKey]);

  const formattedRows = useMemo(
    () => rows.map((row) => ({ ...row, strike_price: Number(row.strike_price) })),
    [rows],
  );

  const formatLtp = (ltp: number | null) => {
    if (ltp === null || ltp === undefined) return "--";
    return `₹${ltp.toLocaleString()}`;
  };

  const formatOI = (oi: number | null) => {
    if (oi === null || oi === undefined) return "--";
    return oi.toLocaleString();
  };

  const formatChange = (val: number | null) => {
    if (val === null || val === undefined) return "0.00";
    return val.toFixed(2);
  };

  return (
    <section className="glass rounded-2xl border border-glow-border overflow-hidden h-full">
      <div className="p-4 border-b border-glow-border bg-card-bg/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-neon-cyan" strokeWidth={2} />
            <span className="font-semibold text-white">Options Chain</span>
          </div>
          <div className="flex items-center gap-2 text-sm text-text-muted">
            <span className="px-2 py-0.5 rounded bg-card-bg text-text-secondary">
              {symbol}
            </span>
            {expiry ? (
              <span className="text-[10px] px-2 py-0.5 rounded bg-neon-violet/20 text-neon-violet">
                {expiry}
              </span>
            ) : (
              <span className="cursor-pointer text-neon-cyan hover:underline text-xs">Select expiry</span>
            )}
          </div>
        </div>
      </div>

      <div className="p-4 bg-card-bg/80 p-4">
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div>
            <label className="text-[10px] text-text-secondary uppercase tracking-wider">Symbol</label>
            <select
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full py-2 rounded bg-card-bg border border-glow-border/50 text-white mt-1 focus:outline-none focus:border-neon-cyan"
            >
              {SYMBOLS.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-[10px] text-text-secondary uppercase tracking-wider">Expiry</label>
            <select
              value={expiry}
              onChange={(e) => setExpiry(e.target.value)}
              className="w-full py-2 rounded bg-card-bg border border-glow-border/50 text-white mt-1 focus:outline-none focus:border-neon-cyan"
            >
              <option value="">None</option>
              {['2024-01-04', '2024-01-11', '2024-01-18'].map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[10px] text-text-secondary uppercase tracking-wider">Strike Count</label>
            <select
              value={strikeCount}
              onChange={(e) => setStrikeCount(Number(e.target.value))}
              className="w-full py-2 rounded bg-card-bg border border-glow-border/50 text-white mt-1 focus:outline-none focus:border-neon-cyan"
            >
              <option value={5}>5</option>
              <option value={10}>10</option>
              <option value={15}>15</option>
              <option value={20}>20</option>
            </select>
          </div>
          <div>
            <button
              onClick={() => setRefreshKey((prev) => prev + 1)}
              className="w-full py-2 rounded bg-gradient-to-r from-neon-cyan to-neon-purple text-true-black font-medium transition-all duration-300 shadow-glow-cyan hover:opacity-90"
            >
              <RefreshCw className="w-4 h-4 me-2" strokeWidth={2} /> Refresh
            </button>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="p-8 text-center text-text-muted">
          <Loader2 className="w-8 h-8 mx-auto mb-3 text-neon-cyan animate-spin" strokeWidth={2} />
          <p className="font-medium text-white">Loading options chain...</p>
        </div>
      ) : error ? (
        <div className="p-8 text-center text-text-muted">
          <AlertCircle className="h-10 w-10 text-neon-red" strokeWidth={2} />
          <p className="font-medium text-white">Error loading options chain</p>
          <p className="text-sm">{error}</p>
        </div>
      ) : rows.length === 0 ? (
        <div className="p-8 text-center text-text-muted">
          <p className="text-text-secondary">No option data available for {symbol}</p>
          <p className="text-sm">Try selecting a different symbol or expiry</p>
        </div>
      ) : (
        <div className="p-4 overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="sticky top-0 bg-card-bg/90 text-text-muted">
              <tr>
                <th className="px-3 py-2 text-right">Call</th>
                <th className="px-3 py-2 text-center">Strike</th>
                <th className="px-3 py-2 text-left">Put</th>
              </tr>
            </thead>
            <tbody>
              {formattedRows.map((row) => (
                <tr
                  key={row.strike_price}
                  className={`border-t border-glow-border/40 ${row.is_atm ? "bg-neon-cyan/10" : "hover:bg-card-bg/50"}`}
                >
                  <td className="px-3 py-2 text-right font-mono text-neon-green">
                    {formatLtp(row.call_ltp)}
                    {row.call_symbol && <span className="ml-2 text-xs text-text-secondary">{row.call_symbol}</span>}
                  </td>
                  <td className="px-3 py-2 text-center font-mono font-bold text-white">
                    {row.strike_price.toLocaleString()}
                    {row.is_atm && <span className="ml-1 text-[10px] text-neon-cyan">ATM</span>}
                  </td>
                  <td className="px-3 py-2 text-left font-mono text-neon-red">
                    {formatLtp(row.put_ltp)}
                    {row.put_symbol && <span className="ml-2 text-xs text-text-secondary">{row.put_symbol}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
