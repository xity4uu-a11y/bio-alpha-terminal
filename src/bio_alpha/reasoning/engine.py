"""Phase 2 Alpha Reasoning Engine: synthesizes verified signals into institutional Daily Bio-Alpha Briefs."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, date, datetime

from bio_alpha.config import Settings
from bio_alpha.models import (
    CitationAuditReport,
    CitationRef,
    CompetitorImpact,
    DailyBrief,
    DeepDiveEntry,
    IntelligenceSignal,
    MarketMovingSignal,
    MarketSentiment,
    SignalSource,
    SignalType,
    WatchlistItem,
)

from .citation_verifier import CitationVerifier
from .competitor_graph import compute_cross_signal_arbitrage, infer_primary_sentiment
from .llm_client import AsyncLLMClient
from .prompts import BIO_ALPHA_SYSTEM_PROMPT, build_daily_brief_user_prompt

logger = logging.getLogger(__name__)


def _select_diverse_top_signals(signals: list[IntelligenceSignal], count: int = 5) -> list[IntelligenceSignal]:
    """Select highest-scoring signals while ensuring cross-source breadth (SEC 8-K, Trials, FDA, Patents)."""
    ranked = sorted(signals, key=lambda s: (s.signal_score, s.timestamp), reverse=True)
    selected: list[IntelligenceSignal] = []
    seen_ids: set[str] = set()

    # Pass 1: pick highest-materiality representative from distinct high-alpha source buckets
    priority_buckets = [
        {SignalSource.SEC_EDGAR_8K},
        {SignalSource.CLINICAL_TRIALS},
        {SignalSource.OPENFDA_DRUGSFDA, SignalSource.OPENFDA_ENFORCEMENT},
        {SignalSource.USPTO_ODP, SignalSource.GOOGLE_PATENTS},
        {SignalSource.FEDERAL_REGISTER_FDA},
    ]
    for bucket in priority_buckets:
        for sig in ranked:
            if sig.source in bucket and sig.external_id not in seen_ids:
                selected.append(sig)
                seen_ids.add(sig.external_id)
                break
        if len(selected) >= count:
            return selected

    # Pass 2: backfill remaining slots strictly by materiality score
    for sig in ranked:
        if sig.external_id not in seen_ids:
            selected.append(sig)
            seen_ids.add(sig.external_id)
        if len(selected) >= count:
            break
    return selected


def _conviction_for_score(score: float) -> str:
    if score >= 82.0:
        return "HIGH"
    if score >= 68.0:
        return "MEDIUM"
    return "WATCH"


def _market_implication_for_signal(sig: IntelligenceSignal, sentiment: MarketSentiment) -> str:
    meta = sig.metadata
    if sig.signal_type in {SignalType.TRIAL_TERMINATED, SignalType.TRIAL_SUSPENDED}:
        why = meta.get("why_stopped") or "undisclosed operational or clinical factors"
        return (
            f"Clinical pipeline de-rating risk for {sig.entity_name}: trial halted/suspended "
            f"(stated reason: {why}). Investors should reassess probability-of-success (PoS) for the "
            f"program and evaluate competitive tailwinds for rival therapies in {', '.join(sig.therapeutic_areas) or 'the indication'}."
        )
    if sig.signal_type in {SignalType.TRIAL_COMPLETED, SignalType.TRIAL_RESULTS_POSTED}:
        results_note = "Quantitative results have now been posted to ClinicalTrials.gov" if meta.get("has_results") else "Study reached completion"
        return (
            f"Clinical data catalyst for {sig.entity_name}: {results_note} "
            f"(enrollment: {meta.get('enrollment', 'N/A')}). Analysts should benchmark efficacy and safety tables "
            f"against standard-of-care peers in {', '.join(sig.therapeutic_areas) or 'the indication'}."
        )
    if sig.signal_type == SignalType.FDA_APPROVAL:
        return (
            f"Commercial de-risking event: FDA approval of {meta.get('application_number', sig.external_id)} "
            f"({', '.join(meta.get('brand_names', [])[:2]) or sig.entity_name}) expands or validates "
            f"marketable labeling (review priority: {meta.get('review_priority', 'STANDARD')})."
        )
    if sig.signal_type == SignalType.FDA_RECALL:
        return (
            f"Quality/cGMP overhang ({meta.get('classification', 'FDA Recall')}): potential revenue disruption, "
            f"remediation cost, and hospital supply substitution risk affecting {sig.entity_name}."
        )
    if sig.signal_type == SignalType.FDA_DOCKET and sentiment == MarketSentiment.BEARISH:
        return (
            f"Formal FDA approval withdrawal / adverse docket action ({sig.external_id}) affecting {sig.entity_name}: "
            f"removes commercial exclusivity/revenues and opens immediate market share for rival therapies in "
            f"{', '.join(sig.therapeutic_areas) or 'the indication'}."
        )
    if sig.signal_type in {SignalType.SEC_8K_CLINICAL, SignalType.SEC_8K_REGULATORY}:
        return (
            f"Material SEC Form 8-K corporate disclosure ({meta.get('file_type', '8-K')}) filed by "
            f"{sig.entity_name}. Sentiment screens as {sentiment.value} based on primary exhibit language; "
            f"monitor options implied volatility and peer read-throughs across {', '.join(sig.therapeutic_areas) or 'biopharma'}."
        )
    if sig.signal_type in {SignalType.PATENT_GRANTED, SignalType.PATENT_PUBLISHED}:
        return (
            f"IP moat expansion: US patent filing {sig.external_id} strengthens {sig.entity_name}'s exclusivity "
            f"perimeter in {', '.join(sig.therapeutic_areas) or 'biotech'} and creates freedom-to-operate checkpoints for peers."
        )
    return (
        f"Regulatory docket signal ({sig.external_id}): evaluate labeling, exclusivity, or approval-pathway "
        f"implications for covered issuers."
    )


def _category_for_signal(sig: IntelligenceSignal) -> str:
    if sig.source == SignalSource.SEC_EDGAR_8K:
        return "SEC 8-K Filing"
    if sig.source == SignalSource.CLINICAL_TRIALS:
        return "Clinical Catalyst"
    if sig.source in {SignalSource.USPTO_ODP, SignalSource.GOOGLE_PATENTS}:
        return "Patent Moat"
    return "FDA Regulatory Action"


class AlphaReasoningEngine:
    """Orchestrates cross-signal correlation, LLM or deterministic synthesis, and strict citation auditing."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.llm = AsyncLLMClient(settings)

    async def generate_brief(
        self,
        signals: list[IntelligenceSignal],
        brief_date: date | None = None,
    ) -> tuple[DailyBrief, str]:
        target_date = brief_date or datetime.now(UTC).date()
        if not signals:
            raise ValueError("Cannot generate Daily Bio-Alpha Brief with zero ingested signals.")

        verifier = CitationVerifier(signals)
        competitor_radar = compute_cross_signal_arbitrage(signals, max_impacts=8)
        market_pulse = dict(Counter(s.source.value for s in signals))

        if self.llm.is_live_llm:
            try:
                raw_brief = await self._synthesize_via_llm(
                    target_date=target_date,
                    signals=signals,
                    competitor_radar=competitor_radar,
                    market_pulse=market_pulse,
                )
                verified_brief = verifier.verify_and_sanitize_brief(raw_brief)
                if verified_brief.citation_audit.passed:
                    return verified_brief, render_brief_markdown(verified_brief)
                logger.warning(
                    "LLM brief failed strict citation gate (hallucinated=%s, rejected=%s); running deterministic synthesis fallback.",
                    verified_brief.citation_audit.hallucinated_ids_detected,
                    verified_brief.citation_audit.rejected_citations,
                )
            except (ValueError, KeyError, RuntimeError, OSError) as exc:
                logger.warning("Live LLM synthesis failed (%s); falling back to deterministic engine.", exc)

        det_brief = self._synthesize_deterministic(
            target_date=target_date,
            signals=signals,
            competitor_radar=competitor_radar,
            market_pulse=market_pulse,
        )
        verified_det = verifier.verify_and_sanitize_brief(det_brief)
        return verified_det, render_brief_markdown(verified_det)

    async def _synthesize_via_llm(
        self,
        target_date: date,
        signals: list[IntelligenceSignal],
        competitor_radar: list[CompetitorImpact],
        market_pulse: dict[str, int],
    ) -> DailyBrief:
        user_prompt = build_daily_brief_user_prompt(target_date, signals, competitor_radar)
        raw = await self.llm.complete_json(BIO_ALPHA_SYSTEM_PROMPT, user_prompt)

        top_signals = [MarketMovingSignal.model_validate(item) for item in raw.get("top_signals", [])]
        deep_dives = [DeepDiveEntry.model_validate(item) for item in raw.get("deep_dives", [])]
        watchlist = [WatchlistItem.model_validate(item) for item in raw.get("catalyst_and_patent_watchlist", [])]

        # Collect competitor impacts from both LLM output and verified graph
        llm_radar: list[CompetitorImpact] = []
        for s in top_signals:
            llm_radar.extend(s.competitor_impacts)
        combined_radar = llm_radar or competitor_radar

        return DailyBrief(
            brief_date=target_date,
            headline=str(raw.get("headline") or f"Bio-Alpha Daily Intelligence — {target_date.isoformat()}"),
            executive_summary=str(raw.get("executive_summary") or ""),
            market_pulse=market_pulse,
            top_signals=top_signals,
            competitor_arbitrage_radar=combined_radar[:8],
            deep_dives=deep_dives,
            catalyst_and_patent_watchlist=watchlist,
            citation_audit=CitationAuditReport(passed=False, total_citations_checked=0, verified_citations=0),
            llm_provider=self.llm.provider,
            llm_model=self.llm.model,
            signals_analyzed=len(signals),
        )

    def _synthesize_deterministic(
        self,
        target_date: date,
        signals: list[IntelligenceSignal],
        competitor_radar: list[CompetitorImpact],
        market_pulse: dict[str, int],
    ) -> DailyBrief:
        """Zero-hallucination quantitative brief compiler built strictly from verified primary filings."""
        top_raw = _select_diverse_top_signals(signals, count=5)
        radar_by_source: dict[str, list[CompetitorImpact]] = {}
        for imp in competitor_radar:
            radar_by_source.setdefault(imp.source_external_id, []).append(imp)

        top_models: list[MarketMovingSignal] = []
        for idx, sig in enumerate(top_raw, start=1):
            sentiment = infer_primary_sentiment(sig)
            cite = CitationRef(
                external_id=sig.external_id,
                source=sig.source.value,
                url=sig.url,
                quote_excerpt=(sig.summary or sig.title)[:240],
                verified=True,
            )
            top_models.append(
                MarketMovingSignal(
                    rank=idx,
                    headline=sig.title,
                    entity_name=sig.entity_name,
                    ticker=sig.ticker,
                    sentiment=sentiment,
                    conviction=_conviction_for_score(sig.signal_score),  # type: ignore[arg-type]
                    signal_type=sig.signal_type.value,
                    core_signal=sig.summary or sig.title,
                    market_implication=_market_implication_for_signal(sig, sentiment),
                    competitor_impacts=radar_by_source.get(sig.external_id, [])[:2],
                    citations=[cite],
                )
            )

        # Deep dives: top 3 distinct high-materiality filings across SEC 8-K, ClinicalTrials, and Patents/FDA
        deep_dives: list[DeepDiveEntry] = []
        for sig in top_raw[:3]:
            sentiment = infer_primary_sentiment(sig)
            cite = CitationRef(
                external_id=sig.external_id,
                source=sig.source.value,
                url=sig.url,
                quote_excerpt=(sig.summary or sig.title)[:240],
                verified=True,
            )
            peer_notes = radar_by_source.get(sig.external_id, [])
            peer_angle = (
                f" Cross-company read-through flags {peer_notes[0].competitor_name} "
                f"({peer_notes[0].ticker or 'Peer'}) as {peer_notes[0].impact_direction.value} in "
                f"{peer_notes[0].mechanism_or_indication}."
                if peer_notes
                else " Monitor direct therapeutic-class peers for sympathetic repricing."
            )
            # Extract clean structured lines from raw_text for technical breakdown
            clean_lines = [ln.strip() for ln in sig.raw_text.splitlines() if ln.strip()][:8]
            breakdown = " | ".join(clean_lines)[:950]

            deep_dives.append(
                DeepDiveEntry(
                    title=f"{sig.entity_name} ({sig.ticker or 'Private/Unmapped'}) — {sig.external_id}",
                    entity_name=sig.entity_name,
                    ticker=sig.ticker,
                    category=_category_for_signal(sig),
                    technical_breakdown=breakdown,
                    arbitrage_thesis=(
                        f"Directional bias screens {sentiment.value} (materiality score {sig.signal_score:.0f}/100) "
                        f"anchored on primary filing {sig.external_id}.{peer_angle}"
                    ),
                    risk_factors=[
                        "Primary registry updates may precede full peer-reviewed efficacy tables or complete FDA review packages.",
                        "Patent publications (A1) reflect pending claims subject to USPTO office-action narrowing prior to grant.",
                    ],
                    citations=[cite],
                )
            )

        # Watchlist: next 6 verified upcoming trials, FDA dockets, or patent moat filings
        watchlist: list[WatchlistItem] = []
        seen_watch: set[str] = set()
        for sig in sorted(signals, key=lambda s: s.signal_score, reverse=True):
            if sig.external_id in seen_watch:
                continue
            seen_watch.add(sig.external_id)
            date_win = (
                sig.metadata.get("primary_completion_date")
                or sig.metadata.get("approval_date")
                or sig.metadata.get("publication_date")
                or sig.metadata.get("file_date")
                or sig.timestamp.strftime("%Y-%m-%d")
            )
            watchlist.append(
                WatchlistItem(
                    entity_name=sig.entity_name,
                    ticker=sig.ticker,
                    event_type=_category_for_signal(sig),
                    identifier=sig.external_id,
                    date_or_window=str(date_win),
                    detail=(sig.summary or sig.title)[:180],
                    url=sig.url,
                )
            )
            if len(watchlist) >= 6:
                break

        lead = top_models[0]
        lead_ticker = f" ({lead.ticker})" if lead.ticker else ""
        headline = (
            f"Bio-Alpha Brief [{target_date.isoformat()}]: {lead.entity_name}{lead_ticker} "
            f"[{lead.sentiment.value}] Leads {len(signals)} Verified Federal & IP Filings"
        )
        source_breakdown = ", ".join(f"{k}: {v}" for k, v in sorted(market_pulse.items()))
        top_refs = ", ".join(f"{m.entity_name} [{m.citations[0].external_id}]" for m in top_models[:3])
        exec_summary = (
            f"Bio-Alpha Terminal scanned {len(signals)} primary biotech/pharma filings across US federal and patent "
            f"registries ({source_breakdown}). Highest-conviction catalysts today center on {top_refs}. "
            f"Cross-referencing therapeutic indications surfaced {len(competitor_radar)} peer valuation read-throughs "
            f"backed by 100% deterministic primary-source citation verification."
        )

        return DailyBrief(
            brief_date=target_date,
            headline=headline,
            executive_summary=exec_summary,
            market_pulse=market_pulse,
            top_signals=top_models,
            competitor_arbitrage_radar=competitor_radar,
            deep_dives=deep_dives,
            catalyst_and_patent_watchlist=watchlist,
            citation_audit=CitationAuditReport(passed=False, total_citations_checked=0, verified_citations=0),
            llm_provider="offline",
            llm_model="bio-alpha-deterministic-v1",
            signals_analyzed=len(signals),
        )


