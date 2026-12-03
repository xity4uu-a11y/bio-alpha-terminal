"""Unified Pydantic v2 domain models for Bio-Alpha Terminal."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator


def _validate_http_url(value: Any) -> str:
    url = str(value).strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Only valid http(s) URLs are allowed, rejected: {url!r}")
    return url


class SignalSource(str, Enum):
    CLINICAL_TRIALS = "clinical_trials"
    OPENFDA_ENFORCEMENT = "openfda_enforcement"
    OPENFDA_DRUGSFDA = "openfda_drugsfda"
    OPENFDA_EVENT = "openfda_event"
    FEDERAL_REGISTER_FDA = "federal_register_fda"
    SEC_EDGAR_8K = "sec_edgar_8k"
    USPTO_ODP = "uspto_odp"
    GOOGLE_PATENTS = "google_patents"


class SignalType(str, Enum):
    TRIAL_TERMINATED = "trial_terminated"
    TRIAL_SUSPENDED = "trial_suspended"
    TRIAL_WITHDRAWN = "trial_withdrawn"
    TRIAL_COMPLETED = "trial_completed"
    TRIAL_RESULTS_POSTED = "trial_results_posted"
    TRIAL_STATUS_UPDATE = "trial_status_update"
    FDA_APPROVAL = "fda_approval"
    FDA_RECALL = "fda_recall"
    FDA_ADVERSE_EVENT = "fda_adverse_event"
    FDA_DOCKET = "fda_docket"
    SEC_8K_CLINICAL = "sec_8k_clinical"
    SEC_8K_REGULATORY = "sec_8k_regulatory"
    PATENT_GRANTED = "patent_granted"
    PATENT_PUBLISHED = "patent_published"


class MarketSentiment(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    CATALYST_WATCH = "CATALYST_WATCH"
    MIXED = "MIXED"


class IntelligenceSignal(BaseModel):
    """Canonical normalized record across ClinicalTrials, OpenFDA, SEC EDGAR, Federal Register & Patents."""

    source: SignalSource
    external_id: str = Field(..., min_length=1, max_length=128)
    entity_name: str = Field(..., min_length=1, max_length=255)
    ticker: str | None = Field(default=None, max_length=16)
    signal_type: SignalType
    therapeutic_areas: list[str] = Field(default_factory=list)
    timestamp: datetime
    title: str = Field(..., min_length=1)
    summary: str = ""
    raw_text: str = Field(..., min_length=1)
    url: str = Field(..., min_length=1)
    signal_score: float = Field(default=0.0, ge=0.0, le=100.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    content_hash: str = ""

    @field_validator("timestamp", mode="before")
    @classmethod
    def ensure_utc(cls, value: Any) -> datetime:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if isinstance(value, date) and not isinstance(value, datetime):
            return datetime(value.year, value.month, value.day, tzinfo=UTC)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                return value.replace(tzinfo=UTC)
            return value.astimezone(UTC)
        raise ValueError(f"Unsupported timestamp: {value!r}")

    @field_validator("entity_name", "title", "external_id", mode="before")
    @classmethod
    def strip_strings(cls, value: Any) -> str:
        return str(value).strip()

    @field_validator("url", mode="before")
    @classmethod
    def validate_url_scheme(cls, value: Any) -> str:
        return _validate_http_url(value)

    @model_validator(mode="after")
    def populate_content_hash(self) -> IntelligenceSignal:
        if not self.content_hash:
            payload = "|".join(
                [
                    self.source.value,
                    self.external_id,
                    self.title,
                    self.raw_text[:2000],
                ]
            )
            self.content_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return self


class CitationRef(BaseModel):
    """Strict traceable reference linking an analytical claim to a verified primary filing."""

    external_id: str = Field(..., description="NCT ID, Patent Number, SEC Accession No, FDA Recall/NDA No, or FedReg Doc No")
    source: str
    url: str
    quote_excerpt: str = ""
    verified: bool = False

    @field_validator("url", mode="before")
    @classmethod
    def validate_url_scheme(cls, value: Any) -> str:
        return _validate_http_url(value)


class CompetitorImpact(BaseModel):
    """Cross-referenced valuation/competitive impact on a peer company in the same therapeutic space."""

    source_entity: str
    source_external_id: str
    competitor_name: str
    ticker: str | None = None
    impact_direction: MarketSentiment
    mechanism_or_indication: str
    rationale: str
    supporting_citations: list[CitationRef] = Field(default_factory=list)


class MarketMovingSignal(BaseModel):
    """Ranked institutional alpha signal for the Daily Brief."""

    rank: int = Field(..., ge=1)
    headline: str
    entity_name: str
    ticker: str | None = None
    sentiment: MarketSentiment
    conviction: Literal["HIGH", "MEDIUM", "WATCH"]
    signal_type: str
    core_signal: str
    market_implication: str
    competitor_impacts: list[CompetitorImpact] = Field(default_factory=list)
    citations: list[CitationRef] = Field(..., min_length=1)


class DeepDiveEntry(BaseModel):
    """In-depth technical breakdown with verbatim verifiable filings."""

    title: str
    entity_name: str
    ticker: str | None = None
    category: str
    technical_breakdown: str
    arbitrage_thesis: str
    risk_factors: list[str] = Field(default_factory=list)
    citations: list[CitationRef] = Field(..., min_length=1)


class WatchlistItem(BaseModel):
    """Upcoming FDA catalyst, clinical readout, or patent moat item."""

    entity_name: str
    ticker: str | None = None
    event_type: str
    identifier: str
    date_or_window: str
    detail: str
    url: str

    @field_validator("url", mode="before")
    @classmethod
    def validate_url_scheme(cls, value: Any) -> str:
        return _validate_http_url(value)


class CitationAuditReport(BaseModel):
    """Deterministic anti-hallucination verification result."""

    passed: bool
    total_citations_checked: int
    verified_citations: int
    rejected_citations: list[str] = Field(default_factory=list)
    hallucinated_ids_detected: list[str] = Field(default_factory=list)
    coverage_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class DailyBrief(BaseModel):
    """Structured Daily Bio-Alpha Brief ready for Markdown, HTML email, and PDF rendering."""

    brief_date: date
    edition_number: int = 1
    headline: str
    executive_summary: str
    market_pulse: dict[str, int] = Field(default_factory=dict)
    top_signals: list[MarketMovingSignal] = Field(default_factory=list)
    competitor_arbitrage_radar: list[CompetitorImpact] = Field(default_factory=list)
    deep_dives: list[DeepDiveEntry] = Field(default_factory=list)
    catalyst_and_patent_watchlist: list[WatchlistItem] = Field(default_factory=list)
    citation_audit: CitationAuditReport
    llm_provider: str
    llm_model: str
    signals_analyzed: int = 0
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class IngestionSummary(BaseModel):
    """Telemetry returned by the async ingestion orchestrator."""

    started_at: datetime
    completed_at: datetime
    lookback_hours: int
    total_fetched: int
    total_persisted: int
    per_source_counts: dict[str, int] = Field(default_factory=dict)
    per_source_errors: dict[str, str] = Field(default_factory=dict)
    snapshot_path: str | None = None
