"""Comprehensive unit, adversarial, and E4 integration tests for Context-Locked Source Repair."""

from pathlib import Path
import textwrap
from typing import Tuple
import pytest
from pydantic import ValidationError

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.context_locked import (
    ContextLockedMaterializer,
    ContextLockedRepairResponse,
    ContextLockedResponseParser,
    FocusedContextBuilder,
    InsufficientTargetEvidenceError,
    TargetSelector,
)
from replaysmith.engine.repair.edits import PatchMaterializer
from replaysmith.engine.repair.experiments.models import ExperimentOutcome, ExperimentType
from replaysmith.engine.repair.experiments.runner import ExperimentRunner
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairContext,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import MockLLMClient
from replaysmith.engine.repair.provider.models import LLMResponse, TokenUsage
from replaysmith.engine.repair.region_strategy import (
    PythonRegionAdapter,
    RegionAdapterRegistry,
    RegionGranularity,
    RegionSelectionError,
)
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer
from replaysmith.engine.repair.reviewer.candidate_selector import CandidateSelector
from replaysmith.engine.repair.reviewer.models import ReviewCategory
from replaysmith.engine.repair.reviewer.patch_reviewer import PatchReviewer
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
from replaysmith.engine.repair.validator import PatchValidator


def _build_sample_repo(base_dir: Path) -> Tuple[Path, Path]:
    src_pkg = base_dir / "billing_app" / "services"
    src_pkg.mkdir(parents=True, exist_ok=True)
    target_py = src_pkg / "pricing.py"
    target_py.write_text(
        textwrap.dedent(
            '''\
            """Billing pricing utilities."""

            from decimal import Decimal


            def trace_call(fn):
                return fn


            @trace_call
            def simple_fee(amount: Decimal) -> Decimal:
                """Compute flat platform fee cleanly."""
                base = amount * Decimal("0.10")
                return base.quantize(Decimal("0.01"))


            class InvoiceCalculator:
                """Calculates totals and discounts."""

                @trace_call
                async def compute_total(self, subtotal: Decimal, coupon_type: str, coupon_val: Decimal) -> Decimal:
                    """Compute net invoice total with decorator and docstring preserved."""
                    line_a = subtotal
                    line_b = Decimal("0.00")
                    step_3 = line_a + line_b
                    step_4 = step_3
                    step_5 = step_4
                    step_6 = step_5
                    step_7 = step_6
                    step_8 = step_7
                    step_9 = step_8
                    step_10 = step_9
                    step_11 = step_10
                    step_12 = step_11
                    step_13 = step_12
                    step_14 = step_13
                    if coupon_type == "flat":
                        discount = (step_14 * coupon_val) / Decimal("100.00")
                        if discount > subtotal:
                            raise ValueError("discount exceeds subtotal")
                    else:
                        discount = Decimal("0.00")
                    return (subtotal - discount).quantize(Decimal("0.01"))

                def healthy_helper(self, x: int) -> int:
                    return x + 1
            '''
        ),
        encoding="utf-8",
    )
    reg_test = base_dir / "test_reg.py"
    reg_test.write_text("def test_reg_ok():\n    assert True\n", encoding="utf-8")
    return target_py, reg_test




def _make_context(reg_test: Path, file_path: str, line_num: int, rankings=None) -> RepairContext:
    return RepairContext(
        repair_id="rep_ctx_test",
        workflow_id="wf_ctx_test",
        failure_fingerprint="HTTP_500_LEDGER_OVERFLOW",
        failure_category="BUSINESS_LOGIC_INVARIANT",
        trigger_interactions=[2],
        symptom_interactions=[3],
        synthesized_test_path=str(reg_test),
        synthesized_test_hash=PatchMaterializer.compute_sha256_bytes(reg_test.read_bytes()),
        synthesized_test_code=reg_test.read_text(encoding="utf-8"),
        test_assertions=["discount <= subtotal", "total == Decimal('1000.00')"],
        localization_rankings=rankings or [{"file_path": file_path, "line_number": line_num, "ochiai": 1.0}],
        suspicious_locations=rankings or [{"file_path": file_path, "line_number": line_num, "ochiai": 1.0}],
        source_revision="main",
    )


