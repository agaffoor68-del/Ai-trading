"use client";

import { motion } from "framer-motion";
import { TrendingUp } from "lucide-react";

export function MarketWatch() {
  return (
    <motion.section className="glass h-96 bg-black p-4">
      <div>
        <p className="text-white">Market Watch</p>
        <TrendingUp className="text-neon-green" />
      </div>
    </motion.section>
  );
}
