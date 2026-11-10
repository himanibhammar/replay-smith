"""Comprehensive unit and integration tests for Prompt 15 structured source edits, anchoring, materialization, and E4 workflow."""

from pathlib import Path
import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.edits import (
    AnchoredFileSnapshot,
    EditOperationType,
    PatchMaterializer,
    SourceAnchorValidator,
    StructuredEdit,
    StructuredResponseParser,
)
from replaysmith.engine.repair.experiments.models import ExperimentOutcome, ExperimentType
from replaysmith.engine.repair.experiments.runner import ExperimentRunner
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairContext,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import MockLLMClient, ProviderTimeoutError
from replaysmith.engine.repair.provider.models import LLMResponse, TokenUsage
from replaysmith.engine.repair.reviewer.candidate_selector import CandidateSelector
from replaysmith.engine.repair.reviewer.models import ReviewCategory, ReviewDecision
from replaysmith.engine.repair.reviewer.patch_reviewer import PatchReviewer
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox, DockerSandboxConfig


SAMPLE_SERVICE = """from decimal import Decimal


def helper_alpha():
    val = Decimal("10.00")
    return val


def helper_beta():
    val = Decimal("10.00")
    return val


class BillingService:
    def compute_discount(self, subtotal: Decimal, fixed_val: Decimal) -> Decimal:
        discount = (subtotal * fixed_val) / Decimal("100.00")
        return discount
"""

HELPER_MODULE = """def normalize_rate(x: int) -> int:
    return x + 1
"""


def _init_repo(tmp_path: Path) -> Path:
    src_dir = tmp_path / "src" / "app"
    src_dir.mkdir(parents=True, exist_ok=True)
    svc = src_dir / "billing.py"
    svc.write_bytes(SAMPLE_SERVICE.encode("utf-8"))
    helper = src_dir / "helpers.py"
    helper.write_bytes(HELPER_MODULE.encode("utf-8"))
    # Create dummy test/config/secret files for protection checks
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "test_billing.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
    (src_dir / "config.py").write_text("DEBUG = True\n", encoding="utf-8")
    return src_dir / "billing.py"


def test_replace_exact_and_round_trip(tmp_path: Path):
    svc_file = _init_repo(tmp_path)
    orig_bytes = svc_file.read_bytes()
    orig_sha = PatchMaterializer.compute_sha256_bytes(orig_bytes)
    snippet = '        discount = (subtotal * fixed_val) / Decimal("100.00")'
    snip_sha = PatchMaterializer.compute_sha256_text(snippet)

    edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet=snippet,
        replacement_source="        discount = min(subtotal, fixed_val)",
        reason="Deduct fixed discount directly instead of percentage",
        evidence_references=["line 16", "invariant: discount <= subtotal"],
        expected_file_sha256=orig_sha,
        expected_snippet_sha256=snip_sha,
    )
    snap = AnchoredFileSnapshot(file_path="src/app/billing.py", file_sha256=orig_sha)
    res = PatchMaterializer.materialize([edit], tmp_path, baseline_snapshots={"src/app/billing.py": snap})

    assert res.success is True
    assert res.round_trip_verified is True
    assert res.syntax_verified is True
    assert res.files_changed == ["src/app/billing.py"]
    assert "--- a/src/app/billing.py" in res.unified_diff
    assert "+++ b/src/app/billing.py" in res.unified_diff
    assert "-        discount = (subtotal * fixed_val) / Decimal(\"100.00\")" in res.unified_diff
    assert "+        discount = min(subtotal, fixed_val)" in res.unified_diff
    assert len(res.audit_records) == 1
    rec = res.audit_records[0]
    assert rec.original_file_sha256 == orig_sha
    assert rec.target_snippet_sha256 == snip_sha
    assert rec.resulting_file_sha256 != orig_sha
    assert rec.symbol_verified is True
    # Original file remains untouched unless apply_to_workspace=True
    assert svc_file.read_bytes() == orig_bytes