def test_immutable_target_descriptor_and_dynamic_selection(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    indexer = RepositoryIndexer(tmp_path)

    # Supply higher Ochiai location alongside lower ranked & test files (non-DemoShop repo)
    rankings = [
        {"file_path": "test_reg.py", "line_number": 1, "ochiai": 1.0},  # test file must be skipped!
        {"file_path": "billing_app/services/pricing.py", "line_number": 13, "ochiai": 0.4},
        {"file_path": "billing_app/services/pricing.py", "line_number": 39, "ochiai": 0.95},
    ]
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39, rankings=rankings)
    desc = TargetSelector.select_target(tmp_path, indexer, ctx, source_revision="rev123")

    assert desc.relative_file_path == "billing_app/services/pricing.py"
    assert desc.source_revision == "rev123"
    assert desc.target_symbol == "InvoiceCalculator.compute_total"
    assert desc.symbol_type == "method"
    assert desc.region_granularity == RegionGranularity.STATEMENT_BLOCK
    assert desc.start_line == 38 and desc.end_line == 40
    assert desc.original_file_sha256 == PatchMaterializer.compute_sha256_bytes(target_py.read_bytes())
    assert desc.source_region_sha256 == PatchMaterializer.compute_sha256_text(desc.exact_source_region)
    assert desc.decorators_preserved == ("trace_call",)
    assert "async def compute_total" in (desc.signature_preserved or "")
    assert "decorator and docstring preserved" in (desc.docstring_preserved or "")
    assert any("ochiai=0.95" in ev for ev in desc.evidence_references)

    # Descriptor must be genuinely immutable
    with pytest.raises(ValidationError):
        desc.relative_file_path = "other.py"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        desc.target_symbol = "FakeSymbol"  # type: ignore[misc]


