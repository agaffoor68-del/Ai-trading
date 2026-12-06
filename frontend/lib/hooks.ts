"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import useSWR, { mutate as mutateSWR } from "swr";
import { useLiveQuotes } from "@/lib/useLiveQuotes";
import {
  fetchWithTimeout,
  getBackendApiUrl,
  parseApiError,
  isServerWakingUp,
  isFyersNotConnected,
  isFyersError,
  isFyersUnreachable,
  isAuthError,
} from "@/lib/api-client";
import type { GrokDecision } from "@/lib/api";

const FYERS_STATUS_KEY = "/api/v1/fyers/status";

interface OptionLegData {
  symbol?: string | null;
  ltp?: number | null;
  oi?: number | null;
  oi_change?: number | null;
  oi_change_pct?: number | null;
  volume?: number | null;
  bid?: number | null;
  ask?: number | null;
}

/** A strike row as returned by the option-chain API. */
export interface StrikeData {
  strike: number;
  is_atm: boolean;
  call_itm: boolean;
  put_itm: boolean;
  call: OptionLegData | null;
  put: OptionLegData | null;
}

interface OptionChainResponse {
  symbol: string;
  expiry: string;
  spot_price: number;
  atm_strike: number;
  strike_interval: number;
  option_chain: StrikeData[];
  /** Optional legacy/enveloped array shape supported by some deployments. */
  data?: StrikeData[];
  expiries: string[];
  timestamp: string;
}

function isFyersSessionExpired(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const candidate = error as { status?: number; code?: string | number; message?: string };
  return candidate.status === 401 && (
    isFyersNotConnected(error) ||
    /fyers.{0,30}(token|expired|auth|connect)/i.test(candidate.message ?? "")
  );
}

function markFyersDisconnected(): void {
  // SWR's shared cache is the global connection state consumed by the header
  // and every market-data panel.
  void mutateSWR(FYERS_STATUS_KEY, (current: any) => {
    if (current?.fyers && typeof current.fyers === "object") {
      return { ...current, fyers: { ...current.fyers, connected: false, valid: false, message: "Fyers session expired" } };
    }
    return { ...(current ?? {}), connected: false, valid: false, message: "Fyers session expired" };
  }, { revalidate: false });
}

function handleApiError(payload: unknown, status: number): Error & { code?: string | number; status?: number } {
  const error = parseApiError(payload, status) as Error & { code?: string | number; status?: number };
  if (isFyersSessionExpired(error)) {
    error.message = "Fyers Session Expired. Please Reconnect.";
    markFyersDisconnected();
  }
  return error;
}

export const createFetcher = <T,>(key: string, directBackend = false) => async (): Promise<T> => {
  const url = directBackend ? getBackendApiUrl(key) : key;
  const response = await fetchWithTimeout(url, { credentials: directBackend ? "omit" : "same-origin" });
  if (!response.ok) {
    const error = handleApiError(await response.json().catch(() => null), response.status);
    if (response.status === 401 && !isFyersSessionExpired(error) && !isFyersNotConnected(error) && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname)}`;
    }
    throw error;
  }
  return response.json();
};

const createPostFetcher = <T,>(key: string, body: unknown) => async (): Promise<T> => {
  const response = await fetchWithTimeout(key, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!response.ok) {
    const error = handleApiError(await response.json().catch(() => null), response.status);
    if (response.status === 401 && !isFyersSessionExpired(error) && !isFyersNotConnected(error) && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname)}`;
    }
    throw error;
  }
  return response.json();
};

type Quote = {
  symbol?: string;
  ltp?: number | null;
  change?: number | null;
  change_percent?: number | null;
  changePercent?: number | null;
  updated_at?: string;
  [key: string]: unknown;
};

