"use client";

import { motion } from "framer-motion";
import { Sidebar, SidebarProvider } from "./Sidebar";
import { Header } from "./Header";
import { HeroBanner } from "./HeroBanner";
import { MarketWatch } from "./MarketWatch";
import { CandlestickChart } from "./CandlestickChart";
import { SymbolProvider, useSelectedSymbol } from "@/lib/symbol-context";
import { OptionsChain } from "./OptionsChain";
import { AISignalCard } from "./AISignalCard";
import { OrderTicket } from "./OrderTicket";
import { BrainAnimation } from "./BrainAnimation";
import { TechnicalAnalysisPanel } from "./TechnicalAnalysisPanel";
import { AINewsIntelligence } from "./AINewsIntelligence";
import { AILearningCenter } from "./AILearningCenter";
import { DashboardErrorBoundary } from "./DashboardErrorBoundary";

function MainChart() {
  const { selectedSymbol } = useSelectedSymbol();
  return <CandlestickChart symbol={selectedSymbol} height={340} />;
}

export function DashboardLayout() {
  return (
    <DashboardErrorBoundary>
      <SymbolProvider>
      <SidebarProvider>
      <div className="min-h-screen bg-[--background] text-[--foreground]">
      {/* Sidebar */}
      <Sidebar />
      
      {/* Main Content */}
      <div className="w-full lg:ml-64 min-h-screen flex flex-col">
        {/* Header */}
        <Header />
        
        {/* Page Content */}
        <main className="flex-1 p-4 md:p-8 lg:p-10 pt-20 lg:pt-24 space-y-6">
          {/* Hero Banner */}
          <HeroBanner />
          
          {/* Row: responsive grid */}
          <div className="w-full grid grid-cols-1 lg:grid-cols-12 gap-6">
            
            {/* Column 1: Market Watch (full width on mobile, spans 4 cols on desktop) */}
            <div className="lg:col-span-4 card glass panel">
              <MarketWatch />
            </div>
            
            {/* Column 2: Chart (spans 6 cols on desktop, full width on mobile) */}
            <div className="lg:col-span-8 card glass panel">
              <MainChart />
            </div>
            
            {/* Column 3: AI Signal + Technical Analysis + News + Learning + Order Ticket + Brain Animation (spans 12 cols on desktop, full width on mobile) */}
            <div className="lg:col-span-12 card glass panel space-y-4">
              <div className="flex flex-col lg:flex-row gap-4">
                <div className="lg:w-1/6 space-y-4">
                  <AISignalCard />
                </div>
                <div className="lg:w-1/6 space-y-4">
                  <TechnicalAnalysisPanel />
                </div>
                <div className="lg:w-1/6 space-y-4">
                  <AINewsIntelligence />
                </div>
                <div className="lg:w-1/6 space-y-4">
                  <AILearningCenter />
                </div>
                <div className="lg:w-1/6 space-y-4">
                  <OrderTicket />
                </div>
                <div className="lg:w-1/6 space-y-4">
                  <BrainAnimation 
                    className="glass rounded-2xl border border-glow-border p-4 bg-card-bg/50"
                    aiActive={true}
                    speed={1}
                  />
                </div>
              </div>
            </div>
            
          </div>
        </main>
      </div>
    </div>
    </SidebarProvider>
    </SymbolProvider>
    </DashboardErrorBoundary>
  );
}
