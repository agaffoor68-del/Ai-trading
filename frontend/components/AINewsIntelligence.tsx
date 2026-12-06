"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { AlertCircle, ExternalLink, Newspaper, RefreshCw } from "lucide-react";
import {
  useBrainNews,
  usePipelineNewsSentiment,
  type BrainNewsItem,
} from "@/lib/hooks";

function istClock(iso: string | null): string {
  if (!iso) return "time unknown";
  const value = new Date(iso);
  if (Number.isNaN(value.getTime())) return "time unknown";
  return value.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function relativeTime(iso: string | null, now: number): string {
  if (!iso || !now) return istClock(iso);
  const timestamp = new Date(iso).getTime();
  if (Number.isNaN(timestamp)) return "time unknown";
  const minutes = Math.max(0, Math.floor((now - timestamp) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function toneFor(value: string): string {
  const text = value.toLowerCase();
  if (/(positive|bullish|high)/.test(text)) return "text-neon-green";
  if (/(negative|bearish|blocked)/.test(text)) return "text-neon-red";
  return "text-text-secondary";
}

function readableLabel(label: string): string {
  const clean = label.replace(/_/g, " ").trim();
  return clean ? clean[0].toUpperCase() + clean.slice(1) : "Unavailable";
}

function itemSentiment(item: BrainNewsItem): string {
  const score = Number(item.sentiment_score || 0);
  return `${item.sentiment || "neutral"} ${score > 0 ? "+" : ""}${score}`;
}

/** Live dashboard card backed by stored news rows and the last pipeline run. */
export function AINewsIntelligence() {
  const { items, count, isLoading, isError, error, mutate } = useBrainNews();
  const {
    sentiment,
    runAt,
    isLoading: sentimentLoading,
    mutate: mutatePipeline,
  } = usePipelineNewsSentiment();
  const [now, setNow] = useState(0);

  useEffect(() => {
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);

  const readHeadlines = sentiment?.headlines ?? [];

  return (
    <motion.section
      className="glass rounded-2xl p-4 h-full flex flex-col min-h-[420px]"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <header className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-text-primary">
            <Newspaper className="h-4 w-4 text-neon-cyan" strokeWidth={2} />
            Market News
          </h3>
          <p className="mt-0.5 text-[10px] text-text-muted">
            {isLoading ? "Loading stored headlines..." : `${count} headlines · auto-refresh 3m`}
          </p>
        </div>
        <button
          type="button"
          aria-label="Refresh news"
          title="Refresh news"
          onClick={() => {
            void mutate();
            void mutatePipeline();
          }}
          className="rounded-lg border border-glow-border p-1.5 text-text-muted transition-colors hover:border-glow-border-hover hover:text-neon-cyan"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
        </button>
      </header>

      {/* Stage 1 sentiment, with the headlines the AI actually read. */}
      <div className="mt-3 rounded-xl border border-glow-border bg-card-bg/60 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[10px] uppercase tracking-wider text-text-muted">
            AI news sentiment
          </span>
          <span className={`text-xs font-semibold ${sentiment ? toneFor(sentiment.label) : "text-text-muted"}`}>
            {sentiment
              ? `${readableLabel(sentiment.label)} · ${sentiment.sentiment_score > 0 ? "+" : ""}${sentiment.sentiment_score}`
              : "No run yet"}
          </span>
        </div>
        {sentiment?.reason ? (
          <p className="mt-1.5 line-clamp-2 text-[11px] text-text-secondary">{sentiment.reason}</p>
        ) : null}
        {runAt ? (
          <p className="mt-1 text-[10px] text-text-muted">Stage 1 at {istClock(runAt)} IST</p>
        ) : null}
        {readHeadlines.length > 0 ? (
          <details className="mt-2">
            <summary className="cursor-pointer list-none text-[10px] text-neon-cyan [&::-webkit-details-marker]:hidden">
              Based on {readHeadlines.length} headlines the AI read ▾
            </summary>
            <ul className="mt-2 max-h-24 space-y-1 overflow-y-auto pr-1">
              {readHeadlines.map((headline, index) => (
                <li key={`${headline}-${index}`} className="text-[10px] leading-snug text-text-secondary">
                  • {headline}
                </li>
              ))}
            </ul>
          </details>
        ) : (
          !sentimentLoading && (
            <p className="mt-1 text-[10px] text-text-muted">Awaiting Stage 1 pipeline run.</p>
          )
        )}
      </div>

      {/* Stored news rows from GET /api/v1/brain/news, newest first. */}
      <div className="mt-3 max-h-[300px] flex-1 space-y-2 overflow-y-auto pr-1">
        {isError ? (
          <div className="rounded-xl border border-neon-red/30 bg-neon-red/10 p-3 text-center">
            <AlertCircle className="mx-auto h-5 w-5 text-neon-red" />
            <p className="mt-1 text-[11px] text-text-secondary">
              {error || "Could not load news"}
            </p>
            <button
              type="button"
              onClick={() => void mutate()}
              className="mt-2 rounded-lg border border-glow-border px-2 py-1 text-[10px] text-neon-cyan hover:border-glow-border-hover"
            >
              Retry
            </button>
          </div>
        ) : isLoading ? (
          [0, 1, 2].map((index) => (
            <div key={index} className="animate-pulse rounded-xl border border-glow-border p-3">
              <div className="h-2.5 w-full rounded bg-surface-2" />
              <div className="mt-2 h-2 w-2/3 rounded bg-surface-2" />
            </div>
          ))
        ) : items.length === 0 ? (
          <p className="rounded-xl border border-dashed border-glow-border p-4 text-center text-[11px] text-text-muted">
            No headlines in the last 7 days. Ingestion runs every 15 minutes.
          </p>
        ) : (
          items.map((item, index) => (
            <article
              key={`${item.url || item.headline}-${index}`}
              className="rounded-xl border border-glow-border bg-card-bg/40 p-2.5 transition-colors hover:border-glow-border-hover"
            >
              <a
                href={item.url}
                target="_blank"
                rel="noopener noreferrer"
                className="group flex items-start gap-1"
              >
                <h4 className="line-clamp-2 text-[11px] font-medium leading-snug text-text-primary group-hover:text-neon-cyan">
                  {item.headline}
                </h4>
                {item.url ? (
                  <ExternalLink className="mt-0.5 h-3 w-3 shrink-0 text-text-muted" />
                ) : null}
              </a>
              {item.summary ? (
                <p className="mt-1 line-clamp-2 text-[10px] leading-snug text-text-secondary">
                  {item.summary}
                </p>
              ) : null}
              <div className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="rounded bg-neon-cyan/10 px-1.5 py-0.5 text-[9px] text-neon-cyan">
                  {item.source}
                </span>
                <span className="text-[9px] text-text-muted">
                  {relativeTime(item.published_at, now)} · {item.region}
                </span>
                <span className={`text-[9px] ${toneFor(item.sentiment || "neutral")}`}>
                  {itemSentiment(item)}
                </span>
                {item.impact === "high" ? (
                  <span className="rounded bg-neon-red/10 px-1.5 py-0.5 text-[9px] text-neon-red">
                    high impact
                  </span>
                ) : null}
              </div>
            </article>
          ))
        )}
      </div>
    </motion.section>
  );
}
