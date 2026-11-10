"""LLM provider interfaces, clients, and models for ReplaySmith Automated Program Repair."""

from replaysmith.engine.repair.provider.client import (
    LLMClient,
    MockLLMClient,
    OpenAICompatibleClient,
    ProviderError,
    ProviderFactory,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    UnconfiguredLLMClient,
    _redact_secrets,
)
from replaysmith.engine.repair.provider.gemini_client import GeminiClient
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
from replaysmith.engine.repair.provider.ollama_client import OllamaClient, OllamaQwenClient

__all__ = [
    "GeminiClient",
    "HealthCheckResult",
    "HealthStatus",
    "LLMClient",
    "LLMMessage",
    "LLMResponse",
    "LLMRole",
    "MockLLMClient",
    "OllamaClient",
    "OllamaQwenClient",
    "OpenAICompatibleClient",
    "ProviderConfig",
    "ProviderError",
    "ProviderFactory",
    "ProviderNotConfiguredError",
    "ProviderRateLimitError",
    "ProviderTimeoutError",
    "ProviderType",
    "TokenUsage",
    "ToolCall",
    "UnconfiguredLLMClient",
    "_redact_secrets",
]
