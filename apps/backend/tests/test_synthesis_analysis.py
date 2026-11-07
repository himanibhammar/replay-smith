"""Unit tests for synthesis analysis layer (contracts, oracles, assertion planning)."""

import pytest
from replaysmith.engine.ingestion.models.request import HeaderItem, RequestBody
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.necessity.models.report import NecessityMapReport
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)
from replaysmith.engine.synthesis.analysis.assertion_planner import AssertionPlanner
from replaysmith.engine.synthesis.analysis.contract_extractor import ContractExtractor
from replaysmith.engine.synthesis.analysis.oracle_selector import OracleSelector
from replaysmith.engine.synthesis.models import (
    AssertionProvenance,
    AssertionType,
    SynthesisConfiguration,
)


def _make_sample_template() -> WorkflowTemplate:
    interactions = [
        TemplatedInteraction(
            interaction_id="int-0",
            sequence_index=0,
            request=TemplatedRequest(
                request_id="req-0",
                sequence_index=0,
                method="POST",
                original_url="http://localhost:8000/api/v1/auth/login",
                templated_url="http://localhost:8000/api/v1/auth/login",
                url_scheme="http",
                host="localhost",
                path="/api/v1/auth/login",
                headers=[HeaderItem(name="Content-Type", value="application/json")],
                body=RequestBody(raw_text='{"email": "alice@example.com", "password": "pass"}'),
            ),
            baseline_response=NormalizedResponse(
                status_code=200,
                body=ResponseBody(json_payload={"data": {"access_token": "token123"}}),
            ),
        ),
        TemplatedInteraction(
            interaction_id="int-3",
            sequence_index=1,
            request=TemplatedRequest(
                request_id="req-3",
                sequence_index=1,
                method="POST",
                original_url="http://localhost:8000/api/v1/cart/items",
                templated_url="http://localhost:8000/api/v1/cart/items",
                url_scheme="http",
                host="localhost",
                path="/api/v1/cart/items",
                headers=[HeaderItem(name="Content-Type", value="application/json")],
                body=RequestBody(raw_text='{"product_id": 1, "quantity": 1}'),
            ),
            baseline_response=NormalizedResponse(
                status_code=200,
                body=ResponseBody(json_payload={"data": {"items": [1]}}),
            ),
        ),
        TemplatedInteraction(
            interaction_id="int-7",
            sequence_index=2,
            request=TemplatedRequest(
                request_id="req-7",
                sequence_index=2,
                method="POST",
                original_url="http://localhost:8000/api/v1/cart/apply-coupon",
                templated_url="http://localhost:8000/api/v1/cart/apply-coupon",
                url_scheme="http",
                host="localhost",
                path="/api/v1/cart/apply-coupon",
                headers=[HeaderItem(name="Content-Type", value="application/json")],
                body=RequestBody(raw_text='{"code": "FLAT200"}'),
            ),
            baseline_response=NormalizedResponse(
                status_code=200,
                body=ResponseBody(json_payload={"data": {"applied_coupon_code": "FLAT200"}}),
            ),
        ),
        TemplatedInteraction(
            interaction_id="int-8",
            sequence_index=3,
            request=TemplatedRequest(
                request_id="req-8",
                sequence_index=3,
                method="POST",
                original_url="http://localhost:8000/api/v1/checkout",
                templated_url="http://localhost:8000/api/v1/checkout",
                url_scheme="http",
                host="localhost",
                path="/api/v1/checkout",
                headers=[HeaderItem(name="Content-Type", value="application/json")],
                body=RequestBody(raw_text='{"shipping_address": "123 Main St"}'),
            ),
            baseline_response=NormalizedResponse(
                status_code=500,
                body=ResponseBody(json_payload={"error": "Internal Server Error"}),
            ),
        ),
    ]
    return WorkflowTemplate(workflow_id="wf-sample-1", interactions=interactions)


