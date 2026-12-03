export type MarketSentiment = "BULLISH" | "BEARISH" | "CATALYST_WATCH" | "MIXED";

export interface CitationRef {
  external_id: string;
  source: string;
  url: string;
  quote_excerpt: string;
  verified: boolean;
}

export interface CompetitorImpact {
  source_entity: string;
  source_external_id: string;
  competitor_name: string;
  ticker: string | null;
  impact_direction: MarketSentiment;
  mechanism_or_indication: string;
  rationale: string;
  supporting_citations: CitationRef[];
}

export interface MarketMovingSignal {
  rank: number;
  headline: string;
  entity_name: string;
  ticker: string | null;
  sentiment: MarketSentiment;
  conviction: "HIGH" | "MEDIUM" | "WATCH";
  signal_type: string;
  core_signal: string;
  market_implication: string;
  competitor_impacts: CompetitorImpact[];
  citations: CitationRef[];
}

export interface DeepDiveEntry {
  title: string;
  entity_name: string;
  ticker: string | null;
  category: string;
  technical_breakdown: string;
  arbitrage_thesis: string;
  risk_factors: string[];
  citations: CitationRef[];
}

export interface WatchlistItem {
  entity_name: string;
  ticker: string | null;
  event_type: string;
  identifier: string;
  date_or_window: string;
  detail: string;
  url: string;
}

export interface CitationAuditReport {
  passed: boolean;
  total_citations_checked: number;
  verified_citations: number;
  rejected_citations: string[];
  hallucinated_ids_detected: string[];
  coverage_ratio: number;
}

export interface DailyBrief {
  brief_date: string;
  edition_number: number;
  headline: string;
  executive_summary: string;
  market_pulse: Record<string, number>;
  top_signals: MarketMovingSignal[];
  competitor_arbitrage_radar: CompetitorImpact[];
  deep_dives: DeepDiveEntry[];
  catalyst_and_patent_watchlist: WatchlistItem[];
  citation_audit: CitationAuditReport;
  llm_provider: string;
  llm_model: string;
  signals_analyzed: number;
  generated_at: string;
}

export interface IntelligenceSignal {
  source: string;
  external_id: string;
  entity_name: string;
  ticker: string | null;
  signal_type: string;
  therapeutic_areas: string[];
  timestamp: string;
  title: string;
  summary: string;
  raw_text: string;
  url: string;
  signal_score: number;
  metadata: Record<string, unknown>;
  content_hash: string;
  live_fetched?: boolean;
}

export interface SignalsSnapshot {
  generated_at: string;
  count: number;
  signals: IntelligenceSignal[];
}
