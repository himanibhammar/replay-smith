"""Tests for uncertainty, edge cases, and contradictory evidence handling in Necessity Map."""

import pytest
from replaysmith.engine.necessity.analysis.confidence import ConfidenceScorer
from replaysmith.engine.necessity.analysis.necessity_analyzer import NecessityAnalyzer
from replaysmith.engine.necessity.analysis.role_classifier import RoleClassifier
from replaysmith.engine.necessity.evidence.evidence_aggregator import EvidenceAggregator
from replaysmith.engine.necessity.evidence.evidence_collector import EvidenceCollector
from replaysmith.engine.necessity.evidence.evidence_validator import EvidenceValidationStatus, EvidenceValidator
from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.experiments.experiment_planner import ExperimentPlanner
from replaysmith.engine.necessity.models.evidence import (
    EvidencePolarity,
    EvidenceRecord,
    EvidenceType,
)
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentResultSummary,
    ExperimentType,
    ExperimentValidity,
)
from replaysmith.engine.necessity.models.necessity import (
    ClassificationStatus,
    ConfidenceLevel,
    InteractionRole,
)
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)


def _make_dummy_template(workflow_id: str = "wf-dummy", count: int = 3) -> WorkflowTemplate:
    interactions = [
        TemplatedInteraction(
            interaction_id=f"int-{i}",
            sequence_index=i,
            request=TemplatedRequest(
                request_id=f"req-{i}",
                sequence_index=i,
                method="POST" if i in (0, count - 1) else "GET",
                original_url=f"http://test.local/api/{i}",
                templated_url=f"http://test.local/api/{i}",
                url_scheme="http",
                host="test.local",
                path=f"/api/{i}",
            ),
        )
        for i in range(count)
    ]
    return WorkflowTemplate(workflow_id=workflow_id, interactions=interactions)


def test_scenario_1_missing_state_injection():
    """Scenario 1: Missing state-injection evidence caps confidence at <= 0.65 and status PROVISIONAL."""
    scorer = ConfidenceScorer()
    classifier = RoleClassifier(confidence_scorer=scorer)
    validator = EvidenceValidator()
    aggregator = EvidenceAggregator()

    # Interaction is necessary (deletion breaks reproduction), but no state injection was conducted
    records = [
        EvidenceRecord(
            interaction_id="int-cart",
            experiment_id="exp-del",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.50,
            description="Interaction is required on failure path.",
        ),
    ]
    agg = aggregator.aggregate(records)["int-cart"]
    val = validator.validate_interaction_evidence(agg)
    res = classifier.classify(
        interaction_id="int-cart",
        interaction_index=1,
        http_method="POST",
        endpoint="/api/cart/items",
        aggregated=agg,
        validation=val,
    )

    assert res.primary_role == InteractionRole.SETUP
    assert res.confidence_score <= 0.65
    assert res.confidence_level == ConfidenceLevel.MEDIUM
    assert res.classification_status == ClassificationStatus.PROVISIONAL
    assert any("Direct state injection has not yet been verified" in q for q in res.unresolved_questions)


def test_scenario_2_invalid_alternative_coupon():
    """Scenario 2: An alternative coupon returning HTTP 400 does NOT establish trigger isolation."""
    collector = EvidenceCollector()
    aggregator = EvidenceAggregator()
    validator = EvidenceValidator()
    classifier = RoleClassifier()

    # Mutation test where the mutated request failed with client error 400 Bad Request
    exp = CounterfactualExperiment(
        experiment_id="exp-mut-inv",
        experiment_type=ExperimentType.TRIGGER_ISOLATION,
        target_interaction_id="int-coupon",
        mutations=[{"param": "code", "new_value": "INVALID_CODE"}],
        result=ExperimentResultSummary(
            experiment_id="exp-mut-inv",
            experiment_type=ExperimentType.TRIGGER_ISOLATION,
            target_interaction_id="int-coupon",
            target_failure_reproduced=False,  # Failure was not H*, but coupon was rejected!
            status_code_observed=400,
            validity=ExperimentValidity.VALID,
        ),
    )

    records = collector.collect(exp)
    # Collector should not produce INPUT_MUTATION_PREVENTS_FAILURE
    assert not any(r.evidence_type == EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE for r in records)
    assert any(
        r.target_role == InteractionRole.TRIGGER and r.polarity == EvidencePolarity.CONTRADICTS
        for r in records
    )

    # Combined with deletion evidence
    del_record = EvidenceRecord(
        interaction_id="int-coupon",
        experiment_id="exp-del-coupon",
        evidence_type=EvidenceType.DELETION_FAILURE_LOST,
        target_role=InteractionRole.TRIGGER,
        polarity=EvidencePolarity.SUPPORTS,
        weight=0.50,
        description="Deletion breaks failure.",
    )
    all_records = records + [del_record]
    agg = aggregator.aggregate(all_records)["int-coupon"]
    val = validator.validate_interaction_evidence(agg)
    res = classifier.classify(
        interaction_id="int-coupon",
        interaction_index=2,
        http_method="POST",
        endpoint="/api/coupons/apply",
        aggregated=agg,
        validation=val,
    )

    # Invalid alternative does not isolate trigger; status is inconclusive or unclear
    assert res.classification_status != ClassificationStatus.CONFIRMED


