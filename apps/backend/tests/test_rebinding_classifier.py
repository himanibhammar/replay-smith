"""Unit and property tests for dynamic value classification."""

import pytest

from replaysmith.engine.rebinding.classification.value_classifier import (
    HEX_TOKEN_PATTERN,
    JWT_PATTERN,
    PREFIXED_ID_PATTERN,
    UUID_PATTERN,
    ValueClassifier,
    calculate_shannon_entropy,
    is_iso_timestamp,
)
from replaysmith.engine.rebinding.models.dynamic_value import (
    DynamicValue,
    SensitivityClassification,
    SourceDirection,
    ValueType,
)
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference


def _make_candidate(val: str, location_type=ReferenceLocationType.JSON_POINTER, leaf_key="id", path="#/id") -> DynamicValue:
    return DynamicValue(
        value_type=ValueType.UNKNOWN,
        original_location=ValueReference(
            location_type=location_type,
            interaction_id="inter_test",
            sequence_index=0,
            path=path,
        ),
        interaction_id="inter_test",
        sequence_index=0,
        source_direction=SourceDirection.RESPONSE,
        extraction_method="test",
        extracted_value=val,
        structural_metadata={"leaf_key": leaf_key},
    )


def test_uuid_classification():
    valid_uuid = "123e4567-e89b-12d3-a456-426614174000"
    cand = _make_candidate(valid_uuid)
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.UUID
    assert classified.sensitivity == SensitivityClassification.ORDINARY


def test_jwt_and_hex_token_classification():
    jwt_val = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozG4X"
    cand = _make_candidate(jwt_val)
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.TOKEN

    hex_val = "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab34"
    cand_hex = _make_candidate(hex_val)
    classified_hex = ValueClassifier.classify_value(cand_hex)
    assert classified_hex.value_type == ValueType.TOKEN


def test_iso_timestamp_classification():
    iso_val = "2026-11-05T17:30:00.000Z"
    cand = _make_candidate(iso_val, leaf_key="created_at")
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.TIMESTAMP


def test_prefixed_identifier_classification():
    order_id = "ord_998877"
    cand = _make_candidate(order_id, leaf_key="order_id")
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.IDENTIFIER

    cart_id = "cart_abc123"
    cand2 = _make_candidate(cart_id, leaf_key="cart_token")
    classified2 = ValueClassifier.classify_value(cand2)
    assert classified2.value_type == ValueType.IDENTIFIER


def test_numeric_identifier_classification():
    num_val = "42"
    cand = _make_candidate(num_val, leaf_key="product_id")
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.NUMERIC_IDENTIFIER


def test_url_classification():
    url_val = "https://checkout.example.com/pay/step2"
    cand = _make_candidate(url_val, leaf_key="next_url")
    classified = ValueClassifier.classify_value(cand)
    assert classified.value_type == ValueType.URL


def test_sensitivity_classification():
    # 1. Pseudonymized secret from HMAC redaction
    pseudo_val = "PSEUDO_SECRET_TOKEN_A1B2C3D4"
    cand_pseudo = _make_candidate(pseudo_val, leaf_key="token")
    classified_pseudo = ValueClassifier.classify_value(cand_pseudo)
    assert classified_pseudo.sensitivity == SensitivityClassification.PSEUDONYMIZED_SECRET
    assert classified_pseudo.value_type == ValueType.TOKEN

    # 2. Sensitive key indicator
    secret_val = "plain_raw_secret_value"
    cand_secret = _make_candidate(secret_val, leaf_key="api_key")
    classified_secret = ValueClassifier.classify_value(cand_secret)
    assert classified_secret.sensitivity == SensitivityClassification.SENSITIVE_PROTECTED

    # 3. Ordinary value
    ordinary_val = "Blue Denim Jacket"
    cand_ord = _make_candidate(ordinary_val, leaf_key="product_name")
    classified_ord = ValueClassifier.classify_value(cand_ord)
    assert classified_ord.sensitivity == SensitivityClassification.ORDINARY


def test_entropy_computation():
    low_entropy = "aaaaaaaaaa"
    high_entropy = "4f53cda18c2baa0c0354bb5f"
    e_low = calculate_shannon_entropy(low_entropy)
    e_high = calculate_shannon_entropy(high_entropy)
    assert e_low == 0.0
    assert e_high > 3.0