def test_insert_after_exact_operation(tmp_path: Path):
    _init_repo(tmp_path)
    edit = StructuredEdit(
        operation=EditOperationType.INSERT_AFTER_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        anchor_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        inserted_source="        discount = min(discount, subtotal)",
        reason="Clamp computed discount by subtotal",
    )
    res = PatchMaterializer.materialize([edit], tmp_path, apply_to_workspace=True)
    assert res.success is True
    assert res.round_trip_verified is True
    updated = (tmp_path / "src" / "app" / "billing.py").read_text(encoding="utf-8")
    assert "discount = min(discount, subtotal)" in updated


def test_delete_exact_operation(tmp_path: Path):
    _init_repo(tmp_path)
    edit = StructuredEdit(
        operation=EditOperationType.DELETE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="helper_alpha",
        expected_source_snippet='    val = Decimal("10.00")',
        reason="Remove unused local constant",
    )
    # Note: val = Decimal("10.00") appears twice in file (helper_alpha & helper_beta),
    # so target_symbol="helper_alpha" also tests symbol-scoped disambiguation!
    res = PatchMaterializer.materialize(
        [
            StructuredEdit(
                operation=EditOperationType.REPLACE_EXACT,
                file_path="src/app/billing.py",
                target_symbol="helper_alpha",
                expected_source_snippet='def helper_alpha():\n    val = Decimal("10.00")\n    return val',
                replacement_source='def helper_alpha():\n    x = 1\n    return Decimal("10.00")',
                reason="Setup for unique delete",
            ),
            StructuredEdit(
                operation=EditOperationType.DELETE_EXACT,
                file_path="src/app/billing.py",
                target_symbol="helper_alpha",
                expected_source_snippet="    x = 1",
                reason="Delete temporary variable line",
            ),
        ],
        tmp_path,
    )
    assert res.success is True
    assert res.round_trip_verified is True


def test_missing_source_anchor_rejected(tmp_path: Path):
    _init_repo(tmp_path)
    edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet="        nonexistent_line = 999",
        replacement_source="        return Decimal('0')",
        reason="Test missing anchor",
    )
    res = PatchMaterializer.materialize([edit], tmp_path)
    assert res.success is False
    assert res.error_code == "CONTEXT_MISMATCH"


def test_duplicate_source_anchor_ambiguous_vs_symbol_scoped(tmp_path: Path):
    _init_repo(tmp_path)
    # Ambiguous across file without symbol scoping -> rejected!
    ambig_edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        expected_source_snippet='    val = Decimal("10.00")\n    return val',
        replacement_source='    return Decimal("20.00")',
        reason="Ambiguous across helper_alpha and helper_beta",
    )
    res_fail = PatchMaterializer.materialize([ambig_edit], tmp_path)
    assert res_fail.success is False
    assert res_fail.error_code == "AMBIGUOUS_ANCHOR"

    # With target_symbol="helper_beta", location becomes unambiguous inside symbol!
    scoped_edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="helper_beta",
        expected_source_snippet='    val = Decimal("10.00")\n    return val',
        replacement_source='    return Decimal("20.00")',
        reason="Scoped uniquely to helper_beta",
    )
    res_ok = PatchMaterializer.materialize([scoped_edit], tmp_path)
    assert res_ok.success is True
    assert res_ok.round_trip_verified is True
    assert res_ok.audit_records[0].matched_start_line >= 9


def test_incorrect_snippet_hash_rejected(tmp_path: Path):
    _init_repo(tmp_path)
    edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = fixed_val",
        reason="Bad snippet hash check",
        expected_snippet_sha256="0" * 64,
    )
    res = PatchMaterializer.materialize([edit], tmp_path)
    assert res.success is False
    assert res.error_code == "SNIPPET_HASH_MISMATCH"


def test_stale_file_hash_rejected(tmp_path: Path):
    svc_file = _init_repo(tmp_path)
    snap = AnchoredFileSnapshot(
        file_path="src/app/billing.py",
        file_sha256="deadbeef" * 8,
    )
    edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = fixed_val",
        reason="Stale snapshot test",
    )
    res = PatchMaterializer.materialize([edit], tmp_path, baseline_snapshots={"src/app/billing.py": snap})
    assert res.success is False
    assert res.error_code == "STALE_FILE_HASH"


