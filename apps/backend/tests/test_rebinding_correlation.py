"""Unit and property tests for producer-consumer correlation and ambiguity handling."""

import pytest

from replaysmith.engine.rebinding.correlation.correlation_engine import CorrelationEngine
from replaysmith.engine.rebinding.models.dependency import DependencyClassification
from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    SourceDirection,
    ValueType,
)
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


def _make_prod(val: str, inter_id: str, seq: int, v_type=ValueType.IDENTIFIER, sens=SensitivityClassification.ORDINARY) -> DynamicValue:
    return DynamicValue(
        value_type=v_type,
        sensitivity=sens,
        original_location=ValueReference(
            location_type=ReferenceLocationType.JSON_POINTER,
            interaction_id=inter_id,
            sequence_index=seq,
            path="#/order_id",
        ),
        interaction_id=inter_id,
        sequence_index=seq,
        source_direction=SourceDirection.RESPONSE,
        extraction_method="json_pointer",
        extracted_value=val,
        structural_metadata={"leaf_key": "order_id"},
    )


def _make_cons(val: str, inter_id: str, seq: int, v_type=ValueType.IDENTIFIER, sens=SensitivityClassification.ORDINARY) -> DynamicValue:
    return DynamicValue(
        value_type=v_type,
        sensitivity=sens,
        original_location=ValueReference(
            location_type=ReferenceLocationType.URL_PATH_SEGMENT,
            interaction_id=inter_id,
            sequence_index=seq,
            path="/path/2",
            segment_index=2,
        ),
        interaction_id=inter_id,
        sequence_index=seq,
        source_direction=SourceDirection.REQUEST,
        extraction_method="url_path_segment",
        extracted_value=val,
        structural_metadata={"segment_index": 2},
    )


def test_temporal_ordering_constraint():
    # Producer at sequence 2, Consumer at sequence 1 -> MUST NOT correlate
    prod = _make_prod("ord_12345", "inter_prod", 2)
    cons = _make_cons("ord_12345", "inter_cons", 1)

    deps, unresolved = CorrelationEngine.correlate([prod], [cons])
    assert len(deps) == 0
    assert len(unresolved) == 1
    assert unresolved[0].extracted_value == "ord_12345"


def test_single_unique_producer_high_confidence():
    # Producer at sequence 0, Consumer at sequence 1 -> high confidence exact match
    prod = _make_prod("ord_998877", "inter_0", 0, v_type=ValueType.IDENTIFIER)
    cons = _make_cons("ord_998877", "inter_1", 1, v_type=ValueType.IDENTIFIER)

    deps, unresolved = CorrelationEngine.correlate([prod], [cons])
    assert len(deps) == 1
    assert len(unresolved) == 0

    dep = deps[0]
    assert dep.producer_interaction_id == "inter_0"
    assert dep.consumer_interaction_id == "inter_1"
    assert dep.confidence_score >= 0.95
    assert dep.classification == DependencyClassification.EXACT_MATCH
    assert dep.is_confirmed is True
    assert "{{value.inter_0.response.body#/order_id}}" in dep.placeholder


def test_multiple_producers_ambiguity_handling():
    # Two earlier producers (seq 0 and seq 1) produce the identical value "session_token_xyz"
    # Consumer at sequence 2 consumes "session_token_xyz"
    prod0 = _make_prod("tok_common_xyz", "inter_0", 0, v_type=ValueType.TOKEN)
    prod1 = _make_prod("tok_common_xyz", "inter_1", 1, v_type=ValueType.TOKEN)
    cons = _make_cons("tok_common_xyz", "inter_2", 2, v_type=ValueType.TOKEN)

    deps, unresolved = CorrelationEngine.correlate([prod0, prod1], [cons])
    # Both candidates must be recorded
    assert len(deps) == 2
    assert len(unresolved) == 0

    for dep in deps:
        assert dep.classification == DependencyClassification.AMBIGUOUS_CANDIDATE
        assert dep.confidence_score < 0.60
        assert dep.is_confirmed is False
        assert any("Ambiguity detected" in ev for ev in dep.evidence)


def test_protected_credential_correlation():
    # Pseudonymized secret produced and consumed
    prod = _make_prod(
        "PSEUDO_SECRET_AUTH_999",
        "inter_auth",
        0,
        v_type=ValueType.TOKEN,
        sens=SensitivityClassification.PSEUDONYMIZED_SECRET,
    )
    cons = _make_cons(
        "PSEUDO_SECRET_AUTH_999",
        "inter_cart",
        1,
        v_type=ValueType.TOKEN,
        sens=SensitivityClassification.PSEUDONYMIZED_SECRET,
    )

    deps, unresolved = CorrelationEngine.correlate([prod], [cons])
    assert len(deps) == 1
    dep = deps[0]
    assert dep.classification == DependencyClassification.PROTECTED_CREDENTIAL
    assert dep.confidence_score >= 0.95
    assert dep.is_confirmed is True
    assert "{{secret." in dep.placeholder
    assert dep.matched_value_preview == "[PROTECTED_SECRET]"


def test_unresolved_consumed_values_tracked():
    # Token consumed without any prior producer
    cons = _make_cons("tok_external_client_000", "inter_1", 1, v_type=ValueType.TOKEN)
    deps, unresolved = CorrelationEngine.correlate([], [cons])
    assert len(deps) == 0
    assert len(unresolved) == 1
    assert unresolved[0].extracted_value == "tok_external_client_000"