def test_contract_extractor():
    """Verify ContractExtractor extracts correct invariants and never asserts HTTP 500."""
    extractor = ContractExtractor()
    template = _make_sample_template()

    # Generic extraction without explicit contracts: failing baseline status (500) must NOT fabricate 201
    generic_contracts = extractor.extract_contracts(template)
    assert len(generic_contracts) == 4
    assert generic_contracts[0].expected_status_code == 200
    assert generic_contracts[3].expected_status_code is None
    assert generic_contracts[3].expected_status_code != 500

    # With domain explicit contracts
    explicit = [
        {
            "step_index": 0,
            "required_response_fields": ["access_token"],
            "business_invariants": ["len(access_token) > 0"],
        },
        {
            "step_index": 3,
            "expected_status_code": 201,
            "business_invariants": ["discount_amount <= subtotal"],
        },
    ]
    contracts = extractor.extract_contracts(template, explicit_contracts=explicit)
    assert len(contracts) == 4

    # Step 0: Login
    c0 = contracts[0]
    assert c0.expected_status_code == 200
    assert "access_token" in c0.required_response_fields

    # Step 3: Checkout
    c3 = contracts[3]
    assert c3.expected_status_code == 201
    assert any("discount_amount <= subtotal" in inv for inv in c3.business_invariants)
    assert c3.expected_status_code != 500


def test_oracle_selector():
    """Verify OracleSelector prioritizes rules and formats python expressions."""
    selector = OracleSelector()
    extractor = ContractExtractor()
    template = _make_sample_template()

    explicit = [
        {
            "step_index": 3,
            "expected_status_code": 201,
            "business_invariants": ["discount_amount <= subtotal"],
        },
    ]
    contracts = extractor.extract_contracts(template, explicit_contracts=explicit)
    checkout_contract = contracts[3]

    user_rule = [
        {
            "step_index": 3,
            "assertion_type": "BUSINESS_INVARIANT",
            "expression": "data['discount_amount'] == 200.0",
            "description": "Exact ₹200 flat discount applied.",
        }
    ]

    assertions = selector.select_assertions(
        contract=checkout_contract,
        user_assertions=user_rule,
    )

    assert any(a.provenance == AssertionProvenance.USER_SPECIFIED for a in assertions)
    assert any(a.assertion_type == AssertionType.HTTP_STATUS and a.expected_value == 201 for a in assertions)
    assert any("float(data.get('discount_amount', 0)) <= float(data.get('subtotal', 0))" in a.expression for a in assertions)


def test_assertion_planner_plan_test_case():
    """Verify AssertionPlanner builds complete SynthesizedTestCase with dynamic rebinding."""
    planner = AssertionPlanner()
    template = _make_sample_template()

    explicit = [
        {
            "step_index": 0,
            "required_response_fields": ["access_token"],
        },
        {
            "step_index": 3,
            "expected_status_code": 201,
            "business_invariants": ["discount_amount <= subtotal"],
        },
    ]

    tc = planner.plan_test_case(
        template=template,
        target_failure_hash="hash-12345",
        config=SynthesisConfiguration(test_framework="pytest", explicit_user_assertions=explicit),
    )

    assert tc.workflow_id == "wf-sample-1"
    assert len(tc.steps) == 4
    assert len(tc.assertions) > 0

    # Step 0 extracts auth_token
    assert "auth_token" in tc.steps[0].extracted_variables

    # Step 1 rebinds Authorization header
    assert tc.steps[1].rebound_parameters.get("headers.Authorization") == "Bearer {auth_token}"

    # Step 3 (checkout) has business invariant assertions
    checkout_assertions = [a for a in tc.assertions if a.target_step_index == 3]
    assert any("discount_amount" in a.expression for a in checkout_assertions)
    assert any(a.assertion_type == AssertionType.HTTP_STATUS and a.expected_value == 201 for a in checkout_assertions)