def test_multiple_edits_same_file_and_stale_revalidation(tmp_path: Path):
    _init_repo(tmp_path)
    # 1. Valid non-overlapping two edits in same file
    e1 = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="helper_alpha",
        expected_source_snippet='    val = Decimal("10.00")\n    return val',
        replacement_source='    return Decimal("15.00")',
        reason="Update helper_alpha",
    )
    e2 = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = min(subtotal, fixed_val)",
        reason="Update BillingService.compute_discount",
    )
    res_ok = PatchMaterializer.materialize([e1, e2], tmp_path)
    assert res_ok.success is True
    assert res_ok.round_trip_verified is True
    assert len(res_ok.audit_records) == 2

    # 2. Second edit targeting original snippet overwritten by first edit -> must fail stale check!
    e_stale = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="helper_alpha",
        expected_source_snippet='    val = Decimal("10.00")',
        replacement_source='    val = Decimal("99.00")',
        reason="Stale second edit referencing overwritten snippet",
    )
    res_stale = PatchMaterializer.materialize([e1, e_stale], tmp_path)
    assert res_stale.success is False
    assert res_stale.error_code in ("CONTEXT_MISMATCH", "TARGET_SYMBOL_MISMATCH")

    # 3. Also verify explicit CONTEXT_MISMATCH when zero matches exist in updated file
    e_stale_unique = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = fixed_val",
        reason="Repeat edit on already-modified unique snippet",
    )
    res_stale2 = PatchMaterializer.materialize([e2, e_stale_unique], tmp_path)
    assert res_stale2.success is False
    assert res_stale2.error_code == "CONTEXT_MISMATCH"


def test_multiple_files_edits_and_round_trip(tmp_path: Path):
    _init_repo(tmp_path)
    e1 = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = min(subtotal, fixed_val)",
        reason="Fix billing discount",
    )
    e2 = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/helpers.py",
        target_symbol="normalize_rate",
        expected_source_snippet="    return x + 1",
        replacement_source="    return max(0, x)",
        reason="Normalize non-negative rate",
    )
    res = PatchMaterializer.materialize([e1, e2], tmp_path)
    assert res.success is True
    assert res.round_trip_verified is True
    assert set(res.files_changed) == {"src/app/billing.py", "src/app/helpers.py"}


def test_crlf_newline_and_no_eof_newline_preservation(tmp_path: Path):
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    crlf_file = src_dir / "win_mod.py"
    crlf_file.write_bytes(b"def calc():\r\n    return 1\r\n")
    no_nl_file = src_dir / "no_nl.py"
    no_nl_file.write_bytes(b"def tail():\n    return 5")

    res_crlf = PatchMaterializer.materialize(
        [
            StructuredEdit(
                operation=EditOperationType.REPLACE_EXACT,
                file_path="src/win_mod.py",
                expected_source_snippet="    return 1",
                replacement_source="    return 2",
                reason="Preserve CRLF",
            )
        ],
        tmp_path,
        apply_to_workspace=True,
    )
    assert res_crlf.success and res_crlf.round_trip_verified
    assert b"\r\n" in crlf_file.read_bytes()

    res_nonl = PatchMaterializer.materialize(
        [
            StructuredEdit(
                operation=EditOperationType.REPLACE_EXACT,
                file_path="src/no_nl.py",
                expected_source_snippet="    return 5",
                replacement_source="    return 6",
                reason="Handle missing EOF newline",
            )
        ],
        tmp_path,
        apply_to_workspace=True,
    )
    assert res_nonl.success and res_nonl.round_trip_verified
    assert no_nl_file.read_bytes() == b"def tail():\n    return 6"


