"""LLM provider client implementations for ReplaySmith Automated Program Repair."""

from abc import ABC, abstractmethod
import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional
import httpx

from replaysmith.engine.repair.provider.models import (
    LLMMessage,
    LLMResponse,
    LLMRole,
    ProviderConfig,
    TokenUsage,
    ToolCall,
)

logger = logging.getLogger("replaysmith.repair.provider")


class ProviderError(Exception):
    """Base error for LLM provider failures."""
    pass


class ProviderNotConfiguredError(ProviderError):
    """Raised when an operation requires an LLM provider but credentials are missing."""
    pass


class ProviderTimeoutError(ProviderError):
    """Raised when an LLM provider request exceeds timeout."""
    pass


class ProviderRateLimitError(ProviderError):
    """Raised when an LLM provider signals rate limits (HTTP 429)."""
    pass


def _redact_secrets(text: str) -> str:
    """Mask potential API keys or tokens in exception messages and logs."""
    if not text:
        return text
    # Mask Bearer tokens
    text = re.sub(r"Bearer\s+[A-Za-z0-9_\-\.]+", "Bearer [REDACTED]", text, flags=re.IGNORECASE)
    # Mask common OpenAI/Anthropic/Gemini key patterns
    text = re.sub(r"sk-[A-Za-z0-9_\-]{20,}", "sk-[REDACTED]", text)
    text = re.sub(r"key=[A-Za-z0-9_\-]{20,}", "key=[REDACTED]", text)
    return text


class LLMClient(ABC):
    """Abstract client interface for interacting with large language models."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider is fully configured with required credentials."""
        pass

    @abstractmethod
    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        """Send prompt messages to the provider and return the structured response."""
        pass


class UnconfiguredLLMClient(LLMClient):
    """Fallback client when no live provider has been configured."""

    def __init__(self, message: Optional[str] = None) -> None:
        self.message = message or (
            "PROVIDER_NOT_CONFIGURED: No LLM provider or API key is configured. "
            "Set REPAIR_PROVIDER ('openai' or 'mock') and REPAIR_LLM_API_KEY in environment."
        )

    def is_configured(self) -> bool:
        return False

    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        logger.error(self.message)
        raise ProviderNotConfiguredError(self.message)


class MockLLMClient(LLMClient):
    """Deterministic mock client for automated tests and offline verification."""

    def __init__(
        self,
        canned_responses: Optional[List[LLMResponse]] = None,
        model_name: str = "mock-repair-model",
    ) -> None:
        self.canned_responses = list(canned_responses or [])
        self.model_name = model_name
        self.request_history: List[List[LLMMessage]] = []

    def is_configured(self) -> bool:
        return True

    def add_response(self, response: LLMResponse) -> None:
        self.canned_responses.append(response)

    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        self.request_history.append(messages)
        if self.canned_responses:
            return self.canned_responses.pop(0)

        # Default fallback response
        return LLMResponse(
            content="Mock repair response: no further actions.",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=50, completion_tokens=15, total_tokens=65),
            model=self.model_name,
            latency_seconds=0.01,
        )


