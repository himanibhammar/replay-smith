"""Generic negative oracle: a >=400 baseline (reported symptom) yields 'failure must not recur', never an expected status."""
from types import SimpleNamespace as NS

from replaysmith.engine.synthesis.analysis.contract_extractor import ContractExtractor
from replaysmith.engine.synthesis.analysis.oracle_selector import OracleSelector
from replaysmith.engine.synthesis.models.test_assertion import AssertionType


def _contract(status, payload):
    resp = NS(status_code=status, body=NS(json_payload=payload))
    return ContractExtractor()._infer_contract_for_step(0, "POST", "/x", None, resp)


def _eval(expr, status, text):
    return eval(expr, {}, {"response": NS(status_code=status, text=text)})


def test_error_baseline_yields_norecur_assertion_and_no_expected_status():
    c = _contract(400, {"detail": "Insufficient stock for 'Widget'. Requested 1, available 1."})
    assert c.expected_status_code is None and c.observed_failure_status == 400
    a = OracleSelector().select_assertions(c)
    assert len(a) == 1 and a[0].assertion_type == AssertionType.HTTP_STATUS and a[0].confidence < 0.9
    assert a[0].unresolved_limitations
    # fails exactly when the reported failure reproduces
    assert _eval(a[0].expression, 400, "Insufficient stock for 'Widget'. Requested 1, available 1.") is False
    assert _eval(a[0].expression, 201, "{}") is True
    assert _eval(a[0].expression, 400, "different validation error") is True


def test_nested_detail_message_and_status_only_fallback():
    c = _contract(500, {"detail": {"error_code": "E", "message": "ledger violated"}})
    assert c.observed_failure_message == "ledger violated"
    c2 = _contract(503, None)
    e = OracleSelector().select_assertions(c2)[0].expression
    assert _eval(e, 503, "") is False and _eval(e, 200, "") is True


def test_success_baseline_unchanged_no_norecur():
    c = _contract(201, {"data": {"id": 1}})
    a = OracleSelector().select_assertions(c)
    assert c.observed_failure_status is None
    assert [x.expression for x in a if x.assertion_id.startswith("assert-norecur")] == []
    assert any("status_code == 201" in x.expression for x in a)
