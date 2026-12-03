"""Command-line interface for running Bio-Alpha Terminal ingestion, reasoning, dispatch, and API server."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

import uvicorn

from bio_alpha.api.app import run_daily_swarm
from bio_alpha.config import get_settings
from bio_alpha.db.repository import BioAlphaRepository
from bio_alpha.ingestion.pipeline import IngestionOrchestrator
from bio_alpha.reasoning.engine import AlphaReasoningEngine


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    # Prevent HTTP client libraries from printing query-string API keys in INFO logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


async def _cmd_ingest(lookback_hours: int, max_per_source: int) -> None:
    settings = get_settings()
    repo = BioAlphaRepository(settings.database_url, embedding_dimensions=settings.embedding_dimensions)
    await repo.init_db()
    try:
        orchestrator = IngestionOrchestrator(settings, repo)
        _, summary = await orchestrator.run(lookback_hours=lookback_hours, max_per_source=max_per_source)
        print(json.dumps(summary.model_dump(mode="json"), indent=2))
    finally:
        await repo.close()


async def _cmd_analyze(lookback_hours: int) -> None:
    settings = get_settings()
    repo = BioAlphaRepository(settings.database_url, embedding_dimensions=settings.embedding_dimensions)
    await repo.init_db()
    try:
        signals = await repo.get_recent_signals(lookback_hours=lookback_hours, limit=120)
        engine = AlphaReasoningEngine(settings)
        brief, md = await engine.generate_brief(signals)
        await repo.save_brief(brief=brief, markdown_body=md)
        print(md)
    finally:
        await repo.close()


async def _cmd_run_daily(lookback_hours: int, max_per_source: int, no_email: bool) -> None:
    settings = get_settings()
    repo = BioAlphaRepository(settings.database_url, embedding_dimensions=settings.embedding_dimensions)
    await repo.init_db()
    try:
        result = await run_daily_swarm(
            settings=settings,
            repository=repo,
            lookback_hours=lookback_hours,
            max_per_source=max_per_source,
            dispatch_email=not no_email,
        )
        print(json.dumps(result, indent=2))
    finally:
        await repo.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="bio-alpha",
        description="Bio-Alpha Terminal — Headless Biotech Patent, Clinical Trial, FDA & SEC 8-K Intelligence Engine",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ing = sub.add_parser("ingest", help="Run Phase 1 async federal/patent ingestion pipeline")
    p_ing.add_argument("--hours", type=int, default=24, help="Lookback window in hours")
    p_ing.add_argument("--max-per-source", type=int, default=15, help="Max signals per federal source")

    p_ana = sub.add_parser("analyze", help="Run Phase 2 AI reasoning & citation verification on stored signals")
    p_ana.add_argument("--hours", type=int, default=168, help="DB signal lookback window in hours")

    p_daily = sub.add_parser("run-daily", help="Run full daily swarm (Ingest -> Reason -> Verify -> HTML/PDF/Email)")
    p_daily.add_argument("--hours", type=int, default=24, help="Lookback window in hours")
    p_daily.add_argument("--max-per-source", type=int, default=15, help="Max signals per federal source")
    p_daily.add_argument("--no-email", action="store_true", help="Generate MD/HTML/PDF locally without sending email")

    p_srv = sub.add_parser("serve", help="Start FastAPI server + 6:00 AM EST APScheduler cron")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    settings = get_settings()
    _configure_logging(settings.log_level)

    if args.command == "ingest":
        asyncio.run(_cmd_ingest(args.hours, args.max_per_source))
    elif args.command == "analyze":
        asyncio.run(_cmd_analyze(args.hours))
    elif args.command == "run-daily":
        asyncio.run(_cmd_run_daily(args.hours, args.max_per_source, args.no_email))
    elif args.command == "serve":
        uvicorn.run("bio_alpha.api.app:app", host=args.host, port=args.port, reload=False)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
