"""Pluggable upstreams for the budget proxy: mock/ollama (OpenAI-compatible, local) and a Gemini STUB."""

import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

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
    thinking_reserve_tokens: int = 0  # extra output-priced tokens the proxy reserves for provider-side thinking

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


GEMINI_OPENAI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
_ALLOWED_FIELDS = ("messages", "max_tokens", "temperature")


class GeminiUpstream(Upstream):
    """Real Gemini upstream through Google's OpenAI-compatible endpoint (Prompt 28). Runs ONLY inside the budget proxy process.

    - reads GEMINI_API_KEY from the proxy process environment only (never from arguments, never logged);
    - sends an allow-listed body (messages, max_tokens, temperature) plus ``reasoning_effort``; no tools, no streaming;
    - exactly one attempt (no retries); per-request deadline; error bodies scrubbed of the key and truncated;
    - usage is normalised so provider-side thinking tokens are never under-counted.
    """

    provider_label = "gemini"

    def __init__(self, config: BudgetConfig, model: str, *, reasoning_effort: str = "low", base_url: str = GEMINI_OPENAI_BASE,
                 thinking_reserve_tokens: int = 1024, require_key: bool = True, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self._key = os.environ.get("GEMINI_API_KEY") or None
        if require_key and not self._key:
            raise NotConfigured("GEMINI_API_KEY is not set in the proxy process environment.")
        price = config.price_for(model)
        if price is None or not price.is_usable() or not config.fx.is_usable():
            raise NotConfigured(f"Prices/FX for '{model}' are not VERIFIED (or the price validity window ended); Gemini upstream refused.")
        self.model, self.reasoning_effort = model, reasoning_effort
        self.base_url = base_url.rstrip("/")
        self.thinking_reserve_tokens = int(thinking_reserve_tokens)
        self._transport = transport  # tests only

    # ---- request construction (no key) -----------------------------------------------------------------------
    def build_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        body: Dict[str, Any] = {k: payload[k] for k in _ALLOWED_FIELDS if k in payload}
        body["model"] = self.model
        body["stream"] = False
        body["reasoning_effort"] = self.reasoning_effort
        return body

    def describe_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """What WOULD be sent, with the credential replaced by a placeholder (dry-run)."""
        return {"method": "POST", "url": f"{self.base_url}/chat/completions",
                "headers": {"Authorization": "Bearer <REDACTED>", "Content-Type": "application/json"},
                "body": self.build_request(payload)}

    def _scrub(self, text: str) -> str:
        t = str(text)
        if self._key:
            t = t.replace(self._key, "[REDACTED]")
        return t[:300]

    @staticmethod
    def normalise_usage(data: Dict[str, Any]) -> Dict[str, Any]:
        """Bill provider-side thinking: output = max(completion_tokens, total_tokens - prompt_tokens). Raw values are kept."""
        u = data.get("usage")
        if not isinstance(u, dict) or "prompt_tokens" not in u or "completion_tokens" not in u:
            return data
        p, c = int(u["prompt_tokens"]), int(u["completion_tokens"])
        reasoning = int((u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0)
        total = int(u.get("total_tokens", p + c) or 0)
        billed = max(c, total - p)
        u["raw"] = {"completion_tokens": c, "reasoning_tokens": reasoning, "total_tokens": total}
        u["completion_tokens"] = billed
        u["completion_tokens_details"] = {**(u.get("completion_tokens_details") or {}), "reasoning_tokens": 0}
        return data

    async def chat(self, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        if not self._key:
            raise NotConfigured("GEMINI_API_KEY is not set in the proxy process environment.")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout), transport=self._transport) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", json=self.build_request(payload),
                                         headers={"Authorization": f"Bearer {self._key}"})
        except httpx.HTTPError as exc:
            raise UpstreamTransportError(type(exc).__name__) from None
        if resp.status_code != 200:
            try:
                body: Any = resp.json()
                msg = self._scrub(body.get("error", {}).get("message", "") if isinstance(body, dict) else "")
                if isinstance(body, dict) and isinstance(body.get("error"), dict):
                    body = {"error": {"message": msg, "status": self._scrub(str(body["error"].get("status", ""))),
                                      "code": body["error"].get("code")}}
                else:
                    body = {"error": {"message": self._scrub(resp.text)}}
            except Exception:
                body = {"error": {"message": self._scrub(resp.text)}}
            raise UpstreamHTTPError(resp.status_code, body)
        try:
            return self.normalise_usage(resp.json())
        except ValueError:
            raise UpstreamTransportError("InvalidJSONResponse") from None