def test_scenario_3_contradictory_deletion_and_substitution():
    """Scenario 3: Contradictory deletion and substitution results return UNCLEAR / INCONCLUSIVE."""
    aggregator = EvidenceAggregator()
    validator = EvidenceValidator()
    classifier = RoleClassifier()

    # Deletion says NOISE (reproduced H*), but another test or substitution contradicts
    records = [
        EvidenceRecord(
            interaction_id="int-ambig",
            experiment_id="exp-del",
            evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.90,
            description="Deletion preserved H*.",
        ),
        EvidenceRecord(
            interaction_id="int-ambig",
            experiment_id="exp-sub",
            evidence_type=EvidenceType.SUBSTITUTION_FAILURE_LOST,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.CONTRADICTS,
            weight=0.85,
            description="Substitution lost failure H*.",
        ),
    ]

    agg = aggregator.aggregate(records)["int-ambig"]
    assert agg.has_conflict is True
    val = validator.validate_interaction_evidence(agg)
    assert val.status == EvidenceValidationStatus.CONTRADICTORY

    res = classifier.classify(
        interaction_id="int-ambig",
        interaction_index=1,
        http_method="GET",
        endpoint="/api/items",
        aggregated=agg,
        validation=val,
    )

    assert res.primary_role == InteractionRole.UNCLEAR
    assert res.confidence_score <= 0.15
    assert res.confidence_level == ConfidenceLevel.VERY_LOW
    assert res.classification_status == ClassificationStatus.INCONCLUSIVE
    assert len(res.contradicting_evidence) > 0


def test_scenario_4_nondeterministic_target_failures():
    """Scenario 4: Nondeterministic target failure reproduction returns BASELINE_FAILED and UNCLEAR."""
    validator = EvidenceValidator()

    # Baseline experiment where failure was not deterministically reproduced
    exp_unstable = CounterfactualExperiment(
        experiment_id="exp-base",
        experiment_type=ExperimentType.BASELINE_REPRODUCTION,
        target_interaction_id="baseline",
        result=ExperimentResultSummary(
            experiment_id="exp-base",
            experiment_type=ExperimentType.BASELINE_REPRODUCTION,
            target_interaction_id="baseline",
            target_failure_reproduced=False,  # Unstable or nondeterministic
            validity=ExperimentValidity.VALID,
        ),
    )

    val = validator.validate_baseline(exp_unstable)
    assert val.is_valid is False
    assert val.status == EvidenceValidationStatus.BASELINE_FAILED
    assert any("Baseline unmodified replay failed" in issue for issue in val.issues)


def test_scenario_5_infrastructure_failure_during_counterfactual():
    """Scenario 5: Infrastructure or transport failure during counterfactual produces no false confidence."""
    collector = EvidenceCollector()
    aggregator = EvidenceAggregator()
    validator = EvidenceValidator()
    classifier = RoleClassifier()

    exp_error = CounterfactualExperiment(
        experiment_id="exp-err",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-broken",
        result=ExperimentResultSummary(
            experiment_id="exp-err",
            experiment_type=ExperimentType.SINGLE_DELETION,
            target_interaction_id="int-broken",
            target_failure_reproduced=False,
            validity=ExperimentValidity.EXECUTION_ERROR,  # Network crash or 503
            description="Connection error to target",
        ),
    )

    # Invalid experiment must be skipped by collector
    records = collector.collect(exp_error)
    assert len(records) == 0

    agg = aggregator._aggregate_single_interaction("int-broken", records)
    val = validator.validate_interaction_evidence(agg)
    assert val.status == EvidenceValidationStatus.INSUFFICIENT

    res = classifier.classify(
        interaction_id="int-broken",
        interaction_index=0,
        http_method="POST",
        endpoint="/api/data",
        aggregated=agg,
        validation=val,
    )

    assert res.primary_role == InteractionRole.UNCLEAR
    assert res.classification_status == ClassificationStatus.INCONCLUSIVE


