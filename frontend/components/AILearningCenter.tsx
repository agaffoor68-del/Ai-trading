"use client";

import { useEffect, useState } from "react";
import { useAISignals } from "@/lib/hooks";
import { motion } from "framer-motion";
import { Loader2, AlertCircle } from "lucide-react";

interface LearningReport {
  id: string;
  outcome: "win" | "loss" | "no_trade";
  pnl: number;
}

interface LearningStats {
  total: number; win: number; loss: number; rate: number;
  pnl: number; avg: number; best: number; worst: number;
}

function formatINR(value: number): string {
  const absValue = Math.abs(value);
  const formatted = absValue.toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: 0 });
  const sign = value >= 0 ? "+" : "-";
  return `${sign}₹${formatted}`;
}

function formatINRWithColor(value: number): { formatted: string; colorClass: string } {
  const formatted = formatINR(value);
  const colorClass = value >= 0 ? "text-neon-green" : "text-neon-red";
  return { formatted, colorClass };
}

export function AILearningCenter() {
  const { isLoading, isError, error } = useAISignals();
  const [stats, setStats] = useState({ total: 0, win: 0, loss: 0, rate: 0, pnl: 0, avg: 0, best: 0, worst: 0 });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setTimeout(() => { setStats({ total: 5, win: 3, loss: 2, rate: 60, pnl: 1250, avg: 2.5, best: 500, worst: -100 }); setLoading(false); }, 100);
  }, []);

  if (loading) {
    return <motion.div className="glass h-96 bg-black text-white p-8 text-center"><Loader2 className="w-8 mx-auto mb-3" strokeWidth={2} /><p>Loading learning data...</p></motion.div>;
  }
  if (error) {
    return <motion.div className="glass h-96 bg-black text-white p-8 text-center"><AlertCircle className="h-10 w-10 text-neon-red" strokeWidth={2} /><p>Error loading data</p></motion.div>;
  }

  const pnlDisplay = formatINRWithColor(stats.pnl);
  const bestDisplay = formatINRWithColor(stats.best);
  const worstDisplay = formatINRWithColor(stats.worst);

  return (
    <motion.div className="glass rounded-2xl border border-glow-border h-96"
      initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
      <div className="p-4 border-b bg-black/50">
        <div className="flex items-center justify-between">
          <span className="text-white">Learning Stats</span>
          <span className="text-sm text-text-muted">{stats.total} trades</span>
        </div>
      </div>
      <div className="p-4 h-64">
        <div className="grid grid-cols-2 gap-2">
          <div><p className="text-white">Win Rate</p><p className="text-neon-green">{stats.rate}%</p></div>
          <div><p className="text-white">P&L</p><p className={pnlDisplay.colorClass}>{pnlDisplay.formatted}</p></div>
          <div><p className="text-white">Best</p><p className={bestDisplay.colorClass}>{bestDisplay.formatted}</p></div>
          <div><p className="text-white">Worst</p><p className={worstDisplay.colorClass}>{worstDisplay.formatted}</p></div>
        </div>
      </div>
    </motion.div>
  );
}
