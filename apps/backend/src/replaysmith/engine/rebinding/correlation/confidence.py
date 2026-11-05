"""Confidence scoring and ambiguity evaluation for dynamic value dependencies."""

from typing import List, Tuple

from replaysmith.engine.rebinding.models.dependency import DependencyClassification
from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    ValueType,
)

# Common words or strings that should never be correlated as dynamic business values
IGNORED_STATIC_VALUES = {
    "true",
    "false",
    "null",
    "none",
    "undefined",
    "ok",
    "success",
    "error",
    "failed",
    "application/json",
    "text/html",
    "text/plain",
    "get",
    "post",
    "put",
    "delete",
    "patch",
    "head",
    "options",
    "localhost",
    "127.0.0.1",
    "0",
    "{}",
    "[]",
}


def is_ignorable_value(val: str) -> bool:
    """Check if value string is a trivial static literal or boolean flag."""
    clean = val.strip().lower()
    if not clean or len(clean) < 2:
        return True
    if clean in IGNORED_STATIC_VALUES:
        return True
    return False


def score_dependency(
    producer: DynamicValue,
    consumer: DynamicValue,
    candidate_producers_count: int,
) -> Tuple[float, DependencyClassification, bool, List[str]]:
    """
    Evaluate correlation confidence between a single producer and consumer.

    Returns:
        (confidence_score, classification, is_confirmed, evidence_list)
    """
    evidence: List[str] = []
    base_score = 0.50

    # 1. Check for Ambiguity: If multiple earlier producers emitted the exact same value
    if candidate_producers_count > 1:
        evidence.append(
            f"Ambiguity detected: {candidate_producers_count} candidate producers emitted the identical value"
        )
        return (
            0.45,
            DependencyClassification.AMBIGUOUS_CANDIDATE,
            False,
            evidence,
        )

    # 2. Check for Protected Credential / Pseudonymized Secret
    if (
        producer.sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET
        or consumer.sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET
    ):
        evidence.append("Matched pseudonymized secret / credential token")
        return (
            0.95,
            DependencyClassification.PROTECTED_CREDENTIAL,
            True,
            evidence,
        )

    # 3. Check value types and structural characteristics
    v_type = producer.value_type
    matched_val = producer.extracted_value

    if v_type == ValueType.UUID:
        base_score = 1.00
        evidence.append("Exact UUID match between producer and consumer")
    elif v_type == ValueType.TOKEN:
        base_score = 0.98
        evidence.append("High-entropy token match")
    elif v_type == ValueType.SESSION_IDENTIFIER:
        base_score = 0.96
        evidence.append("Session identifier match")
    elif v_type == ValueType.COOKIE:
        base_score = 0.92
        evidence.append("HTTP cookie match")
    elif v_type == ValueType.IDENTIFIER:
        # Prefixed identifier (e.g. ord_12345)
        base_score = 0.95
        evidence.append(f"Prefixed business identifier match ('{matched_val}')")
    elif v_type == ValueType.NUMERIC_IDENTIFIER:
        # Numeric ID (e.g., integer >= 1)
        # Check name correlation for extra confidence
        p_name = (
            producer.structural_metadata.get("leaf_key")
            or producer.original_location.header_name
            or ""
        ).lower()
        c_name = (
            consumer.structural_metadata.get("leaf_key")
            or consumer.original_location.query_param_name
            or consumer.original_location.form_field_name
            or ""
        ).lower()

        if p_name and c_name and (p_name in c_name or c_name in p_name):
            base_score = 0.92
            evidence.append(
                f"Numeric identifier with semantic key name correlation ('{p_name}' <-> '{c_name}')"
            )
        else:
            base_score = 0.85
            evidence.append(f"Unique numeric identifier match ({matched_val})")
    elif v_type == ValueType.TIMESTAMP:
        base_score = 0.70
        evidence.append("Timestamp match across interactions")
    else:
        # Generic scalar
        if len(matched_val) >= 8:
            base_score = 0.80
            evidence.append(f"String scalar match of length {len(matched_val)}")
        else:
            base_score = 0.65
            evidence.append(f"Short scalar match: '{matched_val}'")

    # Temporal proximity boost (if consecutive interactions)
    seq_diff = consumer.sequence_index - producer.sequence_index
    if seq_diff == 1:
        evidence.append("Immediately consecutive interactions (temporal proximity)")
        base_score = min(1.0, base_score + 0.02)

    classification = (
        DependencyClassification.EXACT_MATCH
        if base_score >= 0.95
        else DependencyClassification.HIGH_CONFIDENCE_INFERRED
    )
    is_confirmed = base_score >= 0.75

    return (
        round(base_score, 2),
        classification,
        is_confirmed,
        evidence,
    )