def test_security_rejections_paths_and_protected_files(tmp_path: Path):
    _init_repo(tmp_path)

    # Path traversal
    res_trav = PatchMaterializer.materialize(
        [StructuredEdit(operation=EditOperationType.REPLACE_EXACT, file_path="../../etc/passwd", expected_source_snippet="x", replacement_source="y", reason="t")],
        tmp_path,
    )
    assert not res_trav.success and res_trav.error_code == "PATH_TRAVERSAL"

    # Absolute path
    res_abs = PatchMaterializer.materialize(
        [StructuredEdit(operation=EditOperationType.REPLACE_EXACT, file_path="/etc/passwd", expected_source_snippet="x", replacement_source="y", reason="t")],
        tmp_path,
    )
    assert not res_abs.success and res_abs.error_code == "ABSOLUTE_PATH"

    # Protected test file
    res_test = PatchMaterializer.materialize(
        [StructuredEdit(operation=EditOperationType.REPLACE_EXACT, file_path="tests/test_billing.py", expected_source_snippet="assert True", replacement_source="assert False", reason="tamper")],
        tmp_path,
    )
    assert not res_test.success and res_test.error_code == "PROHIBITED_FILE"

    # Protected .env secret file
    res_env = PatchMaterializer.materialize(
        [StructuredEdit(operation=EditOperationType.REPLACE_EXACT, file_path=".env", expected_source_snippet="SECRET_KEY=topsecret", replacement_source="SECRET_KEY=x", reason="env tamper")],
        tmp_path,
    )
    assert not res_env.success and res_env.error_code == "PROHIBITED_FILE"

    # Protected config.py
    res_cfg = PatchMaterializer.materialize(
        [StructuredEdit(operation=EditOperationType.REPLACE_EXACT, file_path="src/app/config.py", expected_source_snippet="DEBUG = True", replacement_source="DEBUG = False", reason="cfg tamper")],
        tmp_path,
    )
    assert not res_cfg.success and res_cfg.error_code == "PROHIBITED_FILE"


def test_syntax_failure_rejected(tmp_path: Path):
    _init_repo(tmp_path)
    edit = StructuredEdit(
        operation=EditOperationType.REPLACE_EXACT,
        file_path="src/app/billing.py",
        target_symbol="BillingService.compute_discount",
        expected_source_snippet='        discount = (subtotal * fixed_val) / Decimal("100.00")',
        replacement_source="        discount = ((( syntax error !!",
        reason="Broken Python syntax",
    )
    res = PatchMaterializer.materialize([edit], tmp_path)
    assert res.success is False
    assert res.error_code == "SYNTAX_ERROR"


def test_structured_response_parser_validation():
    # Malformed JSON
    r_bad = StructuredResponseParser.parse(raw_content="{invalid json")
    assert not r_bad.success and r_bad.error_code == "MALFORMED_JSON"

    # Empty edits list
    r_empty = StructuredResponseParser.parse(
        raw_content='{"hypothesis": {"summary": "bug"}, "repair_plan": {"target_symbols": []}, "edits": []}'
    )
    assert not r_empty.success and r_empty.error_code == "EMPTY_EDITS"

    # Unsupported operation
    r_unsup = StructuredResponseParser.parse(
        raw_content='{"hypothesis": {"summary": "bug"}, "repair_plan": {}, "edits": [{"operation": "run_shell", "file_path": "a.py", "reason": "x"}]}'
    )
    assert not r_unsup.success and r_unsup.error_code == "UNSUPPORTED_OPERATION"

    # Markdown-wrapped valid JSON
    r_ok = StructuredResponseParser.parse(
        raw_content=(
            '```json\n'
            '{"hypothesis": {"summary": "fixed coupon bug", "observed_facts": ["f1"], "inferences": [], "confidence": 0.9}, '
            '"repair_plan": {"target_symbols": ["process_checkout"], "intended_behavior": "fix", "regression_risks": []}, '
            '"edits": [{"operation": "replace_exact", "file_path": "a.py", "target_symbol": "fn", '
            '"expected_source_snippet": "x = 1", "replacement_source": "x = 2", "reason": "fix", "evidence_references": ["L1"]}]}\n'
            '```'
        )
    )
    assert r_ok.success and r_ok.parsed is not None
    assert r_ok.parsed.edits[0].operation == EditOperationType.REPLACE_EXACT


