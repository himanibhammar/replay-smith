"""Unit tests for ReplayDD components: validator, grouper, ranker, slippage, budget, cache."""

import pytest
from replaysmith.engine.ingestion.models.request import HeaderItem
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper
from replaysmith.engine.minimization.execution.budget_manager import BudgetManager
from replaysmith.engine.minimization.execution.evaluation_cache import EvaluationCache
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.minimization.oracle.slippage_detector import (
    InvalidCandidateMemory,
    SlippageDetector,
)
from replaysmith.engine.minimization.ranking.candidate_ranker import CandidateRanker
from replaysmith.engine.minimization.validation.candidate_validator import CandidateValidator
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



def _create_sample_value_graph() -> WorkflowValueGraph:
    """
    Dependency flow:
    inter-0 (login) -> inter-1 (GET items)
                    -> inter-2 (create cart)
    inter-2 (cart)  -> inter-3 (add item)
                    -> inter-4 (checkout)
    """
    deps = [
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
            consumer_interaction_id="inter-4",
            producer_sequence_index=2,
            consumer_sequence_index=4,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-2",
                sequence_index=2,
                path="#/data/cart_id",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_BODY,
                interaction_id="inter-4",
                sequence_index=4,
                path="#/cart_id",
            ),
            matching_method="exact_string",
            confidence_score=1.0,
        ),
    ]
    return WorkflowValueGraph(workflow_id="wf-test-01", dependencies=deps)


def test_dependency_grouper_closures():
    vg = _create_sample_value_graph()
    grouper = DependencyGrouper(vg)

    # Producers
    assert grouper.get_producers("inter-1") == {"inter-0"}
    assert grouper.get_producers("inter-3") == {"inter-2"}

    # Consumers
    assert grouper.get_consumers("inter-0") == {"inter-1", "inter-2"}
    assert grouper.get_consumers("inter-2") == {"inter-3", "inter-4"}
    assert grouper.get_consumers("inter-1") == set()  # Leaf node!

    # Transitive consumers of inter-0
    trans_consumers = grouper.get_transitive_consumers("inter-0")
    assert trans_consumers == {"inter-1", "inter-2", "inter-3", "inter-4"}

    # Removal closure: removing inter-2 must also remove inter-3 and inter-4
    closed_removals = grouper.close_removal_set({"inter-2"})
    assert closed_removals == {"inter-2", "inter-3", "inter-4"}

    # Validation of retained set closure
    is_valid, violations = grouper.validate_dependency_closure({"inter-3"})
    assert is_valid is False
    assert len(violations) > 0  # Missing inter-2 producer

    is_valid_closed, _ = grouper.validate_dependency_closure({"inter-0", "inter-2", "inter-3"})
    assert is_valid_closed is True


def test_candidate_validator():
    base_template = _create_sample_template()
    builder = CandidateBuilder(base_template)
    vg = _create_sample_value_graph()
    grouper = DependencyGrouper(vg)

    config = MinimizationConfiguration(
        workflow_id="wf-test-01",
        authorized_target_origin="http://localhost:8001",
        target_failure_hash="target-hash-123",
        target_interaction_id="inter-4",
    )
    validator = CandidateValidator(config, grouper)

    # 1. Empty candidate
    cand_empty = builder.build_candidate([])
    valid, reason = validator.validate_candidate(cand_empty)
    assert valid is False
    assert "empty" in reason.lower()

    # 2. Missing target interaction
    cand_missing_target = builder.build_candidate(["inter-0", "inter-2"])
    valid, reason = validator.validate_candidate(cand_missing_target)
    assert valid is False
    assert "missing" in reason.lower()

    # 3. Missing producer dependency (has target inter-4, but missing cart inter-2)
    cand_missing_producer = builder.build_candidate(["inter-0", "inter-4"])
    valid, reason = validator.validate_candidate(cand_missing_producer)
    assert valid is False
    assert "broken" in reason.lower() or "missing" in reason.lower()

    # 4. Valid candidate (inter-0, inter-2, inter-4)
    cand_valid = builder.build_candidate(["inter-0", "inter-2", "inter-4"])
    valid, reason = validator.validate_candidate(cand_valid)
    assert valid is True
    assert reason is None


def test_candidate_ranker_prioritizes_noise():
    vg = _create_sample_value_graph()
    grouper = DependencyGrouper(vg)
    all_ids = ["inter-0", "inter-1", "inter-2", "inter-3", "inter-4"]
    methods = {
        "inter-0": "POST",
        "inter-1": "GET",  # Leaf GET request -> pure noise!
        "inter-2": "POST",
        "inter-3": "POST",
        "inter-4": "POST",
    }

    ranker = CandidateRanker(
        all_interaction_ids=all_ids,
        dependency_grouper=grouper,
        target_interaction_id="inter-4",
        interaction_methods=methods,
    )

    builder = CandidateBuilder(_create_sample_template())
    # Cand A removes inter-1 (the leaf GET request)
    cand_a = builder.build_candidate(["inter-0", "inter-2", "inter-3", "inter-4"])
    # Cand B removes inter-0 (the root login producer)
    cand_b = builder.build_candidate(["inter-1", "inter-2", "inter-3", "inter-4"])

    ranked = ranker.rank_candidates([cand_b, cand_a])
    # Cand A must be ranked first because it removes high-probability noise
    assert ranked[0].candidate_id == cand_a.candidate_id


