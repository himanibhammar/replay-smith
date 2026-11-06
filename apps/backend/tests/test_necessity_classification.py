"""Unit tests for evidence aggregation, confidence scoring, and role classification."""

import pytest
from replaysmith.engine.necessity.analysis.confidence import ConfidenceScorer
from replaysmith.engine.necessity.analysis.role_classifier import RoleClassifier
from replaysmith.engine.necessity.evidence.evidence_aggregator import EvidenceAggregator
from replaysmith.engine.necessity.evidence.evidence_collector import EvidenceCollector
from replaysmith.engine.necessity.evidence.evidence_validator import EvidenceValidationStatus, EvidenceValidator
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


def test_evidence_collector_noise_deletion():
    """Verify collector produces strong NOISE evidence when deletion preserves H*."""
    collector = EvidenceCollector()
    experiment = CounterfactualExperiment(
        experiment_id="exp-del-1",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-1",
        result=ExperimentResultSummary(
            experiment_id="exp-del-1",
            experiment_type=ExperimentType.SINGLE_DELETION,
            target_interaction_id="int-1",
            target_failure_reproduced=True,
            validity=ExperimentValidity.VALID,
        ),
    )

    records = collector.collect(experiment)
    assert len(records) == 4
    noise_record = next(r for r in records if r.target_role == InteractionRole.NOISE)
    assert noise_record.polarity == EvidencePolarity.SUPPORTS
    assert noise_record.evidence_type == EvidenceType.DELETION_FAILURE_PRESERVED

    trigger_record = next(r for r in records if r.target_role == InteractionRole.TRIGGER)
    assert trigger_record.polarity == EvidencePolarity.CONTRADICTS


def test_evidence_collector_state_injection():
    """Verify collector produces SETUP evidence when state injection restores H*."""
    collector = EvidenceCollector()
    experiment = CounterfactualExperiment(
        experiment_id="exp-inj-0",
        experiment_type=ExperimentType.STATE_INJECTION,
        target_interaction_id="int-0",
        injected_state={"auth_token": "bearer-xyz"},
        result=ExperimentResultSummary(
            experiment_id="exp-inj-0",
            experiment_type=ExperimentType.STATE_INJECTION,
            target_interaction_id="int-0",
            target_failure_reproduced=True,
            validity=ExperimentValidity.VALID,
        ),
    )

    records = collector.collect(experiment)
    setup_record = next(r for r in records if r.target_role == InteractionRole.SETUP)
    assert setup_record.polarity == EvidencePolarity.SUPPORTS
    assert setup_record.evidence_type == EvidenceType.STATE_INJECTION_RESTORES_FAILURE

    # Contradicts TRIGGER because the request itself was not needed
    trigger_record = next(r for r in records if r.target_role == InteractionRole.TRIGGER)
    assert trigger_record.polarity == EvidencePolarity.CONTRADICTS


def test_evidence_collector_trigger_mutation():
    """Verify collector produces TRIGGER evidence when mutating input prevents defect."""
    collector = EvidenceCollector()
    experiment = CounterfactualExperiment(
        experiment_id="exp-mut-7",
        experiment_type=ExperimentType.TRIGGER_ISOLATION,
        target_interaction_id="int-7",
        mutations=[{"param": "coupon_code", "new_value": "WELCOME10"}],
        result=ExperimentResultSummary(
            experiment_id="exp-mut-7",
            experiment_type=ExperimentType.TRIGGER_ISOLATION,
            target_interaction_id="int-7",
            target_failure_reproduced=False,  # Failure prevented!
            validity=ExperimentValidity.VALID,
        ),
    )

    records = collector.collect(experiment)
    trigger_record = next(r for r in records if r.target_role == InteractionRole.TRIGGER)
    assert trigger_record.polarity == EvidencePolarity.SUPPORTS
    assert trigger_record.evidence_type == EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE


