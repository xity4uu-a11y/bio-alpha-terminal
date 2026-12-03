"""Base collector with async rate limiting, retry with exponential backoff, and HTML/PDF parsing."""

from __future__ import annotations

import asyncio
import html
import io
import logging
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime
from types import TracebackType
from typing import Any, Self

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from bio_alpha.models import IntelligenceSignal

logger = logging.getLogger(__name__)


class AsyncRateLimiter:
    """Async token-bucket / pacing rate limiter with concurrency semaphore."""

    def __init__(self, requests_per_second: float = 3.0, max_concurrency: int = 4) -> None:
        self.min_interval = 1.0 / max(requests_per_second, 0.1)
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._lock = asyncio.Lock()
        self._last_request_ts = 0.0

    async def __aenter__(self) -> Self:
        await self._semaphore.acquire()
        async with self._lock:
            now = time.monotonic()
            wait_for = self.min_interval - (now - self._last_request_ts)
            if wait_for > 0:
                await asyncio.sleep(wait_for)
            self._last_request_ts = time.monotonic()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._semaphore.release()


def _is_retryable_http_error(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {408, 425, 429, 500, 502, 503, 504}
    return False


def clean_html_text(raw_html: str, max_chars: int = 12000) -> str:
    """Strip scripts/styles/markup from HTML filings and normalize whitespace."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def extract_pdf_text(pdf_bytes: bytes, max_pages: int = 15, max_chars: int = 20000) -> str:
    """Extract clean text from regulatory or patent PDFs."""
    if not pdf_bytes:
        return ""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    chunks: list[str] = []
    for page in reader.pages[:max_pages]:
        page_text = page.extract_text() or ""
        if page_text.strip():
            chunks.append(page_text.strip())
    merged = re.sub(r"\s+", " ", "\n".join(chunks)).strip()
    return merged[:max_chars]


class BaseCollector(ABC):
    """Abstract base class for federal and patent data collectors."""

    source_name: str = "base"

    def __init__(
        self,
        client: httpx.AsyncClient,
        rate_limiter: AsyncRateLimiter | None = None,
        max_retries: int = 3,
    ) -> None:
        self.client = client
        self.rate_limiter = rate_limiter or AsyncRateLimiter(requests_per_second=3.0, max_concurrency=4)
        self.max_retries = max_retries

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 25.0,
    ) -> httpx.Response:
        async for attempt in AsyncRetrying(
            retry=retry_if_exception(_is_retryable_http_error),
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential_jitter(multiplier=0.75, max=8.0),
            reraise=True,
        ):
            with attempt:
                async with self.rate_limiter:
                    response = await self.client.request(
                        method,
                        url,
                        params=params,
                        headers=headers,
                        json=json_body,
                        timeout=timeout,
                    )
                    if response.status_code == 429:
                        retry_after = response.headers.get("Retry-After")
                        if retry_after and retry_after.isdigit():
                            await asyncio.sleep(min(int(retry_after), 10))
                    response.raise_for_status()
                    return response
        raise RuntimeError(f"Exhausted retries requesting {url}")

    async def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 25.0,
    ) -> dict[str, Any]:
        resp = await self._request("GET", url, params=params, headers=headers, timeout=timeout)
        return resp.json()

    async def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 25.0,
    ) -> str:
        resp = await self._request("GET", url, params=params, headers=headers, timeout=timeout)
        return resp.text

    @abstractmethod
    async def fetch_signals(
        self,
        since: datetime,
        until: datetime,
        max_results: int = 25,
    ) -> list[IntelligenceSignal]:
        """Fetch and normalize signals updated within [since, until]."""
