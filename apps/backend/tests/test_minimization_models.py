"""Unit tests for ReplayDD minimization domain models and candidate builder."""

import pytest
from replaysmith.engine.ingestion.models.request import (
    CookieItem,
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
)
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.minimization.construction.candidate_builder import (
    CandidateBuilder,
    compute_candidate_hash,
)
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.minimization.models.report import MinimizationReport
from replaysmith.engine.minimization.models.step import MinimizationStep
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)


def _create_sample_template() -> WorkflowTemplate:
    interactions = []
    for i in range(5):
        req = TemplatedRequest(
            request_id=f"req-{i}",
            sequence_index=i,
            method="POST" if i % 2 == 0 else "GET",
            original_url=f"http://localhost:8001/api/step/{i}",
            templated_url=f"http://localhost:8001/api/step/{i}",
            url_scheme="http",
            host="localhost",
            port=8001,
            path=f"/api/step/{i}",
            headers=[HeaderItem(name="content-type", value="application/json")],
            placeholders_used=[f"{{{{step_{i}.token}}}}"] if i > 0 else [],
        )
        resp = NormalizedResponse(
            response_id=f"resp-{i}",
            interaction_id=f"inter-{i}",
            sequence_index=i,
            status_code=200,
            status_text="OK",
            headers=[HeaderItem(name="content-type", value="application/json")],
        )
        inter = TemplatedInteraction(
            interaction_id=f"inter-{i}",
            sequence_index=i,
            request=req,
            baseline_response=resp,
            placeholders_used=req.placeholders_used,
        )
        interactions.append(inter)

    return WorkflowTemplate(
        workflow_id="wf-test-01",
        schema_version="1.0",
        name="test_workflow",
        interactions=interactions,
        total_placeholders=4,
        placeholder_mappings={
            f"{{{{step_{i}.token}}}}": f"inter-{i-1}#/data/token" for i in range(1, 5)
        },
    )


def test_minimization_configuration_defaults():
    config = MinimizationConfiguration(
        workflow_id="wf-100",
        authorized_target_origin="http://localhost:8001",
        target_failure_hash="abc123hash",
    )
    assert config.algorithm == "replaydd"
    assert config.initial_partitions == 2
    assert config.min_partition_size == 1
    assert config.max_evaluations == 100
    assert config.candidate_timeout_seconds == 30.0
    assert config.dependency_grouping_enabled is True
    assert config.verify_1_minimality is True
    assert config.cache_evaluations is True
    assert config.state_reset_strategy == "database_clean_slate"


def test_candidate_hash_determinism():
    ids1 = ["inter-0", "inter-2", "inter-4"]
    ids2 = ["inter-0", "inter-2", "inter-4"]
    ids3 = ["inter-0", "inter-3", "inter-4"]

    assert compute_candidate_hash(ids1) == compute_candidate_hash(ids2)
    assert compute_candidate_hash(ids1) != compute_candidate_hash(ids3)


def test_candidate_builder_order_and_provenance():
    base_template = _create_sample_template()
    builder = CandidateBuilder(base_template)

    assert builder.all_interaction_ids == [f"inter-{i}" for i in range(5)]

    # Request subset in scrambled order
    candidate = builder.build_candidate(
        retained_interaction_ids=["inter-3", "inter-1"],
        parent_candidate_id="root",
        generation=1,
    )

    # Must preserve relative original sequence order: inter-1 then inter-3
    assert candidate.retained_interaction_ids == ["inter-1", "inter-3"]
    assert candidate.removed_interaction_ids == ["inter-0", "inter-2", "inter-4"]
    assert candidate.candidate_hash == compute_candidate_hash(["inter-1", "inter-3"])

    # Template must reflect retained interactions with re-indexed sequence indices
    assert candidate.templated_workflow is not None
    assert len(candidate.templated_workflow.interactions) == 2
    assert candidate.templated_workflow.interactions[0].interaction_id == "inter-1"
    assert candidate.templated_workflow.interactions[0].sequence_index == 0
    assert candidate.templated_workflow.interactions[1].interaction_id == "inter-3"
    assert candidate.templated_workflow.interactions[1].sequence_index == 1

    # Placeholders must be filtered to retained interactions
    assert "{{step_1.token}}" in candidate.templated_workflow.placeholder_mappings
    assert "{{step_3.token}}" in candidate.templated_workflow.placeholder_mappings
    assert "{{step_2.token}}" not in candidate.templated_workflow.placeholder_mappings


def test_minimization_step_and_report_schema():
    step = MinimizationStep(
        step_number=1,
        phase="partition_reduction",
        partitions=2,
        candidate_id="cand-1",
        candidate_hash="hash1",
        retained_count=3,
        outcome=EvaluationOutcome.TARGET_FAILURE_PRESERVED,
        accepted=True,
        elapsed_time_seconds=2.5,
        notes="Accepted partition 1",
    )
    assert step.accepted is True
    assert step.outcome == EvaluationOutcome.TARGET_FAILURE_PRESERVED

    report = MinimizationReport(
        schema_version="1.0",
        minimization_id="min-01",
        workflow_id="wf-test-01",
        algorithm="replaydd",
        target_failure_hash="target-hash-123",
        original_interaction_count=9,
        original_interaction_ids=[f"inter-{i}" for i in range(9)],
        minimized_interaction_count=5,
        minimized_interaction_ids=["inter-0", "inter-2", "inter-3", "inter-7", "inter-8"],
        reduction_ratio=0.4444,
        is_1_minimal=True,
        total_evaluations=12,
        cached_evaluations=2,
        invalid_candidates_avoided=5,
        target_failures_observed=3,
        different_failures_observed=4,
        successes_observed=5,
        total_duration_seconds=18.4,
        steps=[step],
        evaluations=[],
    )
    assert report.reduction_ratio == 0.4444
    assert report.is_1_minimal is True
    assert report.invalid_candidates_avoided == 5