class OpenAICompatibleClient(LLMClient):
    """Production provider client for OpenAI API and OpenAI-compatible endpoints."""

    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        self.api_key = config.api_key or os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.base_url = (config.base_url or os.environ.get("REPAIR_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model_name = config.model_name or os.environ.get("REPAIR_LLM_MODEL") or "gpt-4o"
        self.timeout_seconds = config.timeout_seconds
        self.max_retries = config.max_retries
        self.temperature = config.temperature

    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def generate(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        if not self.is_configured():
            raise ProviderNotConfiguredError(
                f"PROVIDER_NOT_CONFIGURED: Missing API key for {self.config.provider_name}. "
                "Set REPAIR_LLM_API_KEY or OPENAI_API_KEY in environment."
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        # Convert internal LLMMessage to OpenAI wire format
        formatted_messages = []
        for msg in messages:
            item: Dict[str, Any] = {"role": msg.role.value}
            if msg.content is not None:
                item["content"] = msg.content
            if msg.name:
                item["name"] = msg.name
            if msg.tool_call_id:
                item["tool_call_id"] = msg.tool_call_id
            if msg.tool_calls:
                item["tool_calls"] = [
                    {
                        "id": tc.call_id,
                        "type": "function",
                        "function": {
                            "name": tc.tool_name,
                            "arguments": json.dumps(tc.arguments) if isinstance(tc.arguments, dict) else str(tc.arguments),
                        },
                    }
                    for tc in msg.tool_calls
                ]
            formatted_messages.append(item)

        body: Dict[str, Any] = {
            "model": self.model_name,
            "messages": formatted_messages,
            "temperature": temperature if temperature is not None else self.temperature,
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if response_format:
            body["response_format"] = response_format
        if tools:
            body["tools"] = tools

        endpoint = f"{self.base_url}/chat/completions"
        start_time = time.perf_counter()

        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    resp = await client.post(endpoint, headers=headers, json=body)

                latency = round(time.perf_counter() - start_time, 3)

                if resp.status_code == 200:
                    data = resp.json()
                    choice = data.get("choices", [{}])[0]
                    msg_data = choice.get("message", {})

                    content = msg_data.get("content")
                    tool_calls: List[ToolCall] = []

                    raw_tools = msg_data.get("tool_calls") or []
                    for rt in raw_tools:
                        fn = rt.get("function", {})
                        raw_args = fn.get("arguments", "{}")
                        try:
                            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        except json.JSONDecodeError:
                            parsed_args = {"raw_arguments": raw_args}

                        tool_calls.append(
                            ToolCall(
                                call_id=rt.get("id", f"call-{len(tool_calls)}"),
                                tool_name=fn.get("name", "unknown_tool"),
                                arguments=parsed_args if isinstance(parsed_args, dict) else {"arg": parsed_args},
                            )
                        )

                    usage_data = data.get("usage", {})
                    usage = TokenUsage(
                        prompt_tokens=usage_data.get("prompt_tokens", 0),
                        completion_tokens=usage_data.get("completion_tokens", 0),
                        total_tokens=usage_data.get("total_tokens", 0),
                    )

                    return LLMResponse(
                        content=content,
                        tool_calls=tool_calls,
                        finish_reason=choice.get("finish_reason"),
                        usage=usage,
                        model=data.get("model", self.model_name),
                        latency_seconds=latency,
                    )

                # Transient error handling
                status_code = resp.status_code
                error_body = _redact_secrets(resp.text)
                if status_code == 429:
                    logger.warning("Provider rate limited (attempt %d/%d): %s", attempt + 1, self.max_retries + 1, error_body)
                    last_error = ProviderRateLimitError(f"HTTP 429 Rate Limit: {error_body}")
                elif status_code in (500, 502, 503, 504):
                    logger.warning("Provider transient error HTTP %d (attempt %d/%d): %s", status_code, attempt + 1, self.max_retries + 1, error_body)
                    last_error = ProviderError(f"HTTP {status_code} Provider Error: {error_body}")
                else:
                    # Non-transient client error (400, 401, 403, 404)
                    logger.error("Provider non-transient HTTP %d: %s", status_code, error_body)
                    raise ProviderError(f"HTTP {status_code} Error from provider: {error_body}")

            except (httpx.TimeoutException, httpx.ConnectError) as net_err:
                sanitized_err = _redact_secrets(str(net_err))
                logger.warning("Provider network exception (attempt %d/%d): %s", attempt + 1, self.max_retries + 1, sanitized_err)
                last_error = ProviderTimeoutError(f"Network error communicating with provider: {sanitized_err}")

            if attempt < self.max_retries:
                backoff = 0.5 * (2 ** attempt)
                await asyncio.sleep(backoff)

        raise last_error or ProviderError("Failed generating response after retries.")


class ProviderFactory:
    """Instantiates appropriate LLMClient based on environment or explicit config."""

    @classmethod
    def create_client(cls, config: Optional[ProviderConfig] = None) -> LLMClient:
        cfg = config or cls.get_default_config()

        pname = cfg.provider_name.lower().strip()
        if pname in ("mock", "test"):
            return MockLLMClient(model_name=cfg.model_name)

        if pname in ("openai", "openai-compatible", "llm"):
            client = OpenAICompatibleClient(config=cfg)
            if client.is_configured():
                return client
            return UnconfiguredLLMClient(
                f"PROVIDER_NOT_CONFIGURED: Provider '{pname}' requested but credentials missing. "
                "Set REPAIR_LLM_API_KEY or OPENAI_API_KEY in environment."
            )

        # Automatic detection from environment
        if os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"):
            return OpenAICompatibleClient(config=cfg)

        return UnconfiguredLLMClient()

    @classmethod
    def get_default_config(cls) -> ProviderConfig:
        provider_name = os.environ.get("REPAIR_PROVIDER", "openai").lower()
        api_key = os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        base_url = os.environ.get("REPAIR_LLM_BASE_URL")
        model_name = os.environ.get("REPAIR_LLM_MODEL", "gpt-4o")
        timeout_seconds = float(os.environ.get("REPAIR_AGENT_TIMEOUT_SECONDS", "60.0"))
        return ProviderConfig(
            provider_name=provider_name,
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            timeout_seconds=timeout_seconds,
        )

