"""Unit tests for synthesis domain models."""

import pytest
from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.synthesis.models import (
    AssertionProvenance,
    AssertionType,
    BuggyFixedVerificationResult,
    SingleRunResult,
    SynthesisConfiguration,
    SynthesisQualityMetrics,
    SynthesisReport,
    SynthesizedAssertion,
    SynthesizedTestCase,
    SynthesizedTestStep,
    VerificationOutcome,
)


def test_synthesized_test_step_model():
    """Verify SynthesizedTestStep initialization and defaults."""
    step = SynthesizedTestStep(
        step_index=0,
        interaction_id="int-login",
        interaction_role=InteractionRole.SETUP,
        http_method="POST",
        endpoint="/api/v1/auth/login",
        headers={"Content-Type": "application/json"},
        body={"username": "alice", "password": "secret"},
        extracted_variables={"auth_token": "access_token"},
    )
    assert step.step_index == 0
    assert step.interaction_id == "int-login"
    assert step.interaction_role == InteractionRole.SETUP
    assert step.extracted_variables == {"auth_token": "access_token"}


def test_synthesized_assertion_model():
    """Verify SynthesizedAssertion with expression and provenance."""
    assertion = SynthesizedAssertion(
        assertion_id="assert-discount-bound",
        target_step_index=4,
        assertion_type=AssertionType.BUSINESS_INVARIANT,
        provenance=AssertionProvenance.INFERRED_INVARIANT,
        expression="data['discount_amount'] <= data['subtotal']",
        expected_value=True,
        description="Discount amount cannot exceed cart subtotal.",
        confidence=0.98,
        source_evidence=["Ledger invariant definition in DemoShop checkout service."],
    )
    assert assertion.assertion_type == AssertionType.BUSINESS_INVARIANT
    assert assertion.provenance == AssertionProvenance.INFERRED_INVARIANT
    assert assertion.confidence == 0.98


def test_synthesized_test_case_model():
    """Verify SynthesizedTestCase assembly and serialization."""
    step = SynthesizedTestStep(
        step_index=0,
        interaction_id="int-0",
        http_method="GET",
        endpoint="/api/v1/health",
    )
    assertion = SynthesizedAssertion(
        assertion_id="assert-status",
        target_step_index=0,
        assertion_type=AssertionType.HTTP_STATUS,
        provenance=AssertionProvenance.API_CONTRACT,
        expression="response.status_code == 200",
        expected_value=200,
    )
    tc = SynthesizedTestCase(
        name="test_checkout_regression",
        description="Regression test for coupon overflow.",
        workflow_id="wf-123",
        target_failure_hash="hash-456",
        steps=[step],
        assertions=[assertion],
    )
    assert tc.test_id.startswith("test-")
    assert len(tc.steps) == 1
    assert len(tc.assertions) == 1

    dumped = tc.model_dump()
    reloaded = SynthesizedTestCase.model_validate(dumped)
    assert reloaded.test_id == tc.test_id
    assert reloaded.name == tc.name


def test_verification_models():
    """Verify BuggyFixedVerificationResult and SingleRunResult."""
    buggy_run = SingleRunResult(
        run_id="run-b1",
        variant="buggy",
        iteration=0,
        passed=False,
        exit_code=1,
        duration_seconds=1.2,
        failed_assertion="response.status_code == 201",
        failure_reason="Observed 500 Internal Server Error",
    )
    fixed_run = SingleRunResult(
        run_id="run-f1",
        variant="fixed",
        iteration=0,
        passed=True,
        exit_code=0,
        duration_seconds=1.1,
    )
    verif = BuggyFixedVerificationResult(
        verification_id="verif-123",
        test_id="test-123",
        outcome=VerificationOutcome.SUCCESS,
        buggy_runs=[buggy_run],
        fixed_runs=[fixed_run],
        is_discriminating=True,
        flakiness_score=0.0,
        execution_summary="Buggy failed on HTTP 201 assertion, Fixed passed cleanly.",
    )
    assert verif.outcome == VerificationOutcome.SUCCESS
    assert verif.is_discriminating is True
    assert verif.flakiness_score == 0.0


def test_synthesis_report_model():
    """Verify SynthesisReport and SynthesisQualityMetrics."""
    tc = SynthesizedTestCase(
        name="test_reg",
        workflow_id="wf-1",
        target_failure_hash="hash-1",
        steps=[],
        assertions=[],
    )
    metrics = SynthesisQualityMetrics(
        invariant_coverage_score=1.0,
        interaction_coverage_ratio=1.0,
        dynamic_rebinding_coverage=1.0,
        discriminating_power=True,
        flakiness_score=0.0,
        overall_quality="HIGH",
        quality_reasons=["Passed buggy/fixed discrimination", "Zero flakiness"],
    )
    report = SynthesisReport(
        workflow_id="wf-1",
        target_failure_hash="hash-1",
        test_case=tc,
        generated_code="def test_sample(): pass",
        quality_metrics=metrics,
        summary_narrative="High quality regression test synthesized.",
    )
    assert report.synthesis_id.startswith("synth-")
    assert report.quality_metrics.overall_quality == "HIGH"

    dumped = report.model_dump()
    reloaded = SynthesisReport.model_validate(dumped)
    assert reloaded.synthesis_id == report.synthesis_id