function normalizeSymbolKey(symbol: string): string {
  let normalized = symbol.trim().toUpperCase().replace(/\s+/g, " ");
  const separator = normalized.indexOf(":");
  if (separator >= 0) {
    const exchange = normalized.slice(0, separator);
    const alias = normalized.slice(separator + 1).trim();
    if (["NSE_FO", "NSE_CM", "BSE_CM"].includes(exchange)) {
      const indexAliases: Record<string, string> = {
        NIFTY: "NSE:NIFTY50-INDEX",
        "NIFTY 50": "NSE:NIFTY50-INDEX",
        NIFTY50: "NSE:NIFTY50-INDEX",
        BANKNIFTY: "NSE:NIFTYBANK-INDEX",
        "BANK NIFTY": "NSE:NIFTYBANK-INDEX",
        "NIFTY BANK": "NSE:NIFTYBANK-INDEX",
        SENSEX: "BSE:SENSEX-INDEX",
      };
      normalized = indexAliases[alias] ?? alias;
    }
  }

  return normalized
    .replace(/^[A-Z_]+:/, "")
    .replace(/-(?:INDEX|EQ)$/, "")
    .replace(/[^A-Z0-9]/g, "");
}

function normalizeQuotes(payload: unknown, requestedSymbols: string[]): Record<string, Quote> {
  if (!payload || typeof payload !== "object") return {};
  const response = payload as { quotes?: unknown; data?: unknown; d?: unknown };
  const rows = Array.isArray(response.d)
    ? response.d
    : Array.isArray(response.data)
      ? response.data
      : Array.isArray(response.quotes)
        ? response.quotes
        : null;

  if (rows) {
    const normalizedRows = rows.flatMap((row): Quote[] => {
      if (!row || typeof row !== "object") return [];
      const value = row as Record<string, unknown>;
      const fyersValue = value.v && typeof value.v === "object"
        ? value.v as Record<string, unknown>
        : undefined;
      const symbol = typeof value.n === "string" ? value.n : typeof value.symbol === "string" ? value.symbol : undefined;
      if (!symbol) return [];

      const numberOrNull = (candidate: unknown): number | null => {
        if (typeof candidate !== "number" && typeof candidate !== "string") return null;
        const number = Number(candidate);
        return Number.isFinite(number) ? number : null;
      };

      return [{
        ...value,
        symbol,
        ltp: numberOrNull(fyersValue?.lp ?? value.ltp),
        change: numberOrNull(fyersValue?.ch ?? value.change),
        change_percent: numberOrNull(fyersValue?.chp ?? value.change_percent ?? value.changePercent),
        changePercent: numberOrNull(fyersValue?.chp ?? value.changePercent ?? value.change_percent),
        updated_at: typeof value.updated_at === "string" ? value.updated_at : undefined,
      } as Quote];
    });

    const quotes = normalizedRows.reduce<Record<string, Quote>>((result, quote) => {
      result[quote.symbol!] = quote;
      return result;
    }, {});

    for (const requestedSymbol of requestedSymbols) {
      const requestedKey = normalizeSymbolKey(requestedSymbol);
      const match = normalizedRows.find((quote) => normalizeSymbolKey(quote.symbol ?? "") === requestedKey);
      if (match) quotes[requestedSymbol] = match;
    }

    return quotes;
  }

  return response.quotes && typeof response.quotes === "object"
    ? response.quotes as Record<string, Quote>
    : {};
}

function isFyersConnected(status: any): boolean {
  const fyers = status?.fyers ?? status;
  // Some compatible backends return only { connected: true }; when valid is
  // explicitly supplied, honor it, otherwise connection status is sufficient.
  return fyers?.connected === true && fyers?.valid !== false;
}

