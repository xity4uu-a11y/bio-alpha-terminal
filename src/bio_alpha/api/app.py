"""FastAPI orchestration server with APScheduler 6:00 AM EST daily swarm cron."""

from __future__ import annotations

import hmac
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, field_validator

from bio_alpha.config import Settings, get_settings
from bio_alpha.db.repository import BioAlphaRepository
from bio_alpha.dispatch.email_client import BriefDispatcher
from bio_alpha.ingestion.pipeline import IngestionOrchestrator
from bio_alpha.reasoning.engine import AlphaReasoningEngine

logger = logging.getLogger(__name__)
# Prevent httpx/httpcore from logging query-string API keys (e.g., OpenFDA api_key) at INFO level
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SubscriberCreate(BaseModel):
    email: str
    full_name: str | None = None
    firm: str | None = None
    tier: str = "institutional"
    include_pdf: bool = True
    watchlist_tickers: list[str] = []

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not EMAIL_RE.match(cleaned):
            raise ValueError("Invalid email address format")
        return cleaned


class DailyRunRequest(BaseModel):
    lookback_hours: int = 24
    max_per_source: int = 15
    dispatch_email: bool = True


async def run_daily_swarm(
    settings: Settings,
    repository: BioAlphaRepository,
    *,
    lookback_hours: int | None = None,
    max_per_source: int = 18,
    dispatch_email: bool = True,
) -> dict[str, Any]:
    """Execute the full end-to-end daily Bio-Alpha swarm: Ingest -> Reason -> Verify -> Render/Dispatch."""
    orchestrator = IngestionOrchestrator(settings, repository)
    signals, ingest_summary = await orchestrator.run(
        lookback_hours=lookback_hours or settings.ingestion_lookback_hours,
        max_per_source=max_per_source,
    )

    if not signals:
        signals = await repository.get_recent_signals(lookback_hours=168, limit=60)
    if not signals:
        raise RuntimeError("No signals available from live ingestion or recent database window.")

    engine = AlphaReasoningEngine(settings)
    brief, markdown_body = await engine.generate_brief(signals)

    dispatcher = BriefDispatcher(settings)
    subscribers = await repository.get_active_subscribers()
    recipients = [s.email for s in subscribers] or settings.recipient_list

    dispatch_res = await dispatcher.render_and_dispatch(
        brief=brief,
        markdown_body=markdown_body,
        recipients=recipients if dispatch_email else [],
    )
    html_body = dispatch_res.html_path.read_text(encoding="utf-8")

    saved_brief = await repository.save_brief(
        brief=brief,
        markdown_body=markdown_body,
        html_body=html_body,
        pdf_path=str(dispatch_res.pdf_path),
    )
    if dispatch_res.dispatched:
        await repository.mark_brief_dispatched(brief.brief_date)

    return {
        "brief_id": saved_brief.id,
        "brief_date": brief.brief_date.isoformat(),
        "edition_number": saved_brief.edition_number,
        "headline": brief.headline,
        "signals_fetched": ingest_summary.total_fetched,
        "signals_persisted": ingest_summary.total_persisted,
        "per_source_counts": ingest_summary.per_source_counts,
        "per_source_errors": ingest_summary.per_source_errors,
        "citation_audit": brief.citation_audit.model_dump(mode="json"),
        "dispatch": {
            "provider": dispatch_res.provider,
            "dispatched": dispatch_res.dispatched,
            "recipients_count": len(dispatch_res.recipients),
            "markdown_path": str(dispatch_res.markdown_path),
            "html_path": str(dispatch_res.html_path),
            "pdf_path": str(dispatch_res.pdf_path),
            "error": dispatch_res.error,
        },
    }