@pytest.mark.asyncio
async def test_same_model_review_label_and_hard_selection_gates():
    cand = PatchCandidate(
        candidate_id="cand_same",
        repair_id="rep_1",
        unified_diff="--- a/src/app/billing.py\n+++ b/src/app/billing.py\n@@ -15,1 +15,1 @@\n-        discount = x\n+        discount = y\n",
        files_changed=["src/app/billing.py"],
        hypothesis="test",
    )
    mock_rev_llm = MockLLMClient()
    mock_rev_llm.add_response(
        LLMResponse(
            structured_data={"decision": "APPROVE", "explanation": "Looks good"},
            usage=TokenUsage(prompt_tokens=10, completion_tokens=10, total_tokens=20),
        )
    )
    reviewer = PatchReviewer(
        llm_client=mock_rev_llm,
        provider_name="ollama",
        model_name="deepseek-coder:6.7b-instruct",
        generator_provider="ollama",
        generator_model="deepseek-coder:6.7b-instruct",
    )
    rev_res = await reviewer.review_patch(cand)
    assert rev_res.review_category == ReviewCategory.SAME_MODEL_REVIEW
    assert rev_res.is_independent_review is False
    assert "[SAME_MODEL_REVIEW]" in rev_res.explanation

    # Even with APPROVE review, failed regression test MUST keep is_eligible=False and score negative!
    failed_val = PatchValidationResult(
        candidate_id="cand_same",
        repair_id="rep_1",
        validation_status=CandidateValidationStatus.REGRESSION_FAILED,
        regression_test_result={"passed": False},
        existing_test_suite_result={"passed": True},
    )
    score = CandidateSelector.score_candidate(cand, failed_val, rev_res)
    assert score.is_eligible is False
    assert score.overall_score < 0


@pytest.mark.asyncio
async def test_experiment_runner_e4_duplicate_and_timeout_handling(tmp_path: Path, monkeypatch):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    src_dir = tmp_path / "repo"
    (src_dir / "src").mkdir(parents=True, exist_ok=True)
    target = src_dir / "src" / "service.py"
    target.write_text("def compute(x):\n    return x * 100\n", encoding="utf-8")
    test_f = tmp_path / "test_reg.py"
    test_f.write_text("def test_r():\n    pass\n", encoding="utf-8")

    # Mock Docker audit OK so offline unit test works without launching containers
    async def _fake_audit(self):
        return {
            "docker_available": True,
            "base_image_present": True,
            "runner_image_present": True,
            "network_audit": {"internal": True, "network_name": "replaysmith_repair_internal_net"},
            "hardening_policy": {"user": "1000:1000"},
        }

    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setattr(DockerExecutionSandbox, "verify_security_audit", _fake_audit)

    req = RepairRequest(workflow_id="wf_t", repository_path=str(src_dir))
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id="wf_t",
        failure_fingerprint="HTTP_500",
        synthesized_test_path=str(test_f),
        synthesized_test_hash=PatchMaterializer.compute_sha256_bytes(test_f.read_bytes()),
        synthesized_test_code="def test_r(): pass",
        suspicious_locations=[{"file_path": "src/service.py", "line_number": 2}],
    )

    # Mock provider timeout stops early cleanly without fixture fallback
    class TimeoutClient(MockLLMClient):
        async def generate_structured(self, *args, **kwargs):
            raise ProviderTimeoutError("timeout after 600s")

    runner = ExperimentRunner(artifact_store=store, base_source_dir=src_dir)
    manifest = await runner.run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=TimeoutClient(),
        max_correction_attempts=2,
    )
    assert manifest.final_outcome == ExperimentOutcome.LIVE_REPAIR_FAILED
    assert manifest.canonical_integrity_verified is True
    assert manifest.iterations_attempted == 2
    assert manifest.metrics.get("repeated_patch_rate") == 0.0
    assert any("timeout" in d.lower() for d in manifest.failure_diagnostics)


