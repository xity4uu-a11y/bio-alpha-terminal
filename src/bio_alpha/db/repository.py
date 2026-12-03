"""Async SQLAlchemy repository for signal upserts, hybrid FTS/vector search, and brief persistence."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from bio_alpha.models import DailyBrief, IntelligenceSignal, SignalSource, SignalType

from .orm import Base, DailyBriefORM, IntelligenceSignalORM, PipelineRunORM, SubscriberORM


def create_engine_and_sessionmaker(
    database_url: str,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(database_url, echo=False, future=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    return engine, session_factory


def compute_local_hash_embedding(content: str, dimensions: int = 1536) -> list[float]:
    """Deterministic unit-normalized bag-of-trigrams hash embedding for zero-key semantic search."""
    vec = [0.0] * dimensions
    tokens = re.findall(r"[a-z0-9]{3,}", content.lower())
    if not tokens:
        return vec
    for token in tokens[:1500]:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "big")
        idx = val % dimensions
        sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=False))


class BioAlphaRepository:
    """Data access layer abstracting PostgreSQL (pgvector + tsvector) and SQLite fallback."""

    def __init__(self, database_url: str, embedding_dimensions: int = 1536) -> None:
        self.database_url = database_url
        self.is_postgres = database_url.startswith("postgresql")
        self.embedding_dimensions = embedding_dimensions
        self.engine, self.session_factory = create_engine_and_sessionmaker(database_url)

    async def init_db(self) -> None:
        async with self.engine.begin() as conn:
            if self.is_postgres:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            await conn.run_sync(Base.metadata.create_all)
            if self.is_postgres:
                await conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS idx_signals_fts_gin "
                        "ON intelligence_signals USING GIN (search_vector)"
                    )
                )

    async def close(self) -> None:
        await self.engine.dispose()

    def _to_model(self, row: IntelligenceSignalORM) -> IntelligenceSignal:
        return IntelligenceSignal(
            source=SignalSource(row.source),
            external_id=row.external_id,
            entity_name=row.entity_name,
            ticker=row.ticker,
            signal_type=SignalType(row.signal_type),
            therapeutic_areas=list(row.therapeutic_areas or []),
            timestamp=row.published_at,
            title=row.title,
            summary=row.summary or "",
            raw_text=row.raw_text,
            url=row.url,
            signal_score=row.signal_score,
            metadata=dict(row.metadata_json or {}),
            content_hash=row.content_hash,
        )

    async def upsert_signals(
        self,
        signals: list[IntelligenceSignal],
        embeddings: dict[str, list[float]] | None = None,
    ) -> int:
        """Idempotently upsert normalized signals and populate FTS + vector fields."""
        if not signals:
            return 0
        embeddings = embeddings or {}
        persisted = 0

        async with self.session_factory() as session:
            for sig in signals:
                stmt = select(IntelligenceSignalORM).where(
                    IntelligenceSignalORM.source == sig.source.value,
                    IntelligenceSignalORM.external_id == sig.external_id,
                )
                existing = (await session.execute(stmt)).scalar_one_or_none()
                emb = embeddings.get(sig.external_id) or compute_local_hash_embedding(
                    f"{sig.entity_name} {sig.title} {' '.join(sig.therapeutic_areas)} {sig.raw_text[:3000]}",
                    dimensions=self.embedding_dimensions,
                )
                fts_blob = (
                    f"{sig.title} {sig.entity_name} {sig.ticker or ''} "
                    f"{sig.external_id} {' '.join(sig.therapeutic_areas)} {sig.summary} {sig.raw_text[:8000]}"
                )

                if existing:
                    if existing.content_hash != sig.content_hash:
                        existing.content_hash = sig.content_hash
                        existing.entity_name = sig.entity_name
                        existing.ticker = sig.ticker
                        existing.signal_type = sig.signal_type.value
                        existing.therapeutic_areas = sig.therapeutic_areas
                        existing.title = sig.title
                        existing.summary = sig.summary
                        existing.raw_text = sig.raw_text
                        existing.url = sig.url
                        existing.published_at = sig.timestamp
                        existing.signal_score = sig.signal_score
                        existing.metadata_json = sig.metadata
                        existing.embedding = emb
                        if not self.is_postgres:
                            existing.search_vector = fts_blob.lower()
                        persisted += 1
                else:
                    row = IntelligenceSignalORM(
                        source=sig.source.value,
                        external_id=sig.external_id,
                        content_hash=sig.content_hash,
                        entity_name=sig.entity_name,
                        ticker=sig.ticker,
                        signal_type=sig.signal_type.value,
                        therapeutic_areas=sig.therapeutic_areas,
                        title=sig.title,
                        summary=sig.summary,
                        raw_text=sig.raw_text,
                        url=sig.url,
                        published_at=sig.timestamp,
                        signal_score=sig.signal_score,
                        metadata_json=sig.metadata,
                        search_vector=None if self.is_postgres else fts_blob.lower(),
                        embedding=emb,
                    )
                    session.add(row)
                    persisted += 1

            await session.flush()
            if self.is_postgres:
                # Maintain PostgreSQL tsvector column if table was created via SQLAlchemy rather than schema.sql
                await session.execute(
                    text(
                        """
                        UPDATE intelligence_signals
                        SET search_vector =
                            setweight(to_tsvector('english', COALESCE(title, '')), 'A') ||
                            setweight(to_tsvector('english', COALESCE(entity_name, '') || ' ' || COALESCE(ticker, '') || ' ' || COALESCE(external_id, '')), 'B') ||
                            setweight(to_tsvector('english', COALESCE(summary, '') || ' ' || LEFT(COALESCE(raw_text, ''), 16000)), 'C')
                        WHERE search_vector IS NULL
                        """
                    )
                )
            await session.commit()

        return persisted

    async def get_recent_signals(
        self,
        lookback_hours: int = 72,
        limit: int = 200,
        source: str | None = None,
    ) -> list[IntelligenceSignal]:
        cutoff = datetime.now(UTC) - timedelta(hours=lookback_hours)
        async with self.session_factory() as session:
            stmt = (
                select(IntelligenceSignalORM)
                .where(IntelligenceSignalORM.ingested_at >= cutoff)
                .order_by(desc(IntelligenceSignalORM.signal_score), desc(IntelligenceSignalORM.published_at))
                .limit(limit)
            )
            if source:
                stmt = stmt.where(IntelligenceSignalORM.source == source)
            rows = (await session.execute(stmt)).scalars().all()
            return [self._to_model(r) for r in rows]

    async def search_signals(
        self,
        query: str,
        limit: int = 25,
    ) -> list[IntelligenceSignal]:
        """Hybrid full-text search (PostgreSQL tsvector plainto_tsquery or SQLite LIKE + semantic rerank)."""
        query_clean = query.strip()
        if not query_clean:
            return await self.get_recent_signals(lookback_hours=168, limit=limit)

        async with self.session_factory() as session:
            if self.is_postgres:
                ts_q = func.plainto_tsquery("english", query_clean)
                rank = func.ts_rank_cd(IntelligenceSignalORM.search_vector, ts_q)
                stmt = (
                    select(IntelligenceSignalORM)
                    .where(IntelligenceSignalORM.search_vector.op("@@")(ts_q))
                    .order_by(desc(rank), desc(IntelligenceSignalORM.published_at))
                    .limit(limit)
                )
                rows = (await session.execute(stmt)).scalars().all()
                return [self._to_model(r) for r in rows]

            # SQLite hybrid fallback: keyword match + cosine similarity reranking
            pattern = f"%{query_clean.lower()}%"
            stmt = (
                select(IntelligenceSignalORM)
                .where(
                    or_(
                        IntelligenceSignalORM.search_vector.like(pattern),
                        func.lower(IntelligenceSignalORM.entity_name).like(pattern),
                        func.lower(IntelligenceSignalORM.title).like(pattern),
                        func.lower(IntelligenceSignalORM.external_id).like(pattern),
                    )
                )
                .order_by(desc(IntelligenceSignalORM.published_at))
                .limit(limit * 3)
            )
            rows = (await session.execute(stmt)).scalars().all()
            q_vec = compute_local_hash_embedding(query_clean, dimensions=self.embedding_dimensions)
            scored = sorted(
                rows,
                key=lambda r: (
                    _cosine_similarity(r.embedding or [], q_vec)
                    + (0.35 if query_clean.lower() in r.title.lower() else 0.0)
                ),
                reverse=True,
            )
            return [self._to_model(r) for r in scored[:limit]]

    async def save_brief(
        self,
        brief: DailyBrief,
        markdown_body: str,
        html_body: str = "",
        pdf_path: str | None = None,
    ) -> DailyBriefORM:
        async with self.session_factory() as session:
            existing = (
                await session.execute(
                    select(DailyBriefORM).where(DailyBriefORM.brief_date == brief.brief_date)
                )
            ).scalar_one_or_none()
            payload = brief.model_dump(mode="json")
            audit_payload = brief.citation_audit.model_dump(mode="json")

            if existing:
                existing.headline = brief.headline
                existing.executive_summary = brief.executive_summary
                existing.markdown_body = markdown_body
                existing.html_body = html_body
                existing.pdf_path = pdf_path
                existing.brief_json = payload
                existing.citation_audit_json = audit_payload
                existing.citation_verified = brief.citation_audit.passed
                existing.llm_provider = brief.llm_provider
                existing.llm_model = brief.llm_model
                existing.signals_analyzed = brief.signals_analyzed
                row = existing
            else:
                count_res = await session.execute(select(func.count(DailyBriefORM.id)))
                next_edition = int(count_res.scalar() or 0) + 1
                brief.edition_number = next_edition
                payload["edition_number"] = next_edition
                row = DailyBriefORM(
                    brief_date=brief.brief_date,
                    edition_number=next_edition,
                    headline=brief.headline,
                    executive_summary=brief.executive_summary,
                    markdown_body=markdown_body,
                    html_body=html_body,
                    pdf_path=pdf_path,
                    brief_json=payload,
                    citation_audit_json=audit_payload,
                    citation_verified=brief.citation_audit.passed,
                    llm_provider=brief.llm_provider,
                    llm_model=brief.llm_model,
                    signals_analyzed=brief.signals_analyzed,
                )
                session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def get_latest_brief(self) -> DailyBriefORM | None:
        async with self.session_factory() as session:
            stmt = select(DailyBriefORM).order_by(desc(DailyBriefORM.brief_date)).limit(1)
            return (await session.execute(stmt)).scalar_one_or_none()

    async def mark_brief_dispatched(self, brief_date: date) -> None:
        async with self.session_factory() as session:
            row = (
                await session.execute(
                    select(DailyBriefORM).where(DailyBriefORM.brief_date == brief_date)
                )
            ).scalar_one_or_none()
            if row:
                row.dispatched_at = datetime.now(UTC)
                await session.commit()

    async def upsert_subscriber(
        self,
        email: str,
        full_name: str | None = None,
        firm: str | None = None,
        tier: str = "institutional",
        include_pdf: bool = True,
        watchlist_tickers: list[str] | None = None,
    ) -> SubscriberORM:
        async with self.session_factory() as session:
            row = (
                await session.execute(select(SubscriberORM).where(SubscriberORM.email == email.lower()))
            ).scalar_one_or_none()
            if row:
                row.full_name = full_name or row.full_name
                row.firm = firm or row.firm
                row.tier = tier
                row.include_pdf = include_pdf
                row.watchlist_tickers = watchlist_tickers or row.watchlist_tickers
                row.active = True
            else:
                row = SubscriberORM(
                    email=email.lower(),
                    full_name=full_name,
                    firm=firm,
                    tier=tier,
                    include_pdf=include_pdf,
                    watchlist_tickers=watchlist_tickers or [],
                    active=True,
                )
                session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def get_active_subscribers(self) -> list[SubscriberORM]:
        async with self.session_factory() as session:
            stmt = select(SubscriberORM).where(SubscriberORM.active.is_(True))
            return list((await session.execute(stmt)).scalars().all())

    async def record_pipeline_run(
        self,
        run_type: str,
        status: str,
        started_at: datetime,
        completed_at: datetime | None,
        signals_fetched: int,
        signals_persisted: int,
        source_stats: dict[str, Any],
        error_message: str | None = None,
    ) -> PipelineRunORM:
        async with self.session_factory() as session:
            row = PipelineRunORM(
                run_type=run_type,
                status=status,
                started_at=started_at,
                completed_at=completed_at,
                signals_fetched=signals_fetched,
                signals_persisted=signals_persisted,
                source_stats_json=source_stats,
                error_message=error_message,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row
