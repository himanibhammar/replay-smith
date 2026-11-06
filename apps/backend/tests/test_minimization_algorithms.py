"""Unit tests for ReplayDDEngine, DDMinEngine, and MinimalityVerifier using a controlled oracle."""

from typing import List, Set, Tuple
from unittest.mock import AsyncMock, MagicMock
import pytest

from replaysmith.engine.minimization.algorithm.ddmin_engine import DDMinEngine
from replaysmith.engine.minimization.algorithm.minimality_verifier import MinimalityVerifier
from replaysmith.engine.minimization.algorithm.replaydd_engine import ReplayDDEngine
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.rebinding.models.dependency import ValueDependency
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)
from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference
from replaysmith.engine.replay.models.failure_signature import (
    FailureCategory,
    FailureSignature,
    ResponseFingerprint,
)


def _build_test_workflow(count: int = 8) -> Tuple[WorkflowTemplate, WorkflowValueGraph]:
    interactions = []
    for i in range(count):
        req = TemplatedRequest(
            request_id=f"req-{i}",
            sequence_index=i,
            method="POST" if i in {0, 2, 3, 7} else "GET",
            original_url=f"http://localhost:8001/step/{i}",
            templated_url=f"http://localhost:8001/step/{i}",
            url_scheme="http",
            host="localhost",
            port=8001,
            path=f"/step/{i}",
        )
        inter = TemplatedInteraction(
            interaction_id=f"inter-{i}",
            sequence_index=i,
            request=req,
        )
        interactions.append(inter)

    wf = WorkflowTemplate(
        workflow_id="wf-test-algo",
        schema_version="1.0",
        name="test_algo_workflow",
        interactions=interactions,
    )

    # Dependencies:
    # inter-0 (login) -> inter-2 (cart), inter-1 (noise)
    # inter-2 (cart) -> inter-3 (item), inter-7 (checkout)
    deps = [
        ValueDependency(
            producer_interaction_id="inter-0",
            consumer_interaction_id="inter-2",
            producer_sequence_index=0,
            consumer_sequence_index=2,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-0",
                sequence_index=0,
                path="#/data/token",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_HEADER,
                interaction_id="inter-2",
                sequence_index=2,
                path="Authorization",
                header_name="authorization",
            ),
            matching_method="exact_string",
            confidence_score=1.0,
        ),
        ValueDependency(
            producer_interaction_id="inter-0",
            consumer_interaction_id="inter-1",
            producer_sequence_index=0,
            consumer_sequence_index=1,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-0",
                sequence_index=0,
                path="#/data/token",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_HEADER,
                interaction_id="inter-1",
                sequence_index=1,
                path="Authorization",
                header_name="authorization",
            ),
            matching_method="exact_string",
            confidence_score=1.0,
        ),
        ValueDependency(
            producer_interaction_id="inter-2",
            consumer_interaction_id="inter-3",
            producer_sequence_index=2,
            consumer_sequence_index=3,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-2",
                sequence_index=2,
                path="#/data/cart_id",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_BODY,
                interaction_id="inter-3",
                sequence_index=3,
                path="#/cart_id",
            ),
            matching_method="exact_string",
            confidence_score=1.0,
        ),
        ValueDependency(
            producer_interaction_id="inter-2",
            consumer_interaction_id="inter-7",
            producer_sequence_index=2,
            consumer_sequence_index=7,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-2",
                sequence_index=2,
                path="#/data/cart_id",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_BODY,
                interaction_id="inter-7",
                sequence_index=7,
                path="#/cart_id",
            ),
            matching_method="exact_string",
            confidence_score=1.0,
        ),
    ]
    vg = WorkflowValueGraph(workflow_id="wf-test-algo", dependencies=deps)
    return wf, vg


