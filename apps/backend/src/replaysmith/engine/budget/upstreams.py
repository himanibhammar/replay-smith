"""Pluggable upstreams for the budget proxy: mock/ollama (OpenAI-compatible, local) and a Gemini STUB."""

import os
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import httpx

from replaysmith.engine.budget.config import BudgetConfig


class NotConfigured(RuntimeError):
    """Upstream cannot be used (no key and/or unverified prices)."""


class UpstreamHTTPError(Exception):
    """Upstream replied with a non-200 status (request definitely reached the provider)."""

    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"upstream HTTP {status}")
        self.status = status
        self.body = body


class UpstreamTransportError(Exception):
    """No (complete) response from upstream: connection/timeout failure. Billing state is ambiguous."""


class Upstream(ABC):
    provider_label: str = "unknown"

    @abstractmethod
    async def chat(self, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        """POST one chat completion. Must not retry. Returns the provider JSON body."""


class OpenAICompatUpstream(Upstream):
    """Any local OpenAI-compatible server (the mock upstream, or Ollama's /v1 endpoint)."""

    def __init__(self, base_url: str, provider_label: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.provider_label = provider_label

    async def chat(self, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
                resp = await client.post(f"{self.base_url}/v1/chat/completions", json=payload)
        except httpx.HTTPError as exc:
            raise UpstreamTransportError(type(exc).__name__) from exc
        if resp.status_code != 200:
            try:
                body = resp.json()
            except Exception:
                body = {"error": {"message": resp.text[:300]}}
            raise UpstreamHTTPError(resp.status_code, body)
        return resp.json()


def mock_upstream(base_url: str) -> OpenAICompatUpstream:
    return OpenAICompatUpstream(base_url, "mock")


def ollama_upstream(base_url: str = "http://127.0.0.1:11434") -> OpenAICompatUpstream:
    return OpenAICompatUpstream(base_url, "ollama")


class GeminiUpstreamStub(Upstream):
    """Interface stub ONLY. Reads GEMINI_API_KEY (in the proxy process) but never makes a real call in Prompt 27A."""

    provider_label = "gemini"

    def __init__(self, config: BudgetConfig, model: str) -> None:
        self._key = os.environ.get("GEMINI_API_KEY")
        if not self._key:
            raise NotConfigured("GEMINI_API_KEY is not set in the proxy process environment.")
        price = config.price_for(model)
        if price is None or not price.is_usable() or not config.fx.is_usable():
            raise NotConfigured(f"Prices/FX for '{model}' are not VERIFIED; Gemini upstream refused.")

    async def chat(self, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        raise NotConfigured("Real Gemini calls are not implemented in Prompt 27A (stub interface only).")
