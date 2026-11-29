"use client";

import { useEffect, useState } from "react";
import { useAISignals } from "@/lib/hooks";
import { motion } from "framer-motion";
import { AlertCircle } from "lucide-react";

interface NewsItem { id: string; title: string; sentiment: "positive" | "negative" | "neutral"; }

export function AINewsIntelligence() {
  const { isLoading, isError, error } = useAISignals();
  const [items, setItems] = useState<NewsItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setTimeout(() => { setItems([{ id: "1", title: "NIFTY rises", sentiment: "positive" }]); setLoading(false); }, 100);
  }, []);

  if (loading) {
    return <motion.div className="glass h-96 text-white p-8"><p>Loading news...</p></motion.div>;
  }
  if (isError) {
    return <motion.div className="glass text-white text-center"><AlertCircle className="h-8 w-8" strokeWidth={2} /><p>Error loading news</p></motion.div>;
  }

  return (
    <motion.div className="glass rounded-2xl p-4"
      initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
      <p>News: {items.length > 0 ? items[0].title : "No news"}</p>
    </motion.div>
  );
}