def test_slippage_detector_and_invalid_memory():
    detector = SlippageDetector(
        target_failure_hash="target-hash-123",
        target_interaction_id="inter-4",
    )

    # 1. Matching target failure
    is_slip, _ = detector.check_slippage(None, "target-hash-123")
    assert is_slip is False

    # 2. Slipped failure hash (e.g. 401 Unauthorized hash)
    fp_diff = ResponseFingerprint(
        normalized_status_code=401,
        error_pattern="Unauthorized",
        failing_method="POST",
        failing_path="/api/step/2",
        failing_step_index=1,
        structural_hash="different-hash-401",
    )
    sig_diff = FailureSignature(
        failure_category=FailureCategory.AUTHENTICATION,
        http_status=401,
        failing_interaction_id="inter-2",
        fingerprint=fp_diff,
    )
    is_slip, reason = detector.check_slippage(sig_diff, "different-hash-401")
    assert is_slip is True
    assert "different-ha" in reason

    # 3. Invalid candidate memory
    memory = InvalidCandidateMemory()
    memory.record_doomed_removal({"inter-0"}, "Auth failure")
    is_doomed, doomed_reason = memory.is_known_doomed({"inter-0"})
    assert is_doomed is True
    assert "Auth failure" in doomed_reason

    not_doomed, _ = memory.is_known_doomed({"inter-1"})
    assert not_doomed is False


def test_budget_manager_and_evaluation_cache():
    budget = BudgetManager(max_evaluations=2, max_duration_seconds=10.0)
    assert budget.has_budget() is True

    budget.record_evaluation()
    assert budget.remaining_evaluations == 1
    assert budget.has_budget() is True

    budget.record_evaluation()
    assert budget.remaining_evaluations == 0
    assert budget.has_budget() is False
    is_exh, reason = budget.check_exhaustion()
    assert is_exh is True
    assert "maximum limit" in reason

    cache = EvaluationCache(enabled=True)
    eval_item = CandidateEvaluation(
        candidate_id="cand-1",
        candidate_hash="hash-1",
        retained_interaction_count=3,
        outcome=EvaluationOutcome.TARGET_FAILURE_PRESERVED,
        matches_target_failure=True,
    )
    cache.put("hash-1", eval_item)
    assert cache.size == 1

    hit = cache.get("hash-1")
    assert hit is not None
    assert hit.cached is True
    assert cache.hits == 1

    miss = cache.get("hash-2")
    assert miss is None
    assert cache.misses == 1

    # Context-scoped cache keys
    scoped_cache_a = EvaluationCache(enabled=True, context_key="env-target-a")
    scoped_cache_b = EvaluationCache(enabled=True, context_key="env-target-b")
    scoped_cache_a.put("same-hash", eval_item)
    assert scoped_cache_a.get("same-hash") is not None
    assert scoped_cache_b.get("same-hash") is None


def test_dependency_grouper_ignores_unconfirmed_dependencies():
    """Verify that unconfirmed candidate dependencies are not treated as mandatory blockers."""
    deps = [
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
            ),
            matching_method="exact",
            confidence_score=0.99,
            is_confirmed=True,
        ),
        ValueDependency(
            producer_interaction_id="inter-1",
            consumer_interaction_id="inter-2",
            producer_sequence_index=1,
            consumer_sequence_index=2,
            producer_reference=ValueReference(
                location_type=ReferenceLocationType.RESPONSE_BODY,
                interaction_id="inter-1",
                sequence_index=1,
                path="#/data/code",
            ),
            consumer_reference=ValueReference(
                location_type=ReferenceLocationType.REQUEST_BODY,
                interaction_id="inter-2",
                sequence_index=2,
                path="#/code",
            ),
            matching_method="inferred",
            confidence_score=0.5,
            is_confirmed=False,
        ),
    ]
    graph = WorkflowValueGraph(workflow_id="wf-unconfirmed-test", dependencies=deps)
    grouper = DependencyGrouper(graph)

    # inter-0 is a confirmed producer of inter-1
    assert "inter-0" in grouper.get_producers("inter-1")

    # inter-1 is NOT a confirmed producer of inter-2 (is_confirmed=False)
    assert "inter-1" not in grouper.get_producers("inter-2")
