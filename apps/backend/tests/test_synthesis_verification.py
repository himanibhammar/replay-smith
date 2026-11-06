"""Unit tests for synthesis verification and quality validation modules."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest

from replaysmith.engine.synthesis.models import (
    AssertionProvenance,
    AssertionType,
    BuggyFixedVerificationResult,
    SingleRunResult,
    SynthesizedAssertion,
    SynthesizedTestCase,
    SynthesizedTestStep,
    VerificationOutcome,
)
from replaysmith.engine.synthesis.verification.buggy_fixed_verifier import BuggyFixedVerifier
from replaysmith.engine.synthesis.verification.quality_validator import QualityValidator
from replaysmith.engine.synthesis.verification.test_runner import TestRunner


@pytest.mark.asyncio
async def test_test_runner_execution(tmp_path: Path):
    """Verify TestRunner executes pytest script and extracts failure details."""
    test_file = tmp_path / "test_example.py"
    test_file.write_text(
        """
import pytest

def test_failure():
    assert 1 + 1 == 3, "Math invariant violated"
""",
        encoding="utf-8",
    )

    runner = TestRunner()
    result = await runner.run_test(
        test_file_path=test_file,
        target_base_url="http://localhost:8000",
        variant="buggy",
        iteration=0,
    )

    assert result.passed is False
    assert result.exit_code != 0
    assert "Math invariant violated" in (result.failure_reason or result.stdout)


@pytest.mark.asyncio
async def test_buggy_fixed_verifier_discrimination():
    """Verify BuggyFixedVerifier correctly computes SUCCESS when buggy fails and fixed passes."""
    mock_runner = TestRunner()

    buggy_res = SingleRunResult(
        run_id="run-b",
        variant="buggy",
        passed=False,
        exit_code=1,
        failed_assertion="assert discount <= subtotal",
        failure_reason="Invoice calculation failure: discount exceeds subtotal",
    )
    fixed_res = SingleRunResult(
        run_id="run-f",
        variant="fixed",
        passed=True,
        exit_code=0,
    )

    # Mock runner.run_test to return buggy_res for buggy and fixed_res for fixed
    async def mock_run_test(*args, **kwargs):
        variant = kwargs.get("variant")
        return buggy_res if variant == "buggy" else fixed_res

    mock_runner.run_test = AsyncMock(side_effect=mock_run_test)

    mock_env = AsyncMock()
    mock_env.start = AsyncMock(return_value="http://localhost:8001")
    mock_env.reset_state = AsyncMock()
    mock_env.cleanup = AsyncMock()

    verifier = BuggyFixedVerifier(test_runner=mock_runner)
    verif = await verifier.verify_test(
        test_file_path=Path("dummy_test.py"),
        test_id="test-123",
        buggy_environment=mock_env,
        fixed_environment=mock_env,
        repetitions=2,
    )

    assert verif.outcome == VerificationOutcome.SUCCESS
    assert verif.is_discriminating is True
    assert verif.flakiness_score == 0.0
    assert len(verif.buggy_runs) == 2
    assert len(verif.fixed_runs) == 2


def test_quality_validator_rejections():
    """Verify QualityValidator rejects tests asserting HTTP 500 or containing secrets."""
    validator = QualityValidator()

    # Case 1: Test asserting HTTP 500
    tc_500 = SynthesizedTestCase(
        name="test_500",
        workflow_id="wf-1",
        target_failure_hash="hash-1",
        steps=[SynthesizedTestStep(step_index=0, interaction_id="i0", http_method="GET", endpoint="/")],
        assertions=[
            SynthesizedAssertion(
                assertion_id="a-500",
                target_step_index=0,
                assertion_type=AssertionType.HTTP_STATUS,
                provenance=AssertionProvenance.API_CONTRACT,
                expression="response.status_code == 500",
                expected_value=500,
            )
        ],
    )
    metrics_500 = validator.evaluate_quality(tc_500, "def test_500(): pass")
    assert metrics_500.overall_quality == "REJECTED"
    assert any("asserts HTTP 500" in r for r in metrics_500.quality_reasons)

    # Case 2: Test with unredacted secret
    tc_secret = SynthesizedTestCase(
        name="test_secret",
        workflow_id="wf-2",
        target_failure_hash="hash-2",
        steps=[],
        assertions=[],
    )
    code_secret = "headers = {'Authorization': 'Bearer eyJhbGciOiJIUzI1Ni...'}"
    metrics_secret = validator.evaluate_quality(tc_secret, code_secret)
    assert metrics_secret.overall_quality == "REJECTED"
    assert any("credentials or tokens detected" in r for r in metrics_secret.quality_reasons)
