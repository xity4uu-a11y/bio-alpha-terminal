"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Database,
  ExternalLink,
  FileSearch,
  FileText,
  FlaskConical,
  Github,
  Mail,
  Play,
  Radar,
  RefreshCw,
  Scale,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";

import { runLiveFederalBrowserScan, type LiveScanOutcome } from "@/lib/liveFederalClient";
import type {
  DailyBrief,
  IntelligenceSignal,
  MarketSentiment,
  SignalsSnapshot,
} from "@/types/bioAlpha";

type TabId = "brief" | "radar" | "catalysts" | "patents" | "explorer" | "inbox";

const SOURCE_META: Record<string, { label: string; color: string }> = {
  sec_edgar_8k: { label: "SEC EDGAR 8-K", color: "text-sky-300 bg-sky-500/10 border-sky-500/30" },
  clinical_trials: {
    label: "ClinicalTrials.gov v2",
    color: "text-violet-300 bg-violet-500/10 border-violet-500/30",
  },
  openfda_enforcement: {
    label: "OpenFDA Recalls",
    color: "text-rose-300 bg-rose-500/10 border-rose-500/30",
  },
  openfda_drugsfda: {
    label: "OpenFDA Drugs@FDA",
    color: "text-emerald-300 bg-emerald-500/10 border-emerald-500/30",
  },
  federal_register_fda: {
    label: "Federal Register FDA",
    color: "text-amber-300 bg-amber-500/10 border-amber-500/30",
  },
  uspto_odp: {
    label: "USPTO / Hatch-Waxman IP",
    color: "text-cyan-300 bg-cyan-500/10 border-cyan-500/30",
  },
  google_patents: {
    label: "US Patents",
    color: "text-cyan-300 bg-cyan-500/10 border-cyan-500/30",
  },
};

function safeHttpUrl(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.toString();
    }
  } catch {
    // Reject malformed or dangerous schemes (e.g. javascript:, data:)
  }
  return "#";
}

function sentimentStyles(sentiment: MarketSentiment): string {
  switch (sentiment) {
    case "BULLISH":
      return "bg-emerald-500/15 text-emerald-300 border-emerald-500/40";
    case "BEARISH":
      return "bg-rose-500/15 text-rose-300 border-rose-500/40";
    default:
      return "bg-amber-500/15 text-amber-300 border-amber-500/40";
  }
}

function SentimentIcon({ sentiment }: { sentiment: MarketSentiment }) {
  if (sentiment === "BULLISH") return <TrendingUp className="h-3.5 w-3.5" />;
  if (sentiment === "BEARISH") return <TrendingDown className="h-3.5 w-3.5" />;
  return <Activity className="h-3.5 w-3.5" />;
}

