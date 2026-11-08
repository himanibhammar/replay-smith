"""Integration tests verifying autonomous repair agent reasoning, feedback, and APIs."""

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.agent.agent_state import (
    AgentDecision,
    AgentLifecycleState,
)
from replaysmith.engine.repair.agent.repair_agent import AutonomousRepairAgent
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    RepairConfiguration,
    RepairContext,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import (
    MockLLMClient,
    UnconfiguredLLMClient,
)
from replaysmith.engine.repair.provider.models import (
    LLMMessage,
    LLMResponse,
    TokenUsage,
    ToolCall,
)
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
from replaysmith.engine.repair.service import RepairService
from replaysmith.main import app


@pytest.fixture
def test_workflow_and_context(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    wf = NormalizedWorkflow(
        workflow_id="wf-agent-test",
        interactions=[
            NormalizedInteraction(
                interaction_id="inter-0",
                sequence_index=0,
                request=NormalizedRequest(
                    request_id="req-0",
                    sequence_index=0,
                    method="POST",
                    original_url="http://localhost:8000/api/v1/checkout",
                    normalized_url="http://localhost:8000/api/v1/checkout",
                    url_scheme="http",
                    host="localhost",
                    path="/api/v1/checkout",
                    timestamp=datetime.now(timezone.utc),
                ),
                response=NormalizedResponse(
                    response_id="res-0",
                    sequence_index=0,
                    status_code=500,
                    status_text="Internal Server Error",
                    timestamp=datetime.now(timezone.utc),
                ),
            )
        ],
    )
    store.save(wf)

    synth_py = tmp_path / "test_synth.py"
    synth_py.write_text("def test_ok(): assert True", encoding="utf-8")

    ctx = RepairContext(
        repair_id="rep-agent-01",
        workflow_id=wf.workflow_id,
        failure_fingerprint="POST:/api/v1/checkout:500",
        failure_category="BUSINESS_INVARIANT",
        trigger_interactions=[0],
        symptom_interactions=[0],
        synthesized_test_path=str(synth_py),
        synthesized_test_hash=hashlib.sha256(synth_py.read_bytes()).hexdigest(),
        synthesized_test_code="def test_ok(): assert True",
        test_assertions=["assert discount_amount <= subtotal"],
        suspicious_locations=[{"file_path": "demo_shop/services/checkout_service.py", "line_number": 134}],
        highest_tie_group_size=15,
        discrimination_grade="LIMITED",
    )
    req = RepairRequest(
        repair_id="rep-agent-01",
        workflow_id=wf.workflow_id,
        repository_path="demo-shop",
    )
    store.save_repair_request(req)
    return store, req, ctx


@pytest.mark.asyncio
async def test_agent_aborts_when_provider_not_configured(test_workflow_and_context):
    store, req, ctx = test_workflow_and_context
    agent = AutonomousRepairAgent(
        request=req,
        context=ctx,
        artifact_store=store,
        llm_client=UnconfiguredLLMClient(),
    )
    state = await agent.run()
    assert state.lifecycle_state == AgentLifecycleState.PROVIDER_NOT_CONFIGURED
    assert any("PROVIDER_NOT_CONFIGURED" in r for r in state.failure_reasons)


@pytest.mark.asyncio
async def test_agent_aborts_when_sandbox_unavailable(test_workflow_and_context, monkeypatch):
    store, req, ctx = test_workflow_and_context
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: False))
    agent = AutonomousRepairAgent(
        request=req,
        context=ctx,
        artifact_store=store,
        llm_client=MockLLMClient(),
    )
    state = await agent.run()
    assert state.lifecycle_state == AgentLifecycleState.SANDBOX_UNAVAILABLE
    assert any("SANDBOX_UNAVAILABLE" in r for r in state.failure_reasons)


@pytest.mark.asyncio
async def test_agent_budget_exhaustion(test_workflow_and_context, monkeypatch):
    store, req, ctx = test_workflow_and_context
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))

    # Mock responses that just investigate without ever producing a passing patch
    investigate_resp = LLMResponse(
        content="I am investigating the bug.",
        tool_calls=[ToolCall(call_id="c1", tool_name="get_failure_evidence", arguments={})],
        finish_reason="tool_calls",
        usage=TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
    )
    mock_client = MockLLMClient()
    # Fill with responses for all 5 iterations
    for _ in range(15):
        mock_client.add_response(investigate_resp)

    agent = AutonomousRepairAgent(
        request=req,
        context=ctx,
        artifact_store=store,
        llm_client=mock_client,
    )
    agent.state.max_iterations = 2  # limit to 2 iterations for test speed

    state = await agent.run()
    assert state.lifecycle_state == AgentLifecycleState.FAILED
    assert state.final_decision == AgentDecision.STOP_BUDGET_EXHAUSTED
    assert len(state.iterations) == 2