class ControlledOracle:
    """
    Mock oracle simulating an environment where target failure occurs IF AND ONLY IF
    necessary interactions {'inter-0', 'inter-2', 'inter-3', 'inter-7'} are present.
    If 'inter-0' is missing, it produces 401 Unauthorized slippage.
    If 'inter-7' is missing or 'inter-3' is missing, the defect is not triggered (SUCCESS).
    """

    TARGET_HASH = "target-defect-hash-xyz"
    SLIPPAGE_HASH = "auth-slippage-hash-401"

    def __init__(self) -> None:
        self.call_count = 0

    async def evaluate_candidate(self, candidate: CandidateWorkflow) -> CandidateEvaluation:
        self.call_count += 1
        retained = set(candidate.retained_interaction_ids)

        if "inter-0" not in retained:
            # Slipped to 401
            fp = ResponseFingerprint(
                normalized_status_code=401,
                error_pattern="Unauthorized",
                failing_method="POST",
                failing_path="/step/2",
                failing_step_index=0,
                structural_hash=self.SLIPPAGE_HASH,
            )
            sig = FailureSignature(
                failure_category=FailureCategory.AUTHENTICATION,
                http_status=401,
                failing_interaction_id="inter-2",
                fingerprint=fp,
            )
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=len(retained),
                outcome=EvaluationOutcome.DIFFERENT_FAILURE,
                failure_signature=sig,
                observed_failure_hash=self.SLIPPAGE_HASH,
                matches_target_failure=False,
            )

        if {"inter-0", "inter-2", "inter-3", "inter-7"}.issubset(retained):
            # Target failure reproduced!
            fp = ResponseFingerprint(
                normalized_status_code=500,
                error_pattern="Invoice calculation error",
                failing_method="POST",
                failing_path="/step/7",
                failing_step_index=len(retained) - 1,
                structural_hash=self.TARGET_HASH,
            )
            sig = FailureSignature(
                failure_category=FailureCategory.BUSINESS_INVARIANT,
                http_status=500,
                failing_interaction_id="inter-7",
                fingerprint=fp,
            )
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=len(retained),
                outcome=EvaluationOutcome.TARGET_FAILURE_PRESERVED,
                failure_signature=sig,
                observed_failure_hash=self.TARGET_HASH,
                matches_target_failure=True,
            )

        # Defect not reproduced (all requests succeeded without triggering failure)
        return CandidateEvaluation(
            candidate_id=candidate.candidate_id,
            candidate_hash=candidate.candidate_hash,
            retained_interaction_count=len(retained),
            outcome=EvaluationOutcome.SUCCESS,
            matches_target_failure=False,
        )


@pytest.mark.asyncio
async def test_replaydd_engine_controlled_minimization():
    wf, vg = _build_test_workflow(count=8)
    oracle_impl = ControlledOracle()

    # Wrap oracle into CandidateExecutionOracle interface
    mock_oracle = MagicMock(spec=CandidateExecutionOracle)
    mock_oracle.evaluate_candidate = AsyncMock(side_effect=oracle_impl.evaluate_candidate)

    config = MinimizationConfiguration(
        workflow_id="wf-test-algo",
        authorized_target_origin="http://localhost:8001",
        target_failure_hash=ControlledOracle.TARGET_HASH,
        target_interaction_id="inter-7",
        algorithm="replaydd",
        initial_partitions=2,
        verify_1_minimality=True,
    )

    methods = {f"inter-{i}": "POST" if i in {0, 2, 3, 7} else "GET" for i in range(8)}

    engine = ReplayDDEngine(
        config=config,
        base_workflow=wf,
        oracle=mock_oracle,
        value_graph=vg,
        interaction_methods=methods,
    )

    report = await engine.minimize()

    assert report.original_interaction_count == 8
    assert report.minimized_interaction_count == 4
    assert set(report.minimized_interaction_ids) == {"inter-0", "inter-2", "inter-3", "inter-7"}
    assert report.reduction_ratio == 0.5
    assert report.is_1_minimal is True
    assert report.target_failure_hash == ControlledOracle.TARGET_HASH
    assert report.invalid_candidates_avoided > 0


@pytest.mark.asyncio
async def test_ddmin_engine_controlled_minimization():
    wf, _ = _build_test_workflow(count=8)
    oracle_impl = ControlledOracle()

    mock_oracle = MagicMock(spec=CandidateExecutionOracle)
    mock_oracle.evaluate_candidate = AsyncMock(side_effect=oracle_impl.evaluate_candidate)

    config = MinimizationConfiguration(
        workflow_id="wf-test-algo",
        authorized_target_origin="http://localhost:8001",
        target_failure_hash=ControlledOracle.TARGET_HASH,
        target_interaction_id="inter-7",
        algorithm="ddmin",
        initial_partitions=2,
        verify_1_minimality=True,
    )

    engine = DDMinEngine(
        config=config,
        base_workflow=wf,
        oracle=mock_oracle,
    )

    report = await engine.minimize()

    assert report.original_interaction_count == 8
    assert report.minimized_interaction_count == 4
    assert set(report.minimized_interaction_ids) == {"inter-0", "inter-2", "inter-3", "inter-7"}
    assert report.is_1_minimal is True
    # Standard ddmin has zero invalid candidates avoided statically
    assert report.invalid_candidates_avoided == 0
