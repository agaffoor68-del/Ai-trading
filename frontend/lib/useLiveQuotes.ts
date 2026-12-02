"use client";

import { useEffect, useRef, useState, useCallback } from "react";

interface TickData {
  lp: number;
  ch: number;
  chp: number;
  ltp: number;
  change: number;
  change_percent: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  bid: number;
  ask: number;
  source: string;
  updated_at?: string;
}

interface TickUpdateMessage {
  type: "TICK_UPDATE";
  data: Record<string, TickData>;
}

interface SnapshotMessage {
  type: "SNAPSHOT";
  data: Record<string, TickData>;
}

interface PongMessage {
  type: "PONG";
  timestamp: string;
}

interface SubscriptionAckMessage {
  type: "SUBSCRIPTION_ACK";
  action: "subscribe" | "unsubscribe";
  symbols: string[];
}

type WSMessage = TickUpdateMessage | SnapshotMessage | PongMessage | SubscriptionAckMessage;

interface UseLiveQuotesOptions {
  symbols: string[];
  enabled?: boolean;
  onTick?: (symbol: string, tick: TickData) => void;
  onSnapshot?: (ticks: Record<string, TickData>) => void;
  onError?: (error: Event) => void;
  onClose?: (event: CloseEvent) => void;
}

interface LiveQuotesState {
  quotes: Record<string, TickData>;
  isConnected: boolean;
  lastUpdate: Date | null;
  error: Error | null;
}

export function useLiveQuotes({
  symbols,
  enabled = true,
  onTick,
  onSnapshot,
  onError,
  onClose,
}: UseLiveQuotesOptions) {
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const reconnectAttemptsRef = useRef(0);
  const maxReconnectAttempts = 10;
  const baseReconnectDelay = 1000; // 1 second
  const maxReconnectDelay = 30000; // 30 seconds

  const [state, setState] = useState<LiveQuotesState>({
    quotes: {},
    isConnected: false,
    lastUpdate: null,
    error: null,
  });

  // Get the JWT token for authentication
  const getToken = useCallback((): string | null => {
    if (typeof window === "undefined") return null;
    // Try to get from the auth cookie or localStorage
    const cookie = document.cookie
      .split("; ")
      .find((row) => row.startsWith("access_token="));
    if (cookie) {
      return cookie.split("=")[1];
    }
    // Fallback to localStorage if using that approach
    return localStorage.getItem("access_token") || sessionStorage.getItem("access_token");
  }, []);

  const connect = useCallback(() => {
    if (!enabled || typeof window === "undefined") return;

    const token = getToken();
    if (!token) {
      console.warn("[useLiveQuotes] No auth token available, cannot connect WebSocket");
      return;
    }

    // Build WebSocket URL from the API base
    const apiBaseUrl = process.env.NEXT_PUBLIC_API_URL || "https://ai-trading-9qoa.onrender.com";
    let wsUrl: string;
    try {
      const url = new URL(apiBaseUrl);
      wsUrl = `${url.protocol === "https:" ? "wss:" : "ws:"}//${url.host}/ws/live-data?token=${encodeURIComponent(token)}`;
    } catch {
      console.error("[useLiveQuotes] Invalid NEXT_PUBLIC_API_URL");
      return;
    }

    console.log("[useLiveQuotes] Connecting to", wsUrl);

    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log("[useLiveQuotes] WebSocket connected");
      reconnectAttemptsRef.current = 0;
      setState((prev) => ({ ...prev, isConnected: true, error: null }));

      // Send subscription message for our symbols
      if (symbols.length > 0) {
        ws.send(
          JSON.stringify({
            type: "subscribe",
            action: "subscribe",
            symbols,
          })
        );
      }
    };

    ws.onmessage = (event) => {
      try {
        const message: WSMessage = JSON.parse(event.data);

        switch (message.type) {
          case "TICK_UPDATE": {
            const newQuotes = message.data;
            setState((prev) => ({
              ...prev,
              quotes: { ...prev.quotes, ...newQuotes },
              lastUpdate: new Date(),
            }));
            // Call per-tick callbacks
            Object.entries(newQuotes).forEach(([symbol, tick]) => {
              onTick?.(symbol, tick);
            });
            break;
          }

          case "SNAPSHOT": {
            const snapshot = message.data;
            setState((prev) => ({
              ...prev,
              quotes: { ...prev.quotes, ...snapshot },
              lastUpdate: new Date(),
            }));
            onSnapshot?.(snapshot);
            break;
          }

          case "PONG":
            // Heartbeat response
            break;

          case "SUBSCRIPTION_ACK":
            console.log("[useLiveQuotes] Subscription ack:", message);
            break;

          default:
            console.debug("[useLiveQuotes] Unknown message type:", message);
        }
      } catch (err) {
        console.error("[useLiveQuotes] Failed to parse message:", err);
      }
    };

    ws.onerror = (event) => {
      console.error("[useLiveQuotes] WebSocket error:", event);
      setState((prev) => ({ ...prev, error: new Error("WebSocket error") }));
      onError?.(event);
    };

    ws.onclose = (event) => {
      console.log("[useLiveQuotes] WebSocket closed:", event.code, event.reason);
      setState((prev) => ({ ...prev, isConnected: false }));
      onClose?.(event);

      // Attempt reconnection with exponential backoff
      if (enabled && reconnectAttemptsRef.current < maxReconnectAttempts) {
        const delay = Math.min(
          baseReconnectDelay * Math.pow(2, reconnectAttemptsRef.current),
          maxReconnectDelay
        );
        reconnectAttemptsRef.current += 1;
        console.log(`[useLiveQuotes] Reconnecting in ${delay}ms (attempt ${reconnectAttemptsRef.current})`);
        reconnectTimeoutRef.current = setTimeout(connect, delay);
      } else if (reconnectAttemptsRef.current >= maxReconnectAttempts) {
        console.error("[useLiveQuotes] Max reconnection attempts reached");
        setState((prev) => ({
          ...prev,
          error: new Error("Max reconnection attempts reached. Please refresh the page."),
        }));
      }
    };
  }, [enabled, getToken, symbols, onTick, onSnapshot, onError, onClose]);

  const disconnect = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close(1000, "Component unmounting");
      wsRef.current = null;
    }
    reconnectAttemptsRef.current = 0;
  }, []);

  const sendPing = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "ping" }));
    }
  }, []);

  // Subscribe to additional symbols
  const subscribe = useCallback((newSymbols: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN && newSymbols.length > 0) {
      wsRef.current.send(
        JSON.stringify({
          type: "subscribe",
          action: "subscribe",
          symbols: newSymbols,
        })
      );
    }
  }, []);

  // Unsubscribe from symbols
  const unsubscribe = useCallback((symbolsToRemove: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN && symbolsToRemove.length > 0) {
      wsRef.current.send(
        JSON.stringify({
          type: "subscribe",
          action: "unsubscribe",
          symbols: symbolsToRemove,
        })
      );
    }
  }, []);

  // Setup and cleanup
  useEffect(() => {
    connect();

    // Send ping every 30 seconds to keep connection alive
    const pingInterval = setInterval(sendPing, 30000);

    return () => {
      clearInterval(pingInterval);
      disconnect();
    };
  }, [connect, disconnect, sendPing]);

  // Reconnect when symbols change
  useEffect(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      // Re-subscribe with new symbol list
      wsRef.current.send(
        JSON.stringify({
          type: "subscribe",
          action: "subscribe",
          symbols,
        })
      );
    }
  }, [symbols]);

  return {
    ...state,
    connect,
    disconnect,
    subscribe,
    unsubscribe,
    sendPing,
  };
}