@pytest.mark.asyncio
async def test_agent_api_endpoints(test_workflow_and_context, monkeypatch):
    store, req, ctx = test_workflow_and_context
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setenv("REPAIR_PROVIDER", "mock")

    app.state.settings = type("Settings", (), {
        "workflow_storage_dir": str(store.base_dir),
    })()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Get status before run
        res = await ac.get(f"/api/v1/repairs/{req.repair_id}/agent/status")
        # should be 404 since agent hasn't run yet
        assert res.status_code == 404

        # 2. Start agent (using mock provider)
        start_res = await ac.post(
            f"/api/v1/repairs/{req.repair_id}/agent/start",
            json={"provider_name": "mock"},
        )
        assert start_res.status_code == 200
        data = start_res.json()["data"]
        assert data["repair_id"] == req.repair_id

        # 3. Get status after run
        status_res = await ac.get(f"/api/v1/repairs/{req.repair_id}/agent/status")
        assert status_res.status_code == 200
        assert status_res.json()["data"]["repair_id"] == req.repair_id

        # 4. Get iterations
        iter_res = await ac.get(f"/api/v1/repairs/{req.repair_id}/agent/iterations")
        assert iter_res.status_code == 200
        assert isinstance(iter_res.json()["data"], list)

        # 5. Get trace
        trace_res = await ac.get(f"/api/v1/repairs/{req.repair_id}/agent/trace")
        assert trace_res.status_code == 200
        assert "research_metrics" in trace_res.json()["data"]


@pytest.mark.asyncio
async def test_agent_multi_iteration_feedback_refinement(test_workflow_and_context, monkeypatch):
    store, req, ctx = test_workflow_and_context
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))

    from replaysmith.engine.repair.agent.agent_tools import AgentToolRegistry

    run_count = 0

    async def mock_run_regression(self):
        nonlocal run_count
        run_count += 1
        if run_count == 1:
            # First attempt fails
            res = {"passed": False, "stdout": "AssertionError: discount exceeds subtotal", "exit_code": 1}
            self.last_test_output = res
            return res
        else:
            # Second attempt passes
            res = {"passed": True, "exit_code": 0, "stdout": "1 passed"}
            self.last_test_output = res
            return res

    async def mock_run_existing(self):
        return {"passed": True, "summary": "42 passed"}

    monkeypatch.setattr(AgentToolRegistry, "run_regression_test", mock_run_regression)
    monkeypatch.setattr(AgentToolRegistry, "run_existing_tests", mock_run_existing)
    monkeypatch.setattr(AgentToolRegistry, "apply_patch", lambda self, cand=None: {"applied": True, "modified_files": ["service.py"]})

    diff_1 = "--- a/src/service.py\n+++ b/src/service.py\n@@ -1,1 +1,1 @@\n-# old\n+# flawed\n"
    diff_2 = "--- a/src/service.py\n+++ b/src/service.py\n@@ -1,1 +1,1 @@\n-# old\n+# correct\n"

    iter1_resp = LLMResponse(
        content="Iteration 1: Proposing first attempt",
        tool_calls=[
            ToolCall(
                call_id="call-prop-1",
                tool_name="propose_patch",
                arguments={
                    "description": "First flawed attempt",
                    "hypothesis": "Flawed hypothesis",
                    "unified_diff": diff_1,
                },
            )
        ],
        finish_reason="tool_calls",
        usage=TokenUsage(prompt_tokens=150, completion_tokens=30, total_tokens=180),
    )

    iter2_resp = LLMResponse(
        content="Iteration 2: Proposing refined attempt",
        tool_calls=[
            ToolCall(
                call_id="call-prop-2",
                tool_name="propose_patch",
                arguments={
                    "description": "Second corrected attempt",
                    "hypothesis": "Refined root-cause hypothesis",
                    "unified_diff": diff_2,
                },
            )
        ],
        finish_reason="tool_calls",
        usage=TokenUsage(prompt_tokens=200, completion_tokens=40, total_tokens=240),
    )

    client = MockLLMClient(canned_responses=[iter1_resp, iter2_resp])

    agent = AutonomousRepairAgent(
        request=req,
        context=ctx,
        artifact_store=store,
        llm_client=client,
    )
    state = await agent.run()

    assert state.lifecycle_state == AgentLifecycleState.COMPLETED
    assert state.final_decision == AgentDecision.ACCEPT_CANDIDATE
    assert len(state.iterations) == 2
    assert state.accepted_candidate is not None
    assert state.accepted_candidate.candidate_description == "Second corrected attempt"
    assert state.research_metrics["first_attempt_success"] is False
    assert state.research_metrics["iteration_success_rate"] == 1.0
    assert state.research_metrics["average_repair_iterations"] == 2.0
    assert "AssertionError: discount exceeds subtotal" in state.iterations[0].test_failure_summary

