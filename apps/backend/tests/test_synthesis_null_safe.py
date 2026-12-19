"""Opt-in null-safe synthesis (Prompt 32, Task B). Default output must stay unchanged."""
from types import SimpleNamespace

from replaysmith.engine.synthesis.analysis.contract_extractor import ContractExtractor
from replaysmith.engine.synthesis.generators.http_test_generator import HttpTestGenerator
from replaysmith.engine.synthesis.models.synthesis_report import SynthesisConfiguration
from replaysmith.engine.synthesis.models.test_assertion import AssertionProvenance, AssertionType, SynthesizedAssertion
from replaysmith.engine.synthesis.models.test_step import SynthesizedTestStep


def _baseline(payload, status=200):
    return SimpleNamespace(status_code=status, body=SimpleNamespace(json_payload=payload))


def test_default_requires_null_valued_fields():
    cx = ContractExtractor()
    c = cx._infer_contract_for_step(0, "POST", "/x", None, _baseline({"status": "success", "message": "ok", "data": None}))
    assert "data" in c.required_response_fields                    # the old (unsafe) behaviour is preserved by default


def test_null_safe_skips_null_valued_fields_only():
    cx = ContractExtractor(); cx.null_safe = True
    c = cx._infer_contract_for_step(0, "POST", "/x", None, _baseline({"status": "success", "message": "ok", "data": None}))
    assert c.required_response_fields == ["status", "message"]
    c2 = cx._infer_contract_for_step(0, "GET", "/x", None, _baseline({"status": "success", "data": [1, 2]}))
    assert "data" in c2.required_response_fields                    # non-null stays required


def _gen(protect):
    step = SynthesizedTestStep(step_index=0, interaction_id="i" * 8, http_method="GET", endpoint="/x", headers={}, query_params={}, body=None,
                               extracted_variables={}, rebound_parameters={})
    a = SynthesizedAssertion(assertion_id="a", target_step_index=0, assertion_type=AssertionType.RESPONSE_SCHEMA, provenance=AssertionProvenance.API_CONTRACT,
                             expression="'data' in data", expected_value=True, description="d", confidence=0.9, source_evidence=[])
    return HttpTestGenerator().generate_steps_block([step], [a], protect_literals=protect)


def test_generator_default_mangles_quoted_field_named_data():
    assert "'data_0' in data_0" in _gen(False)                      # the defect being fixed, kept as is when the flag is off


def test_generator_protect_literals_keeps_the_field_name():
    assert "assert 'data' in data_0" in _gen(True)


def test_flag_defaults_off():
    assert SynthesisConfiguration().null_safe is False