@pytest.mark.asyncio
async def test_scenario_6_unverified_baseline_reproduction():
    """Scenario 6: When baseline reproduction fails, analyzer returns UNCLEAR for all interactions."""
    # Create mock executor returning failure reproduction = False
    class FailingBaselineExecutor(CounterfactualExecutor):
        async def execute_experiment(self, experiment, *args, **kwargs):
            return ExperimentResultSummary(
                experiment_id=experiment.experiment_id,
                experiment_type=experiment.experiment_type,
                target_interaction_id=experiment.target_interaction_id,
                target_failure_reproduced=False,
                validity=ExperimentValidity.VALID,
                description="Failed baseline",
            )

    analyzer = NecessityAnalyzer(executor=FailingBaselineExecutor())
    template = _make_dummy_template("wf-baseline-fail", count=3)

    report = await analyzer.analyze(
        base_template=template,
        target_failure_hash="target-hash-123",
        config=NecessityAnalysisConfiguration(enable_deletion=True),
    )

    # Entire workflow should be classified as UNCLEAR due to unverified baseline
    for classification in report.classifications:
        assert classification.primary_role == InteractionRole.UNCLEAR
        assert classification.classification_status == ClassificationStatus.INCONCLUSIVE
        assert classification.confidence_level == ConfidenceLevel.VERY_LOW
        assert any("baseline" in q.lower() for q in classification.unresolved_questions)


def test_scenario_7_incomplete_experiment_budget():
    """Scenario 7: When budget is limited to deletion sweep, confidence cannot reach CONFIRMED."""
    aggregator = EvidenceAggregator()
    validator = EvidenceValidator()
    classifier = RoleClassifier()

    # Deletion shows interaction is required, but no subsequent discriminator was run
    records = [
        EvidenceRecord(
            interaction_id="int-budget",
            experiment_id="exp-del",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.50,
            description="Necessary on failure path",
        ),
    ]

    agg = aggregator.aggregate(records)["int-budget"]
    val = validator.validate_interaction_evidence(agg)
    res = classifier.classify(
        interaction_id="int-budget",
        interaction_index=0,
        http_method="POST",
        endpoint="/api/items",
        aggregated=agg,
        validation=val,
    )

    # Must NOT be CONFIRMED without discriminator experiments
    assert res.classification_status != ClassificationStatus.CONFIRMED
    assert res.confidence_level != ConfidenceLevel.HIGH


def test_scenario_8_conflicting_evidence_single_interaction():
    """Scenario 8: Conflicting evidence for a single interaction yields conflict penalty and UNCLEAR."""
    aggregator = EvidenceAggregator()
    validator = EvidenceValidator()
    classifier = RoleClassifier()

    records = [
        EvidenceRecord(
            interaction_id="int-conflict",
            experiment_id="exp-1",
            evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.90,
            description="Run 1: NOISE",
        ),
        EvidenceRecord(
            interaction_id="int-conflict",
            experiment_id="exp-2",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.CONTRADICTS,
            weight=0.95,
            description="Run 2: NOT NOISE",
        ),
    ]

    agg = aggregator.aggregate(records)["int-conflict"]
    assert agg.has_conflict is True
    val = validator.validate_interaction_evidence(agg)
    assert val.status == EvidenceValidationStatus.CONTRADICTORY

    res = classifier.classify(
        interaction_id="int-conflict",
        interaction_index=1,
        http_method="GET",
        endpoint="/api/conflict",
        aggregated=agg,
        validation=val,
    )

    assert res.primary_role == InteractionRole.UNCLEAR
    assert res.classification_status == ClassificationStatus.INCONCLUSIVE
    assert res.confidence_score <= 0.15