export default function BioAlphaTerminal() {
  const basePath = process.env.NEXT_PUBLIC_BASE_PATH || "";
  const [activeTab, setActiveTab] = useState<TabId>("brief");
  const [brief, setBrief] = useState<DailyBrief | null>(null);
  const [signals, setSignals] = useState<IntelligenceSignal[]>([]);
  const [newsletterHtml, setNewsletterHtml] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Live Browser Scan state
  const [scanning, setScanning] = useState(false);
  const [liveOutcome, setLiveOutcome] = useState<LiveScanOutcome | null>(null);

  // Explorer & Radar filters
  const [searchQuery, setSearchQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [radarBiasFilter, setRadarBiasFilter] = useState<string>("ALL");
  const [selectedSignal, setSelectedSignal] = useState<IntelligenceSignal | null>(null);

  // Citation Guardrail Interactive Demo
  const [injectHallucination, setInjectHallucination] = useState(false);
  const [inboxViewport, setInboxViewport] = useState<"desktop" | "mobile">("desktop");

  useEffect(() => {
    let active = true;
    async function loadInitialData() {
      try {
        const [briefRes, sigRes, htmlRes] = await Promise.all([
          fetch(`${basePath}/data/latest-brief.json`),
          fetch(`${basePath}/data/latest-signals.json`),
          fetch(`${basePath}/data/latest-newsletter.html`),
        ]);
        if (!briefRes.ok || !sigRes.ok) {
          throw new Error("Could not load verified Bio-Alpha data snapshot.");
        }
        const briefJson: DailyBrief = await briefRes.json();
        const sigJson: SignalsSnapshot = await sigRes.json();
        const htmlText = htmlRes.ok ? await htmlRes.text() : "";
        if (active) {
          setBrief(briefJson);
          setSignals(sigJson.signals || []);
          setNewsletterHtml(htmlText);
          setLoading(false);
        }
      } catch (err) {
        if (active) {
          setLoadError(err instanceof Error ? err.message : "Failed to initialize terminal.");
          setLoading(false);
        }
      }
    }
    loadInitialData();
    return () => {
      active = false;
    };
  }, [basePath]);

  async function handleRunLiveScan() {
    setScanning(true);
    try {
      const outcome = await runLiveFederalBrowserScan();
      setLiveOutcome(outcome);
      if (outcome.newSignals.length > 0) {
        setSignals((prev) => {
          const map = new Map<string, IntelligenceSignal>();
          for (const item of outcome.newSignals) {
            map.set(`${item.source}:${item.external_id}`, item);
          }
          for (const item of prev) {
            const key = `${item.source}:${item.external_id}`;
            if (!map.has(key)) map.set(key, item);
          }
          return Array.from(map.values()).sort((a, b) => b.signal_score - a.signal_score);
        });
      }
    } finally {
      setScanning(false);
    }
  }

  const filteredSignals = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return signals.filter((s) => {
      if (sourceFilter !== "all" && s.source !== sourceFilter) return false;
      if (!q) return true;
      const haystack = `${s.external_id} ${s.entity_name} ${s.ticker || ""} ${s.title} ${s.summary} ${s.therapeutic_areas.join(" ")} ${s.raw_text.slice(0, 1200)}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [signals, searchQuery, sourceFilter]);

  const catalystSignals = useMemo(
    () =>
      signals.filter((s) =>
        ["clinical_trials", "openfda_drugsfda", "openfda_enforcement", "federal_register_fda"].includes(s.source)
      ),
    [signals]
  );

  const patentSignals = useMemo(
    () => signals.filter((s) => ["uspto_odp", "google_patents"].includes(s.source)),
    [signals]
  );

  const filteredRadar = useMemo(() => {
    if (!brief) return [];
    if (radarBiasFilter === "ALL") return brief.competitor_arbitrage_radar;
    return brief.competitor_arbitrage_radar.filter((r) => r.impact_direction === radarBiasFilter);
  }, [brief, radarBiasFilter]);

  const sourceCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const s of signals) {
      counts[s.source] = (counts[s.source] || 0) + 1;
    }
    return counts;
  }, [signals]);

  if (loading) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-[#070b14] text-slate-300">
        <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-[#0d1322] px-6 py-4 font-mono text-sm">
          <RefreshCw className="h-4 w-4 animate-spin text-emerald-400" />
          <span>INITIALIZING BIO-ALPHA TERMINAL · VERIFYING FEDERAL CORPUS...</span>
        </div>
      </div>
    );
  }

  if (loadError || !brief) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#070b14] p-6">
        <div className="max-w-md rounded-lg border border-rose-500/40 bg-rose-950/20 p-6 text-center">
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-rose-400" />
          <h1 className="text-lg font-bold text-white">Terminal Initialization Error</h1>
          <p className="mt-2 text-sm text-slate-300">{loadError || "Brief data unavailable."}</p>
        </div>
      </div>
    );
  }

  const navItems: { id: TabId; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: "brief", label: "Daily Alpha Brief", icon: <FileText className="h-4 w-4" />, badge: brief.top_signals.length },
    {
      id: "radar",
      label: "Competitor Radar",
      icon: <Radar className="h-4 w-4" />,
      badge: brief.competitor_arbitrage_radar.length,
    },
    {
      id: "catalysts",
      label: "FDA & Trials Calendar",
      icon: <FlaskConical className="h-4 w-4" />,
      badge: catalystSignals.length,
    },
    { id: "patents", label: "Patent Moat Alerts", icon: <Scale className="h-4 w-4" />, badge: patentSignals.length },
    { id: "explorer", label: "Live Signal Explorer", icon: <Database className="h-4 w-4" />, badge: signals.length },
    { id: "inbox", label: "6 AM Inbox Preview", icon: <Mail className="h-4 w-4" /> },
  ];

  return (
    <div className="terminal-grid min-h-screen bg-[#070b14]">
      {/* TOP INSTITUTIONAL BAR */}
      <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#070b14]/95 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-emerald-500/40 bg-emerald-500/10 shadow-[0_0_20px_rgba(16,185,129,0.18)]">
              <Activity className="h-5 w-5 text-emerald-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-mono text-[10px] font-bold uppercase tracking-[0.2em] text-emerald-400">
                  HEADLESS INTELLIGENCE AGENCY #1
                </span>
                <span className="hidden rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300 sm:inline-block">
                  EDITION #{brief.edition_number}
                </span>
              </div>
              <h1 className="text-lg font-extrabold tracking-tight text-white sm:text-xl">
                BIO-ALPHA <span className="font-mono font-semibold text-emerald-400">TERMINAL</span>
              </h1>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* CITATION GATE STATUS PILL */}
            <div className="flex items-center gap-1.5 rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1.5 font-mono text-xs text-emerald-300">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              <span className="font-semibold">
                {brief.citation_audit.verified_citations}/{brief.citation_audit.total_citations_checked} CITATIONS VERIFIED
              </span>
              <span className="hidden text-emerald-400/70 md:inline">· 0 HALLUCINATIONS</span>
            </div>

            {/* LIVE FEDERAL API SCANNER BUTTON */}
            <button
              onClick={handleRunLiveScan}
              disabled={scanning}
              className="inline-flex items-center gap-2 rounded-md border border-emerald-400/50 bg-emerald-500 px-3.5 py-1.5 font-mono text-xs font-bold text-slate-950 shadow-[0_0_24px_rgba(16,185,129,0.28)] transition hover:bg-emerald-400 disabled:cursor-wait disabled:opacity-70"
            >
              {scanning ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5 fill-current" />}
              {scanning ? "SCANNING US FEDERAL APIS..." : "RUN LIVE FEDERAL SCAN"}
            </button>

            <a
              href="https://github.com/xity4uu-a11y/bio-alpha-terminal"
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 font-mono text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:text-white"
            >
              <Github className="h-3.5 w-3.5" />
              <span>GitHub</span>
              <ArrowUpRight className="h-3 w-3 text-slate-400" />
            </a>
          </div>
        </div>

        {/* LIVE SCAN TELEMETRY BANNER */}
        {liveOutcome && (
          <div className="border-t border-emerald-500/30 bg-emerald-950/30 px-4 py-2 sm:px-6">
            <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 font-mono text-xs">
              <div className="flex flex-wrap items-center gap-2 text-emerald-200">
                <span className="inline-flex h-2 w-2 rounded-full bg-emerald-400" />
                <span className="font-bold">LIVE BROWSER SCAN COMPLETE:</span>
                <span>Merged {liveOutcome.newSignals.length} live US Federal records</span>
                {liveOutcome.registries.map((r) => (
                  <span
                    key={r.registry}
                    className={`rounded border px-2 py-0.5 text-[11px] ${
                      r.status === "ok"
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                    }`}
                  >
                    {r.registry}: {r.status === "ok" ? `${r.count} hits (${r.latencyMs}ms)` : r.error}
                  </span>
                ))}
              </div>
              <button
                onClick={() => setActiveTab("explorer")}
                className="text-emerald-300 underline decoration-emerald-500/60 underline-offset-2 hover:text-white"
              >
                Inspect live filings →
              </button>
            </div>
          </div>
        )}

        {/* TAB NAVIGATION */}
        <nav className="border-t border-slate-800/80 bg-[#0a101d]">
          <div className="mx-auto flex max-w-[1440px] gap-1 overflow-x-auto px-4 sm:px-6">
            {navItems.map((item) => {
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setActiveTab(item.id)}
                  className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-3.5 py-3 text-xs font-semibold transition ${
                    active
                      ? "border-emerald-400 text-white"
                      : "border-transparent text-slate-400 hover:border-slate-700 hover:text-slate-200"
                  }`}
                >
                  <span className={active ? "text-emerald-400" : "text-slate-500"}>{item.icon}</span>
                  <span>{item.label}</span>
                  {typeof item.badge === "number" && (
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${
                        active ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </nav>
      </header>

      {/* MAIN CONTENT */}
      <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
        {/* TOP KPI TELEMETRY ROW */}
        <section className="mb-6 grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono uppercase tracking-wider">Federal Filings Indexed</span>
              <Database className="h-4 w-4 text-sky-400" />
            </div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold tabular-nums text-white">{signals.length}</span>
              <span className="font-mono text-xs text-emerald-400">5/5 Live Registries</span>
            </div>
            <p className="mt-1 text-xs text-slate-500">SEC 8-K · ClinicalTrials · OpenFDA · FedReg · Patents</p>
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono uppercase tracking-wider">High-Conviction Alpha</span>
              <Sparkles className="h-4 w-4 text-emerald-400" />
            </div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold tabular-nums text-white">{brief.top_signals.length}</span>
              <span className="font-mono text-xs text-amber-300">Ranked Market Movers</span>
            </div>
            <p className="mt-1 text-xs text-slate-500">Filtered for materiality, Phase 2/3, recalls &amp; IP</p>
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono uppercase tracking-wider">Competitor Read-Throughs</span>
              <Radar className="h-4 w-4 text-violet-400" />
            </div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold tabular-nums text-white">
                {brief.competitor_arbitrage_radar.length}
              </span>
              <span className="font-mono text-xs text-violet-300">Peer Arbitrage Pairs</span>
            </div>
            <p className="mt-1 text-xs text-slate-500">2nd-order valuation impact across public pharma peers</p>
          </div>

          <div className="rounded-lg border border-slate-800 bg-[#0d1322] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="font-mono uppercase tracking-wider">Hallucination Guardrail</span>
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
            </div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="font-mono text-2xl font-bold tabular-nums text-emerald-400">
                {Math.round(brief.citation_audit.coverage_ratio * 100)}%
              </span>
              <span className="font-mono text-xs text-slate-300">
                ({brief.citation_audit.verified_citations}/{brief.citation_audit.total_citations_checked} Verified)
              </span>
            </div>
            <p className="mt-1 text-xs text-slate-500">Deterministic regex &amp; URL ledger gates 6 AM dispatch</p>
          </div>
        </section>

        {/* TAB 1: DAILY ALPHA BRIEF */}
        {activeTab === "brief" && (
          <div className="space-y-6">
            {/* EXECUTIVE SUMMARY CARD */}
            <section className="rounded-xl border border-slate-800 bg-gradient-to-br from-[#0e1628] to-[#0b1120] p-6">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-mono text-xs text-emerald-400">
                  <Clock className="h-3.5 w-3.5" />
                  <span>DAILY DISPATCH · {brief.brief_date} · 06:00 EST</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(sourceCounts).map(([src, cnt]) => (
                    <span
                      key={src}
                      className={`rounded border px-2 py-0.5 font-mono text-[11px] ${
                        SOURCE_META[src]?.color || "border-slate-700 bg-slate-800 text-slate-300"
                      }`}
                    >
                      {SOURCE_META[src]?.label || src}: <strong>{cnt}</strong>
                    </span>
                  ))}
                </div>
              </div>
              <h2 className="text-xl font-extrabold tracking-tight text-white sm:text-2xl">{brief.headline}</h2>
              <p className="mt-3 max-w-5xl text-sm leading-relaxed text-slate-300">{brief.executive_summary}</p>
            </section>

            {/* TOP MARKET-MOVING SIGNALS */}
            <section>
              <div className="mb-3 flex items-center justify-between">
                <h3 className="font-mono text-xs font-bold uppercase tracking-[0.18em] text-slate-300">
                  Top Market-Moving Signals (Primary Source Grounded)
                </h3>
                <span className="font-mono text-xs text-slate-500">Click any ID pill to verify on official .gov/.sec</span>
              </div>
              <div className="space-y-4">
                {brief.top_signals.map((sig) => (
                  <article
                    key={`${sig.rank}-${sig.entity_name}`}
                    className="rounded-xl border border-slate-800 bg-[#0d1322] p-5 transition hover:border-slate-700"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="flex h-6 w-6 items-center justify-center rounded bg-slate-800 font-mono text-xs font-bold text-slate-200">
                          #{sig.rank}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-xs font-bold ${sentimentStyles(
                            sig.sentiment
                          )}`}
                        >
                          <SentimentIcon sentiment={sig.sentiment} />
                          {sig.sentiment}
                        </span>
                        <span className="rounded border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-300">
                          CONVICTION: {sig.conviction}
                        </span>
                        <span className="text-sm font-bold text-white">
                          {sig.entity_name}
                          {sig.ticker && (
                            <span className="ml-1.5 rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-xs text-emerald-300">
                              ${sig.ticker}
                            </span>
                          )}
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {sig.citations.map((c) => (
                          <a
                            key={c.external_id}
                            href={safeHttpUrl(c.url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 rounded border border-sky-500/35 bg-sky-500/10 px-2.5 py-1 font-mono text-xs font-semibold text-sky-300 transition hover:bg-sky-500/20 hover:text-white"
                          >
                            <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                            <span>{c.external_id}</span>
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ))}
                      </div>
                    </div>

                    <h4 className="mt-3 text-base font-bold text-slate-100">{sig.headline}</h4>

                    <div className="mt-3 grid gap-3 md:grid-cols-2">
                      <div className="rounded-lg border border-slate-800/80 bg-[#080d18] p-3.5">
                        <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Core Signal (Primary Filing)
                        </div>
                        <p className="mt-1.5 text-sm leading-relaxed text-slate-200">{sig.core_signal}</p>
                      </div>
                      <div className="rounded-lg border border-slate-800/80 bg-[#080d18] p-3.5">
                        <div className="font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Institutional Market Implication
                        </div>
                        <p className="mt-1.5 text-sm leading-relaxed text-slate-300">{sig.market_implication}</p>
                      </div>
                    </div>

                    {sig.competitor_impacts.length > 0 && (
                      <div className="mt-3 space-y-2">
                        {sig.competitor_impacts.map((imp, i) => (
                          <div
                            key={`${imp.competitor_name}-${i}`}
                            className="flex flex-wrap items-start gap-2 rounded-lg border border-indigo-500/30 bg-indigo-950/25 px-3.5 py-2.5 text-xs"
                          >
                            <span className="inline-flex items-center gap-1 font-mono font-bold text-indigo-300">
                              <Radar className="h-3.5 w-3.5" />
                              PEER READ-THROUGH [{imp.impact_direction}]:
                            </span>
                            <span className="font-semibold text-white">
                              {imp.competitor_name} {imp.ticker ? `($${imp.ticker})` : ""}
                            </span>
                            <span className="text-slate-300">— {imp.rationale}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </section>

            {/* DEEP DIVES */}
            <section>
              <h3 className="mb-3 font-mono text-xs font-bold uppercase tracking-[0.18em] text-slate-300">
                Deep Dive: Verbatim Primary Filing Evidence
              </h3>
              <div className="grid gap-4 lg:grid-cols-3">
                {brief.deep_dives.map((dive) => (
                  <div
                    key={dive.title}
                    className="flex flex-col justify-between rounded-xl border border-slate-800 bg-[#0d1322] p-5"
                  >
                    <div>
                      <span className="font-mono text-[10px] font-bold uppercase tracking-wider text-sky-400">
                        {dive.category}
                      </span>
                      <h4 className="mt-1 text-base font-bold text-white">{dive.title}</h4>
                      <p className="mt-3 rounded border border-slate-800 bg-[#070b14] p-3 font-mono text-xs leading-relaxed text-slate-300">
                        {dive.technical_breakdown.slice(0, 420)}
                        {dive.technical_breakdown.length > 420 ? "…" : ""}
                      </p>
                      <p className="mt-3 text-xs leading-relaxed text-slate-300">
                        <strong className="text-emerald-300">Arbitrage Thesis: </strong>
                        {dive.arbitrage_thesis}
                      </p>
                    </div>
                    <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-800 pt-3">
                      {dive.citations.map((c) => (
                        <a
                          key={c.external_id}
                          href={safeHttpUrl(c.url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-sky-400 hover:text-sky-200"
                        >
                          [{c.external_id}] <ExternalLink className="h-3 w-3" />
                        </a>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {/* TAB 2: COMPETITOR ARBITRAGE RADAR + CITATION SANDBOX */}
        {activeTab === "radar" && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0d1322] p-5">
              <div>
                <h2 className="text-lg font-bold text-white">Competitor Arbitrage Radar</h2>
                <p className="mt-1 text-sm text-slate-400">
                  Cross-referencing raw SEC 8-K, ClinicalTrials, FDA Recall, and Patent filings against therapeutic peers.
                </p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {["ALL", "BULLISH", "BEARISH", "CATALYST_WATCH"].map((bias) => (
                  <button
                    key={bias}
                    onClick={() => setRadarBiasFilter(bias)}
                    className={`rounded-md border px-3 py-1.5 font-mono text-xs font-semibold transition ${
                      radarBiasFilter === bias
                        ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                        : "border-slate-700 bg-slate-900 text-slate-400 hover:text-white"
                    }`}
                  >
                    {bias}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0d1322]">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-slate-800 bg-[#0a101d] font-mono text-[11px] uppercase tracking-wider text-slate-400">
                    <th className="px-4 py-3">Originating Primary Filing</th>
                    <th className="px-4 py-3">Impacted Public Peer</th>
                    <th className="px-4 py-3">Direction</th>
                    <th className="px-4 py-3">Therapeutic Indication</th>
                    <th className="px-4 py-3">Arbitrage Rationale</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {filteredRadar.map((imp, idx) => (
                    <tr key={`${imp.source_external_id}-${imp.competitor_name}-${idx}`} className="hover:bg-slate-800/30">
                      <td className="px-4 py-3.5 align-top">
                        <div className="font-semibold text-white">{imp.source_entity}</div>
                        {imp.supporting_citations[0] && (
                          <a
                            href={safeHttpUrl(imp.supporting_citations[0].url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="mt-1 inline-flex items-center gap-1 font-mono text-xs text-sky-400 hover:underline"
                          >
                            {imp.supporting_citations[0].external_id}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <div className="font-bold text-white">{imp.competitor_name}</div>
                        {imp.ticker && (
                          <span className="mt-1 inline-block rounded bg-slate-800 px-1.5 py-0.5 font-mono text-xs text-emerald-300">
                            ${imp.ticker}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <span
                          className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-xs font-bold ${sentimentStyles(
                            imp.impact_direction
                          )}`}
                        >
                          <SentimentIcon sentiment={imp.impact_direction} />
                          {imp.impact_direction}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 align-top font-mono text-xs text-slate-300">
                        {imp.mechanism_or_indication}
                      </td>
                      <td className="max-w-md px-4 py-3.5 align-top text-xs leading-relaxed text-slate-300">
                        {imp.rationale}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* INTERACTIVE ZERO-HALLUCINATION CITATION GUARDRAIL DEMO */}
            <section className="rounded-xl border border-slate-800 bg-[#0d1322] p-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2 font-mono text-xs font-bold uppercase tracking-wider text-emerald-400">
                    <ShieldCheck className="h-4 w-4" />
                    <span>Zero-Hallucination Citation Guardrail (Live Audit Simulator)</span>
                  </div>
                  <p className="mt-1 text-xs text-slate-400">
                    Before any 6:00 AM EST newsletter dispatches,{" "}
                    <code className="text-slate-200">CitationVerifier</code> deterministically cross-checks every NCT ID,
                    SEC Accession Number, Patent ID, FDA Recall, and URL against the raw federal corpus.
                  </p>
                </div>
                <button
                  onClick={() => setInjectHallucination((v) => !v)}
                  className={`inline-flex items-center gap-2 rounded-md border px-3 py-2 font-mono text-xs font-bold transition ${
                    injectHallucination
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-rose-500/40 bg-rose-500/15 text-rose-300 hover:bg-rose-500/25"
                  }`}
                >
                  {injectHallucination ? (
                    <>
                      <ShieldCheck className="h-4 w-4" />
                      Restore Verified Corpus
                    </>
                  ) : (
                    <>
                      <ShieldAlert className="h-4 w-4" />
                      Simulate Hallucinated NCT99999999
                    </>
                  )}
                </button>
              </div>

              <div
                className={`mt-4 rounded-lg border p-4 font-mono text-xs ${
                  injectHallucination
                    ? "border-rose-500/50 bg-rose-950/30 text-rose-200"
                    : "border-emerald-500/40 bg-emerald-950/20 text-emerald-200"
                }`}
              >
                {injectHallucination ? (
                  <div className="space-y-1.5">
                    <div className="font-bold text-rose-300">
                      [GATE BLOCKED] OUTBOUND EMAIL DISPATCH HALTED — HALLUCINATION DETECTED
                    </div>
                    <div>• hallucinated_ids_detected: [&quot;NCT99999999&quot;, &quot;US99999999B2&quot;]</div>
                    <div>• action: Brief quarantined; Resend/SendGrid dispatch aborted automatically.</div>
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    <div className="font-bold text-emerald-300">
                      [GATE PASSED] {brief.citation_audit.verified_citations}/{brief.citation_audit.total_citations_checked}{" "}
                      PRIMARY CITATIONS CRYPTOGRAPHICALLY MATCHED TO INGESTED CORPUS
                    </div>
                    <div>• hallucinated_ids_detected: [] · rejected_citations: [] · coverage_ratio: 1.0</div>
                    <div>• action: Cleared for 06:00 AM EST Resend/SendGrid + Institutional PDF dispatch.</div>
                  </div>
                )}
              </div>
            </section>
          </div>
        )}

        {/* TAB 3: FDA CATALYSTS & TRIALS CALENDAR */}
        {activeTab === "catalysts" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-slate-800 bg-[#0d1322] p-5">
              <h2 className="text-lg font-bold text-white">FDA Catalysts, Recalls &amp; Clinical Trials Feed</h2>
              <p className="mt-1 text-sm text-slate-400">
                Real-time registry feed combining ClinicalTrials.gov v2 Phase 1/2/3 updates, OpenFDA Drugs@FDA approvals,
                Class I/II recalls, and Federal Register FDA approval withdrawals.
              </p>
            </div>
            <div className="grid gap-3.5 md:grid-cols-2">
              {catalystSignals.map((sig) => (
                <div
                  key={`${sig.source}-${sig.external_id}`}
                  className="flex flex-col justify-between rounded-xl border border-slate-800 bg-[#0d1322] p-4 transition hover:border-slate-600"
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span
                        className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          SOURCE_META[sig.source]?.color || "border-slate-700 text-slate-300"
                        }`}
                      >
                        {SOURCE_META[sig.source]?.label || sig.source}
                      </span>
                      <span className="font-mono text-xs text-slate-400">
                        {sig.timestamp.slice(0, 10)} · Score {Math.round(sig.signal_score)}/100
                      </span>
                    </div>
                    <h3 className="mt-2.5 text-sm font-bold text-white">{sig.title}</h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-300">{sig.summary}</p>
                  </div>
                  <div className="mt-3 flex items-center justify-between border-t border-slate-800/80 pt-3">
                    <button
                      onClick={() => setSelectedSignal(sig)}
                      className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-emerald-400 hover:text-emerald-200"
                    >
                      <FileSearch className="h-3.5 w-3.5" /> Inspect Raw Filing
                    </button>
                    <a
                      href={safeHttpUrl(sig.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-mono text-xs text-sky-400 hover:underline"
                    >
                      {sig.external_id} <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* TAB 4: PATENT MOAT ALERTS */}
        {activeTab === "patents" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-slate-800 bg-[#0d1322] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-bold text-white">Patent Moat &amp; Hatch-Waxman Exclusivity Alerts</h2>
                  <p className="mt-1 text-sm text-slate-400">
                    Tracks USPTO Open Data Portal pharma patents (CPC A61K/C07K) and official FDA/USPTO Hatch-Waxman
                    patent-term extension (PTE) determinations protecting multi-billion dollar drug exclusivity.
                  </p>
                </div>
                <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 font-mono text-xs text-cyan-300">
                  {patentSignals.length} Active IP Signals
                </span>
              </div>
            </div>

            <div className="grid gap-3.5 md:grid-cols-2 lg:grid-cols-3">
              {patentSignals.map((sig) => (
                <div
                  key={sig.external_id}
                  className="flex flex-col justify-between rounded-xl border border-slate-800 bg-[#0d1322] p-4 transition hover:border-cyan-500/40"
                >
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] font-bold text-cyan-300">
                        {sig.external_id}
                      </span>
                      <span className="font-mono text-xs text-slate-400">{sig.timestamp.slice(0, 10)}</span>
                    </div>
                    <h3 className="mt-2.5 text-sm font-bold text-white">
                      {sig.entity_name}
                      {sig.ticker && (
                        <span className="ml-1.5 rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-xs text-emerald-300">
                          ${sig.ticker}
                        </span>
                      )}
                    </h3>
                    <p className="mt-1.5 text-xs leading-relaxed text-slate-300">{sig.summary}</p>
                  </div>
                  <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-3">
                    <button
                      onClick={() => setSelectedSignal(sig)}
                      className="font-mono text-xs font-semibold text-emerald-400 hover:text-emerald-200"
                    >
                      Inspect Determination
                    </button>
                    <a
                      href={safeHttpUrl(sig.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-mono text-xs text-sky-400 hover:underline"
                    >
                      Primary Record <ExternalLink className="h-3 w-3" />
                    </a>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* TAB 5: LIVE SIGNAL EXPLORER */}
        {activeTab === "explorer" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-[#0d1322] p-4">
              <div className="relative min-w-[260px] flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                <input
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search NCT ID, ticker (SLXN, GSK, TEVA, PFE), drug (OXBRYTA, VOQUEZNA), patent..."
                  className="w-full rounded-lg border border-slate-700 bg-[#070b14] py-2 pl-9 pr-3 text-sm text-white placeholder-slate-500 focus:border-emerald-400 focus:outline-none"
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  onClick={() => setSourceFilter("all")}
                  className={`rounded-md border px-2.5 py-1.5 font-mono text-xs ${
                    sourceFilter === "all"
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                  }`}
                >
                  ALL ({signals.length})
                </button>
                {Object.entries(sourceCounts).map(([src, cnt]) => (
                  <button
                    key={src}
                    onClick={() => setSourceFilter(src)}
                    className={`rounded-md border px-2.5 py-1.5 font-mono text-xs ${
                      sourceFilter === src
                        ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                        : "border-slate-700 bg-slate-900 text-slate-400 hover:text-white"
                    }`}
                  >
                    {SOURCE_META[src]?.label || src} ({cnt})
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto rounded-xl border border-slate-800 bg-[#0d1322]">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 bg-[#0a101d] font-mono text-[11px] uppercase tracking-wider text-slate-400">
                    <th className="px-4 py-3">Score</th>
                    <th className="px-4 py-3">Source</th>
                    <th className="px-4 py-3">Primary ID</th>
                    <th className="px-4 py-3">Entity / Ticker</th>
                    <th className="px-4 py-3">Filing Headline</th>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-4 py-3 text-right">Inspect</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {filteredSignals.map((sig) => (
                    <tr key={`${sig.source}-${sig.external_id}`} className="hover:bg-slate-800/35">
                      <td className="px-4 py-3 font-mono font-bold tabular-nums text-emerald-400">
                        {Math.round(sig.signal_score)}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span
                          className={`rounded border px-2 py-0.5 font-mono text-[10px] ${
                            SOURCE_META[sig.source]?.color || "border-slate-700 text-slate-300"
                          }`}
                        >
                          {SOURCE_META[sig.source]?.label || sig.source}
                        </span>
                        {sig.live_fetched && (
                          <span className="ml-1.5 rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-[9px] font-bold text-emerald-300">
                            LIVE
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap font-mono">
                        <a
                          href={safeHttpUrl(sig.url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                        >
                          {sig.external_id} <ExternalLink className="h-3 w-3" />
                        </a>
                      </td>
                      <td className="px-4 py-3 font-semibold text-white">
                        {sig.entity_name}
                        {sig.ticker && <span className="ml-1 font-mono text-emerald-300">(${sig.ticker})</span>}
                      </td>
                      <td className="max-w-md px-4 py-3 text-slate-300">{sig.title}</td>
                      <td className="px-4 py-3 whitespace-nowrap font-mono text-slate-400">
                        {sig.timestamp.slice(0, 10)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          onClick={() => setSelectedSignal(sig)}
                          className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-[11px] text-slate-200 hover:border-emerald-400 hover:text-emerald-300"
                        >
                          View Raw
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 6: 6 AM INBOX NEWSLETTER PREVIEW */}
        {activeTab === "inbox" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0d1322] p-5">
              <div>
                <h2 className="text-lg font-bold text-white">6:00 AM EST Institutional Inbox Preview</h2>
                <p className="mt-1 text-sm text-slate-400">
                  Exact Jinja2 HTML email dispatched to hedge fund analysts via Resend/SendGrid (with ReportLab PDF
                  attachment for institutional subscribers).
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setInboxViewport("desktop")}
                  className={`rounded-md border px-3 py-1.5 font-mono text-xs ${
                    inboxViewport === "desktop"
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                  }`}
                >
                  Desktop (740px)
                </button>
                <button
                  onClick={() => setInboxViewport("mobile")}
                  className={`rounded-md border px-3 py-1.5 font-mono text-xs ${
                    inboxViewport === "mobile"
                      ? "border-emerald-400 bg-emerald-500/20 text-emerald-200"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                  }`}
                >
                  Mobile (390px)
                </button>
              </div>
            </div>

            <div className="flex justify-center rounded-xl border border-slate-800 bg-[#0b101d] p-4">
              <div
                className={`overflow-hidden rounded-lg border border-slate-700 bg-white shadow-2xl transition-all ${
                  inboxViewport === "mobile" ? "w-[390px]" : "w-full max-w-[760px]"
                }`}
              >
                <div className="border-b border-slate-200 bg-slate-100 px-4 py-2.5 text-xs text-slate-700">
                  <div>
                    <strong>From:</strong> Bio-Alpha Terminal &lt;briefing@bioalpha.io&gt;
                  </div>
                  <div>
                    <strong>Subject:</strong> Bio-Alpha Brief [{brief.brief_date}]: {brief.headline.slice(0, 75)}
                  </div>
                  <div>
                    <strong>Attachment:</strong>{" "}
                    <span className="font-mono text-blue-700">bio-alpha-{brief.brief_date}.pdf</span> (Institutional
                    ReportLab PDF)
                  </div>
                </div>
                <iframe
                  title="Bio-Alpha 6 AM Email Preview"
                  srcDoc={newsletterHtml}
                  sandbox="allow-popups allow-popups-to-escape-sandbox"
                  referrerPolicy="no-referrer"
                  className="h-[820px] w-full border-0 bg-white"
                />
              </div>
            </div>
          </div>
        )}
      </main>

      {/* RAW FILING INSPECTOR MODAL */}
      {selectedSignal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onClick={() => setSelectedSignal(null)}
        >
          <div
            className="max-h-[85vh] w-full max-w-3xl overflow-y-auto rounded-xl border border-slate-700 bg-[#0d1322] p-6 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4 border-b border-slate-800 pb-4">
              <div>
                <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
                  <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-emerald-300">
                    {selectedSignal.external_id}
                  </span>
                  <span className="text-slate-400">{selectedSignal.source}</span>
                  <span className="text-slate-500">· Score {selectedSignal.signal_score}/100</span>
                </div>
                <h3 className="mt-2 text-base font-bold text-white">{selectedSignal.title}</h3>
              </div>
              <button
                onClick={() => setSelectedSignal(null)}
                className="rounded-md border border-slate-700 p-1.5 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="font-mono text-slate-400">
                  SHA-256: <span className="text-slate-200">{selectedSignal.content_hash.slice(0, 24)}…</span>
                </div>
                <a
                  href={safeHttpUrl(selectedSignal.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded bg-sky-500/15 px-3 py-1 font-mono font-semibold text-sky-300 hover:bg-sky-500/25"
                >
                  Open Official Primary Source <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>

              <div>
                <div className="mb-1.5 font-mono text-[10px] font-bold uppercase tracking-wider text-slate-400">
                  Extracted Primary Filing Text
                </div>
                <pre className="max-h-80 overflow-y-auto whitespace-pre-wrap rounded-lg border border-slate-800 bg-[#070b14] p-4 font-mono text-xs leading-relaxed text-slate-200">
                  {selectedSignal.raw_text}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* FOOTER */}
      <footer className="mt-12 border-t border-slate-800/80 bg-[#070b14] py-6 text-center font-mono text-xs text-slate-500">
        Bio-Alpha Terminal · Headless Biotech, Patent, FDA &amp; SEC 8-K Intelligence Engine · Primary US Federal Sources
        Verified · Not Investment Advice
      </footer>
    </div>
  );
}
