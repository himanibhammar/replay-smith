"""Live multi-model benchmark probing real Gemini API and local Ollama server."""

import os
import pytest

from replaysmith.engine.repair.provider.gemini_client import GeminiClient
from replaysmith.engine.repair.provider.models import HealthStatus
from replaysmith.engine.repair.provider.ollama_client import OllamaQwenClient


@pytest.mark.asyncio
async def test_live_gemini_api_readiness():
    """Direct live Gemini probe. Disabled by default: GEMINI_API_KEY is read only by the budget proxy (Prompt 28), and a
    direct health check would be an unmetered call. Opt in explicitly with a dedicated variable."""
    api_key = os.environ.get("REPLAYSMITH_ALLOW_DIRECT_GEMINI_PROBE_KEY")
    if not api_key:
        pytest.skip("Direct Gemini probes are disabled; use the budget proxy.")

    from replaysmith.engine.repair.provider.models import ProviderConfig
    client = GeminiClient(config=ProviderConfig(provider_name="gemini", api_key=api_key))
    health = await client.health_check()

    # The key is configured; verify it is transparently reported as READY or BLOCKED
    assert health.provider_type == "LIVE_GEMINI"
    assert health.status in (HealthStatus.READY, HealthStatus.BLOCKED)
    if health.status == HealthStatus.BLOCKED:
        assert "billing" in health.message.lower() or "permissions" in health.message.lower()


@pytest.mark.asyncio
async def test_live_ollama_qwen_readiness():
    """Probe live local Ollama server and verify genuine model presence detection."""
    client = OllamaQwenClient()
    health = await client.health_check()

    assert health.provider_type == "LIVE_QWEN"
    # If Ollama is running on localhost:11434, it should report BLOCKED (model missing) or READY
    if health.status == HealthStatus.SERVER_UNREACHABLE:
        pytest.skip(f"Ollama server not reachable: {health.message}")
    elif health.status == HealthStatus.BLOCKED:
        # Correctly detected Ollama is up, but qwen2.5-coder:7b-instruct is not yet pulled
        assert "not installed" in health.message
        assert "available_models" in health.details
    elif health.status == HealthStatus.READY:
        assert health.details.get("model_present") is True


@pytest.mark.asyncio
async def test_live_ollama_deepseek_readiness():
    """Probe live local Ollama server and verify DeepSeek Coder 6.7B presence detection."""
    from replaysmith.engine.repair.provider.ollama_client import OllamaClient

    client = OllamaClient()
    health = await client.health_check()

    assert health.provider_type == "LIVE_DEEPSEEK"
    if health.status == HealthStatus.SERVER_UNREACHABLE:
        pytest.skip(f"Ollama server not reachable: {health.message}")
    elif health.status == HealthStatus.READY:
        assert health.details.get("model_present") is True
        assert "deepseek-coder:6.7b-instruct" in health.details.get("available_models", [])