def test_evidence_aggregator_and_conflicts():
    """Verify aggregator aggregates scores and detects conflicting evidence."""
    aggregator = EvidenceAggregator()
    records = [
        EvidenceRecord(
            interaction_id="int-test",
            evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.9,
            description="Preserved",
        ),
        EvidenceRecord(
            interaction_id="int-test",
            evidence_type=EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE,
            target_role=InteractionRole.TRIGGER,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.9,
            description="Mutation prevented failure",
        ),
    ]

    aggregated = aggregator.aggregate(records)
    assert "int-test" in aggregated
    item = aggregated["int-test"]
    assert item.has_conflict is True
    assert len(item.conflict_details) > 0


def test_confidence_scorer_ceilings():
    """Verify confidence ceiling when state injection or mutation proof is missing."""
    scorer = ConfidenceScorer()
    aggregator = EvidenceAggregator()

    # SETUP without state injection evidence (only deletion failure lost)
    records = [
        EvidenceRecord(
            interaction_id="int-0",
            experiment_id="exp-del",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.5,
            description="Necessary",
        ),
    ]
    aggregated = aggregator.aggregate(records)["int-0"]
    score = scorer.calculate_confidence(InteractionRole.SETUP, aggregated)
    # Should be capped at 0.65
    assert score <= 0.65
    assert scorer.score_to_level(score) in (ConfidenceLevel.MEDIUM, ConfidenceLevel.LOW)

    # SETUP with state injection evidence
    records.append(
        EvidenceRecord(
            interaction_id="int-0",
            experiment_id="exp-inj",
            evidence_type=EvidenceType.STATE_INJECTION_RESTORES_FAILURE,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.95,
            description="State injection works",
        )
    )
    aggregated_with_inj = aggregator.aggregate(records)["int-0"]
    score_with_inj = scorer.calculate_confidence(InteractionRole.SETUP, aggregated_with_inj)
    assert score_with_inj >= 0.85
    assert scorer.score_to_level(score_with_inj) == ConfidenceLevel.HIGH