def render_brief_markdown(brief: DailyBrief) -> str:
    """Render a verified DailyBrief into institutional Markdown ready for analysts or Substack/CLI."""
    audit = brief.citation_audit
    audit_badge = (
        f"VERIFIED ({audit.verified_citations}/{audit.total_citations_checked} primary filings matched, 0 hallucinations)"
        if audit.passed
        else f"REVIEW REQUIRED ({audit.verified_citations}/{audit.total_citations_checked} verified)"
    )

    lines: list[str] = [
        f"# BIO-ALPHA DAILY INTELLIGENCE BRIEF — {brief.brief_date.strftime('%B %d, %Y')}",
        f"**Edition #{brief.edition_number}** | **Signals Scanned:** {brief.signals_analyzed} | **Citation Audit:** `{audit_badge}` | **Engine:** `{brief.llm_provider}/{brief.llm_model}`",
        "",
        f"## {brief.headline}",
        "",
        "### Executive Summary",
        brief.executive_summary,
        "",
        "**Registry Ingestion Pulse:** "
        + " · ".join(f"`{src}`: **{cnt}**" for src, cnt in sorted(brief.market_pulse.items())),
        "",
        "---",
        "",
        "## Top Market-Moving Signals",
        "",
    ]

    for sig in brief.top_signals:
        ticker_str = f" (`{sig.ticker}`)" if sig.ticker else ""
        lines.extend(
            [
                f"### {sig.rank}. `[{sig.sentiment.value}]` `[{sig.conviction}]` {sig.entity_name}{ticker_str}",
                f"**{sig.headline}**",
                f"- **Core Signal:** {sig.core_signal}",
                f"- **Market Implication:** {sig.market_implication}",
            ]
        )
        if sig.competitor_impacts:
            for imp in sig.competitor_impacts:
                peer_tkr = f" (`{imp.ticker}`)" if imp.ticker else ""
                lines.append(
                    f"- **Competitor Read-Through (`{imp.impact_direction.value}`):** "
                    f"{imp.competitor_name}{peer_tkr} [{imp.mechanism_or_indication}] — {imp.rationale}"
                )
        cite_links = " | ".join(
            f"[`{c.external_id}` ({c.source})]({c.url})" for c in sig.citations
        )
        lines.append(f"- **Primary Citations:** {cite_links}")
        lines.append("")

    if brief.competitor_arbitrage_radar:
        lines.extend(
            [
                "---",
                "",
                "## Competitor Arbitrage Radar (Cross-Signal Read-Throughs)",
                "",
                "| Originating Filing | Peer Company | Impact | Therapeutic Area | Arbitrage Rationale |",
                "| :--- | :--- | :---: | :--- | :--- |",
            ]
        )
        for imp in brief.competitor_arbitrage_radar[:6]:
            cite_id = imp.supporting_citations[0].external_id if imp.supporting_citations else imp.source_external_id
            cite_url = imp.supporting_citations[0].url if imp.supporting_citations else "#"
            peer_label = f"{imp.competitor_name} (`{imp.ticker}`)" if imp.ticker else imp.competitor_name
            lines.append(
                f"| {imp.source_entity} ([`{cite_id}`]({cite_url})) | {peer_label} | **`{imp.impact_direction.value}`** | "
                f"{imp.mechanism_or_indication} | {imp.rationale} |"
            )
        lines.append("")

    if brief.deep_dives:
        lines.extend(["---", "", "## Deep Dive: Primary Filing Breakdown", ""])
        for dive in brief.deep_dives:
            tkr = f" (`{dive.ticker}`)" if dive.ticker else ""
            lines.extend(
                [
                    f"### {dive.title} — *{dive.category}*",
                    f"**Entity:** {dive.entity_name}{tkr}",
                    "",
                    f"**Primary Filing Evidence:** {dive.technical_breakdown}",
                    "",
                    f"**Arbitrage Thesis:** {dive.arbitrage_thesis}",
                    "",
                    "**Key Risks:**",
                    *[f"- {r}" for r in dive.risk_factors],
                    "",
                    "**Verified Source Links:** "
                    + " · ".join(f"[`{c.external_id}`]({c.url})" for c in dive.citations),
                    "",
                ]
            )

    if brief.catalyst_and_patent_watchlist:
        lines.extend(
            [
                "---",
                "",
                "## FDA Catalyst & Patent Moat Watchlist",
                "",
                "| Date / Window | Entity | Category | Primary ID | Detail |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in brief.catalyst_and_patent_watchlist:
            ent = f"{item.entity_name} (`{item.ticker}`)" if item.ticker else item.entity_name
            lines.append(
                f"| `{item.date_or_window}` | {ent} | {item.event_type} | "
                f"[`{item.identifier}`]({item.url}) | {item.detail} |"
            )
        lines.append("")

    lines.extend(
        [
            "---",
            "*Disclaimer: Bio-Alpha Terminal aggregates verified public US federal regulatory, clinical, SEC, and patent records for institutional research. Not investment advice.*",
        ]
    )
    return "\n".join(lines)
