"""Unit tests for Necessity Map data models."""

import pytest
from replaysmith.engine.necessity.models import (
    ClassificationStatus,
    ConfidenceLevel,
    CounterfactualExperiment,
    EvidencePolarity,
    EvidenceRecord,
    EvidenceType,
    ExperimentResultSummary,
    ExperimentType,
    ExperimentValidity,
    InteractionRole,
    NecessityAnalysisConfiguration,
    NecessityClassification,
    NecessityMapReport,
)


def test_necessity_classification_model():
    """Verify NecessityClassification validation and defaults."""
    classification = NecessityClassification(
        interaction_id="int-1",
        interaction_index=0,
        http_method="POST",
        endpoint="/api/login",
        primary_role=InteractionRole.SETUP,
        secondary_roles=[],
        confidence_score=0.95,
        confidence_level=ConfidenceLevel.HIGH,
        classification_status=ClassificationStatus.CONFIRMED,
        supporting_evidence=["State injection restores failure."],
        contradicting_evidence=[],
        experiment_ids=["exp-1", "exp-2"],
        explanation="Login establishes auth token which is injected.",
    )

    assert classification.interaction_id == "int-1"
    assert classification.primary_role == InteractionRole.SETUP
    assert classification.confidence_level == ConfidenceLevel.HIGH
    assert classification.classification_status == ClassificationStatus.CONFIRMED
    assert len(classification.supporting_evidence) == 1
    assert classification.confidence_score == 0.95


def test_counterfactual_experiment_model():
    """Verify CounterfactualExperiment model creation and result summary."""
    result = ExperimentResultSummary(
        experiment_id="exp-101",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-7",
        target_interaction_index=7,
        target_failure_reproduced=False,
        observed_failure_fingerprint=None,
        status_code_observed=200,
        validity=ExperimentValidity.VALID,
        description="Deletion of coupon application prevented defect.",
    )

    experiment = CounterfactualExperiment(
        experiment_id="exp-101",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-7",
        target_interaction_index=7,
        description="Test coupon removal",
        retained_interaction_ids=["int-0", "int-3", "int-4", "int-8"],
        result=result,
    )

    assert experiment.experiment_id == "exp-101"
    assert experiment.experiment_type == ExperimentType.SINGLE_DELETION
    assert experiment.result is not None
    assert experiment.result.target_failure_reproduced is False
    assert experiment.result.validity == ExperimentValidity.VALID


def test_evidence_record_model():
    """Verify EvidenceRecord validation and weighting."""
    record = EvidenceRecord(
        interaction_id="int-7",
        experiment_id="exp-101",
        evidence_type=EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE,
        target_role=InteractionRole.TRIGGER,
        polarity=EvidencePolarity.SUPPORTS,
        weight=0.9,
        description="Coupon mutation from FLAT200 to WELCOME10 prevented the 500 error.",
        observed_details={"mutated_code": "WELCOME10", "status_code": 200},
    )

    assert record.interaction_id == "int-7"
    assert record.target_role == InteractionRole.TRIGGER
    assert record.polarity == EvidencePolarity.SUPPORTS
    assert record.weight == 0.9
    assert record.evidence_id.startswith("ev-")


def test_necessity_map_report_model():
    """Verify NecessityMapReport creation with classifications and summary counts."""
    report = NecessityMapReport(
        workflow_id="wf-demo-123",
        target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        total_interactions=2,
        total_experiments=4,
        classifications=[
            NecessityClassification(
                interaction_id="int-0",
                primary_role=InteractionRole.SETUP,
                confidence_score=0.9,
                confidence_level=ConfidenceLevel.HIGH,
            ),
            NecessityClassification(
                interaction_id="int-7",
                primary_role=InteractionRole.TRIGGER,
                confidence_score=0.85,
                confidence_level=ConfidenceLevel.HIGH,
            ),
        ],
        role_distribution={"SETUP": 1, "TRIGGER": 1},
        execution_time_seconds=12.5,
        summary_narrative="Target defect triggered by coupon calculation.",
    )

    assert report.analysis_id.startswith("nec-")
    assert report.total_interactions == 2
    assert report.role_distribution["TRIGGER"] == 1
    assert len(report.classifications) == 2
    assert report.configuration.enable_deletion is True

