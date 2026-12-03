"""Dual-mode Pharma/Biotech Patent Collector: USPTO Open Data Portal (primary) + Google Patents XHR (keyless fallback)."""

from __future__ import annotations

import html
import logging
import re
import urllib.parse
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from bs4 import BeautifulSoup

from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType

from .base import AsyncRateLimiter, BaseCollector

logger = logging.getLogger(__name__)

# Note: Legacy PatentsView API (search.patentsview.org) was retired and consolidated into USPTO Open Data Portal.
USPTO_ODP_SEARCH_URL = "https://api.uspto.gov/api/v1/patent/applications/search"
GOOGLE_PATENTS_XHR_URL = "https://patents.google.com/xhr/query"
FDA_HATCH_WAXMAN_PTE_URL = "https://www.federalregister.gov/api/v1/documents.json"


def _strip_tags(raw: str) -> str:
    cleaned = re.sub(r"<[^>]+>", "", raw or "")
    return html.unescape(re.sub(r"\s+", " ", cleaned)).strip()


def _parse_date(date_str: str | None, fallback: datetime) -> datetime:
    if not date_str:
        return fallback
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(date_str[:10], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return fallback


class PatentCollector(BaseCollector):
    """Fetches newly granted/published US pharma & biotech patents (CPC A61K/A61P/C07K)."""

    source_name = "patents"

    def __init__(
        self,
        client: httpx.AsyncClient,
        uspto_api_key: str = "",
        enrich_google_claims: bool = True,
    ) -> None:
        super().__init__(
            client=client,
            rate_limiter=AsyncRateLimiter(requests_per_second=1.5, max_concurrency=2),
            max_retries=2,
        )
        self.uspto_api_key = uspto_api_key
        self.enrich_google_claims = enrich_google_claims

    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 15,
    ) -> list[IntelligenceSignal]:
        if self.uspto_api_key:
            try:
                odp_signals = await self._fetch_uspto_odp(since, until, max_results=max_results)
                if odp_signals:
                    return odp_signals
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                logger.warning("USPTO ODP query failed, falling back to Google Patents XHR: %s", exc)

        try:
            gp_signals = await self._fetch_google_patents(since, until, max_results=max_results)
            if gp_signals:
                return gp_signals
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            logger.warning("Google Patents XHR throttled/failed (%s); falling back to official FDA/USPTO Hatch-Waxman Patent Extension Registry.", exc)

        return await self._fetch_hatch_waxman_patent_extensions(until, max_results=max_results)

    async def _fetch_hatch_waxman_patent_extensions(
        self,
        until: datetime,
        max_results: int = 10,
    ) -> list[IntelligenceSignal]:
        """Official keyless US Gov fallback: FDA/USPTO Hatch-Waxman Patent-Term Extension (PTE) notices."""
        params = {
            "conditions[agencies][]": "food-and-drug-administration",
            "conditions[term]": '"patent extension"',
            "per_page": min(max_results, 15),
            "order": "newest",
        }
        data = await self.get_json(FDA_HATCH_WAXMAN_PTE_URL, params=params)
        signals: list[IntelligenceSignal] = []
        for item in data.get("results", [])[:max_results]:
            doc_no = item.get("document_number")
            if not doc_no:
                continue
            title = item.get("title") or doc_no
            abstract = item.get("abstract") or ""
            pub_date = item.get("publication_date")
            ts = _parse_date(pub_date, fallback=until)
            url = item.get("html_url") or f"https://www.federalregister.gov/d/{doc_no}"

            # Extract drug name after semicolon (e.g., "...Patent Extension; ANKTIVA")
            drug_entity = title.split(";", 1)[1].strip() if ";" in title else title
            pte_id = f"PTE-{doc_no}"
            raw_text = (
                f"Hatch-Waxman Patent Extension Notice: {pte_id} (Federal Register {doc_no})\n"
                f"Covered Drug/Biologic: {drug_entity}\n"
                f"Publication Date: {pub_date}\n"
                f"Title: {title}\n"
                f"Abstract: {abstract}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.USPTO_ODP,
                    external_id=pte_id,
                    entity_name=drug_entity,
                    signal_type=SignalType.PATENT_GRANTED,
                    timestamp=ts,
                    title=f"[USPTO/FDA Patent Extension | {pte_id}] {drug_entity}: Regulatory Review Period Determination",
                    summary=f"FDA/USPTO Hatch-Waxman patent-term extension determination for {drug_entity} ({pub_date}).",
                    raw_text=raw_text,
                    url=url,
                    signal_score=80.0,
                    metadata={
                        "document_number": doc_no,
                        "drug_product": drug_entity,
                        "publication_date": pub_date,
                        "patent_channel": "hatch_waxman_pte",
                    },
                )
            )
        return signals

    async def _fetch_uspto_odp(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 15,
    ) -> list[IntelligenceSignal]:
        start_str = (since - timedelta(days=14)).strftime("%Y-%m-%d")
        end_str = until.strftime("%Y-%m-%d")
        headers = {
            "X-API-KEY": self.uspto_api_key,
            "Accept": "application/json",
        }
        params = {
            "q": (
                f"(applicationMetaData.cpcClassificationBag:A61K* OR applicationMetaData.cpcClassificationBag:C07K*) "
                f"AND applicationMetaData.grantDate:[{start_str} TO {end_str}]"
            ),
            "limit": min(max_results, 25),
            "offset": 0,
        }
        data = await self.get_json(USPTO_ODP_SEARCH_URL, params=params, headers=headers)
        records = data.get("patentFileWrapperDataBag") or data.get("results") or []

        signals: list[IntelligenceSignal] = []
        for rec in records[:max_results]:
            meta = rec.get("applicationMetaData") or rec
            pub_no = meta.get("patentNumber") or meta.get("earliestPublicationNumber") or rec.get("applicationNumberText")
            if not pub_no:
                continue
            pub_id = f"US{pub_no}" if not str(pub_no).upper().startswith("US") else str(pub_no)
            title = meta.get("inventionTitle") or f"US Patent {pub_id}"
            assignee = (
                meta.get("firstApplicantName")
                or (meta.get("applicantBag") or [{}])[0].get("applicantNameText")
                or "Unknown Assignee"
            )
            grant_date = meta.get("grantDate") or meta.get("earliestPublicationDate")
            ts = _parse_date(grant_date, fallback=until)
            cpcs = meta.get("cpcClassificationBag") or []
            url = f"https://patents.google.com/patent/{pub_id}/en"
            is_granted = bool(meta.get("patentNumber"))

            raw_text = (
                f"Patent/Publication Number: {pub_id}\n"
                f"Assignee/Applicant: {assignee}\n"
                f"Invention Title: {title}\n"
                f"CPC Classifications: {', '.join(cpcs[:10])}\n"
                f"Grant/Publication Date: {grant_date}\n"
                f"Filing Date: {meta.get('filingDate', 'N/A')}"
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.USPTO_ODP,
                    external_id=pub_id,
                    entity_name=str(assignee),
                    signal_type=SignalType.PATENT_GRANTED if is_granted else SignalType.PATENT_PUBLISHED,
                    timestamp=ts,
                    title=f"[USPTO Patent | {pub_id}] {assignee}: {title}",
                    summary=f"{assignee} — {title} (CPC: {', '.join(cpcs[:3])})",
                    raw_text=raw_text,
                    url=url,
                    signal_score=74.0 if is_granted else 66.0,
                    metadata={
                        "publication_number": pub_id,
                        "cpc_codes": cpcs[:10],
                        "grant_date": grant_date,
                        "filing_date": meta.get("filingDate"),
                    },
                )
            )
        return signals

    async def _fetch_google_patents(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 15,
    ) -> list[IntelligenceSignal]:
        inner_query = urllib.parse.urlencode(
            {
                "q": "(pharmaceutical OR antibody OR oncology OR peptide OR therapeutic OR inhibitor)",
                "country": "US",
                "type": "PATENT",
                "sort": "new",
            }
        )
        params = {"url": inner_query, "exp": "", "tags": ""}
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BioAlphaTerminal/1.0",
            "Accept": "application/json",
        }
        data = await self.get_json(GOOGLE_PATENTS_XHR_URL, params=params, headers=headers)
        clusters = data.get("results", {}).get("cluster", [])
        raw_items: list[dict[str, Any]] = []
        for cluster in clusters:
            raw_items.extend(cluster.get("result", []))

        signals: list[IntelligenceSignal] = []
        for idx, entry in enumerate(raw_items[:max_results]):
            patent = entry.get("patent", {})
            pub_no = patent.get("publication_number")
            if not pub_no:
                continue
            title = _strip_tags(patent.get("title", "")) or pub_no
            snippet = _strip_tags(patent.get("snippet", ""))
            assignee = _strip_tags(patent.get("assignee", "")) or "Unassigned / Individual"
            pub_date = patent.get("publication_date")
            filing_date = patent.get("filing_date")
            priority_date = patent.get("priority_date")
            ts = _parse_date(pub_date, fallback=until)
            url = f"https://patents.google.com/patent/{pub_no}/en"

            # Enrich top 5 patent hits with Claim 1 & full abstract from Google Patents HTML
            claim_1 = ""
            abstract_full = ""
            if self.enrich_google_claims and idx < 5:
                abstract_full, claim_1 = await self._fetch_patent_claim_and_abstract(url, headers)

            is_grant = bool(re.search(r"B[12]$", pub_no))
            score = 76.0 if is_grant else 68.0
            if any(
                k in f"{title} {snippet} {abstract_full}".lower()
                for k in ("antibody", "adc", "glp-1", "alzheimer", "car-t", "crispr", "mrna", "kinase", "bispecific", "tumor")
            ):
                score = min(score + 8.0, 92.0)

            raw_text = (
                f"Publication Number: {pub_no}\n"
                f"Assignee: {assignee}\n"
                f"Title: {title}\n"
                f"Publication Date: {pub_date} | Filing Date: {filing_date} | Priority Date: {priority_date}\n"
                f"Abstract: {abstract_full or snippet}\n"
                + (f"Independent Claim 1: {claim_1}\n" if claim_1 else "")
            )
            signals.append(
                IntelligenceSignal(
                    source=SignalSource.GOOGLE_PATENTS,
                    external_id=pub_no,
                    entity_name=assignee,
                    signal_type=SignalType.PATENT_GRANTED if is_grant else SignalType.PATENT_PUBLISHED,
                    timestamp=ts,
                    title=f"[US Patent | {pub_no}] {assignee}: {title}",
                    summary=(abstract_full or snippet)[:280] or title,
                    raw_text=raw_text,
                    url=url,
                    signal_score=score,
                    metadata={
                        "publication_number": pub_no,
                        "assignee": assignee,
                        "publication_date": pub_date,
                        "filing_date": filing_date,
                        "priority_date": priority_date,
                        "pdf": patent.get("pdf"),
                        "has_claim_1": bool(claim_1),
                    },
                )
            )
        return signals

    async def _fetch_patent_claim_and_abstract(
        self,
        patent_url: str,
        headers: dict[str, str],
    ) -> tuple[str, str]:
        try:
            page_html = await self.get_text(patent_url, headers=headers, timeout=15.0)
            soup = BeautifulSoup(page_html, "html.parser")
            abstract_el = soup.select_one("section[itemprop='abstract'] div.abstract") or soup.select_one("meta[name='DC.description']")
            abstract = ""
            if abstract_el:
                abstract = (
                    abstract_el.get("content", "") if abstract_el.name == "meta" else abstract_el.get_text(" ", strip=True)
                )
            claim_el = soup.select_one("section[itemprop='claims'] div.claim-text")
            claim_1 = claim_el.get_text(" ", strip=True)[:1500] if claim_el else ""
            return (re.sub(r"\s+", " ", abstract).strip()[:1500], re.sub(r"\s+", " ", claim_1).strip())
        except (httpx.HTTPError, ValueError, RuntimeError) as exc:
            logger.debug("Could not enrich patent HTML for %s: %s", patent_url, exc)
            return ("", "")
