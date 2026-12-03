"""Provider-agnostic async LLM client supporting OpenAI, Anthropic, and Google Gemini structured JSON outputs."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from bio_alpha.config import Settings

logger = logging.getLogger(__name__)

JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    match = JSON_FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


class AsyncLLMClient:
    """Async HTTP client calling OpenAI, Anthropic, or Gemini without heavyweight SDK lock-in."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider, self.model = settings.resolve_llm_provider()

    @property
    def is_live_llm(self) -> bool:
        return self.provider in {"openai", "anthropic", "gemini"}

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 4096,
    ) -> dict[str, Any]:
        if not self.is_live_llm:
            raise RuntimeError("No live LLM provider configured; use deterministic offline synthesizer.")

        async with httpx.AsyncClient(timeout=httpx.Timeout(90.0)) as client:
            if self.provider == "openai":
                return await self._call_openai(client, system_prompt, user_prompt, temperature, max_tokens)
            if self.provider == "anthropic":
                return await self._call_anthropic(client, system_prompt, user_prompt, temperature, max_tokens)
            if self.provider == "gemini":
                return await self._call_gemini(client, system_prompt, user_prompt, temperature, max_tokens)
        raise ValueError(f"Unsupported LLM provider: {self.provider}")

    async def _call_openai(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        url = f"{self.settings.openai_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.openai_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return _extract_json_object(content)

    async def _call_anthropic(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.settings.anthropic_api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        blocks = resp.json().get("content", [])
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return _extract_json_object(text)

    async def _call_gemini(
        self,
        client: httpx.AsyncClient,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        # Pass API key strictly via HTTP header (never query string) so it never leaks into HTTP logs or proxies
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {
            "x-goog-api-key": self.settings.gemini_api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
                "responseMimeType": "application/json",
            },
        }
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        parts = resp.json()["candidates"][0]["content"]["parts"]
        text = "\n".join(p.get("text", "") for p in parts if "text" in p)
        return _extract_json_object(text)
