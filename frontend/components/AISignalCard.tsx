"use client";

import { motion } from "framer-motion";
import { Brain, Zap, X, Check, Settings, SlidersHorizontal, AlertCircle, Wifi, Loader2, Clock, Radio, Database, Waves, CheckCircle, ExternalLink, RefreshCw, ChevronDown, ChevronUp, Target, ShieldCheck } from "lucide-react";
import { useAISignals, SERVER_WAKING_MESSAGE } from "@/lib/hooks";
import { BrainAnimation } from "./BrainAnimation";
import { useEffect, useState } from "react";
import useSWR from "swr";
import { createFetcher } from "@/lib/hooks";
import { PipelineChecklist } from "./PipelineChecklist";

export function AISignalCard() {
  const { signals, isLoading, isError, error, isFyersNotConnected, isServerWakingUp: wakingUp, mutate } = useAISignals(["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]);

  // Get the first signal (NIFTY) or none
  const signal = signals[0];

  // Backend sends confidence as a 0-1 score; both the label and the bar need a
  // percentage, otherwise 0.5 renders as "0.5%" and the bar looks empty.
  const rawConfidence = Number(signal?.confidence);
  const confidencePct = Number.isFinite(rawConfidence)
    ? (rawConfidence <= 1 ? rawConfidence * 100 : rawConfidence)
    : 0;
  const confidenceLabel = Number.isFinite(rawConfidence) ? confidencePct.toFixed(0) + "%" : "—";

  const showConnectCard = isFyersNotConnected;

  // The backend reports data_available=false with a reason instead of
  // inventing an RSI. Render that reason rather than a fabricated number.
  const dataUnavailable = signal ? signal.data_available === false : false;

  // Enhanced signal fields
  const signalAction = signal?.signal || "HOLD";
  const signalConfidence = Number(signal?.confidence) || 0;
  const signalPrice = signal?.price || 0;
  const signalRsi = Number(signal?.rsi) || 0;
  // A null RSI means "no reading". Rendering Number(null) || 0 is exactly what
  // produced the 0.0 next to a chart showing 47.4.
  const rsiValue = signal?.rsi === null || signal?.rsi === undefined ? null : Number(signal.rsi);
  const signalEmaTrend = signal?.ema_trend || "NEUTRAL";
  const signalTimestamp = signal?.timestamp ? new Date(signal.timestamp).toLocaleTimeString() : "—";
  const signalRegime = signal?.regime || "unknown";
  const signalRegimeLabel = signal?.regime_label || "Unknown";
  const signalRegimeConfidence = signal?.regime_confidence || 0;
  const supportingIndicators = signal?.supporting_indicators || [];
  const conflictingIndicators = signal?.conflicting_indicators || [];
  const riskRewardRatio = signal?.risk_reward_ratio;
  const hasTrade = signalAction === "BUY" || signalAction === "SELL" || signalAction === "LONG" || signalAction === "SHORT";
  const bullishAgreement = signal?.bullish_agreement || 0;
  const bearishAgreement = signal?.bearish_agreement || 0;
  const neutralAgreement = signal?.neutral_agreement || 0;
  const dataFreshness = signal?.data_freshness || [];

  // --- NEW: Scanner status hook ---
  const { data: scannerStatus, isLoading: scannerLoading } = useSWR<any>(
    "/api/v1/market/ai/scanner/status",
    createFetcher<any>("/api/v1/market/ai/scanner/status"),
    { refreshInterval: 10000, revalidateOnFocus: true, dedupingInterval: 5000 }
  );

  // Countdown timer state — the backend now aligns cycles to :00/:15/:30/:45
  // and reports the exact remaining seconds, so the UI starts at 15:00.
  const [timeToNext, setTimeToNext] = useState<number>(900);
  // True from the moment the local countdown reaches 00:00 until the backend
  // reports the next boundary. Stale metrics are hidden while it is true.
  const [analyzingAtBoundary, setAnalyzingAtBoundary] = useState<boolean>(false);
  const isAnalyzing = Boolean(analyzingAtBoundary || scannerStatus?.is_scanning);
  // Explainable AI reasoning state
  const [showReasoning, setShowReasoning] = useState<boolean>(false);
  const [showTradeBrief, setShowTradeBrief] = useState<boolean>(false);
  
  useEffect(() => {
    const seconds = scannerStatus?.time_to_next_seconds;
    if (typeof seconds !== "number") return;
    setTimeToNext(seconds);
    if (seconds > 0) setAnalyzingAtBoundary(false);
  }, [scannerStatus?.time_to_next_seconds]);

  // Tick once per second independently of SWR so the countdown never stalls.
  useEffect(() => {
    const interval = setInterval(() => {
      setTimeToNext(prev => Math.max(0, prev - 1));
    }, 1000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    if (timeToNext === 0) {
      setAnalyzingAtBoundary(true);
      mutate();
    }
  }, [timeToNext, mutate]);

  // Format countdown as MM:SS
  const formatCountdown = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  };

  // Data source badges from scanner status
  const dataSources = scannerStatus?.data_sources || {
    historical: "Yahoo Finance",
    live: "Fyers WebSocket",
    merged: true,
  };

  // Last scan info - check if we have a valid scan
  const hasValidScan = Boolean(scannerStatus?.last_scan);
  const lastScan = hasValidScan
    ? new Date(scannerStatus.last_scan).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })
    : "Awaiting first scan...";
  
  const grokDecision = hasValidScan ? scannerStatus?.grok_decision : null;
  const scanDuration = hasValidScan ? scannerStatus?.scan_duration_ms : null;

  // Explainable reasoning fields (with fallback to legacy `reasoning` for older cached data)
  const technicalReason = grokDecision?.technical_reason || "";
  const newsReason = grokDecision?.news_reason || "";
  const riskReason = grokDecision?.risk_reason || "";
  const finalSummary = grokDecision?.final_summary || grokDecision?.reasoning || "";
  const triggerCondition = grokDecision?.trigger_condition || "";
  const predictedSpot = grokDecision?.predicted_spot;
  const grokConfidence = Number(grokDecision?.confidence);
  const grokConfidenceLabel = Number.isFinite(grokConfidence)
    ? (grokConfidence <= 1 ? Math.round(grokConfidence * 100) : Math.round(grokConfidence)) + "%"
    : "—";
  const hasReasoning = Boolean(technicalReason || newsReason || riskReason || finalSummary);

  if (showConnectCard) {
    return (
      <motion.div
        className="glass rounded-2xl p-6 text-center"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <Wifi className="h-12 w-12 mx-auto text-neon-orange mb-4" strokeWidth={1.5} />
        <h3 className="font-semibold text-white mb-2">Fyers Not Connected</h3>
        <p className="text-text-secondary text-sm mb-6">
          Connect your Fyers account to enable live market data and AI signals.
        </p>
        <motion.button
          onClick={() => window.location.href = "/broker-connect"}
          whileHover={{ scale: 1.02 }}
          whileTap={{ scale: 0.98 }}
          className="px-6 py-3 rounded-xl bg-gradient-to-r from-neon-cyan to-neon-purple text-true-black font-bold shadow-glow-cyan"
        >
          Connect Fyers
        </motion.button>
      </motion.div>
    );
  }

  if (wakingUp) {
    return (
      <motion.div
        className="glass rounded-2xl p-8 text-center"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <Loader2 className="h-10 w-10 mx-auto text-neon-cyan animate-spin mb-4" strokeWidth={2} />
        <h3 className="font-semibold text-white mb-2">Waking Up Server...</h3>
        <p className="text-text-secondary text-sm">{SERVER_WAKING_MESSAGE}</p>
      </motion.div>
    );
  }

  if (isLoading && !signal) {
    return (
      <motion.div
        className="glass rounded-2xl p-8 text-center"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <BrainAnimation className="mx-auto mb-4" height={60} />
        <p className="text-text-secondary">Loading AI signals...</p>
      </motion.div>
    );
  }

  if (isError) {
    return (
      <motion.div
        className="glass rounded-2xl p-6 text-center text-neon-red"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <AlertCircle className="h-10 w-10 mx-auto mb-3" strokeWidth={2} />
        <h3 className="font-semibold text-white mb-1">Failed to Load Signals</h3>
        <p className="text-text-secondary text-sm mb-4">{error || "Unknown error"}</p>
        <motion.button
          onClick={() => mutate()}
          whileHover={{ scale: 1.02 }}
          whileTap={{ scale: 0.98 }}
          className="px-4 py-2 rounded-lg bg-neon-red/20 border border-neon-red/30 text-neon-red text-sm font-medium hover:bg-neon-red/30 transition-colors"
        >
          <RefreshCw className="w-4 h-4 inline mr-1" strokeWidth={2} />
          Retry
        </motion.button>
      </motion.div>
    );
  }

  // Determine signal tone
  const getSignalTone = (action: string) => {
    switch ((action || "").toUpperCase()) {
      case "BUY":
      case "STRONG_BUY":
      case "LONG_SETUP":
        return { text: "text-neon-green", bg: "bg-neon-green/15 border-neon-green/30", icon: "📈" };
      case "SELL":
      case "STRONG_SELL":
      case "SHORT_SETUP":
        return { text: "text-neon-red", bg: "bg-neon-red/15 border-neon-red/30", icon: "📉" };
      default:
        return { text: "text-neon-orange", bg: "bg-neon-orange/15 border-neon-orange/30", icon: "⏸️" };
    }
  };

  const tone = getSignalTone(signalAction);

  return (
    <motion.div
      className="glass rounded-2xl overflow-hidden"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      {/* Header with Scanner Status */}
      <div className="p-4 border-b border-glass-border flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-xl bg-neon-purple/20">
            <Brain className="w-5 h-5 text-neon-purple" strokeWidth={2} />
          </div>
          <div>
            <h3 className="font-semibold text-white">Grok AI Radar</h3>
            <p className="text-[11px] text-text-muted">
              Hybrid: Yahoo Historical + Fyers Live → Vectorized Indicators → Grok Decision
            </p>
          </div>
        </div>

        {/* Countdown Timer */}
        <div className="flex items-center gap-4 flex-wrap">
          <motion.div
            className={`flex items-center gap-2 px-3 py-1.5 rounded-full border ${
              isAnalyzing
                ? "bg-neon-purple/10 border-neon-purple/40"
                : "bg-neon-cyan/10 border-neon-cyan/30"
            }`}
            animate={isAnalyzing ? undefined : { boxShadow: ["0 0 0px neon-cyan", "0 0 10px neon-cyan", "0 0 0px neon-cyan"] }}
            transition={{ duration: 2, repeat: Infinity }}
          >
            {isAnalyzing
              ? <Loader2 className="w-4 h-4 text-neon-purple animate-spin" strokeWidth={2} />
              : <Clock className="w-4 h-4 text-neon-cyan" strokeWidth={2} />}
            <span className={`font-mono font-bold text-sm ${isAnalyzing ? "text-neon-purple" : "text-neon-cyan"}`}>
              {isAnalyzing ? "Analyzing..." : `Next Scan: ${formatCountdown(timeToNext)}`}
            </span>
          </motion.div>

          {/* Live Badge */}
          <span className="px-2 py-1 rounded-full bg-neon-green/10 border border-neon-green/30 text-neon-green text-[10px] font-medium flex items-center gap-1">
            <span className="w-1.5 h-1.5 rounded-full bg-neon-green animate-pulse" />
            LIVE
          </span>
        </div>
      </div>

      {/* Data Source Badges */}
      <div className="px-4 py-2 border-b border-glass-border bg-glass-bg/50 flex flex-wrap items-center gap-2">
        <span className="text-[10px] text-text-muted uppercase tracking-wider">Data Sources:</span>
        <span className="px-2 py-0.5 rounded text-[10px] font-medium bg-neon-purple/10 border border-neon-purple/30 text-neon-purple flex items-center gap-1">
          <Database className="w-3 h-3" strokeWidth={2} />
          Historical: {dataSources.historical}
        </span>
        <span className="px-2 py-0.5 rounded text-[10px] font-medium bg-neon-cyan/10 border border-neon-cyan/30 text-neon-cyan flex items-center gap-1">
          <Waves className="w-3 h-3" strokeWidth={2} />
          Live: {dataSources.live}
        </span>
        <span className={`px-2 py-0.5 rounded text-[10px] font-medium flex items-center gap-1 ${
          dataSources.merged
            ? "bg-neon-green/10 border border-neon-green/30 text-neon-green"
            : "bg-neon-red/10 border border-neon-red/30 text-neon-red"
        }`}>
          <CheckCircle className="w-3 h-3" strokeWidth={2} />
          Merged: {dataSources.merged ? "✅" : "❌"}
        </span>
      </div>

      {/* Strict 5-stage pipeline: News > Data > Indicators > Risk Check > Execution */}
      <PipelineChecklist />

      {/* Main Signal Card — hidden while a cycle runs so stale data is never shown */}
      {!isAnalyzing && (
      <div className="p-4">
        {/* Awaiting-first-scan state: never dress defaults up as a real scan */}
        {!hasValidScan && (
          <div className="mb-4 p-4 rounded-xl bg-neon-purple/5 border border-neon-purple/25">
            <div className="flex items-center gap-3">
              <Loader2 className="w-5 h-5 text-neon-purple animate-spin" strokeWidth={2} />
              <div>
                <p className="font-semibold text-white">Awaiting first AI scan</p>
                <p className="text-[11px] text-text-secondary">
                  {scannerLoading
                    ? "Contacting the scanner..."
                    : "The 15-minute scanner has not published a result yet. Decision, confidence and regime stay hidden until it does."}
                </p>
                {scannerStatus?.last_error && (
                  <p className="text-[11px] text-neon-red mt-1">
                    Last attempt failed: {scannerStatus.last_error}
                  </p>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Signal Header */}
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <motion.div
              className={`p-3 rounded-xl ${tone.bg}`}
              initial={{ scale: 0.8, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ delay: 0.2, type: "spring", stiffness: 200 }}
            >
              <span className="text-2xl">{tone.icon}</span>
            </motion.div>
            <div>
              <div className="flex items-center gap-2">
                <span className={`font-bold text-xl ${tone.text}`}>{signalAction}</span>
                {grokDecision && grokDecision.action !== "WAIT" && (
                  <motion.span
                    className="px-2 py-0.5 rounded text-[10px] font-bold bg-neon-purple/20 border border-neon-purple/30 text-neon-purple"
                    initial={{ opacity: 0, x: -10 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: 0.4 }}
                  >
                    GROK: {grokDecision.action}
                  </motion.span>
                )}
              </div>
              <p className="text-text-secondary text-sm">
                {signal.symbol || "NIFTY"} • Confidence: {hasValidScan ? confidenceLabel : "—"}
              </p>
            </div>
          </div>

          {/* Confidence Bar */}
          <div className="w-32 h-2 bg-glass-border rounded-full overflow-hidden">
            <motion.div
              className={`h-full rounded-full ${tone.text.replace("text-", "bg-")}`}
              initial={{ width: 0 }}
              animate={{ width: hasValidScan ? `${Math.min(confidencePct, 100)}%` : "0%" }}
              transition={{ delay: 0.3, duration: 0.8, type: "spring" }}
            />
          </div>
        </div>

        {/* Key Metrics Grid */}
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div className="p-3 rounded-xl bg-card-bg border border-glow-border">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">Spot Price</p>
            <p className="font-mono font-semibold text-white text-lg">₹{signalPrice.toFixed(2)}</p>
          </div>
          <div className="p-3 rounded-xl bg-card-bg border border-glow-border">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">RSI(14)</p>
            <p className={`font-mono font-semibold text-lg ${
              rsiValue === null ? "text-text-muted" : signalRsi > 70 ? "text-neon-red" : signalRsi < 30 ? "text-neon-green" : "text-neon-cyan"
            }`}>{rsiValue === null ? "—" : signalRsi.toFixed(1)}</p>
          </div>
          <div className="p-3 rounded-xl bg-card-bg border border-glow-border">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">EMA Trend</p>
            <p className={`font-mono font-semibold ${
              signalEmaTrend === "BULLISH" ? "text-neon-green" : signalEmaTrend === "BEARISH" ? "text-neon-red" : "text-neon-orange"
            } text-lg`}>{signalEmaTrend}</p>
          </div>
          <div className="p-3 rounded-xl bg-card-bg border border-glow-border">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">Risk/Reward</p>
            <p className="font-mono font-semibold text-neon-orange text-lg">
              {hasTrade && riskRewardRatio ? riskRewardRatio.toFixed(1) : "N/A"}
            </p>
          </div>
        </div>

        {/* Regime & Agreement */}
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div className="p-3 rounded-xl bg-neon-purple/5 border border-neon-purple/20">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">Market Regime</p>
            <p className="font-medium text-white capitalize">{signalRegimeLabel}</p>
            <p className="text-[11px] text-text-secondary">Confidence: {Math.round(signalRegimeConfidence * 100)}%</p>
          </div>
          <div className="p-3 rounded-xl bg-neon-cyan/5 border border-neon-cyan/20">
            <p className="text-[11px] text-text-muted uppercase tracking-wider">MTF Agreement</p>
            <div className="flex items-center justify-between text-sm">
              <span className="text-neon-green">📈 {bullishAgreement}%</span>
              <span className="text-neon-orange">➖ {neutralAgreement}%</span>
              <span className="text-neon-red">📉 {bearishAgreement}%</span>
            </div>
            <p className="text-[10px] text-text-muted mt-1">
              Total: {bullishAgreement + neutralAgreement + bearishAgreement}%
            </p>
          </div>
        </div>

        {/* Supporting / Conflicting Indicators */}
        {(supportingIndicators.length > 0 || conflictingIndicators.length > 0) && (
          <div className="mb-4 p-3 rounded-xl bg-card-bg border border-glow-border">
            <p className="text-[11px] text-text-muted uppercase tracking-wider mb-2">Indicator Consensus</p>
            <div className="flex flex-wrap gap-1.5">
              {supportingIndicators.map((ind: string, i: number) => (
                <motion.span
                  key={ind}
                  initial={{ opacity: 0, scale: 0.8 }}
                  animate={{ opacity: 1, scale: 1 }}
                  transition={{ delay: 0.5 + i * 0.05 }}
                  className="px-2 py-0.5 rounded text-[10px] font-medium bg-neon-green/10 border border-neon-green/30 text-neon-green"
                >
                  ✓ {ind}
                </motion.span>
              ))}
              {conflictingIndicators.map((ind: string, i: number) => (
                <motion.span
                  key={ind}
                  initial={{ opacity: 0, scale: 0.8 }}
                  animate={{ opacity: 1, scale: 1 }}
                  transition={{ delay: 0.5 + i * 0.05 }}
                  className="px-2 py-0.5 rounded text-[10px] font-medium bg-neon-red/10 border border-neon-red/30 text-neon-red"
                >
                  ✗ {ind}
                </motion.span>
              ))}
            </div>
          </div>
        )}

        {/* Expandable AI Reasoning — Grok explains every decision */}
        {hasReasoning && (
          <div className="mb-3 rounded-xl border border-neon-purple/25 bg-neon-purple/5 overflow-hidden">
            <button
              onClick={() => setShowReasoning((v) => !v)}
              className="w-full flex items-center justify-between gap-2 p-3 text-left hover:bg-neon-purple/10 transition-colors"
              aria-expanded={showReasoning}
            >
              <div className="flex items-center gap-2">
                <Brain className="w-4 h-4 text-neon-purple" strokeWidth={2} />
                <span className="text-[11px] text-text-muted uppercase tracking-wider">
                  AI Reasoning
                </span>
                {grokDecision && (
                  <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                    grokDecision.action === "LONG"
                      ? "bg-neon-green/20 text-neon-green"
                      : grokDecision.action === "SHORT"
                      ? "bg-neon-red/20 text-neon-red"
                      : "bg-neon-orange/20 text-neon-orange"
                  }`}>
                    {grokDecision.action}
                  </span>
                )}
              </div>
              {showReasoning ? (
                <ChevronUp className="w-4 h-4 text-text-muted" strokeWidth={2} />
              ) : (
                <ChevronDown className="w-4 h-4 text-text-muted" strokeWidth={2} />
              )}
            </button>

            {showReasoning && (
              <div className="px-3 pb-3 space-y-2">
                {technicalReason && (
                  <div className="flex gap-2 p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                    <span className="text-base leading-none mt-0.5" role="img" aria-label="Technical">📊</span>
                    <div className="min-w-0">
                      <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Technical</p>
                      <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{technicalReason}</p>
                    </div>
                  </div>
                )}
                {newsReason && (
                  <div className="flex gap-2 p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                    <span className="text-base leading-none mt-0.5" role="img" aria-label="News">📰</span>
                    <div className="min-w-0">
                      <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">News</p>
                      <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{newsReason}</p>
                    </div>
                  </div>
                )}
                {riskReason && (
                  <div className="flex gap-2 p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                    <span className="text-base leading-none mt-0.5" role="img" aria-label="Risk">🛡️</span>
                    <div className="min-w-0">
                      <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Risk</p>
                      <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{riskReason}</p>
                    </div>
                  </div>
                )}
                {finalSummary && (
                  <div className="flex gap-2 p-2.5 rounded-lg bg-neon-cyan/5 border border-neon-cyan/20">
                    <Target className="w-4 h-4 text-neon-cyan mt-0.5 shrink-0" strokeWidth={2} />
                    <div className="min-w-0">
                      <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Summary</p>
                      <p className="text-sm text-white whitespace-pre-line leading-relaxed">{finalSummary}</p>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Grok Decision Details / Trade Brief trigger */}
        {grokDecision && (
          <button
            onClick={() => setShowTradeBrief(true)}
            className="mb-4 w-full p-4 rounded-xl bg-gradient-to-br from-neon-purple/10 to-neon-cyan/10 border border-neon-purple/30 text-left hover:border-neon-purple/60 transition-colors group"
          >
            <div className="flex items-center gap-2 mb-3">
              <Brain className="w-5 h-5 text-neon-purple" strokeWidth={2} />
              <h4 className="font-semibold text-white">Grok AI Decision</h4>
              <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                grokDecision.action === "LONG"
                  ? "bg-neon-green/20 text-neon-green"
                  : grokDecision.action === "SHORT"
                  ? "bg-neon-red/20 text-neon-red"
                  : "bg-neon-orange/20 text-neon-orange"
              }`}>
                {grokDecision.action}
              </span>
              <span className="ml-auto text-[11px] font-mono text-neon-cyan flex items-center gap-1">
                Trade Brief <ExternalLink className="w-3 h-3 group-hover:translate-x-0.5 transition-transform" strokeWidth={2} />
              </span>
            </div>
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div>
                <p className="text-text-muted text-[10px] uppercase">Pred. Spot</p>
                <p className="font-mono font-semibold text-neon-cyan">₹{(predictedSpot ?? grokDecision.predicted_spot)?.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 }) || "—"}</p>
              </div>
              <div>
                <p className="text-text-muted text-[10px] uppercase">Confidence</p>
                <p className="font-mono font-semibold text-white">{grokConfidenceLabel}</p>
              </div>
              <div>
                <p className="text-text-muted text-[10px] uppercase">Horizon</p>
                <p className="font-mono font-semibold text-white">{grokDecision.time_horizon_minutes || "—"} min</p>
              </div>
            </div>
            {finalSummary && (
              <p className="text-sm text-text-secondary mt-2 line-clamp-2">{finalSummary}</p>
            )}
          </button>
        )}

        {/* Last Scan Info */}
        <div className="flex items-center justify-between text-xs text-text-muted pt-3 border-t border-glass-border">
          <span>Last AI Scan: {lastScan}</span>
          <span>Scan Time: {scanDuration ? `${scanDuration}ms` : "—"}</span>
        </div>

        {/* Refresh Button */}
        <motion.button
          onClick={() => mutate()}
          whileHover={{ scale: 1.02 }}
          whileTap={{ scale: 0.98 }}
          className="w-full py-3 rounded-xl bg-gradient-to-r from-neon-purple to-neon-cyan text-true-black font-bold text-lg shadow-glow-purple transition-all duration-300 flex items-center justify-center gap-2 mt-4"
        >
          <RefreshCw className="w-5 h-5" strokeWidth={2.5} />
          Refresh Signals
        </motion.button>
      </div>
      )}

      {isAnalyzing && (
        <div className="p-8 text-center" role="status" aria-live="polite">
          <motion.div
            animate={{ rotate: 360 }}
            transition={{ duration: 1.5, repeat: Infinity, ease: "linear" }}
            className="inline-block mb-3"
          >
            <Brain className="w-9 h-9 text-neon-purple" strokeWidth={1.8} />
          </motion.div>
          <p className="font-semibold text-white">AI is analyzing News &amp; 168 Indicators...</p>
          <p className="text-[11px] text-text-secondary mt-1">
            15-minute cycle in progress. Stages run in order: News → Data → Indicators → Risk Check → Execution.
          </p>
        </div>
      )}

      {/* Trade Brief Modal */}
      {showTradeBrief && grokDecision && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-true-black/70 backdrop-blur-sm"
          onClick={() => setShowTradeBrief(false)}
          role="dialog"
          aria-modal="true"
          aria-label="Grok AI Trade Brief"
        >
          <motion.div
            className="w-full max-w-md rounded-2xl border border-neon-purple/30 bg-glass-bg p-5 shadow-glow-purple max-h-[85vh] overflow-y-auto"
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 300, damping: 30 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2">
                <Brain className="w-5 h-5 text-neon-purple" strokeWidth={2} />
                <h3 className="font-semibold text-white text-lg">Trade Brief</h3>
              </div>
              <button
                onClick={() => setShowTradeBrief(false)}
                className="p-2 rounded-lg hover:bg-white/5 transition-colors"
                aria-label="Close"
              >
                <X className="w-5 h-5 text-text-muted" strokeWidth={2} />
              </button>
            </div>

            {/* Header: action + confidence */}
            <div className="flex items-center gap-3 mb-4">
              <span className={`px-3 py-1 rounded-lg text-sm font-bold ${
                grokDecision.action === "LONG"
                  ? "bg-neon-green/20 text-neon-green"
                  : grokDecision.action === "SHORT"
                  ? "bg-neon-red/20 text-neon-red"
                  : "bg-neon-orange/20 text-neon-orange"
              }`}>
                {grokDecision.action}
              </span>
              <span className="text-sm text-text-muted">Confidence:</span>
              <span className="font-mono font-semibold text-white text-sm">{grokConfidenceLabel}</span>
            </div>

            {/* Predicted Spot Target */}
            <div className="p-3 rounded-xl bg-neon-cyan/5 border border-neon-cyan/20 mb-3">
              <div className="flex items-center gap-2">
                <Target className="w-4 h-4 text-neon-cyan" strokeWidth={2} />
                <p className="text-[11px] text-text-muted uppercase tracking-wider">Predicted Spot Target</p>
              </div>
              <p className="font-mono font-bold text-neon-cyan text-2xl mt-1">
                ₹{(predictedSpot ?? grokDecision.predicted_spot)?.toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 }) || "—"}
              </p>
            </div>

            {/* Trigger Condition */}
            {triggerCondition && (
              <div className="p-3 rounded-xl bg-neon-purple/5 border border-neon-purple/20 mb-3">
                <p className="text-[11px] text-text-muted uppercase tracking-wider mb-1">Trigger Condition</p>
                <p className="text-sm text-white leading-relaxed">{triggerCondition}</p>
              </div>
            )}

            {/* Order levels */}
            <div className="grid grid-cols-2 gap-2 mb-3">
              {(grokDecision.strike != null) && (
                <div className="p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <p className="text-text-muted text-[10px] uppercase">Strike</p>
                  <p className="font-mono font-semibold text-white text-sm">₹{grokDecision.strike.toLocaleString()}</p>
                </div>
              )}
              {(grokDecision.entry != null) && (
                <div className="p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <p className="text-text-muted text-[10px] uppercase">Entry</p>
                  <p className="font-mono font-semibold text-white text-sm">₹{grokDecision.entry.toFixed(2)}</p>
                </div>
              )}
              {(grokDecision.target != null) && (
                <div className="p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <p className="text-text-muted text-[10px] uppercase">Target</p>
                  <p className="font-mono font-semibold text-neon-green text-sm">₹{grokDecision.target.toFixed(2)}</p>
                </div>
              )}
              {(grokDecision.sl != null) && (
                <div className="p-2.5 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <p className="text-text-muted text-[10px] uppercase">Stop Loss</p>
                  <p className="font-mono font-semibold text-neon-red text-sm">₹{grokDecision.sl.toFixed(2)}</p>
                </div>
              )}
            </div>

            {grokDecision.time_horizon_minutes ? (
              <div className="flex items-center gap-2 mb-3 text-sm">
                <Clock className="w-4 h-4 text-text-muted" strokeWidth={2} />
                <span className="text-text-muted">Time horizon: {grokDecision.time_horizon_minutes} min</span>
              </div>
            ) : null}

            {/* Reasoning blocks */}
            <div className="space-y-2.5">
              {technicalReason && (
                <div className="flex gap-2 p-3 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <span className="text-base leading-none mt-0.5" role="img" aria-label="Technical">📊</span>
                  <div className="min-w-0">
                    <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Technical</p>
                    <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{technicalReason}</p>
                  </div>
                </div>
              )}
              {newsReason && (
                <div className="flex gap-2 p-3 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <span className="text-base leading-none mt-0.5" role="img" aria-label="News">📰</span>
                  <div className="min-w-0">
                    <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">News</p>
                    <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{newsReason}</p>
                  </div>
                </div>
              )}
              {riskReason && (
                <div className="flex gap-2 p-3 rounded-lg bg-glass-bg/60 border border-glass-border">
                  <span className="text-base leading-none mt-0.5" role="img" aria-label="Risk">🛡️</span>
                  <div className="min-w-0">
                    <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Risk</p>
                    <p className="text-sm text-text-secondary whitespace-pre-line leading-relaxed">{riskReason}</p>
                  </div>
                </div>
              )}
              {finalSummary && (
                <div className="flex gap-2 p-3 rounded-lg bg-neon-purple/5 border border-neon-purple/20">
                  <ShieldCheck className="w-4 h-4 text-neon-purple mt-0.5 shrink-0" strokeWidth={2} />
                  <div className="min-w-0">
                    <p className="text-[10px] text-text-muted uppercase tracking-wider mb-0.5">Final Summary</p>
                    <p className="text-sm text-white whitespace-pre-line leading-relaxed">{finalSummary}</p>
                  </div>
                </div>
              )}
            </div>
          </motion.div>
        </div>
      )}
    </motion.div>
  );
}