def create_app(
    settings: Settings | None = None,
    enable_scheduler: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()
    repo = BioAlphaRepository(cfg.database_url, embedding_dimensions=cfg.embedding_dimensions)
    scheduler = AsyncIOScheduler(timezone=ZoneInfo("America/New_York"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await repo.init_db()
        app.state.settings = cfg
        app.state.repo = repo
        app.state.scheduler = scheduler

        if enable_scheduler:
            trigger = CronTrigger(
                hour=cfg.schedule_hour_est,
                minute=cfg.schedule_minute_est,
                timezone=ZoneInfo("America/New_York"),
            )
            scheduler.add_job(
                run_daily_swarm,
                trigger=trigger,
                kwargs={"settings": cfg, "repository": repo},
                id="bio_alpha_daily_6am_est",
                replace_existing=True,
                misfire_grace_time=1800,
            )
            scheduler.start()
            logger.info(
                "APScheduler started: Bio-Alpha daily swarm scheduled for %02d:%02d America/New_York",
                cfg.schedule_hour_est,
                cfg.schedule_minute_est,
            )
        try:
            yield
        finally:
            if scheduler.running:
                scheduler.shutdown(wait=False)
            await repo.close()

    app = FastAPI(
        title="Bio-Alpha Terminal API",
        description="Headless Biotech Patents, Clinical Trials, FDA & SEC 8-K Intelligence Engine",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-API-Key"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    def require_admin_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
        """Fail-closed admin authentication for mutating endpoints (triggering runs or adding subscribers)."""
        expected = cfg.admin_api_key.strip()
        if not expected:
            raise HTTPException(
                status_code=503,
                detail="ADMIN_API_KEY is not configured; mutating endpoints are disabled by default for security.",
            )
        if not x_api_key or not hmac.compare_digest(x_api_key, expected):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        next_run = None
        if scheduler.running:
            job = scheduler.get_job("bio_alpha_daily_6am_est")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()
        provider, model = cfg.resolve_llm_provider()
        return {
            "status": "ok",
            "service": "bio-alpha-terminal",
            "database_backend": "postgresql" if cfg.is_postgres else "sqlite",
            "llm_engine": f"{provider}/{model}",
            "email_provider": cfg.email_provider,
            "next_scheduled_run_est": next_run,
            "timestamp_utc": datetime.now(UTC).isoformat(),
        }

    @app.get("/signals")
    async def list_signals(
        q: str | None = Query(default=None, description="Full-text / semantic search query"),
        source: str | None = Query(default=None, description="Filter by source enum"),
        limit: int = Query(default=25, ge=1, le=200),
    ) -> dict[str, Any]:
        if q:
            items = await repo.search_signals(q, limit=limit)
        else:
            items = await repo.get_recent_signals(lookback_hours=168, limit=limit, source=source)
        return {"count": len(items), "signals": [s.model_dump(mode="json") for s in items]}

    @app.get("/briefs/latest")
    async def latest_brief() -> dict[str, Any]:
        row = await repo.get_latest_brief()
        if not row:
            raise HTTPException(status_code=404, detail="No Daily Bio-Alpha Brief generated yet.")
        return {
            "id": row.id,
            "brief_date": row.brief_date.isoformat(),
            "edition_number": row.edition_number,
            "headline": row.headline,
            "citation_verified": row.citation_verified,
            "citation_audit": row.citation_audit_json,
            "pdf_path": row.pdf_path,
            "markdown": row.markdown_body,
            "brief": row.brief_json,
        }

    @app.get("/briefs/latest/html", response_class=HTMLResponse)
    async def latest_brief_html() -> HTMLResponse:
        row = await repo.get_latest_brief()
        if not row or not row.html_body:
            raise HTTPException(status_code=404, detail="No rendered HTML brief available yet.")
        return HTMLResponse(
            content=row.html_body,
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src https:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            },
        )

    @app.post("/runs/daily", dependencies=[Depends(require_admin_api_key)])
    async def trigger_daily_run(req: DailyRunRequest | None = None) -> dict[str, Any]:
        params = req or DailyRunRequest()
        return await run_daily_swarm(
            settings=cfg,
            repository=repo,
            lookback_hours=params.lookback_hours,
            max_per_source=params.max_per_source,
            dispatch_email=params.dispatch_email,
        )

    @app.post("/subscribers", dependencies=[Depends(require_admin_api_key)])
    async def add_subscriber(payload: SubscriberCreate) -> dict[str, Any]:
        sub = await repo.upsert_subscriber(
            email=str(payload.email),
            full_name=payload.full_name,
            firm=payload.firm,
            tier=payload.tier,
            include_pdf=payload.include_pdf,
            watchlist_tickers=payload.watchlist_tickers,
        )
        return {
            "id": sub.id,
            "email": sub.email,
            "tier": sub.tier,
            "include_pdf": sub.include_pdf,
            "active": sub.active,
        }

    return app


app = create_app()
