"""Unit and integration tests for repair experiment framework (E1-E4) and research metrics."""

from pathlib import Path
import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.experiments.metrics import RepairMetricsCalculator
from replaysmith.engine.repair.experiments.models import (
    ExperimentManifest,
    ExperimentOutcome,
    ExperimentType,
)
from replaysmith.engine.repair.experiments.runner import ExperimentRunner
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairConfiguration,
    RepairContext,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import MockLLMClient
from replaysmith.engine.repair.provider.models import LLMResponse, TokenUsage


def test_metrics_calculator_all_14_metrics():
    cand = PatchCandidate(
        candidate_id="cand_test",
        repair_id="rep_test",
        unified_diff="""--- a/checkout_service.py
+++ b/checkout_service.py
@@ -134,1 +134,1 @@
- discount_amount = coupon.amount * total_items
+ discount_amount = coupon.amount
""",
        files_changed=["checkout_service.py"],
        hypothesis="Fix coupon math",
    )
    val = PatchValidationResult(
        candidate_id="cand_test",
        repair_id="rep_test",
        validation_status=CandidateValidationStatus.VALIDATED,
        regression_passed=True,
        existing_suite_passed=True,
        financial_invariants_passed=True,
    )

    metrics = RepairMetricsCalculator.calculate_metrics(
        candidate=cand,
        validation_result=val,
        all_candidate_hashes=["hash1", "hash2"],
        iterations_count=2,
        duration_seconds=12.5,
        prompt_tokens=1500,
        completion_tokens=300,
        model_name="gemini-2.5-flash",
    )

    assert metrics["repair_success_rate"] == 1.0
    assert metrics["first_attempt_success"] is False
    assert metrics["iterative_repair_success"] is True
    assert metrics["root_cause_accuracy"] == 1.0
    assert metrics["regression_pass_rate"] == 1.0
    assert metrics["existing_test_preservation"] == 1.0
    assert metrics["patch_acceptance_rate"] == 0.5
    assert metrics["patch_size"]["files_changed"] == 1
    assert metrics["patch_size"]["lines_added"] == 1
    assert metrics["patch_size"]["lines_deleted"] == 1
    assert metrics["patch_minimality"] > 0.8
    assert metrics["repair_latency_seconds"] == 12.5
    assert metrics["token_consumption"]["total_tokens"] == 1800
    assert metrics["api_cost_estimated_usd"] > 0.0
    assert metrics["repeated_patch_rate"] == 0.0
    assert metrics["regression_introduction_rate"] == 0.0


@pytest.mark.asyncio
async def test_experiment_runner_e1_baseline_mock(tmp_path: Path):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    runner = ExperimentRunner(artifact_store=store, base_source_dir=tmp_path)

    # Prepare dummy files
    src_dir = tmp_path / "demo_shop" / "services"
    src_dir.mkdir(parents=True, exist_ok=True)
    target_file = src_dir / "checkout_service.py"
    target_file.write_text("def checkout(): pass\n", encoding="utf-8")

    req = RepairRequest(
        workflow_id="wf_001",
        repository_path=str(tmp_path),
        base_source_revision="main",
    )
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id=req.workflow_id,
        failure_fingerprint="HTTP_500",
        failure_category="LOGIC",
        trigger_interactions=[1],
        symptom_interactions=[2],
        synthesized_test_path="test_regression.py",
        synthesized_test_hash="abc123hash",
        synthesized_test_code="def test_regression(): pass",
    )

    mock_client = MockLLMClient()
    mock_client.add_response(
        LLMResponse(
            content="```diff\n--- a/demo_shop/services/checkout_service.py\n+++ b/demo_shop/services/checkout_service.py\n@@ -1,1 +1,1 @@\n-def checkout(): pass\n+def checkout(): return True\n```",
            usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )
    )

    manifest = await runner.run_experiment(
        experiment_type=ExperimentType.E1_ONE_SHOT,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=mock_client,
    )

    assert manifest.experiment_type == ExperimentType.E1_ONE_SHOT
    assert manifest.provider_name == "mock"
    assert manifest.tokens_consumed == 150
    assert manifest.regression_artifact_hash == "abc123hash"
    assert len(manifest.candidate_patch_hashes) == 1

    # Verify persistence
    loaded = store.load_repair_experiment_manifest(manifest.experiment_id)
    assert loaded is not None
    assert loaded.experiment_id == manifest.experiment_id


@pytest.mark.asyncio
async def test_experiment_runner_blocked_when_unconfigured(tmp_path: Path):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    runner = ExperimentRunner(artifact_store=store, base_source_dir=tmp_path)

    req = RepairRequest(
        workflow_id="wf_002",
        repository_path=str(tmp_path),
        base_source_revision="main",
    )
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id=req.workflow_id,
        failure_fingerprint="HTTP_500",
        failure_category="LOGIC",
        trigger_interactions=[1],
        symptom_interactions=[2],
        synthesized_test_path="test_regression.py",
        synthesized_test_hash="abc123hash",
        synthesized_test_code="def test_regression(): pass",
    )

    # Gemini with no API key -> should record BLOCKED outcome
    manifest = await runner.run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="gemini",
    )

    assert manifest.final_outcome in (ExperimentOutcome.BLOCKED, ExperimentOutcome.PROVIDER_UNAVAILABLE)
    assert any("BLOCKED" in note or "UNAVAILABLE" in note for note in manifest.notes)

