"""Live LLM Autonomous Program Repair Benchmark on DemoShop BUG-001.

This benchmark invokes the configured frontier LLM provider (OpenAI / compatible)
to autonomously investigate DemoShop BUG-001, form a root-cause hypothesis,
generate patches, and validate them in the restricted Docker sandbox.

If no provider credentials are configured in the environment, the benchmark
reports BLOCKED and cleanly skips to ensure standard test suite passability.
"""

import hashlib
import os
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.agent.agent_state import AgentLifecycleState
from replaysmith.engine.repair.agent.repair_agent import AutonomousRepairAgent
from replaysmith.engine.repair.models import RepairConfiguration, RepairContext, RepairRequest
from replaysmith.engine.repair.provider.client import ProviderFactory
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox

BENCHMARK_SYNTH_PY = Path("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py")
DEMOSHOP_DIR = Path("demo-shop")
CHECKOUT_SERVICE_FILE = DEMOSHOP_DIR / "src" / "demo_shop" / "services" / "checkout_service.py"


def is_live_provider_configured() -> bool:
    """Return True if an actual live LLM provider credential is present."""
    api_key = os.environ.get("REPAIR_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    return bool(api_key and api_key.strip() and not api_key.startswith("mock"))


@pytest.mark.asyncio
async def test_demoshop_bug001_live_llm_benchmark(tmp_path):
    """
    Genuine Live LLM Benchmark on DemoShop BUG-001.
    Evaluates whether the autonomous agent can discover, repair, and validate
    the defect without hardcoded templates or benchmark candidate fixtures.
    """
    if not is_live_provider_configured():
        pytest.skip(
            "BLOCKED: No live LLM provider credentials configured (REPAIR_LLM_API_KEY or OPENAI_API_KEY). "
            "Autonomous live repair benchmark is BLOCKED awaiting live provider keys."
        )

    if not DockerExecutionSandbox.is_docker_available():
        pytest.skip(
            "BLOCKED: Docker daemon is not accessible. Autonomous code execution requires Docker sandbox."
        )

    store = WorkflowArtifactStore(base_dir=tmp_path / "live_bench_store")

    # Record initial hash of canonical source
    with open(CHECKOUT_SERVICE_FILE, "rb") as f:
        canonical_initial_hash = hashlib.sha256(f.read()).hexdigest()

    # Read synthesized test artifact
    with open(BENCHMARK_SYNTH_PY, "r", encoding="utf-8") as f:
        synth_code = f.read()
    synth_hash = hashlib.sha256(synth_code.encode("utf-8")).hexdigest()

    wf = NormalizedWorkflow(
        workflow_id="4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
        interactions=[],
    )
    store.save(wf)

    # Construct genuine repair context
    ctx = RepairContext(
        repair_id="rep-live-demoshop-bug001",
        workflow_id=wf.workflow_id,
        failure_fingerprint="POST:/api/v1/checkout:500",
        failure_category="BUSINESS_INVARIANT",
        trigger_interactions=[7],
        setup_interactions=[0, 2, 3, 4],
        symptom_interactions=[8],
        synthesized_test_path=str(BENCHMARK_SYNTH_PY),
        synthesized_test_hash=synth_hash,
        synthesized_test_code=synth_code,
        test_assertions=[
            "assert float(discount_amount) <= float(subtotal)",
            "assert float(discount_amount) >= 0.0",
            "assert float(discount_amount) == 200.0",
            "assert resp_4.status_code == 201",
        ],
        suspicious_locations=[
            {"file_path": "src/demo_shop/services/checkout_service.py", "line_number": 134, "ochiai_score": 1.0},
        ],
        highest_tie_group_size=15,
        discrimination_grade="LIMITED",
    )

    req = RepairRequest(
        repair_id=ctx.repair_id,
        workflow_id=wf.workflow_id,
        repository_path=str(DEMOSHOP_DIR),
        repair_config=RepairConfiguration(
            run_existing_tests=True,
            use_docker_sandbox=True,
        ),
    )
    store.save_repair_request(req)

    # Instantiate live LLM client
    live_client = ProviderFactory.create_client()
    assert live_client.is_configured()

    agent = AutonomousRepairAgent(
        request=req,
        context=ctx,
        artifact_store=store,
        llm_client=live_client,
        base_source_dir=DEMOSHOP_DIR,
    )

    state = await agent.run()

    # Verify canonical source was NEVER touched
    with open(CHECKOUT_SERVICE_FILE, "rb") as f:
        canonical_final_hash = hashlib.sha256(f.read()).hexdigest()
    assert canonical_final_hash == canonical_initial_hash

    # Report results
    print("\n" + "=" * 70)
    print("LIVE LLM AUTONOMOUS PROGRAM REPAIR BENCHMARK RESULTS")
    print("=" * 70)
    print(f"Final Lifecycle State: {state.lifecycle_state.value}")
    print(f"Iterations Executed:   {len(state.iterations)}")
    print(f"Total Tokens Used:     {state.total_tokens_used}")
    print(f"Total Duration (s):    {state.total_duration_seconds}s")
    print(f"Accepted Candidate ID: {state.accepted_candidate.candidate_id if state.accepted_candidate else 'None'}")
    print("=" * 70)

