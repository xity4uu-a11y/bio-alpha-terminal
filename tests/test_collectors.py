"""Mocked async collector tests covering ClinicalTrials, OpenFDA, Federal Register, SEC EDGAR, and Patents."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from reportlab.pdfgen import canvas

from bio_alpha.ingestion.base import clean_html_text, extract_pdf_text
from bio_alpha.ingestion.clinical_trials import CLINICAL_TRIALS_V2_URL, ClinicalTrialsCollector
from bio_alpha.ingestion.federal_register import FEDERAL_REGISTER_URL, FederalRegisterFDACollector
from bio_alpha.ingestion.openfda import (
    OPENFDA_DRUGSFDA_URL,
    OPENFDA_ENFORCEMENT_URL,
    OPENFDA_EVENT_URL,
    OpenFDACollector,
)
from bio_alpha.ingestion.patents import (
    GOOGLE_PATENTS_XHR_URL,
    USPTO_ODP_SEARCH_URL,
    PatentCollector,
)
from bio_alpha.ingestion.sec_edgar import SEC_EFTS_URL, SECEdgar8KCollector
from bio_alpha.models import SignalSource, SignalType


def test_html_and_pdf_extraction() -> None:
    html_sample = "<html><head><style>p{color:red}</style></head><body><h1>Phase 3 Met Primary Endpoint</h1><p>p &lt; 0.001</p></body></html>"
    cleaned = clean_html_text(html_sample)
    assert "Phase 3 Met Primary Endpoint" in cleaned
    assert "p < 0.001" in cleaned
    assert "color:red" not in cleaned

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "US Patent Claim 1: A monoclonal antibody targeting amyloid-beta.")
    c.showPage()
    c.save()
    extracted = extract_pdf_text(buf.getvalue())
    assert "monoclonal antibody" in extracted


@pytest.mark.asyncio
async def test_clinical_trials_collector_with_retry() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    since = now - timedelta(hours=24)

    payload = {
        "studies": [
            {
                "hasResults": False,
                "protocolSection": {
                    "identificationModule": {
                        "nctId": "NCT06123456",
                        "briefTitle": "Phase 3 Study of Drug X in NSCLC",
                    },
                    "statusModule": {
                        "overallStatus": "TERMINATED",
                        "whyStopped": "Lack of efficacy at interim analysis",
                        "lastUpdatePostDateStruct": {"date": "2026-12-02"},
                    },
                    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Apex Oncology Inc."}},
                    "conditionsModule": {"conditions": ["Non-Small Cell Lung Cancer"]},
                    "designModule": {"phases": ["PHASE3"], "enrollmentInfo": {"count": 420}},
                    "armsInterventionsModule": {"interventions": [{"name": "APX-01", "type": "DRUG"}]},
                    "descriptionModule": {"briefSummary": "Randomized Phase 3 NSCLC trial."},
                    "outcomesModule": {"primaryOutcomes": [{"measure": "Overall Survival"}]},
                },
            }
        ]
    }

    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(CLINICAL_TRIALS_V2_URL).mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(200, json=payload),
                httpx.Response(200, json={"studies": []}),
            ]
        )
        async with httpx.AsyncClient() as client:
            collector = ClinicalTrialsCollector(client)
            signals = await collector.fetch_signals(since, now, max_results=10)

        assert route.call_count >= 2
        assert len(signals) == 1
        assert signals[0].external_id == "NCT06123456"
        assert signals[0].signal_type == SignalType.TRIAL_TERMINATED
        assert signals[0].signal_score >= 90.0


@pytest.mark.asyncio
async def test_openfda_and_federal_register_collectors() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    since = now - timedelta(hours=24)

    with respx.mock(assert_all_called=False) as mock:
        mock.get(OPENFDA_ENFORCEMENT_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "recall_number": "D-0199-2027",
                            "recalling_firm": "SterilePharm Corp",
                            "classification": "Class I",
                            "reason_for_recall": "Lack of sterility assurance in injectable vials",
                            "product_description": "Sterile Heparin Injection USP",
                            "report_date": "20261202",
                            "status": "Ongoing",
                        }
                    ]
                },
            )
        )
        mock.get(OPENFDA_DRUGSFDA_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "application_number": "BLA761999",
                            "sponsor_name": "Regeneron Pharmaceuticals",
                            "products": [
                                {
                                    "brand_name": "NOVABIO",
                                    "active_ingredients": [{"name": "NOVAMAB"}],
                                }
                            ],
                            "submissions": [
                                {
                                    "submission_type": "ORIG",
                                    "submission_number": "1",
                                    "submission_status": "AP",
                                    "submission_status_date": "20261201",
                                    "review_priority": "PRIORITY",
                                    "submission_class_code_description": "Type 1 - New Molecular Entity",
                                }
                            ],
                        }
                    ]
                },
            )
        )
        mock.get(OPENFDA_EVENT_URL).mock(return_value=httpx.Response(200, json={"results": []}))
        mock.get(FEDERAL_REGISTER_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "document_number": "2026-24999",
                            "title": "Determination of Regulatory Review Period for Patent Extension; NOVABIO",
                            "type": "Notice",
                            "publication_date": "2026-12-02",
                            "abstract": "FDA determined the regulatory review period for Hatch-Waxman patent extension.",
                            "html_url": "https://www.federalregister.gov/d/2026-24999",
                            "docket_ids": ["FDA-2026-E-1010"],
                        }
                    ]
                },
            )
        )

        async with httpx.AsyncClient() as client:
            fda_signals = await OpenFDACollector(client).fetch_signals(since, now, max_results=10)
            fr_signals = await FederalRegisterFDACollector(client).fetch_signals(since, now, max_results=10)

        assert any(s.signal_type == SignalType.FDA_RECALL and s.external_id == "D-0199-2027" for s in fda_signals)
        assert any(s.signal_type == SignalType.FDA_APPROVAL and s.external_id == "BLA761999-1" for s in fda_signals)
        assert len(fr_signals) == 1
        assert fr_signals[0].external_id == "2026-24999"


@pytest.mark.asyncio
async def test_sec_edgar_and_dual_mode_patent_collectors() -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    since = now - timedelta(hours=24)

    with respx.mock(assert_all_called=False) as mock:
        mock.get(SEC_EFTS_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "hits": {
                        "hits": [
                            {
                                "_id": "0001104659-26-132606:ex99-1.htm",
                                "_source": {
                                    "adsh": "0001104659-26-132606",
                                    "ciks": ["0001953926"],
                                    "display_names": ["Zenas BioPharma, Inc. (ZBIO) (CIK 0001953926)"],
                                    "sics": ["2834"],
                                    "form": "8-K",
                                    "file_type": "EX-99.1",
                                    "file_date": "2026-12-01",
                                    "items": ["8.01"],
                                },
                            }
                        ]
                    }
                },
            )
        )
        mock.get("https://www.sec.gov/Archives/edgar/data/1953926/000110465926132606/ex99-1.htm").mock(
            return_value=httpx.Response(
                200,
                text="<html><body>Zenas BioPharma announced positive Phase 3 topline data meeting its primary endpoint in IgG4-related disease.</body></html>",
            )
        )
        # USPTO ODP primary mode
        mock.get(USPTO_ODP_SEARCH_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "patentFileWrapperDataBag": [
                        {
                            "applicationMetaData": {
                                "patentNumber": "12199999",
                                "inventionTitle": "Bispecific CD19 Antibody for Autoimmune Disease",
                                "firstApplicantName": "Zenas BioPharma, Inc.",
                                "cpcClassificationBag": ["A61K39/395", "C07K16/28"],
                                "grantDate": "2026-12-02",
                                "filingDate": "2024-03-10",
                            }
                        }
                    ]
                },
            )
        )
        # Google Patents keyless fallback mode
        mock.get(GOOGLE_PATENTS_XHR_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "results": {
                        "cluster": [
                            {
                                "result": [
                                    {
                                        "patent": {
                                            "publication_number": "US20260274920A1",
                                            "title": "Engineered TIL cells for solid tumors",
                                            "snippet": "Methods for treating melanoma and NSCLC.",
                                            "assignee": "Iovance Biotherapeutics, Inc.",
                                            "publication_date": "2026-12-01",
                                            "filing_date": "2026-06-05",
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                },
            )
        )

        async with httpx.AsyncClient() as client:
            sec_signals = await SECEdgar8KCollector(client).fetch_signals(since, now, max_results=5)
            odp_signals = await PatentCollector(client, uspto_api_key="test-key").fetch_signals(since, now, max_results=5)
            gp_signals = await PatentCollector(client, uspto_api_key="", enrich_google_claims=False).fetch_signals(since, now, max_results=5)

        assert len(sec_signals) == 1
        assert sec_signals[0].ticker == "ZBIO"
        assert "positive Phase 3 topline data" in sec_signals[0].raw_text
        assert odp_signals[0].source == SignalSource.USPTO_ODP
        assert odp_signals[0].external_id == "US12199999"
        assert gp_signals[0].source == SignalSource.GOOGLE_PATENTS
        assert gp_signals[0].external_id == "US20260274920A1"
