"use client";

import { motion } from "framer-motion";
import { Check, X, Loader2, Circle, ShieldCheck, Newspaper, Database, BarChart3, Target, Send } from "lucide-react";
import useSWR from "swr";
import { createFetcher } from "@/lib/hooks";

type StageStatus = "ok" | "blocked" | "failed" | "skipped";

interface Stage {
  stage: string;
  status: StageStatus;
  detail?: Record<string, unknown>;
  duration_ms?: number;
}

interface PipelineResult {
  decision_id: string;
  action: string;
  final_direction: string;
  has_trade: boolean;
  no_trade_reason?: string | null;
  stopped_at?: string | null;
  stages: Stage[];
  created_at?: string;
}

const STAGE_META = [
  { key: "news_sentiment", label: "News", Icon: Newspaper },
  { key: "market_data", label: "Data", Icon: Database },
  { key: "indicator_consensus", label: "Indicators", Icon: BarChart3 },
  { key: "trade_confirmation", label: "Risk Check", Icon: Target },
  { key: "execution", label: "Execution", Icon: Send },
] as const;

function stateOf(stage?: Stage): "done" | "blocked" | "running" | "pending" {
  if (!stage) return "pending";
  if (stage.status === "ok") return "done";
  if (stage.status === "blocked" || stage.status === "failed") return "blocked";
  return "running";
}

function reasonOf(stage?: Stage): string {
  if (!stage) return "Not reached";
  const detail = stage.detail || {};
  const reason = detail.reason;
  if (typeof reason === "string") return reason;
  if (Array.isArray(reason)) return reason.join(", ");
  const reasons = detail.reasons;
  if (Array.isArray(reasons)) return reasons.join(", ");
  if (stage.status === "ok") return "Passed";
  if (stage.status === "blocked") return "Blocked";
  if (stage.status === "failed") return "Failed";
  return "Waiting";
}

/** Stage-by-stage view of the strict 5-stage pipeline on the Grok AI Radar. */
export function PipelineChecklist() {
  const { data, isLoading } = useSWR<{ result: PipelineResult | null }>(
    "/api/v1/brain/pipeline/last",
    createFetcher<{ result: PipelineResult | null }>("/api/v1/brain/pipeline/last"),
    { refreshInterval: 10000, revalidateOnFocus: true, dedupingInterval: 5000 }
  );

  const result = data?.result || null;
  const byKey = new Map((result?.stages || []).map((s) => [s.stage, s]));

  return (
    <div className="mb-4 p-3 rounded-xl bg-card-bg/60 border border-glow-border">
      <div className="flex items-center justify-between mb-2">
        <p className="text-[11px] text-text-muted uppercase tracking-wider flex items-center gap-1.5">
          <ShieldCheck className="w-3.5 h-3.5 text-neon-purple" />
          Strict Pipeline
        </p>
        {result && (
          <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
            result.has_trade
              ? "bg-neon-green/15 text-neon-green"
              : "bg-neon-orange/15 text-neon-orange"
          }`}>
            {result.has_trade ? result.final_direction : "NO_TRADE"}
          </span>
        )}
        {isLoading && <Loader2 className="w-3.5 h-3.5 animate-spin text-text-muted" />}
      </div>

      <div className="flex flex-wrap items-center gap-x-1 gap-y-2">
        {STAGE_META.map(({ key, label, Icon }, index) => {
          const stage = byKey.get(key);
          const state = stateOf(stage);
          return (
            <div key={key} className="flex items-center gap-1">
              {index > 0 && <span className="text-text-muted text-[10px]">›</span>}
              <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={{ delay: index * 0.05 }}
                title={reasonOf(stage)}
                className={`flex items-center gap-1 px-2 py-1 rounded-lg border text-[10px] ${
                  state === "done"
                    ? "bg-neon-green/10 border-neon-green/30 text-neon-green"
                    : state === "blocked"
                      ? "bg-neon-red/10 border-neon-red/30 text-neon-red"
                      : state === "running"
                        ? "bg-neon-cyan/10 border-neon-cyan/30 text-neon-cyan"
                        : "bg-glass-bg/50 border-glass-border text-text-muted"
                }`}
              >
                {state === "done" ? <Check className="w-3 h-3" strokeWidth={3} />
                  : state === "blocked" ? <X className="w-3 h-3" strokeWidth={3} />
                    : state === "running" ? <Loader2 className="w-3 h-3 animate-spin" />
                      : <Circle className="w-2.5 h-2.5" />}
                <Icon className="w-3 h-3" />
                <span>{label}</span>
              </motion.div>
            </div>
          );
        })}
      </div>

      {result?.no_trade_reason && (
        <p className="text-[11px] text-neon-red mt-2">
          Stopped at {result.stopped_at || "pipeline"}: {result.no_trade_reason}
        </p>
      )}
      {!result && !isLoading && (
        <p className="text-[11px] text-text-muted mt-2">
          Awaiting first pipeline run.
        </p>
      )}
    </div>
  );
}

export default PipelineChecklist;
