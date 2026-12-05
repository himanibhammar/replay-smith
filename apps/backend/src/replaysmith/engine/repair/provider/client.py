"""LLM provider client implementations for ReplaySmith Automated Program Repair."""

from abc import ABC, abstractmethod
import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Type
import httpx

from replaysmith.engine.repair.provider.models import (
    HealthCheckResult,
    HealthStatus,
    LLMMessage,
    LLMResponse,
    LLMRole,
    ProviderConfig,
    ProviderType,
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


class InfrastructureError(ProviderError):
    """Transport/infrastructure failure (not a model or reasoning failure); may carry partial output."""

    kind = "INFRASTRUCTURE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        partial_output: str = "",
        partial_tokens: int = 0,
        wall_elapsed_seconds: float = 0.0,
        monotonic_elapsed_seconds: float = 0.0,
        deadline_seconds: Optional[float] = None,
        request_options: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.partial_output = partial_output
        self.partial_tokens = partial_tokens
        self.wall_elapsed_seconds = wall_elapsed_seconds
        self.monotonic_elapsed_seconds = monotonic_elapsed_seconds
        self.deadline_seconds = deadline_seconds
        self.request_options = request_options or {}

    @property
    def suspected_system_suspend(self) -> bool:
        """True when wall-clock advanced noticeably more than the monotonic clock (e.g. laptop sleep)."""
        return (self.wall_elapsed_seconds - self.monotonic_elapsed_seconds) > 5.0


class InfrastructureTimeout(InfrastructureError, ProviderTimeoutError):
    """Total per-request wall-clock (or monotonic) deadline exceeded. Never retried."""

    kind = "INFRASTRUCTURE_TIMEOUT"


class ProviderRateLimitError(ProviderError):
    """Raised when an LLM provider signals rate limits (HTTP 429)."""
    pass


def _redact_secrets(text: str) -> str:
    """Mask potential API keys or tokens in exception messages and logs."""
    if not text:
        return text
    text = re.sub(r"Bearer\s+[A-Za-z0-9_\-\.]+", "Bearer [REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"AQ\.[A-Za-z0-9_\-]{20,}", "AQ.[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]{20,}", "sk-[REDACTED]", text)
    text = re.sub(r"key=[A-Za-z0-9_\-]{20,}", "key=[REDACTED]", text)
    return text


class LLMClient(ABC):
    """Abstract client interface for interacting with large language models."""

    provider_label: str = ProviderType.MOCK_PROVIDER.value

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider is fully configured with required credentials."""
        pass

    @abstractmethod
    async def health_check(self) -> HealthCheckResult:
        """Probe provider connectivity, model availability, and credentials."""
        pass

    @abstractmethod
    def get_model_info(self) -> Dict[str, Any]:
        """Return dictionary of provider and model metadata."""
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

    async def generate_structured(
        self,
        messages: List[LLMMessage],
        schema: Optional[Type[Any]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        """Request structured output conforming to a JSON or Pydantic schema."""
        resp = await self.generate(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        if resp.content and not resp.structured_data:
            try:
                resp.structured_data = json.loads(resp.content)
            except Exception:
                resp.structured_data = {"raw_json": resp.content}
        return resp

    async def request_tool_calls(
        self,
        messages: List[LLMMessage],
        tools: List[Dict[str, Any]],
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Request tool invocations from the model."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)

    async def submit_tool_results(
        self,
        messages: List[LLMMessage],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Submit tool outputs back to conversation context."""
        return await self.generate(messages=messages, tools=tools, temperature=temperature)


class UnconfiguredLLMClient(LLMClient):
    """Fallback client when no live provider has been configured."""

    def __init__(self, message: Optional[str] = None) -> None:
        self.provider_label = "UNCONFIGURED"
        self.message = message or (
            "PROVIDER_NOT_CONFIGURED: No LLM provider or API key is configured. "
            "Set GEMINI_API_KEY, REPAIR_LLM_API_KEY, or start Ollama for local models."
        )

    def is_configured(self) -> bool:
        return False

    async def health_check(self) -> HealthCheckResult:
        return HealthCheckResult(
            provider_type=self.provider_label,
            status=HealthStatus.UNCONFIGURED,
            model_name="",
            message=self.message,
            details={"configured": False},
        )

    def get_model_info(self) -> Dict[str, Any]:
        return {
            "provider_label": self.provider_label,
            "status": "UNCONFIGURED",
            "message": self.message,
        }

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
        self.provider_label = ProviderType.MOCK_PROVIDER.value
        self.canned_responses = list(canned_responses or [])
        self.model_name = model_name
        self.request_history: List[List[LLMMessage]] = []

    def is_configured(self) -> bool:
        return True

    async def health_check(self) -> HealthCheckResult:
        return HealthCheckResult(
            provider_type=self.provider_label,
            status=HealthStatus.READY,
            model_name=self.model_name,
            message="Mock LLM provider is active for deterministic testing.",
            details={"canned_responses_remaining": len(self.canned_responses)},
        )

    def get_model_info(self) -> Dict[str, Any]:
        return {
            "provider_label": self.provider_label,
            "provider_name": "mock",
            "model_name": self.model_name,
            "is_configured": True,
        }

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
            resp = self.canned_responses.pop(0)
            resp.provider_label = self.provider_label
            return resp

        # Default fallback response
        return LLMResponse(
            provider_label=self.provider_label,
            content="Mock repair response: no further actions.",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=50, completion_tokens=15, total_tokens=65),
            model=self.model_name,
            latency_seconds=0.01,
        )


class OpenAICompatibleClient(LLMClient):
    """Production provider client for OpenAI API and OpenAI-compatible endpoints."""

    def __init__(self, config: Optional[ProviderConfig] = None) -> None:
        self.config = config or ProviderConfig(provider_name="openai")
        self.api_key = self.config.api_key or os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.base_url = (self.config.base_url or os.environ.get("REPAIR_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model_name = self.config.model_name or os.environ.get("REPAIR_LLM_MODEL") or "gpt-4o"
        self.timeout_seconds = self.config.timeout_seconds
        self.max_retries = self.config.max_retries
        self.temperature = self.config.temperature
        self.provider_label = ProviderType.OPENAI_COMPATIBLE.value

    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def health_check(self) -> HealthCheckResult:
        if not self.is_configured():
            return HealthCheckResult(
                provider_type=self.provider_label,
                status=HealthStatus.UNCONFIGURED,
                model_name=self.model_name,
                message="OpenAI API key is not configured.",
                details={"configured": False},
            )
        return HealthCheckResult(
            provider_type=self.provider_label,
            status=HealthStatus.READY,
            model_name=self.model_name,
            message=f"OpenAI endpoint configured for model '{self.model_name}'.",
            details={"base_url": self.base_url},
        )

    def get_model_info(self) -> Dict[str, Any]:
        return {
            "provider_label": self.provider_label,
            "provider_name": "openai_compatible",
            "model_name": self.model_name,
            "base_url": self.base_url,
            "temperature": self.temperature,
            "is_configured": self.is_configured(),
        }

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
                        provider_label=self.provider_label,
                        content=content,
                        tool_calls=tool_calls,
                        finish_reason=choice.get("finish_reason"),
                        usage=usage,
                        model=data.get("model", self.model_name),
                        latency_seconds=latency,
                    )

                status_code = resp.status_code
                error_body = _redact_secrets(resp.text)
                if status_code == 429:
                    logger.warning("Provider rate limited (attempt %d/%d): %s", attempt + 1, self.max_retries + 1, error_body)
                    last_error = ProviderRateLimitError(f"HTTP 429 Rate Limit: {error_body}")
                elif status_code in (500, 502, 503, 504):
                    logger.warning("Provider transient error HTTP %d (attempt %d/%d): %s", status_code, attempt + 1, self.max_retries + 1, error_body)
                    last_error = ProviderError(f"HTTP {status_code} Provider Error: {error_body}")
                else:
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
    """Instantiates and manages LLM provider clients based on configuration."""

    @classmethod
    def create_client(
        cls,
        provider_name: Optional[str] = None,
        config: Optional[ProviderConfig] = None,
    ) -> LLMClient:
        """Instantiate client for Gemini, Qwen, Mock, or OpenAI."""
        target_name = (
            provider_name
            or (config.provider_name if config else None)
            or os.environ.get("REPAIR_PROVIDER", "gemini")
        ).lower().strip()

        cfg = config or cls.get_default_config(target_name)

        if target_name in ("mock", "test"):
            return MockLLMClient(model_name=cfg.model_name)

        if target_name in ("gemini", "google", "genai"):
            from replaysmith.engine.repair.provider.gemini_client import GeminiClient
            return GeminiClient(config=cfg)

        if target_name in ("qwen", "ollama", "local", "deepseek"):
            from replaysmith.engine.repair.provider.ollama_client import OllamaClient
            return OllamaClient(config=cfg)

        if target_name in ("openai", "openai-compatible"):
            client = OpenAICompatibleClient(config=cfg)
            if client.is_configured():
                return client
            return UnconfiguredLLMClient(
                "PROVIDER_NOT_CONFIGURED: OpenAI requested but API key missing. "
                "Set REPAIR_LLM_API_KEY or OPENAI_API_KEY in environment."
            )

        # Fallback automatic discovery
        # GEMINI_API_KEY is deliberately NOT consulted here: only the budget proxy process may read it (Prompt 28),
        # so no direct, unmetered Gemini call can be configured from the environment.

        if os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"):
            return OpenAICompatibleClient(config=cfg)

        return UnconfiguredLLMClient()

    @classmethod
    async def check_all_providers(cls) -> Dict[str, HealthCheckResult]:
        """Probe health and readiness across all known providers."""
        from replaysmith.engine.repair.provider.gemini_client import GeminiClient
        from replaysmith.engine.repair.provider.ollama_client import OllamaClient

        providers: Dict[str, LLMClient] = {
            "gemini": GeminiClient(config=cls.get_default_config("gemini")),
            "ollama": OllamaClient(config=cls.get_default_config("ollama")),
            "qwen": OllamaClient(config=cls.get_default_config("qwen")),
            "openai": OpenAICompatibleClient(config=cls.get_default_config("openai")),
            "mock": MockLLMClient(),
        }

        results: Dict[str, HealthCheckResult] = {}
        for name, client in providers.items():
            try:
                results[name] = await client.health_check()
            except Exception as exc:
                results[name] = HealthCheckResult(
                    provider_type=name,
                    status=HealthStatus.ERROR,
                    model_name="",
                    message=f"Health probe error: {_redact_secrets(str(exc))}",
                )
        return results

    @classmethod
    def get_default_config(cls, provider_name: str = "gemini") -> ProviderConfig:
        """Construct default configuration for specified provider."""
        pname = provider_name.lower().strip()
        if pname in ("gemini", "google", "genai"):
            return ProviderConfig(
                provider_name="gemini",
                api_key=None,  # never from GEMINI_API_KEY: only the budget proxy reads it
                model_name=os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
                temperature=float(os.environ.get("GEMINI_TEMPERATURE", "0.2")),
                timeout_seconds=float(os.environ.get("REPAIR_AGENT_TIMEOUT_SECONDS", "60.0")),
            )
        if pname in ("deepseek", "ollama", "local"):
            return ProviderConfig(
                provider_name="ollama",
                base_url=os.environ.get("REPAIR_OLLAMA_BASE_URL", "http://localhost:11434"),
                model_name=os.environ.get("REPAIR_OLLAMA_MODEL") or os.environ.get("REPAIR_DEEPSEEK_MODEL") or "deepseek-coder:6.7b-instruct",
                temperature=float(os.environ.get("REPAIR_OLLAMA_TEMPERATURE", "0.2")),
                context_length=int(os.environ.get("REPAIR_OLLAMA_CONTEXT_LENGTH", "16384")),
                timeout_seconds=float(os.environ.get("REPAIR_AGENT_TIMEOUT_SECONDS", "600.0")),
            )
        if pname in ("qwen",):
            return ProviderConfig(
                provider_name="qwen",
                base_url=os.environ.get("REPAIR_QWEN_BASE_URL", "http://localhost:11434"),
                model_name=os.environ.get("REPAIR_QWEN_MODEL", "qwen2.5-coder:7b-instruct"),
                temperature=float(os.environ.get("REPAIR_QWEN_TEMPERATURE", "0.2")),
                context_length=int(os.environ.get("REPAIR_QWEN_CONTEXT_LENGTH", "16384")),
                timeout_seconds=float(os.environ.get("REPAIR_AGENT_TIMEOUT_SECONDS", "600.0")),
            )
        # OpenAI or general
        return ProviderConfig(
            provider_name=pname,
            api_key=os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"),
            base_url=os.environ.get("REPAIR_LLM_BASE_URL"),
            model_name=os.environ.get("REPAIR_LLM_MODEL", "gpt-4o"),
            temperature=float(os.environ.get("REPAIR_AGENT_TEMPERATURE", "0.2")),
            timeout_seconds=float(os.environ.get("REPAIR_AGENT_TIMEOUT_SECONDS", "60.0")),
        )
