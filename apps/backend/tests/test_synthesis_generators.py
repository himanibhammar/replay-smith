"""Unit tests for code generation modules (fixtures, HTTP steps, and pytest file)."""

import pytest
from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.synthesis.generators.fixture_generator import FixtureGenerator
from replaysmith.engine.synthesis.generators.http_test_generator import HttpTestGenerator
from replaysmith.engine.synthesis.generators.pytest_generator import PytestGenerator
from replaysmith.engine.synthesis.models import (
    AssertionProvenance,
    AssertionType,
    SynthesizedAssertion,
    SynthesizedTestCase,
    SynthesizedTestStep,
)


def _make_dummy_test_case() -> SynthesizedTestCase:
    steps = [
        SynthesizedTestStep(
            step_index=0,
            interaction_id="int-login",
            interaction_role=InteractionRole.SETUP,
            http_method="POST",
            endpoint="/api/v1/auth/login",
            headers={"Content-Type": "application/json"},
            body={"email": "alice@example.com", "password": "pass"},
            extracted_variables={"auth_token": "access_token"},
        ),
        SynthesizedTestStep(
            step_index=1,
            interaction_id="int-checkout",
            interaction_role=InteractionRole.UNCLEAR,
            http_method="POST",
            endpoint="/api/v1/checkout",
            headers={"Content-Type": "application/json"},
            body={"shipping_address": "Street 1"},
            rebound_parameters={"headers.Authorization": "Bearer {auth_token}"},
        ),
    ]

    assertions = [
        SynthesizedAssertion(
            assertion_id="assert-login-status",
            target_step_index=0,
            assertion_type=AssertionType.HTTP_STATUS,
            provenance=AssertionProvenance.API_CONTRACT,
            expression="response.status_code == 200",
            expected_value=200,
            description="Login returns 200 OK",
        ),
        SynthesizedAssertion(
            assertion_id="assert-checkout-status",
            target_step_index=1,
            assertion_type=AssertionType.HTTP_STATUS,
            provenance=AssertionProvenance.API_CONTRACT,
            expression="response.status_code == 201",
            expected_value=201,
            description="Checkout returns 201 Created",
        ),
        SynthesizedAssertion(
            assertion_id="assert-checkout-invariant",
            target_step_index=1,
            assertion_type=AssertionType.BUSINESS_INVARIANT,
            provenance=AssertionProvenance.INFERRED_INVARIANT,
            expression="data.get('discount_amount', 0) <= data.get('subtotal', 0)",
            expected_value=True,
            description="Discount does not exceed subtotal",
        ),
    ]

    return SynthesizedTestCase(
        name="test_dummy_regression",
        description="Test case verifying coupon invariant.",
        workflow_id="wf-test-gen",
        target_failure_hash="hash-abc-123",
        steps=steps,
        assertions=assertions,
    )


def test_fixture_generator():
    """Verify FixtureGenerator produces valid pytest fixture code."""
    fg = FixtureGenerator()
    code = fg.generate_fixtures_block("http://localhost:8001")
    assert "TARGET_BASE_URL" in code
    assert "@pytest.fixture" in code
    assert "reset_target_state" in code
    assert "api_client" in code


def test_http_test_generator():
    """Verify HttpTestGenerator formats steps, dynamic bindings, and assertions."""
    htg = HttpTestGenerator()
    tc = _make_dummy_test_case()
    block = htg.generate_steps_block(tc.steps, tc.assertions)

    assert "headers_0" in block
    assert "headers_1" in block
    assert "context['auth_token']" in block
    assert "headers_1['Authorization'] = f\"Bearer {context['auth_token']}\"" in block
    assert "assert resp_0.status_code == 200" in block
    assert "assert resp_1.status_code == 201" in block
    assert "data_1.get('discount_amount', 0) <= data_1.get('subtotal', 0)" in block


def test_pytest_generator_compiles():
    """Verify PytestGenerator produces syntactically valid Python code."""
    pg = PytestGenerator()
    tc = _make_dummy_test_case()
    code = pg.generate_test_file(tc, target_origin="http://localhost:8001")

    assert tc.workflow_id in code
    assert tc.target_failure_hash in code
    assert f"def {tc.name}" in code

    # Compilation check: Must be syntactically valid Python!
    compiled = compile(code, "<string>", "exec")
    assert compiled is not None
