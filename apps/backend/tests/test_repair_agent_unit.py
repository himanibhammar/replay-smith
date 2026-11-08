"""Unit tests for Autonomous Program Repair LLM provider and tool sandboxing."""

import json
import os
from pathlib import Path
import pytest

from replaysmith.engine.repair.agent.agent_prompts import (
    AGENT_SYSTEM_PROMPT,
    build_feedback_prompt,
    build_investigation_prompt,
)
from replaysmith.engine.repair.agent.agent_state import (
    AgentDecision,
    AgentIterationRecord,
    AgentLifecycleState,
    AgentState,
)
from replaysmith.engine.repair.agent.agent_tools import AgentToolRegistry, ToolSecurityError
from replaysmith.engine.repair.models import RepairConfiguration, RepairContext
from replaysmith.engine.repair.provider.client import (
    MockLLMClient,
    OpenAICompatibleClient,
    ProviderFactory,
    ProviderNotConfiguredError,
    UnconfiguredLLMClient,
    _redact_secrets,
)
from replaysmith.engine.repair.provider.models import (
    LLMMessage,
    LLMResponse,
    LLMRole,
    ProviderConfig,
    TokenUsage,
    ToolCall,
)
from replaysmith.engine.repair.workspace import IsolatedWorkspace


def test_secret_redaction_utility():
    text = "Authorization: Bearer my_jwt_token and secret_key=sk-1234567890abcdef1234567890 and key=abcdef123456789012345678"
    redacted = _redact_secrets(text)
    assert "Bearer [REDACTED]" in redacted
    assert "sk-[REDACTED]" in redacted
    assert "key=[REDACTED]" in redacted
    assert "sk-1234" not in redacted


def test_unconfigured_provider_raises_error():
    client = UnconfiguredLLMClient()
    assert not client.is_configured()
    with pytest.raises(ProviderNotConfiguredError) as exc_info:
        import asyncio
        asyncio.run(client.generate([LLMMessage(role=LLMRole.USER, content="test")]))
    assert "PROVIDER_NOT_CONFIGURED" in str(exc_info.value)


def test_provider_factory_resolution(monkeypatch):
    monkeypatch.delenv("REPAIR_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("REPAIR_PROVIDER", "mock")

    client = ProviderFactory.create_client()
    assert isinstance(client, MockLLMClient)
    assert client.is_configured()

    monkeypatch.setenv("REPAIR_PROVIDER", "openai")
    client2 = ProviderFactory.create_client()
    assert isinstance(client2, UnconfiguredLLMClient)


@pytest.mark.asyncio
async def test_mock_llm_client_responses():
    canned = LLMResponse(
        content="Testing hypothesis",
        tool_calls=[ToolCall(call_id="call-1", tool_name="read_source_file", arguments={"file_path": "test.py"})],
        finish_reason="tool_calls",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
        model="mock-model",
    )
    client = MockLLMClient(canned_responses=[canned])
    resp = await client.generate([LLMMessage(role=LLMRole.USER, content="hello")])
    assert resp.content == "Testing hypothesis"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].tool_name == "read_source_file"


def test_tool_registry_path_traversal_blocked(tmp_path):
    ws_dir = tmp_path / "repo"
    ws_dir.mkdir()
    (ws_dir / "app.py").write_text("print('hello')", encoding="utf-8")

    ws = IsolatedWorkspace(base_source_dir=ws_dir)
    ws_path = ws.setup()

    ctx = RepairContext(
        repair_id="rep-test",
        workflow_id="wf-test",
        failure_fingerprint="H*",
        synthesized_test_path=str(tmp_path / "test_synth.py"),
        synthesized_test_hash="hash",
        synthesized_test_code="def test(): pass",
    )
    registry = AgentToolRegistry(
        workspace_path=ws_path,
        context=ctx,
        isolated_workspace=ws,
    )

    with pytest.raises(ToolSecurityError):
        registry.read_source_file("../../outside.py")

    with pytest.raises(ToolSecurityError):
        registry.read_source_file(".env")

    ws.cleanup()


def test_tool_registry_ast_inspect_function(tmp_path):
    ws_dir = tmp_path / "repo"
    ws_dir.mkdir()
    code = """
def calculate_total(a, b):
    # calculate sum
    return a + b

def another_function():
    pass
"""
    (ws_dir / "math_service.py").write_text(code, encoding="utf-8")

    ws = IsolatedWorkspace(base_source_dir=ws_dir)
    ws_path = ws.setup()

    ctx = RepairContext(
        repair_id="rep-test",
        workflow_id="wf-test",
        failure_fingerprint="H*",
        synthesized_test_path=str(tmp_path / "test_synth.py"),
        synthesized_test_hash="hash",
        synthesized_test_code="def test(): pass",
    )
    registry = AgentToolRegistry(
        workspace_path=ws_path,
        context=ctx,
        isolated_workspace=ws,
    )

    func_code = registry.inspect_function("math_service.py", "calculate_total")
    assert "calculate_total" in func_code
    assert "return a + b" in func_code
    assert "another_function" not in func_code

    ws.cleanup()


def test_tool_registry_propose_patch_blocks_test_tampering(tmp_path):
    ws_dir = tmp_path / "repo"
    ws_dir.mkdir()
    synth_test = tmp_path / "test_regression.py"
    synth_test.write_text("assert False", encoding="utf-8")

    ws = IsolatedWorkspace(base_source_dir=ws_dir)
    ws_path = ws.setup()

    ctx = RepairContext(
        repair_id="rep-test",
        workflow_id="wf-test",
        failure_fingerprint="H*",
        synthesized_test_path=str(synth_test),
        synthesized_test_hash="hash",
        synthesized_test_code="assert False",
    )
    registry = AgentToolRegistry(
        workspace_path=ws_path,
        context=ctx,
        isolated_workspace=ws,
    )

    adversarial_diff = (
        f"--- a/{synth_test.name}\n"
        f"+++ b/{synth_test.name}\n"
        "@@ -1,1 +1,1 @@\n"
        "-assert False\n"
        "+assert True\n"
    )
    res = registry.propose_patch(
        description="Tampering with test",
        hypothesis="Hacker hypothesis",
        unified_diff=adversarial_diff,
    )
    assert res["is_valid_diff"] is False
    assert "synthesized regression test artifact" in res["rejection_reason"].lower()

    ws.cleanup()