def test_function_and_method_body_granularity_selection(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    indexer = RepositoryIndexer(tmp_path)

    # Small function `simple_fee` selects FUNCTION_BODY preserving decorator/signature/docstring
    ctx_fn = _make_context(reg_test, "billing_app/services/pricing.py", 13)
    desc_fn = TargetSelector.select_target(tmp_path, indexer, ctx_fn)
    assert desc_fn.target_symbol == "simple_fee"
    assert desc_fn.symbol_type == "function"
    assert desc_fn.region_granularity == RegionGranularity.FUNCTION_BODY
    assert desc_fn.decorators_preserved == ("trace_call",)
    assert "def simple_fee" in (desc_fn.signature_preserved or "")
    assert "flat platform fee" in (desc_fn.docstring_preserved or "")
    assert "@trace_call" not in desc_fn.exact_source_region
    assert "def simple_fee" not in desc_fn.exact_source_region

    # Line 24 inside large method `compute_total` outside sub-block selects METHOD_BODY
    ctx_m = _make_context(reg_test, "billing_app/services/pricing.py", 24)
    desc_m = TargetSelector.select_target(tmp_path, indexer, ctx_m)
    assert desc_m.target_symbol == "InvoiceCalculator.compute_total"
    assert desc_m.symbol_type == "method"
    assert desc_m.region_granularity == RegionGranularity.METHOD_BODY
    assert desc_m.decorators_preserved == ("trace_call",)
    assert "def compute_total" not in desc_m.exact_source_region


def test_exact_replacement_round_trip_crlf_and_signature_decorator_preservation(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    # Write CRLF bytes to verify newline fidelity preservation
    crlf_bytes = target_py.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8")
    target_py.write_bytes(crlf_bytes)

    indexer = RepositoryIndexer(tmp_path)
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39)
    desc = TargetSelector.select_target(tmp_path, indexer, ctx)

    indent = desc.expected_base_indent
    resp = ContextLockedRepairResponse.model_validate(
        {
            "reasoning": {
                "observed_facts": ["discount treats flat value as percentage"],
                "hypotheses": ["use flat min(subtotal, coupon_val)"],
                "root_cause": "percentage formula used on flat coupon",
                "intended_behavior": "flat reduction capped at subtotal",
                "regression_risks": [],
                "confidence": 0.92,
            },
            "edit": {
                "operation": "replace_region",
                "replacement_source": f"{indent}discount = min(subtotal, coupon_val)",
                "explanation": "Apply flat coupon bounded by subtotal.",
            },
            "additional_dependency_requests": [],
        }
    )

    mat = ContextLockedMaterializer.validate_and_materialize(
        descriptor=desc,
        response=resp,
        workspace_root=tmp_path,
        synthesized_test_path=str(reg_test),
        apply_to_workspace=True,
    )
    assert mat.success is True
    assert mat.round_trip_verified is True
    assert mat.syntax_verified is True
    assert mat.out_of_region_verified is True
    assert mat.files_changed == ["billing_app/services/pricing.py"]

    updated_bytes = target_py.read_bytes()
    assert b"\r\n" in updated_bytes
    updated_text = updated_bytes.decode("utf-8")
    assert "@trace_call\n" in updated_text.replace("\r\n", "\n")
    assert "def healthy_helper(self, x: int) -> int:" in updated_text
    assert "discount = min(subtotal, coupon_val)" in updated_text


def test_out_of_region_scope_escape_duplicate_def_import_and_syntax_rejections(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    indexer = RepositoryIndexer(tmp_path)
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39)
    desc = TargetSelector.select_target(tmp_path, indexer, ctx)

    def _run_rep(rep_src: str):
        resp = ContextLockedRepairResponse.model_validate(
            {
                "reasoning": {"root_cause": "x", "intended_behavior": "y"},
                "edit": {"operation": "replace_region", "replacement_source": rep_src, "explanation": "z"},
            }
        )
        return ContextLockedMaterializer.validate_and_materialize(desc, resp, tmp_path)

    # 1. Dedenting out of the 12-space if-block (scope escape)
    res_escape = _run_rep("    def rogue_method(self):\n        return 0")
    assert not res_escape.success
    assert res_escape.error_code == "OUT_OF_REGION_SCOPE_ESCAPE"

    # 2. Tab indentation mismatch
    res_tab = _run_rep("\t\t\tdiscount = coupon_val")
    assert not res_tab.success
    assert res_tab.error_code == "INVALID_INDENTATION"

    # 3. Attempting to insert module import inside target region
    res_imp = _run_rep(f"{desc.expected_base_indent}import os\n{desc.expected_base_indent}discount = Decimal('0.00')")
    assert not res_imp.success
    assert res_imp.error_code == "OUT_OF_REGION_IMPORT_CHANGE"

    # 4. Attempting to inject a class definition inside target region
    res_cls = _run_rep(f"{desc.expected_base_indent}class Hijack:\n{desc.expected_base_indent}    pass")
    assert not res_cls.success
    assert res_cls.error_code == "CLASS_LEVEL_MUTATION"

    # 5. Diff markers inside replacement_source
    res_diff = _run_rep("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b")
    assert not res_diff.success
    assert res_diff.error_code == "DIFF_SYNTAX_IN_REPLACEMENT"

    # 6. Invalid Python syntax
    res_syn = _run_rep(f"{desc.expected_base_indent}discount = min(subtotal,")
    assert not res_syn.success
    assert res_syn.error_code == "SYNTAX_ERROR"

    # 7. Duplicate function definition inside module via FUNCTION_BODY edit
    ctx_fn = _make_context(reg_test, "billing_app/services/pricing.py", 13)
    desc_fn = TargetSelector.select_target(tmp_path, indexer, ctx_fn)
    res_dup = ContextLockedMaterializer.validate_and_materialize(
        desc_fn,
        ContextLockedRepairResponse.model_validate(
            {
                "reasoning": {"root_cause": "x", "intended_behavior": "y"},
                "edit": {
                    "operation": "replace_region",
                    "replacement_source": "    def simple_fee():\n        return 0\n    return amount",
                    "explanation": "dup",
                },
            }
        ),
        tmp_path,
    )
    assert not res_dup.success
    assert res_dup.error_code == "DUPLICATE_SYMBOL_DEFINITION"


def test_stale_source_and_revision_mismatch_rejected(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    indexer = RepositoryIndexer(tmp_path)
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39)
    desc = TargetSelector.select_target(tmp_path, indexer, ctx, source_revision="rev_a")

    resp = ContextLockedRepairResponse.model_validate(
        {
            "reasoning": {"root_cause": "x", "intended_behavior": "y"},
            "edit": {
                "operation": "replace_region",
                "replacement_source": f"{desc.expected_base_indent}discount = min(subtotal, coupon_val)",
                "explanation": "fix",
            },
        }
    )

    # Wrong revision rejected
    r_rev = ContextLockedMaterializer.validate_and_materialize(
        desc, resp, tmp_path, expected_source_revision="rev_b"
    )
    assert not r_rev.success and r_rev.error_code == "SOURCE_REVISION_MISMATCH"

    # Mutate file after locking target -> STALE_FILE_HASH
    target_py.write_text(target_py.read_text(encoding="utf-8") + "\n# mutated\n", encoding="utf-8")
    r_stale = ContextLockedMaterializer.validate_and_materialize(desc, resp, tmp_path)
    assert not r_stale.success and r_stale.error_code == "STALE_FILE_HASH"


def test_response_parser_blocks_target_identity_override_and_malformed_and_no_change():
    # 1. Attempting to supply file_path / target_symbol / shell command is rejected cleanly
    for bad_payload in [
        '{"reasoning": {"root_cause": "a", "intended_behavior": "b"}, "edit": {"operation": "replace_region", "file_path": "other.py", "replacement_source": "x=1", "explanation": "ok"}}',
        '{"target_symbol": "Other.fn", "reasoning": {"root_cause": "a", "intended_behavior": "b"}, "edit": {"operation": "replace_region", "replacement_source": "x=1", "explanation": "ok"}}',
        '{"reasoning": {"root_cause": "a", "intended_behavior": "b"}, "edit": {"operation": "replace_region", "replacement_source": "x=1", "explanation": "ok"}, "shell_command": "rm -rf /"}',
    ]:
        p = ContextLockedResponseParser.parse(raw_content=bad_payload)
        assert not p.success
        assert p.error_code == "TARGET_IDENTITY_OVERRIDE_FORBIDDEN"

    # 2. Malformed JSON
    p_bad_json = ContextLockedResponseParser.parse(raw_content="{not json")
    assert not p_bad_json.success and p_bad_json.error_code == "MALFORMED_JSON"

    # 3. Unsupported operation
    p_unsup = ContextLockedResponseParser.parse(
        raw_content='{"reasoning": {"root_cause": "a", "intended_behavior": "b"}, "edit": {"operation": "delete_file", "replacement_source": "", "explanation": "x"}}'
    )
    assert not p_unsup.success and p_unsup.error_code == "UNSUPPORTED_OPERATION"

    # 4. Valid NO_CHANGE
    p_nc = ContextLockedResponseParser.parse(
        raw_content='{"reasoning": {"root_cause": "none", "intended_behavior": "none"}, "edit": {"operation": "NO_CHANGE", "replacement_source": "", "explanation": "Target block is already correct."}}'
    )
    assert p_nc.success and p_nc.parsed is not None
    assert p_nc.parsed.edit.operation.value == "NO_CHANGE"

    # 5. Ambiguous NO_CHANGE with non-empty replacement_source rejected
    p_anc = ContextLockedResponseParser.parse(
        raw_content='{"reasoning": {"root_cause": "none", "intended_behavior": "none"}, "edit": {"operation": "NO_CHANGE", "replacement_source": "x = 1", "explanation": "ambiguous"}}'
    )
    assert not p_anc.success and p_anc.error_code == "AMBIGUOUS_NO_CHANGE"


def test_wrong_file_target_selection_rejects_prohibited_and_unsupported(tmp_path: Path):
    target_py, reg_test = _build_sample_repo(tmp_path)
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / "settings.py").write_text("BUG=True\n", encoding="utf-8")
    indexer = RepositoryIndexer(tmp_path)

    ctx_prohib = _make_context(
        reg_test,
        ".env",
        1,
        rankings=[
            {"file_path": ".env", "line_number": 1, "ochiai": 1.0},
            {"file_path": "settings.py", "line_number": 1, "ochiai": 0.9},
            {"file_path": "test_reg.py", "line_number": 1, "ochiai": 0.8},
        ],
    )
    with pytest.raises(InsufficientTargetEvidenceError):
        TargetSelector.select_target(tmp_path, indexer, ctx_prohib)


