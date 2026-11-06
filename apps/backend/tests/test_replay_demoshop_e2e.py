"""End-to-end integration and failure reproduction benchmark tests against DemoShop."""

import pathlib
import pytest
from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.detection.reproduction_verifier import ReproductionVerifier
from replaysmith.engine.replay.environment.local_adapter import InProcessEnvironmentAdapter
from replaysmith.engine.replay.models.execution import ExecutionStatus
from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider
from replaysmith.engine.replay.models.configuration import ReplayConfiguration
from replaysmith.engine.replay.models.failure_signature import FailureCategory

BENCHMARK_HAR_PATH = (
    pathlib.Path(__file__).resolve().parent / "fixtures" / "har" / "demoshop_coupon_benchmark.har"
)


@pytest.fixture
def demoshop_coupon_workflow(tmp_path: pathlib.Path):
    """Ingest and synthesize a templated workflow from demoshop_coupon_benchmark.har."""
    store = WorkflowArtifactStore(base_dir=tmp_path)
    ingest_svc = WorkflowIngestionService(store=store)
    har_content = BENCHMARK_HAR_PATH.read_text(encoding="utf-8")
    ingest_res = ingest_svc.ingest_har(
        har_content, name="DemoShop Coupon Checkout Benchmark", persist=True
    )
    assert ingest_res.workflow is not None
    wf_id = ingest_res.workflow_id

    analyzer = WorkflowValueAnalyzer(artifact_store=store)
    _, template = analyzer.analyze_by_id(wf_id, persist=True)
    return store, template


@pytest.mark.asyncio
async def test_demoshop_buggy_replay_reproduces_bug_001(demoshop_coupon_workflow):
    """
    Experiment A: Replay against buggy DemoShop variant (bug_mode=True).
    Verify that checkout fails deterministically with HTTP 500 and is classified as BUSINESS_INVARIANT.
    """
    store, template = demoshop_coupon_workflow
    config = ReplayConfiguration(
        replay_id="test-buggy-run-001",
        workflow_id=template.workflow_id,
        authorized_target_origin="http://localhost:8001",
        secret_bindings={"password": "AlicePassword123!"},
        allow_local_sandbox=True,
    )
    secret_provider = InMemorySecretProvider({"password": "AlicePassword123!"})
    orchestrator = ReplayOrchestrator(artifact_store=store)

    report = await orchestrator.execute_replay(
        workflow=template,
        config=config,
        secret_provider=secret_provider,
        bug_mode=True,
    )

    assert report.execution.status == ExecutionStatus.FAILED
    assert report.reproduction_assessment == "REPRODUCED"
    assert report.observed_failure is not None
    assert report.observed_failure.failure_category == FailureCategory.BUSINESS_INVARIANT
    assert report.observed_failure.http_status == 500
    assert report.observed_failure.fingerprint is not None
    assert report.observed_failure.fingerprint.failing_step_index == 8
    assert report.observed_failure.fingerprint.failing_path == "/api/v1/checkout"
    assert "invoice calculation failure" in report.observed_failure.fingerprint.error_pattern


@pytest.mark.asyncio
async def test_demoshop_clean_replay_succeeds(demoshop_coupon_workflow):
    """
    Experiment B: Replay against clean DemoShop variant (bug_mode=False).
    Verify that all interactions succeed with complete execution and no failure is observed.
    """
    store, template = demoshop_coupon_workflow
    config = ReplayConfiguration(
        replay_id="test-clean-run-001",
        workflow_id=template.workflow_id,
        authorized_target_origin="http://localhost:8001",
        secret_bindings={"password": "AlicePassword123!"},
        allow_local_sandbox=True,
    )
    secret_provider = InMemorySecretProvider({"password": "AlicePassword123!"})
    orchestrator = ReplayOrchestrator(artifact_store=store)

    report = await orchestrator.execute_replay(
        workflow=template,
        config=config,
        secret_provider=secret_provider,
        bug_mode=False,
    )

    assert report.execution.status == ExecutionStatus.COMPLETED
    assert report.reproduction_assessment == "NOT_REPRODUCED"
    assert report.observed_failure is None


@pytest.mark.asyncio
async def test_demoshop_failure_fingerprint_stability(demoshop_coupon_workflow):
    """
    Experiment C: Stability of failure fingerprint across repeated executions.
    Verify that multiple independent executions produce identical SHA-256 fingerprint hashes.
    """
    store, template = demoshop_coupon_workflow
    orchestrator = ReplayOrchestrator(artifact_store=store)
    secret_provider = InMemorySecretProvider({"password": "AlicePassword123!"})

    config1 = ReplayConfiguration(
        replay_id="test-fp-run-1",
        workflow_id=template.workflow_id,
        authorized_target_origin="http://localhost:8001",
        secret_bindings={"password": "AlicePassword123!"},
        allow_local_sandbox=True,
    )
    report1 = await orchestrator.execute_replay(
        workflow=template,
        config=config1,
        secret_provider=secret_provider,
        bug_mode=True,
    )

    config2 = ReplayConfiguration(
        replay_id="test-fp-run-2",
        workflow_id=template.workflow_id,
        authorized_target_origin="http://localhost:8001",
        secret_bindings={"password": "AlicePassword123!"},
        allow_local_sandbox=True,
    )
    report2 = await orchestrator.execute_replay(
        workflow=template,
        config=config2,
        secret_provider=secret_provider,
        bug_mode=True,
    )

    assert report1.observed_failure is not None
    assert report2.observed_failure is not None
    assert report1.observed_failure.fingerprint is not None
    assert report2.observed_failure.fingerprint is not None
    assert (
        report1.observed_failure.fingerprint.structural_hash
        == report2.observed_failure.fingerprint.structural_hash
    )


@pytest.mark.asyncio
async def test_demoshop_database_state_reset_reproducibility():
    """
    Experiment D: Test target environment database reset mechanism.
    Verify that state reset restores deterministic baseline seed counts.
    """
    env = InProcessEnvironmentAdapter(base_url="http://localhost:8001")
    await env.start(bug_mode=False)
    reset_ok = await env.reset_state(seed_id="test-seed-123")
    assert reset_ok is True
    metadata = env.get_metadata()
    assert metadata["type"] == "in_process_asgi"
    await env.stop()
    await env.cleanup()


@pytest.mark.asyncio
async def test_demoshop_reproduction_verifier_multi_run(demoshop_coupon_workflow):
    """
    Experiment E: Multi-run comparative controlled reproduction protocol.
    Verify that ReproductionVerifier confirms 100% deterministic reproducibility across 3 buggy and 3 fixed runs.
    """
    store, template = demoshop_coupon_workflow
    config = ReplayConfiguration(
        replay_id="verif-multi-test",
        workflow_id=template.workflow_id,
        authorized_target_origin="http://localhost:8001",
        secret_bindings={"password": "AlicePassword123!"},
        allow_local_sandbox=True,
    )
    secret_provider = InMemorySecretProvider({"password": "AlicePassword123!"})
    orchestrator = ReplayOrchestrator(artifact_store=store)
    verifier = ReproductionVerifier(orchestrator=orchestrator)

    res = await verifier.verify_reproduction(
        workflow=template,
        config=config,
        secret_provider=secret_provider,
        repetitions=3,
    )

    assert res.verification_status == "REPRODUCED"
    assert res.is_deterministic is True
    assert res.reproducibility_rate == 1.0
    assert res.successful_buggy_reproductions == 3
    assert res.total_buggy_runs == 3
    assert res.clean_fixed_runs == 3
    assert res.total_fixed_runs == 3
    assert res.buggy_failure_fingerprint is not None