export function useMarketQuotes(symbols: string[]) {
  const stableSymbols = [...symbols].sort();
  const symbolsKey = stableSymbols.join(",");

  // Use WebSocket for live updates
  const { quotes: wsQuotes, isConnected, lastUpdate, error: wsError } = useLiveQuotes({
    symbols: stableSymbols,
    enabled: true,
  });

  // Fallback to REST for initial load / when WS not connected
  const { data, error: restError, isLoading, mutate } = useSWR<unknown>(
    symbolsKey ? ["/api/v1/market/live-quotes", symbolsKey] : null,
    () => createFetcher<unknown>(`/api/v1/market/live-quotes?symbols=${encodeURIComponent(symbolsKey)}`, true)(),
    {
      // Only use REST as fallback; live data comes from WebSocket
      revalidateOnFocus: false,
      revalidateOnReconnect: false,
      dedupingInterval: 30000,
      refreshInterval: 0,
    },
  );

  const { status } = useFyersStatus();
  const restQuotes = normalizeQuotes(data, stableSymbols);
  const sessionExpired = isFyersSessionExpired(restError) || isFyersSessionExpired(wsError as any);

  // Merge quotes: WebSocket takes precedence for symbols it has, fallback to REST
  const mergedQuotes = sessionExpired
    ? {}
    : {
        ...restQuotes,
        ...wsQuotes,
      };

  return {
    quotes: mergedQuotes,
    response: data && typeof data === "object" ? { data } : undefined,
    total: Object.keys(mergedQuotes).length,
    isLoading: isLoading && Object.keys(wsQuotes).length === 0,
    isError: !!restError || !!wsError,
    error: (restError as any)?.message || (wsError as any)?.message,
    errorCode: (restError as any)?.code || (wsError as any)?.code,
    isFyersNotConnected: sessionExpired || ((restError as any)?.status === 401 && isFyersNotConnected(restError)),
    isFyersConnected: isFyersConnected(status) && !sessionExpired && isConnected,
    isFyersError: isFyersError(restError) || isFyersError(wsError as any),
    isFyersUnreachable: isFyersUnreachable(restError) || isFyersUnreachable(wsError as any),
    isServerWakingUp: isServerWakingUp(restError) || isServerWakingUp(wsError as any),
    mutate,
    // WebSocket-specific state
    isWsConnected: isConnected,
    lastWsUpdate: lastUpdate,
  };
}

export function useOptionChain(symbol: string, expiry: string, strikes = 10) {
  const { status, isLoading: isStatusLoading } = useFyersStatus();
  const fyersConnected = isFyersConnected(status);
  const key = symbol
    ? `/api/v1/market/options/chain?symbol=${encodeURIComponent(symbol)}${expiry ? `&expiry=${encodeURIComponent(expiry)}` : ""}&strike_count=${strikes}`
    : null;
  const [chainData, setChainData] = useState<OptionChainResponse>();
  const [chainError, setChainError] = useState<unknown>();
  const [chainLoading, setChainLoading] = useState(Boolean(key));
  const requestId = useRef(0);

  const fetchChain = useCallback(async () => {
    if (!key) {
      setChainData(undefined);
      setChainError(undefined);
      setChainLoading(false);
      return;
    }

    const currentRequest = ++requestId.current;
    setChainLoading(true);
    setChainError(undefined);
    try {
      const payload = await createFetcher<any>(key, true)();
      if (!Array.isArray(payload) && !Array.isArray(payload?.option_chain)) {
        throw new Error("Options chain API returned an invalid response.");
      }
      const rows: StrikeData[] = Array.isArray(payload)
        ? payload.map((row: any) => ({
            strike: Number(row.strike_price),
            is_atm: Boolean(row.is_atm),
            call_itm: false,
            put_itm: false,
            call: row.call_symbol ? { symbol: row.call_symbol, ltp: row.call_ltp } : null,
            put: row.put_symbol ? { symbol: row.put_symbol, ltp: row.put_ltp } : null,
          }))
        : payload.option_chain;

      if (requestId.current === currentRequest) {
        setChainData({
          symbol,
          expiry: Array.isArray(payload) ? expiry : payload?.expiry ?? expiry,
          spot_price: Array.isArray(payload) ? 0 : Number(payload?.spot_price ?? 0),
          atm_strike: Array.isArray(payload)
            ? rows.find((row) => row.is_atm)?.strike ?? 0
            : Number(payload?.atm_strike ?? 0),
          strike_interval: 50,
          option_chain: rows,
          expiries: [],
          timestamp: new Date().toISOString(),
        });
      }
    } catch (error) {
      if (requestId.current === currentRequest) {
        setChainError(error);
        setChainData(undefined);
      }
    } finally {
      if (requestId.current === currentRequest) setChainLoading(false);
    }
  }, [key, symbol, expiry]);

  useEffect(() => {
    void fetchChain();
    if (!key) return;
    // The chain is a snapshot that changes on a minutes scale. One request per
    // second tripped the Fyers rate limiter and produced the repeated
    // /market/status lines in the logs.
    const interval = window.setInterval(() => void fetchChain(), 30000);
    return () => window.clearInterval(interval);
  }, [fetchChain, key]);

  const sessionExpired = isFyersSessionExpired(chainError);
  return {
    chainData: sessionExpired ? undefined : chainData,
    isLoading: chainLoading,
    isError: !!chainError,
    error: (chainError as any)?.message,
    errorCode: (chainError as any)?.code,
    isFyersNotConnected: sessionExpired || (!isStatusLoading && Boolean(status) && !fyersConnected) || ((chainError as any)?.status === 401 && isFyersNotConnected(chainError) && !fyersConnected),
    isFyersConnected: fyersConnected && !sessionExpired,
    isFyersError: isFyersError(chainError),
    isFyersUnreachable: isFyersUnreachable(chainError),
    isServerWakingUp: isServerWakingUp(chainError),
    mutate: fetchChain,
  };
}