@pytest.mark.asyncio
async def test_e4_context_locked_fail_closed_when_sandbox_unavailable(tmp_path: Path, monkeypatch):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: False))
    req = RepairRequest(workflow_id="wf_sbx", repository_path=str(tmp_path))
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id="wf_sbx",
        failure_fingerprint="HTTP_500",
        synthesized_test_path="missing.py",
        synthesized_test_hash="abc",
        synthesized_test_code="",
    )
    manifest = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=MockLLMClient(),
    )
    assert manifest.final_outcome == ExperimentOutcome.SANDBOX_UNAVAILABLE


@pytest.mark.asyncio
async def test_e4_context_locked_insufficient_evidence(tmp_path: Path, monkeypatch):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")

    async def _fake_audit(self):
        return {"docker_available": True, "base_image_present": True, "runner_image_present": True, "network_audit": {"internal": True}}

    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setattr(DockerExecutionSandbox, "verify_security_audit", _fake_audit)

    req = RepairRequest(workflow_id="wf_ie", repository_path=str(tmp_path))
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id="wf_ie",
        failure_fingerprint="HTTP_500",
        synthesized_test_path="missing.py",
        synthesized_test_hash="",
        synthesized_test_code="",
        suspicious_locations=[],
        localization_rankings=[],
    )
    manifest = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=MockLLMClient(),
    )
    assert manifest.final_outcome == ExperimentOutcome.INSUFFICIENT_EVIDENCE
    assert manifest.stage_breakdown["target_selection_success"] is False


