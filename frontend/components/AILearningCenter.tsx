"use client";

import { useEffect, useState } from "react";
import { useAISignals } from "@/lib/hooks";
import { motion } from "framer-motion";

// AI Learning Center with genuine learning data from backend
// Displays: historical analysis, strategy performance, signal accuracy, win/loss statistics, backtesting status, learning progress

interface LearningReport {
  id: string;
  decision_id: string;
  symbol: string;
  outcome: "win" | "loss" | "no_trade";
  pnl: number;
  r_multiple: number;
  plan_followed: boolean;
  lessons: string[];
  suggestions: string[];
  created_at: string;
}

interface LearningStats {
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate: number;
  total_pnl: number;
  average_r_multiple: number;
  best_trade: number;
  worst_trade: number;
}

export function AILearningCenter() {
  const { signals, isLoading, isError, error } = useAISignals();
  const [reports, setReports] = useState<LearningReport[]>([]);
  const [stats, setStats] = useState<LearningStats>({
    total_trades: 0,
    winning_trades: 0,
    losing_trades: 0,
    win_rate: 0,
    total_pnl: 0,
    average_r_multiple: 0,
    best_trade: 0,
    worst_trade: 0,
  });
  const [isLoadingReports, setIsLoadingReports] = useState(true);
  const [hasError, setHasError] = useState(false);

  useEffect(() => {
    // Fetch learning reports from the backend
    async function fetchReports() {
      setIsLoadingReports(true);
      setHasError(false);
      setReports([]);
      setStats({
        total_trades: 0,
        winning_trades: 0,
        losing_trades: 0,
        win_rate: 0,
        total_pnl: 0,
        average_r_multiple: 0,
        best_trade: 0,
        worst_trade: 0,
      });

      try {
        const response = await fetch("/api/v1/brain/learning/reports", {
          method: "GET",
          headers: {
            "Content-Type": "application/json",
          },
        });

        if (!response.ok) {
          throw new Error("Learning reports endpoint returned " + response.status);
        }

        const data = await response.json();
        
        if (data && Array.isArray(data.reports)) {
          const reportList = data.reports as LearningReport[];
          setReports(reportList);
          
          // Calculate statistics
          const total = reportList.length;
          const winning = reportList.filter((r) => r.outcome === "win").length;
          const losing = reportList.filter((r) => r.outcome === "loss").length;
          const winRate = total > 0 ? (winning / total * 100).toFixed(1) : 0;
          const totalPnl = reportList.reduce((sum: number, r: LearningReport) => sum + r.pnl, 0);
          const avgRMultiple = total > 0 
            ? reportList.reduce((sum: number, r: LearningReport) => sum + r.r_multiple, 0) / total 
            : 0;
          const bestTrade = total > 0 
            ? Math.max(...reportList.map((r: LearningReport) => r.pnl), 0) 
            : 0;
          const worstTrade = total > 0 
            ? Math.min(...reportList.map((r: LearningReport) => r.pnl), 0) 
            : 0;
          
          setStats({
            total_trades: total,
            winning_trades: winning,
            losing_trades: losing,
            win_rate: parseFloat(winRate),
            total_pnl: totalPnl,
            average_r_multiple: parseFloat(avgRMultiple.toFixed(2)),
            best_trade,
            worst_trade,
          });
        } else {
          // No reports available - show empty state with guidance
          setReports([]);
        }
      } catch (err) {
        console.error("Failed to fetch learning reports:", err);
        setHasError(true);
        setReports([]);
      } finally {
        setIsLoadingReports(false);
      }
    }

    void fetchReports();

    // Refetch periodically
    const interval = setInterval(() => {
      void fetchReports();
    }, 300000); // Every 5 minutes
    
    return () => clearInterval(interval);
  }, []);

  if (isLoadingReports) {
    return (
      <motion.div
        className="glass rounded-2xl border border-glow-border overflow-hidden h-full"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div className="p-8 text-center text-text-muted">
          <Loader2 className="w-8 h-8 mx-auto mb-3 text-neon-cyan animate-spin" strokeWidth={2} />
          <p className="font-medium text-white">Loading learning data...</p>
        </div>
      </motion.div>
    );
  }

  if (hasError && reports.length === 0) {
    return (
      <motion.div
        className="glass rounded-2xl border border-glow-border overflow-hidden h-full"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div className="p-8 text-center text-text-muted">
          <AlertCircle className="h-10 w-10 text-neon-red" strokeWidth={2} />
          <p className="font-medium text-white">Learning data load failed</p>
          <p className="text-sm">Showing empty state</p>
        </div>
      </motion.div>
    );
  }

  return (
    <motion.div
      className="glass rounded-2xl border border-glow-border overflow-hidden h-full"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <div className="p-4 border-b border-glow-border bg-card-bg/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Brain className="w-4 h-4 text-neon-cyan" strokeWidth={2} />
            <span className="font-semibold text-white">AI Learning Center</span>
          </div>
          <div className="flex items-center gap-2 text-sm text-text-muted">
            <span className="px-2 py-0.5 rounded bg-card-bg text-text-secondary">
              {stats.total_trades} trades
            </span>
          </div>
        </div>
      </div>

      <div className="p-4 h-80 overflow-y-auto">
        {/* Stats Summary */}
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Total Trades</p>
            <p className="font-mono font-semibold text-white text-lg">{stats.total_trades}</p>
          </div>
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Win Rate</p>
            <p className={`font-mono font-semibold ${stats.win_rate > 50 ? "text-neon-green" : stats.win_rate < 50 ? "text-neon-red" : "text-neon-orange"} text-lg`}>
              {stats.win_rate.toFixed(1)}%
            </p>
          </div>
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Total P&L</p>
            <p className={`font-mono font-semibold ${stats.total_pnl >= 0 ? "text-neon-green" : "text-neon-red"} text-lg`}>
              ₹{stats.total_pnl.toFixed(2)}
            </p>
          </div>
          <div className="glass rounded-xl border border-glow-border p-3">
            <p className="text-[10px] text-text-secondary uppercase tracking-winner">Avg R-Multiple</p>
            <p className={`font-mono font-semibold text-neon-cyan text-lg`}>
              {stats.average_r_multiple.toFixed(2)}
            </p>
          </div>
        </div>
        
        {/* Trade History */}
        <div className="space-y-3 mb-4">
          {reports.length === 0 ? (
            <div className="p-8 text-center text-text-muted">
              <p className="text-text-secondary">No trade history yet</p>
              <p className="text-sm">Execute trades to generate learning reports</p>
            </div>
          ) : (
            reports.slice(0, 10).map((report) => {
              const outcomeClass = `bg-${report.outcome}-${report.outcome === "win" ? "10" : report.outcome === "loss" ? "5" : "10"}/20`;
              const outcomeText = report.outcome === "win" ? "WIN" : report.outcome === "loss" ? "LOSS" : "NO_TRADE";
              
              return (
                <div
                  key={report.id}
                  className={`flex items-start gap-3 rounded-xl px-3 py-2 hover:bg-card-bg/50 transition-colors ${outcomeClass}`}
                >
                  <span className={`w-2 h-2 rounded-full ${report.outcome === "win" ? "bg-neon-green" : report.outcome === "loss" ? "bg-neon-red" : "bg-neon-orange"}`} />
                  <div className="flex-1 min-w-0">
                    <p className={`font-medium text-sm text-white break-all`}>{report.symbol || "NIFTY"}</p>
                    <p className="text-[10px] text-text-secondary">{report.lessons.length > 0 ? report.lessons[0] : "No lessons yet"}</p>
                  </div>
                  <div className="text-right text-xs">
                    <span className={`${report.outcome === "win" ? "text-neon-green" : report.outcome === "loss" ? "text-neon-red" : "text-neon-orange"}`}>
                      {report.pnl >= 0 ? "+" : ""}{report.pnl.toFixed(2)}
                    </span>
                    <span className="mx-2">|</span>
                    <span>{report.r_multiple.toFixed(2)}R</span>
                  </div>
                </div>
              );
            })
          )}
        </div>
        
        {/* Learning Progress */}
        {stats.total_trades > 0 && (
          <div className="mt-4 p-3 rounded-xl border border-glow-border/50">
            <p className="text-[10px] text-text-secondary uppercase tracking-wider">Learning Progress</p>
            <div className="mt-2">
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <p className="text-white">Win Rate</p>
                  <p className="font-mono font-semibold text-neon-green">{stats.win_rate.toFixed(1)}%</p>
                </div>
                <div>
                  <p className="text-white">Profit Factor</p>
                  <p className={`font-mono ${stats.total_pnl >= 0 ? "text-neon-green" : "text-neon-red"} font-semibold}`>
                    {stats.total_pnl >= 0 ? "+" : ""}{stats.total_pnl.toFixed(0).toLocaleString()}
                  </p>
                </div>
                <div>
                  <p className="text-white">Best Trade</p>
                  <p className={`font-mono text-neon-green font-semibold`}>₹{stats.best_trade.toFixed(2)}</p>
                </div>
                <div>
                  <p className="text-white">Worst Trade</p>
                  <p className={`font-mono text-neon-red font-semibold`}>₹{stats.worst_trade.toFixed(2)}</p>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </motion.div>
  );
}
