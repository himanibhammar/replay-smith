"""Security and isolation tests for replay target authorization, SSRF, and credential masking."""

import pytest
from replaysmith.engine.ingestion.models.request import HeaderItem
from replaysmith.engine.replay.executor.header_policy import HeaderPolicy
from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider
from replaysmith.engine.replay.models.configuration import RedirectPolicy
from replaysmith.engine.replay.security.network_guard import NetworkGuard, SSRFViolationError
from replaysmith.engine.replay.security.redirect_policy import RedirectSecurityError, RedirectValidator
from replaysmith.engine.replay.security.target_policy import TargetRegistry, UnauthorizedTargetError


def test_target_registry_authorization():
    registry = TargetRegistry()

    # Pre-registered DemoShop targets
    assert registry.is_authorized("http://localhost:8001") is True
    assert registry.is_authorized("http://127.0.0.1:8001") is True
    assert registry.is_authorized("http://demoshop:8000") is True

    # Unknown or untrusted origin
    assert registry.is_authorized("http://untrusted-api.com") is False
    with pytest.raises(UnauthorizedTargetError):
        registry.validate_origin("http://untrusted-api.com")


def test_network_guard_cloud_metadata_blocking():
    # Cloud metadata IP
    with pytest.raises(SSRFViolationError, match="cloud metadata"):
        NetworkGuard.validate_destination_url(
            url="http://169.254.169.254/latest/meta-data/",
            authorized_origin="http://169.254.169.254",
            allow_local_sandbox=True,
        )

    # Cloud metadata hostname
    with pytest.raises(SSRFViolationError, match="cloud metadata host"):
        NetworkGuard.validate_destination_url(
            url="http://metadata.google.internal/computeMetadata/v1/",
            authorized_origin="http://metadata.google.internal",
            allow_local_sandbox=True,
        )


def test_network_guard_private_ip_blocking():
    # Private RFC 1918 IP without local sandbox authorization
    with pytest.raises(SSRFViolationError, match="private/loopback subnet"):
        NetworkGuard.validate_destination_url(
            url="http://10.0.0.5:8000/api",
            authorized_origin="http://10.0.0.5:8000",
            allow_local_sandbox=False,
        )


def test_network_guard_disallowed_schemes_and_userinfo():
    # Non-HTTP scheme
    with pytest.raises(SSRFViolationError, match="Forbidden scheme"):
        NetworkGuard.validate_destination_url(
            url="file:///etc/passwd",
            authorized_origin="file:///etc",
        )

    # Embedded userinfo credentials
    with pytest.raises(SSRFViolationError, match="Embedded credentials"):
        NetworkGuard.validate_destination_url(
            url="http://admin:secret@localhost:8001/admin",
            authorized_origin="http://localhost:8001",
            allow_local_sandbox=True,
        )


def test_network_guard_origin_mismatch():
    # Host mismatch
    with pytest.raises(SSRFViolationError, match="does not match authorized origin host"):
        NetworkGuard.validate_destination_url(
            url="http://otherhost:8001/api",
            authorized_origin="http://localhost:8001",
            allow_local_sandbox=True,
        )

    # Port mismatch
    with pytest.raises(SSRFViolationError, match="does not match authorized origin port"):
        NetworkGuard.validate_destination_url(
            url="http://localhost:9000/api",
            authorized_origin="http://localhost:8001",
            allow_local_sandbox=True,
        )


def test_redirect_validator_security():
    # 1. Disallowed policy
    with pytest.raises(RedirectSecurityError, match="strictly disallowed"):
        RedirectValidator.resolve_and_validate_redirect(
            location="/next-step",
            current_url="http://localhost:8001/api/v1/step1",
            authorized_origin="http://localhost:8001",
            policy=RedirectPolicy.DISALLOW,
        )

    # 2. Cross-origin redirect rejected under FOLLOW_SAME_ORIGIN
    with pytest.raises(RedirectSecurityError, match="Cross-origin redirect"):
        RedirectValidator.resolve_and_validate_redirect(
            location="http://evil.com/leak",
            current_url="http://localhost:8001/api/v1/step1",
            authorized_origin="http://localhost:8001",
            policy=RedirectPolicy.FOLLOW_SAME_ORIGIN,
            allow_local_sandbox=True,
        )

    # 3. Redirect hopping to cloud metadata rejected
    with pytest.raises(RedirectSecurityError):
        RedirectValidator.resolve_and_validate_redirect(
            location="http://169.254.169.254/meta-data",
            current_url="http://localhost:8001/api/v1/step1",
            authorized_origin="http://localhost:8001",
            policy=RedirectPolicy.FOLLOW_SAME_ORIGIN,
            allow_local_sandbox=True,
        )

    # 4. Valid same-origin relative redirect succeeds
    resolved = RedirectValidator.resolve_and_validate_redirect(
        location="/api/v1/orders/123",
        current_url="http://localhost:8001/api/v1/checkout",
        authorized_origin="http://localhost:8001",
        policy=RedirectPolicy.FOLLOW_SAME_ORIGIN,
        allow_local_sandbox=True,
    )
    assert resolved == "http://localhost:8001/api/v1/orders/123"


def test_header_policy_filtering_and_redaction():
    headers = [
        HeaderItem(name="Connection", value="keep-alive"),  # Hop-by-hop: omit
        HeaderItem(name="Upgrade", value="websocket"),       # Hop-by-hop: omit
        HeaderItem(name=":method", value="POST"),            # Pseudo-header: omit
        HeaderItem(name="Authorization", value="Bearer secret_tok_123"),
        HeaderItem(name="Content-Type", value="application/json"),
    ]

    filtered = HeaderPolicy.filter_request_headers(headers)
    assert "Connection" not in filtered
    assert "Upgrade" not in filtered
    assert ":method" not in filtered
    assert filtered["Authorization"] == "Bearer secret_tok_123"
    assert filtered["Content-Type"] == "application/json"

    # Redaction check
    sanitized = HeaderPolicy.sanitize_headers_for_report(filtered)
    assert sanitized["Authorization"] == "[REDACTED]"
    assert sanitized["Content-Type"] == "application/json"


def test_secret_provider_string_masking():
    provider = InMemorySecretProvider({"api_token": "RAW_SUPER_SECRET_123"})
    assert provider.get_secret("api_token") == "RAW_SUPER_SECRET_123"

    # Verify secret is never disclosed via repr or str
    assert "RAW_SUPER_SECRET_123" not in repr(provider)
    assert "RAW_SUPER_SECRET_123" not in str(provider)
    assert "[REDACTED]" in str(provider)
