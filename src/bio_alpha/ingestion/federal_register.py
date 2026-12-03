"""Federal Register API v1 collector for FDA dockets, regulatory rules, and Hatch-Waxman patent extensions."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx

from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType

from .base import AsyncRateLimiter, BaseCollector

logger = logging.getLogger(__name__)

FEDERAL_REGISTER_URL = "https://www.federalregister.gov/api/v1/documents.json"


class FederalRegisterFDACollector(BaseCollector):
    """Fetches official FDA notices, advisory committees, and patent-term restoration dockets."""

    source_name = SignalSource.FEDERAL_REGISTER_FDA.value

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(
            client=client,
            rate_limiter=AsyncRateLimiter(requests_per_second=3.0, max_concurrency=3),
        )

    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 15,
    ) -> list[IntelligenceSignal]:
        # Federal Register publishes on US business days; widen window to 7 days for weekend continuity
        start_date = (since - timedelta(days=7)).strftime("%Y-%m-%d")
        params = {
            "conditions[agencies][]": "food-and-drug-administration",
            "conditions[publication_date][gte]": start_date,
            "per_page": min(max_results, 25),
            "order": "newest",
        }
        data = await self.get_json(FEDERAL_REGISTER_URL, params=params)

        signals: list[IntelligenceSignal] = []
        for item in data.get("results", []):
            doc_no = item.get("document_number")
            if not doc_no:
                continue
            title = item.get("title") or doc_no
            abstract = item.get("abstract") or ""
            doc_type = item.get("type") or "Notice"
            pub_date_str = item.get("publication_date")
            try:
                ts = datetime.strptime(pub_date_str, "%Y-%m-%d").replace(tzinfo=UTC)
            except (TypeError, ValueError):
                ts = until

            docket_ids = item.get("docket_ids") or []
            html_url = item.get("html_url") or f"https://www.federalregister.gov/d/{doc_no}"

            text_blob = f"{title} {abstract}".lower()
            is_withdrawal = "withdrawal of approval" in text_blob
            is_patent_ext = "patent" in text_blob or "regulatory review period" in text_blob
            is_high_value = any(
                k in text_blob
                for k in (
                    "advisory committee",
                    "new drug",
                    "biologic",
                    "biosimilar",
                    "approval",
                    "orphan",
                    "accelerated",
                    "oncologic",
                    "clinical",
                )
            )
            score = 92.0 if is_withdrawal else (
                80.0 if is_patent_ext else (70.0 if is_high_value else 48.0)
            )

            # Parse named sponsor when FDA notice follows "Company Name; Action..." format
            entity_name = "U.S. Food and Drug Administration (FDA)"
            if ";" in title:
                lead_segment = title.split(";", 1)[0].strip()
                if (
                    3 <= len(lead_segment) <= 80
                    and not lead_segment.lower().startswith(
                        ("medical devices", "agency information", "determination of", "food additives", "animal drugs", "list of")
                    )
                ):
                    entity_name = lead_segment

            raw_text = (
                f"Federal Register Document Number: {doc_no}\n"
                f"Type: {doc_type}\n"
                f"Publication Date: {pub_date_str}\n"
                f"FDA Docket IDs: {', '.join(docket_ids) if docket_ids else 'None'}\n"
                f"Title: {title}\n"
                f"Abstract: {abstract}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.FEDERAL_REGISTER_FDA,
                    external_id=str(doc_no),
                    entity_name=entity_name,
                    signal_type=SignalType.FDA_DOCKET,
                    timestamp=ts,
                    title=f"[FDA {doc_type} | {doc_no}] {title}",
                    summary=abstract[:280] if abstract else title,
                    raw_text=raw_text,
                    url=html_url,
                    signal_score=score,
                    metadata={
                        "document_number": doc_no,
                        "document_type": doc_type,
                        "docket_ids": docket_ids,
                        "publication_date": pub_date_str,
                        "pdf_url": item.get("pdf_url"),
                    },
                )
            )
        return signals[:max_results]
