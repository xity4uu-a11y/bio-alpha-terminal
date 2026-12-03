"""Integration tests for async DB persistence, FTS search, HTML/PDF rendering, dispatch gate, and FastAPI."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from bio_alpha.api.app import create_app
from bio_alpha.config import Settings
from bio_alpha.db.repository import BioAlphaRepository
from bio_alpha.dispatch.email_client import BriefDispatcher
from bio_alpha.dispatch.pdf_generator import generate_brief_pdf
from bio_alpha.dispatch.renderer import render_brief_html
from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType
from bio_alpha.reasoning.engine import AlphaReasoningEngine


def _make_signals() -> list[IntelligenceSignal]:
    return [
        IntelligenceSignal(
            source=SignalSource.SEC_EDGAR_8K,
            external_id="0001104659-26-132606",
            entity_name="Zenas BioPharma, Inc.",
            ticker="ZBIO",
            signal_type=SignalType.SEC_8K_CLINICAL,
            therapeutic_areas=["Autoimmune & Immunology"],
            timestamp=datetime(2026, 12, 2, 13, 0, tzinfo=UTC),
            title="[SEC 8-K | ZBIO] Positive Phase 3 topline results in IgG4-related disease",
            summary="Zenas BioPharma reported positive Phase 3 topline data meeting its primary endpoint.",
            raw_text="Accession: 0001104659-26-132606\nObexelimab met primary endpoint in IgG4-RD.",
            url="https://www.sec.gov/Archives/edgar/data/1953926/000110465926132606/ex99-1.htm",
            signal_score=93.0,
        ),
        IntelligenceSignal(
            source=SignalSource.CLINICAL_TRIALS,
            external_id="NCT06999001",
            entity_name="NeuroNova Therapeutics",
            signal_type=SignalType.TRIAL_TERMINATED,
            therapeutic_areas=["Alzheimer's & Neurodegeneration"],
            timestamp=datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
            title="[PHASE2 | TERMINATED] NeuroNova Therapeutics: Phase 2 Alzheimer's Trial Halted",
            summary="Terminated due to interim futility in early Alzheimer's disease.",
            raw_text="NCT06999001 halted for futility.",
            url="https://clinicaltrials.gov/study/NCT06999001",
            signal_score=91.0,
            metadata={"why_stopped": "Interim futility"},
        ),
        IntelligenceSignal(
            source=SignalSource.GOOGLE_PATENTS,
            external_id="US20260274920A1",
            entity_name="Iovance Biotherapeutics, Inc.",
            ticker="IOVA",
            signal_type=SignalType.PATENT_PUBLISHED,
            therapeutic_areas=["Oncology, IO & Cell Therapy"],
            timestamp=datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
            title="[US Patent | US20260274920A1] Iovance Biotherapeutics: Engineered TIL Cells",
            summary="Engineered antigen presenting cells for tumor infiltrating lymphocytes in melanoma & NSCLC.",
            raw_text="US20260274920A1 TIL therapy patent claims.",
            url="https://patents.google.com/patent/US20260274920A1/en",
            signal_score=80.0,
        ),
    ]


@pytest.mark.asyncio
async def test_db_reasoning_render_pdf_and_fastapi(tmp_path: Path) -> None:
    db_path = tmp_path / "test_bio_alpha.db"
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        llm_provider="offline",
        email_provider="dry_run",
        admin_api_key="test-admin-secret-key",
        output_dir=tmp_path / "out",
        data_dir=tmp_path / "data",
    )
    settings.ensure_dirs()

    repo = BioAlphaRepository(settings.database_url)
    await repo.init_db()
    try:
        signals = _make_signals()
        inserted = await repo.upsert_signals(signals)
        assert inserted == 3
        # Idempotent second upsert should write 0 duplicates
        inserted_again = await repo.upsert_signals(signals)
        assert inserted_again == 0

        # Hybrid search test
        hits = await repo.search_signals("Alzheimer")
        assert len(hits) == 1
        assert hits[0].external_id == "NCT06999001"

        # Reasoning + Citation Gate
        engine = AlphaReasoningEngine(settings)
        brief, md = await engine.generate_brief(signals, brief_date=date(2026, 12, 3))
        assert brief.citation_audit.passed is True
        assert "NCT06999001" in md
        assert "0001104659-26-132606" in md

        # HTML + PDF + Dry-Run Dispatch
        html_out = render_brief_html(brief)
        assert "BIO-ALPHA TERMINAL" in html_out
        assert "CITATIONS 100% VERIFIED" in html_out

        pdf_file = generate_brief_pdf(brief, tmp_path / "brief.pdf")
        assert pdf_file.exists()
        assert pdf_file.read_bytes().startswith(b"%PDF-")

        dispatcher = BriefDispatcher(settings)
        disp = await dispatcher.render_and_dispatch(brief, md)
        assert disp.error is None
        assert disp.markdown_path.exists()
        assert disp.html_path.exists()
        assert disp.pdf_path.exists()

        # Persist brief for FastAPI inspection
        await repo.save_brief(brief=brief, markdown_body=md, html_body=html_out, pdf_path=str(disp.pdf_path))
    finally:
        await repo.close()

    # FastAPI endpoints test
    app = create_app(settings=settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_health = await client.get("/health")
            assert r_health.status_code == 200
            assert r_health.json()["status"] == "ok"

            r_sig = await client.get("/signals", params={"q": "Zenas"})
            assert r_sig.status_code == 200
            assert r_sig.json()["count"] == 1

            r_sub = await client.post(
                "/subscribers",
                headers={"X-API-Key": "test-admin-secret-key"},
                json={"email": "pm@biotechfund.com", "firm": "Alpha Biotech LP", "tier": "institutional"},
            )
            assert r_sub.status_code == 200
            assert r_sub.json()["email"] == "pm@biotechfund.com"

            r_brief = await client.get("/briefs/latest")
            assert r_brief.status_code == 200
            assert r_brief.json()["citation_verified"] is True

            r_html = await client.get("/briefs/latest/html")
            assert r_html.status_code == 200
            assert "BIO-ALPHA TERMINAL" in r_html.text


@pytest.mark.asyncio
async def test_dispatcher_blocks_email_when_citation_gate_fails(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'g.db').as_posix()}",
        llm_provider="offline",
        email_provider="resend",
        resend_api_key="re_dummy",
        output_dir=tmp_path / "out",
        data_dir=tmp_path / "data",
    )
    settings.ensure_dirs()
    engine = AlphaReasoningEngine(settings)
    brief, md = await engine.generate_brief(_make_signals(), brief_date=date(2026, 12, 3))
    tampered = brief.model_copy(
        update={
            "citation_audit": brief.citation_audit.model_copy(
                update={"passed": False, "hallucinated_ids_detected": ["NCT99999999"]}
            )
        }
    )
    dispatcher = BriefDispatcher(settings)
    res = await dispatcher.render_and_dispatch(tampered, md, enforce_citation_gate=True)
    assert res.dispatched is False
    assert res.error is not None
    assert "strict citation gate failed" in res.error