export function useAISignals(symbols: string[] = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]) {
  const query = symbols.map(encodeURIComponent).join(",");
  const key = symbols.length ? `/api/v1/market/ai/signals?symbols=${query}` : null;
  const { data, error, isLoading, mutate } = useSWR<any>(key, key ? createFetcher<any>(key, true) : null, {
    // Signals are derived from quotes; 5 minutes matches backend scheduler interval
    // and avoids tripping Fyers rate limiter / wasting DeepSeek/Grok API calls.
    refreshInterval: 300000, revalidateOnFocus: false, revalidateOnReconnect: true, dedupingInterval: 240000,
  });
  const { status } = useFyersStatus();
  const sessionExpired = isFyersSessionExpired(error);
  const signals = sessionExpired ? [] : Array.isArray(data) ? data : Array.isArray(data?.signals) ? data.signals : [];
  return {
    signals,
    timestamp: data?.timestamp,
    isLoading,
    isError: !!error,
    error: (error as any)?.message,
    errorCode: (error as any)?.code,
    isFyersNotConnected: sessionExpired || ((error as any)?.status === 401 && isFyersNotConnected(error)),
    isFyersConnected: isFyersConnected(status) && !sessionExpired,
    isFyersError: isFyersError(error),
    isFyersUnreachable: isFyersUnreachable(error),
    isServerWakingUp: isServerWakingUp(error),
    mutate,
  };
}

export function useCandles(symbol: string, interval = "5m", days = 5) {
  const key = symbol ? `/api/v1/market/candles?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}&days=${days}` : null;
  const { data, error, isLoading, mutate } = useSWR<any>(key, key ? createFetcher<any>(key) : null, {
    // Historical candles must NOT be re-requested on every price tick or focus
    // event -- that is what exhausts the Fyers 5 req/s plan limit.  The SWR key
    // already changes on symbol / timeframe / days, so those still refetch
    // immediately; everything else is capped at one request per 5 minutes.
    // Live ticks only mutate the last candle locally in CandlestickChart.
    refreshInterval: 300000,
    dedupingInterval: 300000,
    revalidateOnFocus: false,
    revalidateOnReconnect: false,
    revalidateIfStale: false,
  });
  const sessionExpired = isFyersSessionExpired(error);
  return {
    candles: sessionExpired ? [] : data?.candles || [],
    isLoading,
    isError: !!error,
    error: sessionExpired ? "Data unavailable. Please reconnect Fyers." : (error as any)?.message,
    errorCode: (error as any)?.code,
    isFyersNotConnected: sessionExpired || isFyersNotConnected(error),
    isFyersConnected: !sessionExpired,
    isFyersError: isFyersError(error),
    isFyersUnreachable: isFyersUnreachable(error),
    isServerWakingUp: isServerWakingUp(error),
    mutate,
  };
}

export function useMarketStatus() {
  const { data, error, isLoading, mutate } = useSWR<any>("/api/v1/market/status", createFetcher<any>("/api/v1/market/status"), {
    // Market open/close moves on a minute scale; 30s is plenty.
    refreshInterval: 30000, revalidateOnFocus: true, revalidateOnReconnect: true, dedupingInterval: 20000,
  });
  return { status: data, isLoading, isError: !!error, error: (error as any)?.message, mutate };
}