def test_role_classifier_classification():
    """Verify full classification pipeline for SETUP, TRIGGER, NOISE, and SYMPTOM."""
    classifier = RoleClassifier()
    validator = EvidenceValidator()
    aggregator = EvidenceAggregator()

    # 1. SETUP interaction
    setup_records = [
        EvidenceRecord(
            interaction_id="int-0",
            experiment_id="exp-inj-0",
            evidence_type=EvidenceType.STATE_INJECTION_RESTORES_FAILURE,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.95,
            description="State injection restored defect.",
        ),
        EvidenceRecord(
            interaction_id="int-0",
            experiment_id="exp-del-0",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.SETUP,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.5,
            description="Deletion breaks reproduction.",
        ),
    ]
    agg_setup = aggregator.aggregate(setup_records)["int-0"]
    val_setup = validator.validate_interaction_evidence(agg_setup)
    res_setup = classifier.classify(
        interaction_id="int-0",
        interaction_index=0,
        http_method="POST",
        endpoint="/api/login",
        aggregated=agg_setup,
        validation=val_setup,
    )
    assert res_setup.primary_role == InteractionRole.SETUP
    assert res_setup.confidence_level == ConfidenceLevel.HIGH
    assert res_setup.classification_status == ClassificationStatus.CONFIRMED

    # 2. TRIGGER interaction
    trigger_records = [
        EvidenceRecord(
            interaction_id="int-7",
            experiment_id="exp-del-7",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.TRIGGER,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.5,
            description="Deletion breaks failure.",
        ),
        EvidenceRecord(
            interaction_id="int-7",
            experiment_id="exp-mut-7",
            evidence_type=EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE,
            target_role=InteractionRole.TRIGGER,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.95,
            description="Mutating coupon prevented defect.",
        ),
    ]
    agg_trigger = aggregator.aggregate(trigger_records)["int-7"]
    val_trigger = validator.validate_interaction_evidence(agg_trigger)
    res_trigger = classifier.classify(
        interaction_id="int-7",
        interaction_index=7,
        http_method="POST",
        endpoint="/api/cart/apply-coupon",
        aggregated=agg_trigger,
        validation=val_trigger,
    )
    assert res_trigger.primary_role == InteractionRole.TRIGGER
    assert res_trigger.confidence_level == ConfidenceLevel.HIGH
    assert res_trigger.classification_status == ClassificationStatus.CONFIRMED

    # 3. NOISE interaction
    noise_records = [
        EvidenceRecord(
            interaction_id="int-1",
            experiment_id="exp-del-1",
            evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
            target_role=InteractionRole.NOISE,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.9,
            description="Deletion preserved failure.",
        ),
    ]
    agg_noise = aggregator.aggregate(noise_records)["int-1"]
    val_noise = validator.validate_interaction_evidence(agg_noise)
    res_noise = classifier.classify(
        interaction_id="int-1",
        interaction_index=1,
        http_method="GET",
        endpoint="/api/products",
        aggregated=agg_noise,
        validation=val_noise,
    )
    assert res_noise.primary_role == InteractionRole.NOISE
    assert res_noise.confidence_level == ConfidenceLevel.HIGH
    assert res_noise.classification_status == ClassificationStatus.CONFIRMED

    # 4. Pure query observation SYMPTOM (e.g. GET query)
    symptom_records_pure = [
        EvidenceRecord(
            interaction_id="int-8",
            experiment_id="exp-del-8",
            evidence_type=EvidenceType.DELETION_FAILURE_LOST,
            target_role=InteractionRole.SYMPTOM,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.5,
            description="Deletion breaks failure observation.",
        ),
        EvidenceRecord(
            interaction_id="int-8",
            experiment_id="exp-sym-8",
            evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED,
            target_role=InteractionRole.SYMPTOM,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.9,
            description="Pure query surfaces pre-existing failure.",
        ),
    ]
    agg_sym_pure = aggregator.aggregate(symptom_records_pure)["int-8"]
    val_sym_pure = validator.validate_interaction_evidence(agg_sym_pure)
    res_sym_pure = classifier.classify(
        interaction_id="int-8",
        interaction_index=8,
        http_method="GET",
        endpoint="/api/orders/invoice",
        aggregated=agg_sym_pure,
        validation=val_sym_pure,
    )
    assert res_sym_pure.primary_role == InteractionRole.SYMPTOM
    assert res_sym_pure.confidence_level == ConfidenceLevel.HIGH
    assert res_sym_pure.classification_status == ClassificationStatus.CONFIRMED

    # 5. Transactional execution-site ambiguity (e.g. POST checkout)
    symptom_records_tx = [
        EvidenceRecord(
            interaction_id="int-8",
            experiment_id="exp-sym-8",
            evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED,
            target_role=InteractionRole.SYMPTOM,
            polarity=EvidencePolarity.SUPPORTS,
            weight=0.5,
            description="Transactional endpoint executes defect calculation and surfaces 500.",
        ),
    ]
    agg_sym_tx = aggregator.aggregate(symptom_records_tx)["int-8"]
    val_sym_tx = validator.validate_interaction_evidence(agg_sym_tx)
    res_sym_tx = classifier.classify(
        interaction_id="int-8",
        interaction_index=8,
        http_method="POST",
        endpoint="/api/checkout",
        aggregated=agg_sym_tx,
        validation=val_sym_tx,
    )
    assert res_sym_tx.primary_role == InteractionRole.UNCLEAR
    assert InteractionRole.SYMPTOM in res_sym_tx.secondary_roles
    assert res_sym_tx.confidence_level == ConfidenceLevel.LOW
    assert res_sym_tx.classification_status == ClassificationStatus.INCONCLUSIVE
    assert len(res_sym_tx.unresolved_questions) > 0
    assert any("defect execution site" in q for q in res_sym_tx.unresolved_questions)