@pytest.mark.asyncio
async def test_experiment_runner_e4_duplicate_candidate_stops_early(tmp_path: Path, monkeypatch):
    import json
    from replaysmith.engine.repair.models import PatchValidationResult
    from replaysmith.engine.repair.validator import PatchValidator

    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    src_dir = tmp_path / "repo"
    (src_dir / "src").mkdir(parents=True, exist_ok=True)
    target = src_dir / "src" / "service.py"
    target.write_text("def compute(x):\n    return x * 100\n", encoding="utf-8")
    test_f = tmp_path / "test_reg.py"
    test_f.write_text("def test_r():\n    pass\n", encoding="utf-8")

    async def _fake_audit(self):
        return {
            "docker_available": True,
            "base_image_present": True,
            "runner_image_present": True,
            "network_audit": {"internal": True, "network_name": "replaysmith_repair_internal_net"},
        }

    async def _fake_validate(self, candidate, context, config=None):
        return PatchValidationResult(
            candidate_id=candidate.candidate_id,
            repair_id=candidate.repair_id,
            validation_status=CandidateValidationStatus.REGRESSION_FAILED,
            patch_application_result={"passed": True},
            syntax_validation_result={"passed": True},
            static_validation_result={"passed": True},
            regression_test_result={"passed": False, "error": "assertion mismatch"},
            existing_test_suite_result={"passed": True, "passed_count": 1, "failed_count": 0},
        )

    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: True))
    monkeypatch.setattr(DockerExecutionSandbox, "verify_security_audit", _fake_audit)
    monkeypatch.setattr(PatchValidator, "validate_candidate", _fake_validate)

    dup_payload = {
        "hypothesis": {"summary": "wrong op", "observed_facts": [], "inferences": [], "confidence": 0.7},
        "repair_plan": {"target_symbols": ["compute"], "intended_behavior": "fix", "regression_risks": []},
        "edits": [
            {
                "operation": "replace_exact",
                "file_path": "repo/src/service.py",
                "target_symbol": "compute",
                "expected_source_snippet": "    return x * 100",
                "replacement_source": "    return x * 10",
                "reason": "test duplicate detection",
                "evidence_references": [],
            }
        ],
    }
    mock_client = MockLLMClient()
    # Turn 1: structured proposal; Turn 1 review; Turn 2: exact duplicate edit
    mock_client.add_response(LLMResponse(structured_data=dup_payload, usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30)))
    mock_client.add_response(LLMResponse(structured_data={"decision": "APPROVE"}, usage=TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)))
    mock_client.add_response(LLMResponse(structured_data=dup_payload, usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30)))

    req = RepairRequest(workflow_id="wf_dup", repository_path=str(src_dir))
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id="wf_dup",
        failure_fingerprint="HTTP_500",
        synthesized_test_path=str(test_f),
        synthesized_test_hash=PatchMaterializer.compute_sha256_bytes(test_f.read_bytes()),
        synthesized_test_code="def test_r(): pass",
        suspicious_locations=[{"file_path": "src/service.py", "line_number": 2}],
    )

    manifest = await ExperimentRunner(artifact_store=store, base_source_dir=src_dir).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=mock_client,
        prompt_version="v1.5.0-prompt15",
    )
    assert manifest.final_outcome == ExperimentOutcome.LIVE_REPAIR_FAILED
    assert manifest.distinct_candidates_count == 1
    assert manifest.iterations_attempted == 2
    assert any("DUPLICATE_EDIT" in d for d in manifest.failure_diagnostics)


@pytest.mark.asyncio
async def test_experiment_runner_e4_sandbox_unavailable(tmp_path: Path, monkeypatch):
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")
    monkeypatch.setattr(DockerExecutionSandbox, "is_docker_available", classmethod(lambda cls: False))

    req = RepairRequest(workflow_id="wf_sbx", repository_path=str(tmp_path))
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id="wf_sbx",
        failure_fingerprint="HTTP_500",
        synthesized_test_path="missing_test.py",
        synthesized_test_hash="abc",
        synthesized_test_code="",
    )
    mock_client = MockLLMClient()
    manifest = await ExperimentRunner(artifact_store=store, base_source_dir=tmp_path).run_experiment(
        experiment_type=ExperimentType.E4_FULL_METHODOLOGY,
        request=req,
        context=ctx,
        provider_name="mock",
        llm_client=mock_client,
    )
    assert manifest.final_outcome == ExperimentOutcome.SANDBOX_UNAVAILABLE