export function useFyersStatus() {
  const { data, error, isLoading, mutate } = useSWR<any>(FYERS_STATUS_KEY, createFetcher<any>(FYERS_STATUS_KEY), {
    // Token validity changes on an hourly scale. This was the main source of
    // the per-second GET /api/v1/fyers/status flood.
    refreshInterval: 30000, revalidateOnFocus: true, revalidateOnReconnect: true, dedupingInterval: 25000,
  });
  return { status: data, isLoading, isError: !!error, error: (error as any)?.message, mutate };
}

export function useFullStatus() {
  return useFyersStatus();
}

export function useExpiries(symbol: string) {
  const key = symbol ? `/api/v1/market/instrument-info?symbol=${encodeURIComponent(symbol)}` : null;
  const { data, error, isLoading, mutate } = useSWR<{ expiry_dates?: string[] }>(key, key ? createFetcher<{ expiry_dates?: string[] }>(key, true) : null, {
    refreshInterval: 3600000, revalidateOnFocus: true, revalidateOnReconnect: true, dedupingInterval: 1800000,
  });
  return { expiries: data?.expiry_dates || [], isLoading, isError: !!error, error: (error as any)?.message, mutate };
}

export function useMe() {
  const { data, error, isLoading, mutate } = useSWR<any>("/api/auth/me", createFetcher<any>("/api/auth/me"), {
    revalidateOnFocus: true, revalidateOnReconnect: true, dedupingInterval: 60000,
  });
  return { user: data, isLoading, isError: !!error, error: (error as any)?.message, mutate };
}

export {
  isFyersNotConnected,
  isFyersError,
  isFyersUnreachable,
  isServerWakingUp,
  isAuthError,
  formatFyersSymbol,
  SERVER_WAKING_MESSAGE,
} from "@/lib/api-client";

export interface IndicatorDefinition {
  id: string;
  name: string;
  category: string;
  category_label: string;
  description: string;
  formula: string;
  params: { name: string; default: any; type: string; min?: number; max?: number; step?: number; label: string }[];
  required_data: string;
  status: string;
  chart: string;
  repaint: boolean;
  markets: string[];
  timeframes: string[];
  interpretation: string;
  limitations: string;
  note?: string | null;
}

export interface IndicatorLibraryResponse {
  indicators: IndicatorDefinition[];
  total: number;
  library_total: number;
  categories: { id: string; label: string; order: number; count: number; statuses: Record<string, number> }[];
}

/** Full 169-indicator library with search / category / status filters. */
export function useIndicatorLibrary(params: {
  category?: string; q?: string; status?: string; market?: string; timeframe?: string; chart?: string;
} = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v) search.set(k, v); });
  const qs = search.toString();
  const key = "/api/v1/indicators" + (qs ? "?" + qs : "");
  const { data, error, isLoading, mutate } = useSWR<IndicatorLibraryResponse>(key, createFetcher<IndicatorLibraryResponse>(key), {
    revalidateOnFocus: false, dedupingInterval: 30000,
  });
  return {
    indicators: data?.indicators || [], categories: data?.categories || [],
    total: data?.total ?? 0, libraryTotal: data?.library_total ?? 169,
    isLoading, isError: !!error, error: (error as any)?.message, mutate,
  };
}

export interface ScannerStatusResponse {
  last_scan: string | null;
  next_scan: string;
  time_to_next_seconds: number;
  signals: Record<string, any>;
  grok_decision: GrokDecision | null;
  scan_duration_ms: number | null;
  is_scanning: boolean;
  data_sources: {
    historical: string;
    live: string;
    merged: boolean;
  };
  timestamp: string;
}

/** Fetch AI Scanner status with countdown timer. */
export function useScannerStatus() {
  const { data, error, isLoading, mutate } = useSWR<ScannerStatusResponse>(
    "/api/v1/market/ai/scanner/status",
    createFetcher<ScannerStatusResponse>("/api/v1/market/ai/scanner/status"),
    { refreshInterval: 10000, revalidateOnFocus: true, dedupingInterval: 5000 }
  );
  return { data, isLoading, isError: !!error, error: (error as any)?.message, mutate };
}

