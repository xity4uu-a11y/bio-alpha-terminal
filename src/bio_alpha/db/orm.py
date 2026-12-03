"""SQLAlchemy 2.0 async ORM schema supporting PostgreSQL (pgvector + tsvector) and SQLite fallback."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    Computed,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid_str() -> str:
    return str(uuid.uuid4())


# Cross-dialect column types: native PostgreSQL types in prod, portable JSON/Text in SQLite dev/tests.
JSONVariant = JSON().with_variant(JSONB(), "postgresql")
StringListVariant = JSON().with_variant(ARRAY(Text), "postgresql")
EmbeddingVariant = JSON().with_variant(Vector(1536), "postgresql")
SearchVectorVariant = Text().with_variant(TSVECTOR(), "postgresql")


class Base(DeclarativeBase):
    pass


class IntelligenceSignalORM(Base):
    """Normalized regulatory, clinical, patent, and SEC 8-K filings with FTS + vector embeddings."""

    __tablename__ = "intelligence_signals"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_signals_source_external"),
        Index("idx_signals_published_at", "published_at"),
        Index("idx_signals_source_type", "source", "signal_type"),
        Index("idx_signals_ticker", "ticker"),
        # PostgreSQL GIN index on tsvector is created in sql/schema.sql and DDL hook for Postgres
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    ticker: Mapped[str | None] = mapped_column(String(16), nullable=True)
    signal_type: Mapped[str] = mapped_column(String(64), nullable=False)
    therapeutic_areas: Mapped[list[str]] = mapped_column(StringListVariant, nullable=False, default=list)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    signal_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False, default=dict)

    # Full-text search column (populated via to_tsvector in Postgres or normalized text in SQLite)
    search_vector: Mapped[str | None] = mapped_column(SearchVectorVariant, nullable=True)
    # 1536-dim semantic vector (pgvector Vector(1536) in Postgres, JSON list in SQLite)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVariant, nullable=True)


class DailyBriefORM(Base):
    """Persisted Daily Bio-Alpha Brief with immutable citation verification ledger."""

    __tablename__ = "daily_briefs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    brief_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True, index=True)
    edition_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    markdown_body: Mapped[str] = mapped_column(Text, nullable=False)
    html_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pdf_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    brief_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    citation_audit_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    citation_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    llm_provider: Mapped[str] = mapped_column(String(40), nullable=False)
    llm_model: Mapped[str] = mapped_column(String(80), nullable=False)
    signals_analyzed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class SubscriberORM(Base):
    """Institutional inbox distribution list."""

    __tablename__ = "subscribers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    firm: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tier: Mapped[str] = mapped_column(String(32), nullable=False, default="institutional")
    include_pdf: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    watchlist_tickers: Mapped[list[str]] = mapped_column(StringListVariant, nullable=False, default=list)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class PipelineRunORM(Base):
    """Execution telemetry for scheduled 6:00 AM EST swarm runs."""

    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    signals_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    signals_persisted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_stats_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


# Ensure Computed import is available if callers introspect generated columns
__all__ = [
    "Base",
    "Computed",
    "DailyBriefORM",
    "IntelligenceSignalORM",
    "PipelineRunORM",
    "SubscriberORM",
]
