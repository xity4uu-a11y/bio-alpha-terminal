"""Deterministic Zero-Hallucination Citation Verifier guarding every Bio-Alpha Brief before dispatch."""

from __future__ import annotations

import re

from bio_alpha.models import CitationAuditReport, CitationRef, DailyBrief, IntelligenceSignal

# Patterns capturing verifiable federal/patent identifiers that must NEVER be fabricated in prose
PRIMARY_ID_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bNCT\d{8}\b"),
    re.compile(r"\bUS\d{7,11}[A-Z]\d?\b"),
    re.compile(r"\b\d{10}-\d{2}-\d{6}\b"),  # SEC EDGAR Accession Number
    re.compile(r"\b(?:NDA|BLA|ANDA)\d{6}\b"),
    re.compile(r"\bD-\d{4}-\d{4}\b"),  # OpenFDA Drug Recall Number
    re.compile(r"\bFAERS-\d{6,12}\b"),
]
URL_RE = re.compile(r"https?://[^\s\)\]>\"']+")


class CitationVerifier:
    """Validates every structured citation and inline identifier against the raw ingested corpus."""

    def __init__(self, corpus: list[IntelligenceSignal]) -> None:
        self.by_id: dict[str, IntelligenceSignal] = {}
        self.by_url: dict[str, IntelligenceSignal] = {}
        for sig in corpus:
            self.by_id[sig.external_id.upper()] = sig
            self.by_url[sig.url.rstrip("/")] = sig
            # Also register base NDA/BLA numbers (e.g., NDA019953 from NDA019953-042)
            app_no = sig.metadata.get("application_number")
            if app_no:
                self.by_id[str(app_no).upper()] = sig

    def _verify_ref(self, ref: CitationRef) -> tuple[CitationRef, bool, str | None]:
        key_id = ref.external_id.strip().upper()
        key_url = ref.url.strip().rstrip("/")
        matched = self.by_id.get(key_id) or self.by_url.get(key_url)
        if not matched:
            return (ref.model_copy(update={"verified": False}), False, f"{ref.external_id} ({ref.url})")

        # Canonicalize URL and source from authoritative ingested record
        canon = ref.model_copy(
            update={
                "external_id": matched.external_id,
                "source": matched.source.value,
                "url": matched.url,
                "verified": True,
            }
        )
        return (canon, True, None)

    def _scan_prose_for_hallucinations(self, texts: list[str]) -> list[str]:
        hallucinated: list[str] = []
        seen: set[str] = set()

        for text in texts:
            if not text:
                continue
            for pattern in PRIMARY_ID_PATTERNS:
                for match in pattern.findall(text):
                    upper = match.upper()
                    if upper not in self.by_id and upper not in seen:
                        seen.add(upper)
                        hallucinated.append(match)
            for url_match in URL_RE.findall(text):
                cleaned_url = url_match.rstrip(".,;:)")
                if cleaned_url.rstrip("/") not in self.by_url and cleaned_url not in seen:
                    seen.add(cleaned_url)
                    hallucinated.append(cleaned_url)
        return hallucinated

    def verify_and_sanitize_brief(self, brief: DailyBrief) -> DailyBrief:
        """Verify all structured citations and scan prose for fabricated primary IDs or URLs."""
        total_checked = 0
        verified_count = 0
        rejected: list[str] = []

        def verify_list(refs: list[CitationRef]) -> list[CitationRef]:
            nonlocal total_checked, verified_count
            valid_out: list[CitationRef] = []
            for r in refs:
                total_checked += 1
                canon, ok, err = self._verify_ref(r)
                if ok:
                    verified_count += 1
                    valid_out.append(canon)
                elif err:
                    rejected.append(err)
            return valid_out

        # 1. Verify Top Signals & nested competitor impacts
        updated_signals = []
        for sig in brief.top_signals:
            v_cites = verify_list(sig.citations)
            v_impacts = []
            for imp in sig.competitor_impacts:
                imp_cites = verify_list(imp.supporting_citations)
                v_impacts.append(imp.model_copy(update={"supporting_citations": imp_cites}))
            if v_cites:
                updated_signals.append(
                    sig.model_copy(update={"citations": v_cites, "competitor_impacts": v_impacts})
                )

        # 2. Verify top-level Competitor Arbitrage Radar
        updated_radar = []
        for imp in brief.competitor_arbitrage_radar:
            imp_cites = verify_list(imp.supporting_citations)
            if imp_cites:
                updated_radar.append(imp.model_copy(update={"supporting_citations": imp_cites}))

        # 3. Verify Deep Dives
        updated_dives = []
        for dive in brief.deep_dives:
            d_cites = verify_list(dive.citations)
            if d_cites:
                updated_dives.append(dive.model_copy(update={"citations": d_cites}))

        # 4. Verify Watchlist URLs & IDs
        updated_watchlist = []
        for item in brief.catalyst_and_patent_watchlist:
            total_checked += 1
            matched = self.by_id.get(item.identifier.upper()) or self.by_url.get(item.url.rstrip("/"))
            if matched:
                verified_count += 1
                updated_watchlist.append(
                    item.model_copy(update={"identifier": matched.external_id, "url": matched.url})
                )
            else:
                rejected.append(f"Watchlist:{item.identifier} ({item.url})")

        # 5. Scan all prose fields for ungrounded primary IDs or URLs
        prose_corpus = [brief.headline, brief.executive_summary]
        for s in updated_signals:
            prose_corpus.extend([s.headline, s.core_signal, s.market_implication])
            prose_corpus.extend(imp.rationale for imp in s.competitor_impacts)
        for d in updated_dives:
            prose_corpus.extend([d.title, d.technical_breakdown, d.arbitrage_thesis, *d.risk_factors])
        for imp in updated_radar:
            prose_corpus.append(imp.rationale)

        hallucinated_ids = self._scan_prose_for_hallucinations(prose_corpus)
        coverage = round(verified_count / total_checked, 4) if total_checked > 0 else 0.0
        passed = (
            total_checked > 0
            and len(rejected) == 0
            and len(hallucinated_ids) == 0
            and len(updated_signals) > 0
        )

        audit = CitationAuditReport(
            passed=passed,
            total_citations_checked=total_checked,
            verified_citations=verified_count,
            rejected_citations=rejected,
            hallucinated_ids_detected=hallucinated_ids,
            coverage_ratio=coverage,
        )
        return brief.model_copy(
            update={
                "top_signals": updated_signals,
                "competitor_arbitrage_radar": updated_radar,
                "deep_dives": updated_dives,
                "catalyst_and_patent_watchlist": updated_watchlist,
                "citation_audit": audit,
            }
        )