export interface IndicatorCalculationResponse {
  symbol: string; interval: string; candles: number; data_available: boolean;
  message?: string; as_of?: number; last_close?: number | null; extras_used?: string[];
  results: Record<string, any>;
}

/** Calculate a batch of indicators for one symbol on the real provider candles. */
export function useIndicatorCalculation(symbol: string, interval: string, ids: string[], enabled = true, params: Record<string, any> = {}) {
  const paramKey = JSON.stringify(params);
  const key = symbol && ids.length ? ["/api/v1/indicators/calculate", symbol, interval, [...ids].sort().join(","), paramKey] : null;
  const { data, error, isLoading, mutate } = useSWR<IndicatorCalculationResponse>(
    key,
    key ? () => createPostFetcher<IndicatorCalculationResponse>("/api/v1/indicators/calculate", {
      symbol, interval, indicator_ids: ids, limit: 300,
      params,
    })() : null,
    { revalidateOnFocus: false, dedupingInterval: 20000, keepPreviousData: true },
  );
  return { data, isLoading, isError: !!error, error: (error as any)?.message, mutate, enabled };
}

export function useStrategies() {
  const { data, error, isLoading, mutate } = useSWR<any>("/api/v1/strategies", createFetcher<any>("/api/v1/strategies"), {
    revalidateOnFocus: true, revalidateOnReconnect: true, dedupingInterval: 5000,
  });
  return {
    strategies: Array.isArray(data) ? data : (data?.strategies || []),
    isLoading,
    isError: !!error,
    error: (error as any)?.message,
    mutate,
  };
}

// ------------------------------------------------------------- brain news feed
/** One row of GET /api/v1/brain/news (no id/raw_excerpt is exposed). */
export interface BrainNewsItem {
  headline: string;
  source: string;
  url: string;
  region: string;
  published_at: string | null;
  instruments: string[];
  sectors: string[];
  sentiment: string;
  sentiment_score: number;
  impact: string;
  reliability: string;
  confirmation: string;
  impact_duration: string | null;
  summary: string | null;
}

export interface BrainNewsResponse {
  items: BrainNewsItem[];
  count: number;
}

/** Stored news rows, newest first; polls every 3 minutes. */
export function useBrainNews(limit = 30) {
  const key = `/api/v1/brain/news?limit=${limit}&hours=168`;
  const { data, error, isLoading, mutate } = useSWR<BrainNewsResponse>(
    key,
    createFetcher<BrainNewsResponse>(key),
    {
      refreshInterval: 180_000,
      revalidateOnFocus: true,
      revalidateOnReconnect: true,
      dedupingInterval: 60_000,
      keepPreviousData: true,
    },
  );
  return {
    items: data && Array.isArray(data.items) ? data.items : [],
    count: data?.count ?? 0,
    isLoading,
    isError: !!error,
    error: (error as any)?.message,
    mutate,
  };
}

export interface PipelineNewsSentiment {
  headlines: string[];
  sentiment_score: number;
  label: string;
  reason: string;
  block_long: boolean;
}

export interface LastPipelineResult {
  decision_id?: string;
  symbol?: string;
  action?: string;
  final_direction?: string;
  created_at?: string;
  news?: PipelineNewsSentiment | null;
  stages?: Array<{ stage: string; status: string; detail?: Record<string, unknown> }>;
}

/** Stage 1 sentiment from the last pipeline run, with the headlines it read. */
export function usePipelineNewsSentiment() {
  const key = "/api/v1/brain/pipeline/last";
  const { data, error, isLoading, mutate } = useSWR<{ result: LastPipelineResult | null }>(
    key,
    createFetcher<{ result: LastPipelineResult | null }>(key),
    {
      refreshInterval: 60_000,
      revalidateOnFocus: true,
      dedupingInterval: 30_000,
      keepPreviousData: true,
    },
  );
  return {
    sentiment: data?.result?.news ?? null,
    runAt: data?.result?.created_at ?? null,
    isLoading,
    isError: !!error,
    mutate,
  };
}
