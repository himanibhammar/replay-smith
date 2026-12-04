"""Unit tests for Gemini and Ollama Qwen provider clients and secret redaction."""

from unittest.mock import AsyncMock, MagicMock, patch
import httpx
import pytest

from replaysmith.engine.repair.provider.client import (
    MockLLMClient,
    ProviderFactory,
    ProviderNotConfiguredError,
    _redact_secrets,
)
from replaysmith.engine.repair.provider.gemini_client import GeminiClient
from replaysmith.engine.repair.provider.models import (
    HealthStatus,
    LLMMessage,
    LLMRole,
    ProviderConfig,
    ProviderType,
)
from replaysmith.engine.repair.provider.ollama_client import OllamaQwenClient


def test_secret_redaction():
    raw_str = (
        "Auth: Bearer my_jwt_token and "
        "Gemini: AQ.Ab8RN6LzYNGcv7vv8ugCQkemKoBziSYdW5E1P1EaQUDyU8NpGw and "
        "OpenAI: sk-proj-1234567890abcdef1234567890 and key=abcdef1234567890abcdef"
    )
    redacted = _redact_secrets(raw_str)

    assert "Bearer [REDACTED]" in redacted
    assert "AQ.[REDACTED]" in redacted
    assert "sk-[REDACTED]" in redacted
    assert "key=[REDACTED]" in redacted
    assert "AQ.Ab8RN6" not in redacted
    assert "sk-proj-123" not in redacted


def test_gemini_client_unconfigured():
    client = GeminiClient(config=ProviderConfig(api_key=""))
    assert not client.is_configured()


@pytest.mark.asyncio
async def test_gemini_client_health_check_unconfigured():
    client = GeminiClient(config=ProviderConfig(api_key=""))
    health = await client.health_check()
    assert health.status == HealthStatus.UNCONFIGURED


@pytest.mark.asyncio
async def test_gemini_client_blocked_permission_denied():
    client = GeminiClient(config=ProviderConfig(api_key="fake_key"))

    mock_sdk = MagicMock()
    mock_sdk.models.generate_content.side_effect = Exception("403 PERMISSION_DENIED: The Gemini API free tier is not available")
    client._sdk_client = mock_sdk

    health = await client.health_check()
    assert health.status == HealthStatus.BLOCKED
    assert "Project permissions or billing required" in health.message


@pytest.mark.asyncio
async def test_ollama_client_health_check_blocked_when_model_missing():
    client = OllamaQwenClient()

    # Mock httpx response for /api/tags
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "models": [{"name": "deepseek-coder:6.7b-instruct"}]
    }

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_resp
        health = await client.health_check()

    assert health.status == HealthStatus.BLOCKED
    assert "qwen2.5-coder:7b-instruct' is not installed" in health.message
    assert "Automatic downloading is prohibited" in health.message


@pytest.mark.asyncio
async def test_ollama_client_health_check_server_unreachable():
    client = OllamaQwenClient()

    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("Connection refused")):
        health = await client.health_check()

    assert health.status == HealthStatus.SERVER_UNREACHABLE
    assert "unreachable" in health.message.lower()


@pytest.mark.asyncio
async def test_ollama_client_generate_when_model_ready():
    client = OllamaQwenClient()

    mock_tags_resp = MagicMock()
    mock_tags_resp.status_code = 200
    mock_tags_resp.json.return_value = {
        "models": [{"name": "qwen2.5-coder:7b-instruct"}]
    }

    mock_chat_resp = MagicMock()
    mock_chat_resp.status_code = 200
    mock_chat_resp.json.return_value = {
        "model": "qwen2.5-coder:7b-instruct",
        "message": {
            "role": "assistant",
            "content": "Fixed code",
            "tool_calls": [],
        },
        "done": True,
        "prompt_eval_count": 80,
        "eval_count": 25,
    }

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = mock_tags_resp
        with patch("replaysmith.engine.repair.provider.ollama_client.OllamaClient._stream_chat", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_chat_resp.json.return_value
            resp = await client.generate(
                messages=[LLMMessage(role=LLMRole.USER, content="Hello")]
            )

    assert resp.provider_label == ProviderType.LIVE_QWEN.value
    assert resp.content == "Fixed code"
    assert resp.usage.total_tokens == 105
    assert resp.model == "qwen2.5-coder:7b-instruct"


def test_provider_factory_routing():
    mock_c = ProviderFactory.create_client(provider_name="mock")
    assert mock_c.provider_label == ProviderType.MOCK_PROVIDER.value

    gemini_c = ProviderFactory.create_client(provider_name="gemini")
    assert gemini_c.provider_label == ProviderType.LIVE_GEMINI.value

    qwen_c = ProviderFactory.create_client(provider_name="qwen")
    assert qwen_c.provider_label == ProviderType.LIVE_QWEN.value


@pytest.mark.asyncio
async def test_ollama_client_rejects_mismatched_model_tag_and_identity():
    from replaysmith.engine.repair.provider.client import ProviderError

    client = OllamaQwenClient()  # expects qwen2.5-coder:7b-instruct
    mock_tags = MagicMock()
    mock_tags.status_code = 200
    # Different tag of same family must NOT falsely match exact requested tag
    mock_tags.json.return_value = {"models": [{"name": "qwen2.5-coder:1.5b"}]}

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_tags):
        health = await client.health_check()
    assert health.status == HealthStatus.BLOCKED

    # Mismatched returned model in /api/chat response must fail closed cleanly
    mock_tags_ok = MagicMock()
    mock_tags_ok.status_code = 200
    mock_tags_ok.json.return_value = {"models": [{"name": "qwen2.5-coder:7b-instruct"}]}
    mock_chat_bad = MagicMock()
    mock_chat_bad.status_code = 200
    mock_chat_bad.json.return_value = {
        "model": "deepseek-coder:6.7b-instruct",
        "message": {"role": "assistant", "content": "hi"},
        "done": True,
    }
    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_tags_ok):
        with patch("replaysmith.engine.repair.provider.ollama_client.OllamaClient._stream_chat", new_callable=AsyncMock, return_value=mock_chat_bad.json.return_value):
            with pytest.raises(ProviderError, match="model mismatch"):
                await client.generate(messages=[LLMMessage(role=LLMRole.USER, content="hi")])

