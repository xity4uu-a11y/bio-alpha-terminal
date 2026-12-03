"""Unit tests for Pydantic models, Competitor Arbitrage Graph, and Zero-Hallucination Citation Verifier."""

from __future__ import annotations

from datetime import UTC, date, datetime

from bio_alpha.models import (
    CitationAuditReport,
    CitationRef,
    DailyBrief,
    DeepDiveEntry,
    IntelligenceSignal,
    MarketMovingSignal,
    MarketSentiment,
    SignalSource,
    SignalType,
)
from bio_alpha.reasoning.citation_verifier import CitationVerifier
from bio_alpha.reasoning.competitor_graph import (
    compute_cross_signal_arbitrage,
    enrich_signal_entities_and_areas,
)


def _sample_alzheimer_termination() -> IntelligenceSignal:
    return IntelligenceSignal(
        source=SignalSource.CLINICAL_TRIALS,
        external_id="NCT05551234",
        entity_name="NeuroVantage Bio Inc.",
        signal_type=SignalType.TRIAL_TERMINATED,
        therapeutic_areas=["Alzheimer Disease"],
        timestamp=datetime(2026, 12, 2, 14, 0, tzinfo=UTC),
        title="[PHASE2 | TERMINATED] NeuroVantage Bio Inc.: Anti-Amyloid Molecule NV-101 in Early Alzheimer's",
        summary="Phase 2 trial NCT05551234 terminated due to lack of clinical efficacy at interim futility analysis.",
        raw_text="NCT ID: NCT05551234\nSponsor: NeuroVantage Bio Inc.\nWhy Stopped: Futility at interim efficacy readout.",
        url="https://clinicaltrials.gov/study/NCT05551234",
        signal_score=94.0,
        metadata={"why_stopped": "Futility at interim efficacy readout", "phases": ["PHASE2"]},
    )


def _sample_patent() -> IntelligenceSignal:
    return IntelligenceSignal(
        source=SignalSource.USPTO_ODP,
        external_id="US12145678B2",
        entity_name="Eli Lilly and Company",
        signal_type=SignalType.PATENT_GRANTED,
        timestamp=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
        title="[USPTO Patent | US12145678B2] Eli Lilly and Company: Oral GLP-1 Receptor Agonist Formulation",
        summary="Composition of matter patent covering high-bioavailability oral GLP-1 peptide for obesity.",
        raw_text="Publication Number: US12145678B2\nAssignee: Eli Lilly and Company\nAbstract: Oral GLP-1 obesity drug.",
        url="https://patents.google.com/patent/US12145678B2/en",
        signal_score=86.0,
    )


def test_signal_content_hash_and_entity_enrichment() -> None:
    sig = _sample_patent()
    assert len(sig.content_hash) == 64
    enriched = enrich_signal_entities_and_areas(sig)
    assert enriched.ticker == "LLY"
    assert "Obesity, GLP-1 & Metabolic" in enriched.therapeutic_areas


def test_competitor_arbitrage_alzheimer_failure_turns_bullish_for_peers() -> None:
    sig = enrich_signal_entities_and_areas(_sample_alzheimer_termination())
    impacts = compute_cross_signal_arbitrage([sig])
    assert len(impacts) >= 1
    first = impacts[0]
    assert first.impact_direction == MarketSentiment.BULLISH
    assert first.ticker in {"LLY", "BIIB", "PRTA", "DNLI"}
    assert first.supporting_citations[0].external_id == "NCT05551234"
    assert first.supporting_citations[0].verified is True


def test_citation_verifier_passes_verified_brief() -> None:
    corpus = [_sample_alzheimer_termination(), _sample_patent()]
    verifier = CitationVerifier(corpus)
    brief = DailyBrief(
        brief_date=date(2026, 12, 3),
        headline="NeuroVantage Terminates Phase 2 Alzheimer's Trial [NCT05551234]",
        executive_summary="NeuroVantage terminated NCT05551234 while Eli Lilly secured US12145678B2.",
        top_signals=[
            MarketMovingSignal(
                rank=1,
                headline="Phase 2 Alzheimer's Futility",
                entity_name="NeuroVantage Bio Inc.",
                sentiment=MarketSentiment.BEARISH,
                conviction="HIGH",
                signal_type="trial_terminated",
                core_signal="NCT05551234 halted for futility.",
                market_implication="Tailwind for incumbent anti-amyloid leaders.",
                citations=[
                    CitationRef(
                        external_id="NCT05551234",
                        source="clinical_trials",
                        url="https://clinicaltrials.gov/study/NCT05551234",
                    )
                ],
            )
        ],
        deep_dives=[
            DeepDiveEntry(
                title="Eli Lilly GLP-1 Moat",
                entity_name="Eli Lilly and Company",
                ticker="LLY",
                category="Patent Moat",
                technical_breakdown="US12145678B2 covers oral GLP-1 formulation.",
                arbitrage_thesis="Strengthens LLY exclusivity.",
                citations=[
                    CitationRef(
                        external_id="US12145678B2",
                        source="uspto_odp",
                        url="https://patents.google.com/patent/US12145678B2/en",
                    )
                ],
            )
        ],
        citation_audit=CitationAuditReport(passed=False, total_citations_checked=0, verified_citations=0),
        llm_provider="test",
        llm_model="unit",
        signals_analyzed=2,
    )

    verified = verifier.verify_and_sanitize_brief(brief)
    assert verified.citation_audit.passed is True
    assert verified.citation_audit.verified_citations == 2
    assert verified.citation_audit.hallucinated_ids_detected == []
    assert verified.top_signals[0].citations[0].verified is True


def test_citation_verifier_blocks_hallucinated_ids_and_urls() -> None:
    corpus = [_sample_alzheimer_termination()]
    verifier = CitationVerifier(corpus)
    brief = DailyBrief(
        brief_date=date(2026, 12, 3),
        headline="Hallucinated Filing Test",
        executive_summary="Follow-on trial NCT99999999 and patent US99999999B2 were supposedly filed.",
        top_signals=[
            MarketMovingSignal(
                rank=1,
                headline="Valid signal with forged citation",
                entity_name="NeuroVantage Bio Inc.",
                sentiment=MarketSentiment.BEARISH,
                conviction="HIGH",
                signal_type="trial_terminated",
                core_signal="Real NCT05551234 paired with fake NCT88888888.",
                market_implication="Bearish.",
                citations=[
                    CitationRef(
                        external_id="NCT05551234",
                        source="clinical_trials",
                        url="https://clinicaltrials.gov/study/NCT05551234",
                    ),
                    CitationRef(
                        external_id="NCT88888888",
                        source="clinical_trials",
                        url="https://clinicaltrials.gov/study/NCT88888888",
                    ),
                ],
            )
        ],
        citation_audit=CitationAuditReport(passed=False, total_citations_checked=0, verified_citations=0),
        llm_provider="test",
        llm_model="unit",
        signals_analyzed=1,
    )

    verified = verifier.verify_and_sanitize_brief(brief)
    assert verified.citation_audit.passed is False
    assert "NCT99999999" in verified.citation_audit.hallucinated_ids_detected
    assert "US99999999B2" in verified.citation_audit.hallucinated_ids_detected
    assert any("NCT88888888" in r for r in verified.citation_audit.rejected_citations)