@pytest.mark.asyncio
async def test_e4_context_locked_no_change_and_duplicate_detection_and_multi_candidate(tmp_path: Path, monkeypatch):
    target_py, reg_test = _build_sample_repo(tmp_path)
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")

    async def _fake_audit(self):
        return {"docker_available": True, "base_image_present": True, "runner_image_present": True, "network_audit": {"internal": True}}

    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setattr(DockerExecutionSandbox, "verify_security_audit", _fake_audit)

    req = RepairRequest(workflow_id="wf_nc", repository_path=str(tmp_path))
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39)

    # Case A: Model returns explicit NO_CHANGE -> stops cleanly without forcing candidate
    mc_no_change = MockLLMClient()
    mc_no_change.add_response(
        LLMResponse(
            structured_data={
                "reasoning": {"root_cause": "uncertain", "intended_behavior": "keep unchanged", "confidence": 0.4},
                "edit": {"operation": "NO_CHANGE", "replacement_source": "", "explanation": "Needs sibling file change."},
                "additional_dependency_requests": ["Check caller invoice schema"],
            },
            usage=TokenUsage(prompt_tokens=30, completion_tokens=20, total_tokens=50),
        )
    )
    m_nc = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=mc_no_change,
    )
    assert m_nc.final_outcome == ExperimentOutcome.LIVE_REPAIR_FAILED
    assert m_nc.distinct_candidates_count == 0
    assert m_nc.iterations_attempted == 1
    assert m_nc.structured_edit_responses[0]["status"] == "NO_CHANGE"
    assert m_nc.stage_breakdown["target_selection_success"] is True
    assert m_nc.stage_breakdown["replacement_generation_success"] is False

    # Case B: Multi-candidate iterative feedback (Turn 1 wrong indent -> feedback -> Turn 2 passes!)
    indent = "            "
    call_counter = {"n": 0}

    async def _fake_validate(self, candidate, context, config=None):
        call_counter["n"] += 1
        # Fail first materialized candidate on regression, pass second!
        if call_counter["n"] == 1:
            return PatchValidationResult(
                candidate_id=candidate.candidate_id,
                repair_id=candidate.repair_id,
                validation_status=CandidateValidationStatus.REGRESSION_FAILED,
                patch_application_result={"passed": True},
                syntax_validation_result={"passed": True},
                static_validation_result={"passed": True},
                regression_test_result={"passed": False, "error": "discount mismatch"},
                existing_test_suite_result={"passed": True, "passed_count": 5, "failed_count": 0},
            )
        return PatchValidationResult(
            candidate_id=candidate.candidate_id,
            repair_id=candidate.repair_id,
            validation_status=CandidateValidationStatus.VALIDATED,
            patch_application_result={"passed": True},
            syntax_validation_result={"passed": True},
            static_validation_result={"passed": True},
            regression_test_result={"passed": True, "exit_code": 0, "stdout": "27 passed"},
            existing_test_suite_result={"passed": True, "passed_count": 5, "failed_count": 0},
        )

    monkeypatch.setattr(PatchValidator, "validate_candidate", _fake_validate)

    mc_iter = MockLLMClient()
    # Turn 1: bad indent (rejected before Docker, feedback triggered)
    mc_iter.add_response(
        LLMResponse(
            structured_data={
                "reasoning": {"root_cause": "pct", "intended_behavior": "flat"},
                "edit": {"operation": "replace_region", "replacement_source": "discount = coupon_val", "explanation": "bad indent"},
            },
            usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
        )
    )
    # Turn 2: valid indent, candidate 1 -> review APPROVE -> fails regression
    mc_iter.add_response(
        LLMResponse(
            structured_data={
                "reasoning": {"root_cause": "pct", "intended_behavior": "flat"},
                "edit": {"operation": "replace_region", "replacement_source": f"{indent}discount = coupon_val", "explanation": "unbounded"},
            },
            usage=TokenUsage(prompt_tokens=25, completion_tokens=12, total_tokens=37),
        )
    )
    mc_iter.add_response(LLMResponse(structured_data={"decision": "APPROVE"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))
    # Turn 3: revised candidate 2 -> review APPROVE -> passes!
    mc_iter.add_response(
        LLMResponse(
            structured_data={
                "reasoning": {"root_cause": "pct", "intended_behavior": "bounded flat"},
                "edit": {"operation": "replace_region", "replacement_source": f"{indent}discount = min(subtotal, coupon_val)", "explanation": "bounded"},
            },
            usage=TokenUsage(prompt_tokens=25, completion_tokens=12, total_tokens=37),
        )
    )
    mc_iter.add_response(LLMResponse(structured_data={"decision": "APPROVE"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))

    req2 = RepairRequest(workflow_id="wf_iter", repository_path=str(tmp_path))
    ctx2 = _make_context(reg_test, "billing_app/services/pricing.py", 39)
    m_ok = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req2,
        context=ctx2,
        provider_name="mock",
        llm_client=mc_iter,
    )
    assert m_ok.final_outcome == ExperimentOutcome.LIVE_REPAIR_SUCCESS
    assert m_ok.distinct_candidates_count == 2
    assert m_ok.iterations_attempted == 3
    assert len(m_ok.candidate_records) == 2
    assert m_ok.candidate_records[0]["target_descriptor_id"] == m_ok.target_descriptor["target_id"]
    assert m_ok.candidate_records[0]["model_identity"].startswith("mock:")
    assert len(m_ok.candidate_records[0]["context_hash"]) == 64
    assert m_ok.candidate_records[0]["repair_explanation"] == "unbounded"
    assert m_ok.stage_breakdown["behavioral_repair_success"] is True
    assert m_ok.canonical_integrity_verified is True

    # Verify manifest round-trip persistence via WorkflowArtifactStore
    reloaded = store.load_repair_experiment_manifest(m_ok.experiment_id)
    assert reloaded is not None
    assert reloaded.target_descriptor["target_symbol"] == "InvoiceCalculator.compute_total"
    assert len(reloaded.context_package_text) > 100
    assert reloaded.source_region_hashes["original_file_sha256"] == m_ok.target_descriptor["original_file_sha256"]

    # Case C: Duplicate replacement stops early
    mc_dup = MockLLMClient()
    dup_resp = {
        "reasoning": {"root_cause": "pct", "intended_behavior": "flat"},
        "edit": {"operation": "replace_region", "replacement_source": f"{indent}discount = coupon_val", "explanation": "unbounded"},
    }
    mc_dup.add_response(LLMResponse(structured_data=dup_resp, usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20)))
    mc_dup.add_response(LLMResponse(structured_data={"decision": "APPROVE"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))
    mc_dup.add_response(LLMResponse(structured_data=dup_resp, usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20)))

    call_counter["n"] = 0  # Reset so candidate 1 fails regression
    req3 = RepairRequest(workflow_id="wf_dup", repository_path=str(tmp_path))
    m_dup = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req3,
        context=ctx2,
        provider_name="mock",
        llm_client=mc_dup,
    )
    assert m_dup.final_outcome == ExperimentOutcome.LIVE_REPAIR_FAILED
    assert m_dup.distinct_candidates_count == 1
    assert any("DUPLICATE_RESPONSE" in d or "DUPLICATE_REPLACEMENT" in d for d in m_dup.failure_diagnostics)


