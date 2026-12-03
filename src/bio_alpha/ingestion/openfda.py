"""OpenFDA async collector covering Drug Enforcement Recalls, Drugs@FDA Approvals, and Serious Adverse Events."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType

from .base import AsyncRateLimiter, BaseCollector

logger = logging.getLogger(__name__)

OPENFDA_ENFORCEMENT_URL = "https://api.fda.gov/drug/enforcement.json"
OPENFDA_DRUGSFDA_URL = "https://api.fda.gov/drug/drugsfda.json"
OPENFDA_EVENT_URL = "https://api.fda.gov/drug/event.json"


def _parse_fda_yyyymmdd(val: str | None, fallback: datetime) -> datetime:
    if not val:
        return fallback
    cleaned = val.strip()[:8]
    try:
        return datetime.strptime(cleaned, "%Y%m%d").replace(tzinfo=UTC)
    except ValueError:
        return fallback


class OpenFDACollector(BaseCollector):
    """Fetches drug recalls, NDA/BLA approvals, and serious FAERS adverse events from OpenFDA."""

    source_name = "openfda"

    def __init__(self, client: httpx.AsyncClient, api_key: str = "") -> None:
        super().__init__(
            client=client,
            rate_limiter=AsyncRateLimiter(requests_per_second=3.5, max_concurrency=3),
        )
        self.api_key = api_key

    def _with_key(self, params: dict[str, Any]) -> dict[str, Any]:
        out = dict(params)
        if self.api_key:
            out["api_key"] = self.api_key
        return out

    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 30,
    ) -> list[IntelligenceSignal]:
        per_feed = max(5, max_results // 3)
        results = await asyncio.gather(
            self._fetch_enforcement(since, until, limit=per_feed),
            self._fetch_drugsfda(since, until, limit=per_feed),
            self._fetch_serious_events(since, until, limit=per_feed),
            return_exceptions=True,
        )
        combined: list[IntelligenceSignal] = []
        for res in results:
            if isinstance(res, Exception):
                logger.warning("OpenFDA sub-feed failed: %s", res)
                continue
            combined.extend(res)
        return combined[:max_results]

    async def _fetch_enforcement(
        self,
        since: datetime,
        until: datetime,
        limit: int = 10,
    ) -> list[IntelligenceSignal]:
        # OpenFDA enforcement reports are batched weekly; widen slightly if 24h returns zero so brief has latest recalls
        start_str = (since - timedelta(days=14)).strftime("%Y%m%d")
        end_str = until.strftime("%Y%m%d")
        params = self._with_key(
            {
                "search": f"report_date:[{start_str} TO {end_str}]",
                "sort": "report_date:desc",
                "limit": limit,
            }
        )
        try:
            data = await self.get_json(OPENFDA_ENFORCEMENT_URL, params=params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                # Fallback to most recent enforcement reports regardless of batch lag
                data = await self.get_json(
                    OPENFDA_ENFORCEMENT_URL,
                    params=self._with_key({"sort": "report_date:desc", "limit": limit}),
                )
            else:
                raise

        signals: list[IntelligenceSignal] = []
        for item in data.get("results", []):
            recall_no = item.get("recall_number") or item.get("event_id")
            if not recall_no:
                continue
            firm = item.get("recalling_firm") or "Unknown Manufacturer"
            classification = item.get("classification") or "Unclassified"
            reason = item.get("reason_for_recall") or "No reason specified"
            product = item.get("product_description") or "Pharmaceutical product"
            status = item.get("status") or "Ongoing"
            report_date = item.get("report_date")
            ts = _parse_fda_yyyymmdd(report_date, fallback=until)

            score = 84.0 if "Class I" in classification else 64.0 if "Class II" in classification else 44.0
            if any(k in product.lower() for k in ("injection", "injectable", "sterile", "infusion", "biologic", "tablet", "capsule")):
                score = min(score + 6.0, 95.0)

            url = f"https://api.fda.gov/drug/enforcement.json?search=recall_number:%22{recall_no}%22"
            raw_text = (
                f"Recall Number: {recall_no}\n"
                f"Recalling Firm: {firm}\n"
                f"Classification: {classification}\n"
                f"Status: {status}\n"
                f"Report Date: {report_date}\n"
                f"Distribution: {item.get('distribution_pattern', 'N/A')}\n"
                f"Product Description: {product}\n"
                f"Reason for Recall: {reason}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.OPENFDA_ENFORCEMENT,
                    external_id=str(recall_no),
                    entity_name=firm,
                    signal_type=SignalType.FDA_RECALL,
                    timestamp=ts,
                    title=f"[FDA {classification} Recall] {firm}: {reason[:120]}",
                    summary=f"{classification} recall ({recall_no}) by {firm} — {reason[:180]}",
                    raw_text=raw_text,
                    url=url,
                    signal_score=score,
                    metadata={
                        "recall_number": recall_no,
                        "event_id": item.get("event_id"),
                        "classification": classification,
                        "status": status,
                        "report_date": report_date,
                        "distribution_pattern": item.get("distribution_pattern"),
                        "voluntary_mandated": item.get("voluntary_mandated"),
                    },
                )
            )
        return signals

    async def _fetch_drugsfda(
        self,
        since: datetime,
        until: datetime,
        limit: int = 10,
    ) -> list[IntelligenceSignal]:
        # Drugs@FDA updates in batches; scan recent window for newly approved NDA/BLA submissions
        start_str = (since - timedelta(days=30)).strftime("%Y%m%d")
        end_str = until.strftime("%Y%m%d")
        params = self._with_key(
            {
                "search": f'submissions.submission_status:"AP" AND submissions.submission_status_date:[{start_str} TO {end_str}]',
                "limit": limit,
            }
        )
        try:
            data = await self.get_json(OPENFDA_DRUGSFDA_URL, params=params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return []
            raise

        signals: list[IntelligenceSignal] = []
        for item in data.get("results", []):
            app_no = item.get("application_number")
            if not app_no:
                continue
            sponsor = item.get("sponsor_name") or "Unknown Sponsor"
            products = item.get("products") or []
            submissions = item.get("submissions") or []

            # Pick most recent approved submission
            ap_subs = [s for s in submissions if s.get("submission_status") == "AP" and s.get("submission_status_date")]
            ap_subs.sort(key=lambda s: s.get("submission_status_date", ""), reverse=True)
            latest_sub = ap_subs[0] if ap_subs else (submissions[0] if submissions else {})

            sub_type = latest_sub.get("submission_type", "SUPPL")
            sub_class = latest_sub.get("submission_class_code_description", "Regulatory Action")
            review_priority = latest_sub.get("review_priority", "STANDARD")
            sub_date = latest_sub.get("submission_status_date")
            ts = _parse_fda_yyyymmdd(sub_date, fallback=until)

            brand_names = sorted({p.get("brand_name", "") for p in products if p.get("brand_name")})
            ingredients = sorted(
                {
                    ing.get("name", "")
                    for p in products
                    for ing in p.get("active_ingredients", [])
                    if ing.get("name")
                }
            )
            brand_label = ", ".join(brand_names[:3]) or app_no

            is_orig = sub_type == "ORIG"
            is_bla = app_no.startswith("BLA")
            is_nda = app_no.startswith("NDA")
            score = 88.0 if (is_orig and (is_bla or is_nda)) else 74.0 if (is_bla or is_nda) else 54.0
            if review_priority == "PRIORITY":
                score = min(score + 6.0, 96.0)

            numeric_appl = "".join(ch for ch in app_no if ch.isdigit())
            url = (
                f"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm"
                f"?event=overview.process&ApplNo={numeric_appl}"
            )
            raw_text = (
                f"Application Number: {app_no}\n"
                f"Sponsor: {sponsor}\n"
                f"Brand Name(s): {', '.join(brand_names) or 'N/A'}\n"
                f"Active Ingredients: {', '.join(ingredients) or 'N/A'}\n"
                f"Latest Approved Submission: {sub_type}-{latest_sub.get('submission_number', '')} ({sub_class})\n"
                f"Review Priority: {review_priority}\n"
                f"Approval Date: {sub_date}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.OPENFDA_DRUGSFDA,
                    external_id=f"{app_no}-{latest_sub.get('submission_number', 'LATEST')}",
                    entity_name=sponsor,
                    signal_type=SignalType.FDA_APPROVAL,
                    timestamp=ts,
                    title=f"[FDA Approval | {app_no}] {sponsor}: {brand_label} ({sub_type} - {sub_class})",
                    summary=f"FDA approved {app_no} ({brand_label}) for {sponsor}; priority={review_priority}, date={sub_date}",
                    raw_text=raw_text,
                    url=url,
                    signal_score=score,
                    metadata={
                        "application_number": app_no,
                        "brand_names": brand_names,
                        "active_ingredients": ingredients,
                        "submission_type": sub_type,
                        "submission_class": sub_class,
                        "review_priority": review_priority,
                        "approval_date": sub_date,
                    },
                )
            )
        return signals

    async def _fetch_serious_events(
        self,
        since: datetime,
        until: datetime,
        limit: int = 8,
    ) -> list[IntelligenceSignal]:
        # Serious FAERS adverse events (death / life-threatening) received recently
        start_str = (since - timedelta(days=45)).strftime("%Y%m%d")
        end_str = until.strftime("%Y%m%d")
        params = self._with_key(
            {
                "search": f"serious:1 AND (seriousnessdeath:1 OR seriousnesslifethreatening:1) AND receivedate:[{start_str} TO {end_str}]",
                "sort": "receivedate:desc",
                "limit": limit,
            }
        )
        try:
            data = await self.get_json(OPENFDA_EVENT_URL, params=params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return []
            raise

        signals: list[IntelligenceSignal] = []
        for item in data.get("results", []):
            report_id = item.get("safetyreportid")
            if not report_id:
                continue
            patient = item.get("patient", {})
            drugs = patient.get("drug", [])
            reactions = [r.get("reactionmeddrapt", "") for r in patient.get("reaction", []) if r.get("reactionmeddrapt")]
            suspect_drug = next((d for d in drugs if d.get("drugcharacterization") == "1"), drugs[0] if drugs else {})
            openfda_meta = suspect_drug.get("openfda", {})
            mfr = (openfda_meta.get("manufacturer_name") or [None])[0] or item.get("companynumb") or "Unknown Manufacturer"
            drug_name = (
                (openfda_meta.get("brand_name") or [None])[0]
                or suspect_drug.get("medicinalproduct")
                or "Unknown Drug"
            )
            indication = suspect_drug.get("drugindication") or ""
            receive_date = item.get("receivedate")
            ts = _parse_fda_yyyymmdd(receive_date, fallback=until)

            url = f"https://api.fda.gov/drug/event.json?search=safetyreportid:%22{report_id}%22"
            raw_text = (
                f"FAERS Safety Report ID: {report_id}\n"
                f"Receive Date: {receive_date}\n"
                f"Manufacturer / Sender: {mfr}\n"
                f"Primary Suspect Drug: {drug_name}\n"
                f"Drug Indication: {indication}\n"
                f"Reactions: {', '.join(reactions[:8])}\n"
                f"Seriousness Death: {item.get('seriousnessdeath')} | Life-Threatening: {item.get('seriousnesslifethreatening')}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.OPENFDA_EVENT,
                    external_id=f"FAERS-{report_id}",
                    entity_name=str(mfr),
                    signal_type=SignalType.FDA_ADVERSE_EVENT,
                    therapeutic_areas=[indication] if indication else [],
                    timestamp=ts,
                    title=f"[FAERS Serious Event] {drug_name} ({mfr}): {', '.join(reactions[:3])}",
                    summary=f"Serious FAERS report FAERS-{report_id} for {drug_name} ({mfr}): {', '.join(reactions[:4])}",
                    raw_text=raw_text,
                    url=url,
                    signal_score=58.0,
                    metadata={
                        "safetyreportid": report_id,
                        "drug_name": drug_name,
                        "reactions": reactions[:10],
                        "seriousnessdeath": item.get("seriousnessdeath"),
                        "seriousnesslifethreatening": item.get("seriousnesslifethreatening"),
                    },
                )
            )
        return signals
