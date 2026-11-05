"""Comprehensive unit tests for sensitive data redaction and pseudonymization."""

import json
from pathlib import Path
import pytest
from replaysmith.engine.ingestion.parsers.har_parser import HAR12Parser
from replaysmith.engine.ingestion.security.redaction import SensitiveDataRedactor

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest.fixture
def redactor() -> SensitiveDataRedactor:
    return SensitiveDataRedactor()


def test_redact_sensitive_credentials_fixture(redactor: SensitiveDataRedactor) -> None:
    fixture_path = FIXTURES_DIR / "sensitive_credentials.har"
    content = fixture_path.read_text(encoding="utf-8")
    parser = HAR12Parser()
    parse_result = parser.parse(content)
    assert parse_result.is_successful is True

    redacted_interactions, summary = redactor.redact_interactions(parse_result.interactions)
    assert summary.total_redactions > 0

    inter = redacted_interactions[0]

    # Verify Authorization header is pseudonymized
    auth_header = next(h for h in inter.request.headers if h.name.lower() == "authorization")
    assert "my_secret_bearer_token_xyz" not in auth_header.value
    assert auth_header.value.startswith("Bearer PSEUDO_AUTHORIZATION_HEADER_")

    # Verify sensitive query parameter is pseudonymized
    api_key_query = next(q for q in inter.request.query_params if q.name == "api_key")
    assert "my_super_secret_api_key_123" not in api_key_query.value
    assert api_key_query.value.startswith("PSEUDO_QUERY_PARAM_")

    # Non-sensitive query preserved
    sort_query = next(q for q in inter.request.query_params if q.name == "sort")
    assert sort_query.value == "asc"

    # Verify JSON body passwords and keys are pseudonymized
    body_json = inter.request.body.json_payload
    assert body_json["username"] == "alice"
    assert "MySuperSecretPassword#123" not in body_json["password"]
    assert body_json["password"].startswith("PSEUDO_PASSWORD_")
    assert "4111222233334444" not in body_json["credit_card"]
    assert body_json["credit_card"].startswith("PSEUDO_CREDIT_CARD_")
    assert body_json["meta"]["secret_key"].startswith("PSEUDO_")

    # Response token redacted
    resp_body = inter.response.body.json_payload
    assert "my_secret_bearer_token_xyz" not in resp_body["auth_token"]
    assert resp_body["auth_token"].startswith("PSEUDO_")


def test_consistent_pseudonymization_within_workflow(redactor: SensitiveDataRedactor) -> None:
    # Same secret in two places within one workflow must yield the identical pseudonym
    secret = "shared-secret-token-12345"
    p1 = redactor.pseudonymize(secret, category="test")
    p2 = redactor.pseudonymize(secret, category="test")
    assert p1 == p2
    assert p1.startswith("PSEUDO_TEST_")


def test_different_secrets_yield_different_pseudonyms(redactor: SensitiveDataRedactor) -> None:
    s1 = "secret-one"
    s2 = "secret-two"
    p1 = redactor.pseudonymize(s1, category="auth")
    p2 = redactor.pseudonymize(s2, category="auth")
    assert p1 != p2


def test_different_salt_yields_different_pseudonyms() -> None:
    secret = "my-secret-value"
    r1 = SensitiveDataRedactor(salt=b"salt_1_11111111111111111111111111111111")
    r2 = SensitiveDataRedactor(salt=b"salt_2_22222222222222222222222222222222")
    assert r1.pseudonymize(secret, category="c") != r2.pseudonymize(secret, category="c")


def test_redaction_summary_metrics(redactor: SensitiveDataRedactor) -> None:
    fixture_path = FIXTURES_DIR / "sensitive_credentials.har"
    content = fixture_path.read_text(encoding="utf-8")
    parser = HAR12Parser()
    parse_result = parser.parse(content)
    _, summary = redactor.redact_interactions(parse_result.interactions)

    assert summary.total_redactions > 0
    assert summary.redactions_by_category.get("AUTHORIZATION_HEADER", 0) > 0
    assert summary.redactions_by_category.get("SESSION_COOKIE", 0) > 0
    assert summary.redactions_by_category.get("PASSWORD", 0) > 0
    assert summary.redactions_by_category.get("API_KEY", 0) > 0


def test_no_raw_secret_leakage(redactor: SensitiveDataRedactor) -> None:
    raw_secret = "UltraSecret123"
    fixture_path = FIXTURES_DIR / "sensitive_credentials.har"
    content = fixture_path.read_text(encoding="utf-8").replace("MySuperSecretPassword#123", raw_secret)
    parser = HAR12Parser()
    parse_result = parser.parse(content)
    redacted_interactions, summary = redactor.redact_interactions(parse_result.interactions)

    # Convert entire redacted interactions to string and ensure raw_secret is nowhere in it
    dumped = json.dumps([i.model_dump(mode="json") for i in redacted_interactions])
    assert raw_secret not in dumped
    summary_dump = json.dumps(summary.model_dump(mode="json"))
    assert raw_secret not in summary_dump