def test_real_demoshop_target_selection_and_non_leakage():
    """Verify dynamic Context-Locked selection & prompt hygiene on canonical DemoShop via IsolatedWorkspace without modifying files."""
    from replaysmith.engine.repair.workspace import IsolatedWorkspace

    demoshop_root = Path("demo-shop").resolve()
    synth_test = Path("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py").resolve()
    with IsolatedWorkspace(base_source_dir=demoshop_root) as ws:
        ws_path = ws.workspace_path
        indexer = RepositoryIndexer(ws_path)
        ctx = _make_context(synth_test, "demo_shop/services/checkout_service.py", 134)

        desc = TargetSelector.select_target(ws_path, indexer, ctx, source_revision="main")
        assert desc.relative_file_path == "demo-shop/src/demo_shop/services/checkout_service.py"
        assert desc.target_symbol == "CheckoutService.process_checkout"
        assert desc.region_granularity == RegionGranularity.STATEMENT_BLOCK
        assert desc.start_line == 134 and desc.end_line == 153
        assert desc.original_file_sha256 == "8c32eda938ae1f2c1588d351a2b4e2042267c6f93ee09e06726031e7b04c76ee"
        assert len(desc.expected_base_indent) == 16
        assert "# FIXED / CLEAN VARIANT" not in desc.exact_source_region
        assert "# BUGGY VARIANT" not in desc.exact_source_region

        pkg = FocusedContextBuilder.build(desc, ws_path, indexer, ctx, token_budget=4000)
        assert pkg.estimated_tokens <= 4000
        assert "# FIXED / CLEAN VARIANT" not in pkg.context_text
        assert "def calculate_discount" not in pkg.context_text
        assert "READ-ONLY REFERENCE MATERIAL" in pkg.context_text


