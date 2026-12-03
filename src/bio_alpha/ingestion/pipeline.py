"""Async Ingestion Orchestrator: runs all federal & patent collectors concurrently and persists clean signals."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from bio_alpha.config import Settings
from bio_alpha.db.repository import BioAlphaRepository
from bio_alpha.models import IngestionSummary, IntelligenceSignal
from bio_alpha.reasoning.competitor_graph import enrich_signal_entities_and_areas

from .clinical_trials import ClinicalTrialsCollector
from .federal_register import FederalRegisterFDACollector
from .openfda import OpenFDACollector
from .patents import PatentCollector
from .sec_edgar import SECEdgar8KCollector

logger = logging.getLogger(__name__)


class IngestionOrchestrator:
    """Coordinates parallel async collection, enrichment, deduplication, DB upsert, and JSON snapshot export."""

    def __init__(self, settings: Settings, repository: BioAlphaRepository) -> None:
        self.settings = settings
        self.repository = repository

    async def run(
        self,
        lookback_hours: int | None = None,
        max_per_source: int = 18,
    ) -> tuple[list[IntelligenceSignal], IngestionSummary]:
        started_at = datetime.now(UTC)
        hours = lookback_hours or self.settings.ingestion_lookback_hours
        since = started_at - timedelta(hours=hours)

        timeout = httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0)
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)

        async with httpx.AsyncClient(timeout=timeout, limits=limits, follow_redirects=True) as client:
            collectors = [
                ClinicalTrialsCollector(client),
                OpenFDACollector(client, api_key=self.settings.openfda_api_key),
                FederalRegisterFDACollector(client),
                SECEdgar8KCollector(client, user_agent=self.settings.sec_user_agent),
                PatentCollector(client, uspto_api_key=self.settings.uspto_api_key),
            ]

            tasks = [
                collector.fetch_signals(since=since, until=started_at, max_results=max_per_source)
                for collector in collectors
            ]
            raw_results = await asyncio.gather(*tasks, return_exceptions=True)

        per_source_counts: dict[str, int] = {}
        per_source_errors: dict[str, str] = {}
        deduped: dict[tuple[str, str], IntelligenceSignal] = {}

        for collector, result in zip(collectors, raw_results, strict=True):
            if isinstance(result, Exception):
                logger.error("Collector %s failed: %s", collector.source_name, result)
                per_source_errors[collector.source_name] = str(result)
                per_source_counts[collector.source_name] = 0
                continue

            per_source_counts[collector.source_name] = len(result)
            for sig in result:
                enriched = enrich_signal_entities_and_areas(sig)
                deduped[(enriched.source.value, enriched.external_id)] = enriched

        signals = sorted(
            deduped.values(),
            key=lambda s: (s.signal_score, s.timestamp),
            reverse=True,
        )

        persisted = await self.repository.upsert_signals(signals)

        snapshot_path = self._write_json_snapshot(signals, started_at)
        completed_at = datetime.now(UTC)
        status = "succeeded" if not per_source_errors else ("partial" if signals else "failed")

        await self.repository.record_pipeline_run(
            run_type="ingest",
            status=status,
            started_at=started_at,
            completed_at=completed_at,
            signals_fetched=len(signals),
            signals_persisted=persisted,
            source_stats={"counts": per_source_counts, "errors": per_source_errors},
            error_message="; ".join(f"{k}: {v}" for k, v in per_source_errors.items()) or None,
        )

        summary = IngestionSummary(
            started_at=started_at,
            completed_at=completed_at,
            lookback_hours=hours,
            total_fetched=len(signals),
            total_persisted=persisted,
            per_source_counts=per_source_counts,
            per_source_errors=per_source_errors,
            snapshot_path=str(snapshot_path),
        )
        return signals, summary

    def _write_json_snapshot(self, signals: list[IntelligenceSignal], ts: datetime) -> Path:
        self.settings.ensure_dirs()
        snapshot_file = self.settings.data_dir / "snapshots" / f"signals-{ts.strftime('%Y-%m-%d')}.json"
        payload = {
            "generated_at": ts.isoformat(),
            "count": len(signals),
            "signals": [s.model_dump(mode="json") for s in signals],
        }
        snapshot_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return snapshot_file
