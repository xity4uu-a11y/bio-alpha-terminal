"""SEC EDGAR Full-Text Search (EFTS) collector for Biotech/Pharma 8-K clinical & FDA catalysts."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta

import httpx

from bio_alpha.models import IntelligenceSignal, SignalSource, SignalType

from .base import AsyncRateLimiter, BaseCollector, clean_html_text

logger = logging.getLogger(__name__)

SEC_EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
BIOTECH_PHARMA_SICS = {"2834", "2835", "2836", "3841", "3845", "8731"}

TICKER_RE = re.compile(r"\(([A-Z]{1,5}(?:-[A-Z])?)(?:\s*,\s*[A-Z0-9-]{1,6})*\)")
CIK_CLEAN_RE = re.compile(r"\s*\(CIK\s*\d+\)\s*", re.IGNORECASE)
EXHIBIT_PREFIX_RE = re.compile(
    r"^(?:EX-?99(?:\.\d+)?\s+\d+\s+\S+\.(?:htm|html|txt)\s+)?(?:EXHIBIT\s*99(?:\.\d+)?\s*)+",
    re.IGNORECASE,
)
CATALYST_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bcomplete response letter\b",
        r"\bclinical hold\b",
        r"\bfda\b",
        r"\bphase\s*[123](?:/[23])?\b",
        r"\btopline\b",
        r"\bprimary endpoint\b",
        r"\bpdufa\b",
        r"\bnda\b",
        r"\bbla\b",
        r"\bstatistically significant\b",
        r"\bclinical trial\b",
    )
]


def _extract_entity_and_ticker(display_names: list[str]) -> tuple[str, str | None]:
    if not display_names:
        return ("Unknown Registrant", None)
    raw = display_names[0]
    ticker = None
    for m in TICKER_RE.finditer(raw):
        cand = m.group(1)
        if not cand.startswith("CIK"):
            ticker = cand
            break
    clean_name = CIK_CLEAN_RE.sub("", raw)
    clean_name = TICKER_RE.sub(" ", clean_name)
    clean_name = re.sub(r"\s+", " ", clean_name).strip()
    return (clean_name or raw, ticker)


def _build_sec_archive_url(cik: str, adsh: str, filename: str) -> str:
    cik_num = str(int(cik)) if cik.isdigit() else cik.lstrip("0") or cik
    adsh_nodash = adsh.replace("-", "")
    if filename:
        return f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{adsh_nodash}/{filename}"
    return f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{adsh_nodash}/{adsh}-index.htm"


def _score_sec_8k(text: str, sics: list[str], file_type: str) -> tuple[SignalType, float]:
    low = text.lower()
    is_biotech_sic = any(s in BIOTECH_PHARMA_SICS for s in sics)
    score = 68.0 if is_biotech_sic else 52.0
    sig_type = SignalType.SEC_8K_CLINICAL

    if any(k in low for k in ("complete response letter", "clinical hold", "fda approval", "pdufa", "bla", "nda", "breakthrough therapy", "fast track")):
        sig_type = SignalType.SEC_8K_REGULATORY
        score += 18.0
    if any(k in low for k in ("phase 3", "pivotal", "topline", "primary endpoint", "statistically significant", "did not meet", "discontinu")):
        score += 14.0
    elif "phase 2" in low:
        score += 9.0
    if file_type.upper().startswith("EX-99"):
        score += 4.0

    return sig_type, min(score, 98.0)


class SECEdgar8KCollector(BaseCollector):
    """Queries SEC EDGAR EFTS for Form 8-K biotech clinical readouts & FDA actions and extracts exhibit text."""

    source_name = SignalSource.SEC_EDGAR_8K.value

    def __init__(
        self,
        client: httpx.AsyncClient,
        user_agent: str = "BioAlphaTerminal research@bioalpha.io",
        fetch_exhibit_text: bool = True,
    ) -> None:
        # SEC Fair Access policy caps automated requests at 10 req/sec; stay conservatively at 4 req/sec
        super().__init__(
            client=client,
            rate_limiter=AsyncRateLimiter(requests_per_second=4.0, max_concurrency=3),
        )
        self.sec_headers = {
            "User-Agent": user_agent,
            "Accept-Encoding": "gzip, deflate",
            "Accept": "application/json, text/html",
        }
        self.fetch_exhibit_text = fetch_exhibit_text

    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 20,
    ) -> list[IntelligenceSignal]:
        # Expand at least 5 days if 24h falls across a weekend/holiday so live tests capture recent filings
        effective_since = min(since, until - timedelta(days=5))
        params = {
            "q": (
                '"Phase 3" OR "Phase 2" OR "Complete Response Letter" '
                'OR "FDA approval" OR "PDUFA" OR "primary endpoint" OR "clinical hold"'
            ),
            "forms": "8-K",
            "dateRange": "custom",
            "startdt": effective_since.strftime("%Y-%m-%d"),
            "enddt": until.strftime("%Y-%m-%d"),
        }
        data = await self.get_json(SEC_EFTS_URL, params=params, headers=self.sec_headers)
        hits = data.get("hits", {}).get("hits", [])

        seen_adsh: set[str] = set()
        signals: list[IntelligenceSignal] = []

        # Prioritize biotech/pharma SIC codes first
        biotech_hits = [
            h for h in hits if any(s in BIOTECH_PHARMA_SICS for s in (h.get("_source", {}).get("sics") or []))
        ]
        ordered_hits = biotech_hits + [h for h in hits if h not in biotech_hits]

        for hit in ordered_hits:
            src = hit.get("_source", {})
            adsh = src.get("adsh")
            if not adsh or adsh in seen_adsh:
                continue

            sics = src.get("sics") or []
            display_names = src.get("display_names") or []
            entity_name, ticker = _extract_entity_and_ticker(display_names)

            # Skip obvious non-biotech filings unless biotech SIC or explicit pharma name
            if not any(s in BIOTECH_PHARMA_SICS for s in sics) and not any(
                k in entity_name.lower()
                for k in ("bio", "pharma", "therapeut", "oncol", "med", "health", "gen", "science", "rx")
            ):
                continue

            seen_adsh.add(adsh)
            ciks = src.get("ciks") or [""]
            cik = ciks[0]
            hit_id = hit.get("_id", "")
            filename = hit_id.split(":", 1)[1] if ":" in hit_id else ""
            doc_url = _build_sec_archive_url(cik, adsh, filename)
            file_date = src.get("file_date")
            try:
                ts = datetime.strptime(file_date, "%Y-%m-%d").replace(tzinfo=UTC)
            except (TypeError, ValueError):
                ts = until

            file_type = src.get("file_type") or "8-K"
            items = src.get("items") or []

            exhibit_excerpt = ""
            if self.fetch_exhibit_text and filename.lower().endswith((".htm", ".html", ".txt")):
                try:
                    raw_doc = await self.get_text(doc_url, headers=self.sec_headers, timeout=20.0)
                    exhibit_excerpt = clean_html_text(raw_doc, max_chars=5000)
                except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                    logger.debug("Could not fetch SEC exhibit %s: %s", doc_url, exc)

            body_text = exhibit_excerpt or (
                f"SEC Form {src.get('form', '8-K')} ({file_type}) filed by {entity_name} "
                f"on {file_date}; Items: {', '.join(items) or 'N/A'}."
            )
            signal_type, score = _score_sec_8k(body_text, sics, file_type)

            # Extract a crisp headline sentence if present
            headline_snippet = self._extract_catalyst_sentence(body_text, entity_name, file_type)
            raw_text = (
                f"SEC Accession Number: {adsh}\n"
                f"Registrant: {entity_name} (Ticker: {ticker or 'N/A'}, CIK: {cik}, SIC: {','.join(sics)})\n"
                f"Form: {src.get('form', '8-K')} | Exhibit/Type: {file_type} | Items: {', '.join(items)}\n"
                f"Filing Date: {file_date}\n"
                f"Document URL: {doc_url}\n"
                f"Extracted Text:\n{body_text[:4500]}"
            )

            signals.append(
                IntelligenceSignal(
                    source=SignalSource.SEC_EDGAR_8K,
                    external_id=adsh,
                    entity_name=entity_name,
                    ticker=ticker,
                    signal_type=signal_type,
                    timestamp=ts,
                    title=f"[SEC 8-K | {ticker or entity_name}] {headline_snippet}",
                    summary=headline_snippet,
                    raw_text=raw_text,
                    url=doc_url,
                    signal_score=score,
                    metadata={
                        "accession_number": adsh,
                        "cik": cik,
                        "sics": sics,
                        "form": src.get("form", "8-K"),
                        "file_type": file_type,
                        "items": items,
                        "file_date": file_date,
                        "filename": filename,
                    },
                )
            )
            if len(signals) >= max_results:
                break

        return signals

    @staticmethod
    def _extract_catalyst_sentence(text: str, entity_name: str, file_type: str) -> str:
        cleaned = EXHIBIT_PREFIX_RE.sub("", text).strip()
        sentences = re.split(r"(?<=[.!?])\s+", cleaned)
        for sent in sentences:
            s = EXHIBIT_PREFIX_RE.sub("", sent).strip()
            if 35 <= len(s) <= 260 and any(pat.search(s) for pat in CATALYST_PATTERNS):
                return s
        return f"{entity_name} Form 8-K ({file_type}) biotech clinical/regulatory filing"