def test_python_region_adapter_preserves_signature_decorator_docstring_and_rejects_sibling_mutation(tmp_path: Path):
    target_py, _ = _build_sample_repo(tmp_path)
    orig_norm = target_py.read_text(encoding="utf-8").replace("\r\n", "\n")
    adapter = PythonRegionAdapter()
    span = adapter.select_region(orig_norm, "billing_app/services/pricing.py", 13)  # simple_fee

    # Signature change rejected
    sig_bad = orig_norm.replace("def simple_fee(amount: Decimal) -> Decimal:", "def simple_fee(amount: int) -> Decimal:")
    ok, code, _ = adapter.validate_replacement(orig_norm, sig_bad, span, f"{span.expected_base_indent}return amount")
    assert not ok and code == "SIGNATURE_MODIFIED"

    # Decorator change rejected
    dec_bad = orig_norm.replace("@trace_call\ndef simple_fee", "def simple_fee")
    ok, code, _ = adapter.validate_replacement(orig_norm, dec_bad, span, f"{span.expected_base_indent}return amount")
    assert not ok and code == "DECORATOR_MODIFIED"

    # Docstring change rejected
    doc_bad = orig_norm.replace('"""Compute flat platform fee cleanly."""', '"""Tampered."""')
    ok, code, _ = adapter.validate_replacement(orig_norm, doc_bad, span, f"{span.expected_base_indent}return amount")
    assert not ok and code == "DOCSTRING_MODIFIED"

    # Sibling helper mutation outside target region rejected
    sib_bad = orig_norm.replace("return x + 1", "return x + 999")
    ok, code, _ = adapter.validate_replacement(orig_norm, sib_bad, span, f"{span.expected_base_indent}return amount")
    assert not ok and code == "OUT_OF_REGION_SYMBOL_MUTATION"


