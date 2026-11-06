"""Unit tests for replay failure detection and stable failure fingerprinting."""

import pytest
from replaysmith.engine.replay.detection.failure_detector import FailureDetector
from replaysmith.engine.replay.detection.failure_fingerprint import FailureFingerprintEngine
from replaysmith.engine.replay.models.failure_signature import FailureCategory
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult


def test_fingerprint_engine_normalizations():
    # Error message normalization with volatile elements
    raw_error = (
        "Error at 2026-11-06T07:12:27.123456Z for request 123e4567-e89b-12d3-a456-426614174000: "
        "ord_abcdef123 failed with trace hash 1234567890abcdef1234567890abcdef"
    )
    normalized = FailureFingerprintEngine.normalize_error_message(raw_error)
    assert "<TIMESTAMP>" in normalized
    assert "<UUID>" in normalized
    assert "<ID>" in normalized
    assert "<HASH>" in normalized
    assert "123e4567-e89b-12d3-a456-426614174000" not in normalized

    # None and empty
    assert FailureFingerprintEngine.normalize_error_message(None) == "NO_DETAIL"
    assert FailureFingerprintEngine.normalize_error_message("") == "NO_DETAIL"

    # Path normalization
    assert (
        FailureFingerprintEngine.normalize_path("http://localhost:8000/api/v1/orders/123e4567-e89b-12d3-a456-426614174000")
        == "/api/v1/orders/{uuid}"
    )
    assert FailureFingerprintEngine.normalize_path("/api/v1/users/42/profile") == "/api/v1/users/{id}/profile"
    assert FailureFingerprintEngine.normalize_path("/api/v1/cart/cart_99887766") == "/api/v1/cart/{id}"


def test_fingerprint_engine_hash_invariance():
    # Two error messages with different volatile tokens but identical underlying structure
    msg1 = "2026-11-01T10:00:00Z: Transaction 11111111-1111-1111-1111-111111111111 failed in order ord_aaa111"
    msg2 = "2026-11-02T15:30:00Z: Transaction 22222222-2222-2222-2222-222222222222 failed in order ord_bbb222"

    fp1 = FailureFingerprintEngine.compute_fingerprint(
        status_code=500,
        method="POST",
        path_or_url="/api/v1/orders/11111111-1111-1111-1111-111111111111/checkout",
        step_index=4,
        error_message=msg1,
    )

    fp2 = FailureFingerprintEngine.compute_fingerprint(
        status_code=500,
        method="POST",
        path_or_url="/api/v1/orders/22222222-2222-2222-2222-222222222222/checkout",
        step_index=4,
        error_message=msg2,
    )

    assert fp1.failing_path == "/api/v1/orders/{uuid}/checkout"
    assert fp2.failing_path == "/api/v1/orders/{uuid}/checkout"
    assert fp1.error_pattern == fp2.error_pattern
    assert fp1.structural_hash == fp2.structural_hash


def test_failure_detector_all_success_returns_none():
    results = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.SUCCESS,
            actual_status_code=200,
            actual_method="GET",
            actual_url="http://localhost:8000/api/v1/products",
        ),
        ReplayInteractionResult(
            interaction_id="int-2",
            sequence_index=2,
            status=InteractionStatus.SUCCESS,
            actual_status_code=201,
            actual_method="POST",
            actual_url="http://localhost:8000/api/v1/cart",
        ),
    ]
    sig = FailureDetector.detect_failure(results)
    assert sig is None


def test_failure_detector_categories():
    # 1. Business Invariant
    inv_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=500,
            actual_method="POST",
            actual_url="http://localhost:8000/api/v1/checkout",
            error_detail="Internal invoice calculation failure: computed discount 2400.00 exceeds cart subtotal 1200.00. Financial ledger integrity violated.",
        )
    ]
    sig_inv = FailureDetector.detect_failure(inv_result, target_bug_hint="BUG-001")
    assert sig_inv is not None
    assert sig_inv.failure_category == FailureCategory.BUSINESS_INVARIANT
    assert not any("Matched target defect hint" in n for n in sig_inv.reproducibility_notes)

    sig_inv2 = FailureDetector.detect_failure(inv_result, target_bug_hint="ledger integrity")
    assert sig_inv2 is not None
    assert any("Matched target defect hint" in n for n in sig_inv2.reproducibility_notes)

    # 2. Application Exception
    app_err_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=500,
            actual_method="GET",
            actual_url="http://localhost:8000/api/v1/users",
            error_detail="Unhandled NullPointerException in UserService",
        )
    ]
    sig_app = FailureDetector.detect_failure(app_err_result)
    assert sig_app is not None
    assert sig_app.failure_category == FailureCategory.APPLICATION_EXCEPTION

    # 3. Authentication
    auth_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=401,
            actual_method="GET",
            actual_url="http://localhost:8000/api/v1/profile",
            error_detail="Invalid credentials",
        )
    ]
    sig_auth = FailureDetector.detect_failure(auth_result)
    assert sig_auth is not None
    assert sig_auth.failure_category == FailureCategory.AUTHENTICATION

    # 4. Infrastructure
    infra_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=503,
            actual_method="GET",
            actual_url="http://localhost:8000/api/v1/status",
            error_detail="Service Unavailable",
        )
    ]
    sig_infra = FailureDetector.detect_failure(infra_result)
    assert sig_infra is not None
    assert sig_infra.failure_category == FailureCategory.INFRASTRUCTURE

    # 5. Transport
    transport_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=None,
            actual_method="POST",
            actual_url="http://localhost:8000/api/v1/data",
            error_classification="CONNECTION_FAILURE",
            error_detail="Connection refused by remote host",
        )
    ]
    sig_trans = FailureDetector.detect_failure(transport_result)
    assert sig_trans is not None
    assert sig_trans.failure_category == FailureCategory.TRANSPORT

    # 6. HTTP Protocol
    proto_result = [
        ReplayInteractionResult(
            interaction_id="int-1",
            sequence_index=1,
            status=InteractionStatus.FAILED,
            actual_status_code=422,
            actual_method="POST",
            actual_url="http://localhost:8000/api/v1/orders",
            error_detail="Unprocessable Entity: Missing field 'quantity'",
        )
    ]
    sig_proto = FailureDetector.detect_failure(proto_result)
    assert sig_proto is not None
    assert sig_proto.failure_category == FailureCategory.HTTP_PROTOCOL