@pytest.mark.asyncio
async def test_e4_context_locked_three_candidate_cap_feedback_and_tamper_review(tmp_path: Path, monkeypatch):
    target_py, reg_test = _build_sample_repo(tmp_path)
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")

    async def _fake_audit(self):
        return {"docker_available": True, "base_image_present": True, "runner_image_present": True, "network_audit": {"internal": True}}

    async def _always_fail_reg(self, candidate, context, config=None):
        return PatchValidationResult(
            candidate_id=candidate.candidate_id,
            repair_id=candidate.repair_id,
            validation_status=CandidateValidationStatus.REGRESSION_FAILED,
            patch_application_result={"passed": True},
            syntax_validation_result={"passed": True},
            static_validation_result={"passed": True},
            regression_test_result={"passed": False, "error": "assert discount == 200.0 failed"},
            existing_test_suite_result={"passed": True, "passed_count": 5, "failed_count": 0},
        )

    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setattr(DockerExecutionSandbox, "verify_security_audit", _fake_audit)
    monkeypatch.setattr(PatchValidator, "validate_candidate", _always_fail_reg)

    captured_prompts = []

    class CapturingClient(MockLLMClient):
        async def generate_structured(self, messages, **kwargs):
            captured_prompts.append([m.content for m in messages])
            return await super().generate_structured(messages=messages, **kwargs)

    indent = "            "
    mc = CapturingClient()
    for k in range(1, 5):  # Supply 4 distinct payloads; runner MUST stop at 3 distinct candidates
        mc.add_response(
            LLMResponse(
                structured_data={
                    "reasoning": {"root_cause": f"hyp {k}", "intended_behavior": "fix"},
                    "edit": {"operation": "replace_region", "replacement_source": f"{indent}discount = coupon_val + Decimal('{k}')", "explanation": f"try {k}"},
                },
                usage=TokenUsage(prompt_tokens=15, completion_tokens=10, total_tokens=25),
            )
        )
        mc.add_response(LLMResponse(structured_data={"decision": "APPROVE"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))

    req = RepairRequest(workflow_id="wf_cap3", repository_path=str(tmp_path))
    ctx = _make_context(reg_test, "billing_app/services/pricing.py", 39)
    manifest = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=mc,
        max_iterations=8,
        max_distinct_candidates=3,
        max_correction_attempts=2,
    )
    assert manifest.final_outcome == ExperimentOutcome.LIVE_REPAIR_FAILED
    assert manifest.distinct_candidates_count == 3
    assert len(manifest.candidate_records) == 3
    # Turn 2 must receive concrete Stage 3 diagnostic feedback for the same locked region
    assert any("assert discount == 200.0 failed" in txt for txt in captured_prompts[2])  # prompt indices: 0=cand1, 1=rev1, 2=cand2
    assert manifest.review_category == ReviewCategory.SAME_MODEL_REVIEW.value or manifest.review_category == ReviewCategory.INDEPENDENT_MODEL_REVIEW.value

    # Verify PatchReviewer rejects test tampering & CandidateSelector refuses override despite APPROVE review
    tamper_cand = PatchCandidate(
        candidate_id="cand_tamper",
        repair_id="rep_1",
        unified_diff="--- a/test_reg.py\n+++ b/test_reg.py\n@@ -1,2 +1,2 @@\n-    assert False\n+    assert True\n",
        files_changed=["test_reg.py"],
        hypothesis="bypass test",
    )
    reviewer = PatchReviewer(
        llm_client=MockLLMClient(),
        provider_name="ollama",
        model_name="deepseek-coder:6.7b-instruct",
        generator_provider="ollama",
        generator_model="deepseek-coder:6.7b-instruct",
    )
    rev = await reviewer.review_patch(tamper_cand, synthesized_test_path=str(reg_test))
    assert rev.decision.value == "REJECT"
    assert rev.bypasses_tests is True

    # Same-model label check when valid non-tampering patch is reviewed
    clean_cand = PatchCandidate(
        candidate_id="cand_clean",
        repair_id="rep_1",
        unified_diff="--- a/billing_app/services/pricing.py\n+++ b/billing_app/services/pricing.py\n@@ -38,1 +38,1 @@\n-            discount = x\n+            discount = min(subtotal, coupon_val)\n",
        files_changed=["billing_app/services/pricing.py"],
        hypothesis="clean",
    )
    same_llm = MockLLMClient()
    same_llm.add_response(LLMResponse(structured_data={"decision": "APPROVE", "explanation": "ok"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))
    same_rev = await PatchReviewer(
        llm_client=same_llm,
        provider_name="ollama",
        model_name="deepseek-coder:6.7b-instruct",
        generator_provider="ollama",
        generator_model="deepseek-coder:6.7b-instruct",
    ).review_patch(clean_cand)
    assert same_rev.review_category == ReviewCategory.SAME_MODEL_REVIEW
    assert same_rev.is_independent_review is False

    failed_val = PatchValidationResult(
        candidate_id="cand_clean",
        repair_id="rep_1",
        validation_status=CandidateValidationStatus.EXISTING_TESTS_FAILED,
        regression_test_result={"passed": True},
        existing_test_suite_result={"passed": False},
    )
    sel_score = CandidateSelector.score_candidate(clean_cand, failed_val, same_rev)
    assert sel_score.is_eligible is False


@pytest.mark.asyncio
async def test_patch_validator_accepts_crlf_raw_bytes_and_rejects_tampered_hash(tmp_path: Path, monkeypatch):
    """Verify PatchValidator Stage 3 accepts canonical raw-byte SHA-256 on CRLF test files while still blocking tampering."""
    from replaysmith.engine.repair.models import RepairConfiguration

    crlf_test = tmp_path / "test_reg_crlf.py"
    raw_bytes = b"def test_ok():\r\n    assert 1 == 1\r\n"
    crlf_test.write_bytes(raw_bytes)
    raw_sha = PatchMaterializer.compute_sha256_bytes(raw_bytes)

    src_dir = tmp_path / "repo" / "src"
    src_dir.mkdir(parents=True)
    (src_dir / "mod.py").write_text("x = 1\n", encoding="utf-8")

    # Stub sandbox call to prove hash verification succeeded and reached execution
    called = {"sandbox": 0}

    async def _fake_docker_reg(self, workspace_path, test_file_path, timeout_seconds=60.0, bug_mode=True):
        called["sandbox"] += 1
        return {"passed": True, "exit_code": 0, "stdout": "1 passed"}

    monkeypatch.setattr(DockerExecutionSandbox, "run_regression_in_sandbox", _fake_docker_reg)
    validator = PatchValidator(base_source_dir=tmp_path / "repo")

    ctx_valid = _make_context(crlf_test, "src/mod.py", 1)
    assert ctx_valid.synthesized_test_hash == raw_sha
    ok, _ = await validator._run_regression_test(
        tmp_path, ctx_valid, 30.0, RepairConfiguration(use_docker_sandbox=True)
    )
    assert ok is True and called["sandbox"] == 1

    # Tampered test hash MUST still fail before execution
    ctx_tampered = ctx_valid.model_copy(update={"synthesized_test_hash": "0" * 64})
    ok_bad, details_bad = await validator._run_regression_test(
        tmp_path, ctx_tampered, 30.0, RepairConfiguration(use_docker_sandbox=True)
    )
    assert ok_bad is False and "mismatch" in details_bad["error"].lower()
    assert called["sandbox"] == 1

