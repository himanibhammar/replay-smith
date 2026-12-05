"""RepairSpecificationBuilder: budgets, redaction, leak scanner, stable hashes, shared editable pool."""
import json
from pathlib import Path

import pytest

from replaysmith.engine.repair.spec_builder import (BUDGET, EvidenceBundle, RepairSpecificationBuilder, SpecBudgetError, SpecLeakError, scan_leaks)
from replaysmith.engine.budget.tokens import estimate_tokens


def bundle(**kw):
    base = dict(
        title="Checkout fails when a coupon is applied",
        symptom={"method": "POST", "path": "/api/v1/checkout", "status": 500, "message": "Internal failure: computed total is wrong"},
        trace=[f"POST /api/v1/step{i} -> 200" for i in range(8)] + ["POST /api/v1/checkout -> 500"],
        failing_request={"shipping_address": "1 Test Road", "password": "hunter2-very-secret", "token": "abc"},
        minimized=[{"step": 3, "method": "POST", "path": "/api/v1/cart/items", "payload": {"product_id": 1, "quantity": 1}}],
        roles={"i0": "SETUP", "i1": "NOISE"}, fingerprint="a" * 64,
        test_assertions=[f"Business invariant: value_{i} is consistent" for i in range(12)],
        localization=[{"file": "demo_shop/services/x.py", "line": 10, "score": 1.0, "tie_group": 4}],
        editable_pool=["src/demo_shop/services/b.py", "src/demo_shop/services/a.py"])
    base.update(kw)
    return EvidenceBundle(**base)


@pytest.fixture
def builder(tmp_path):
    return RepairSpecificationBuilder(repo_root=tmp_path)      # empty repo root: no ground truth present


def test_budgets_and_condition_contents(builder):
    c0, c1 = builder.build(bundle(), "C0"), builder.build(bundle(), "C1")
    assert c0.estimated_tokens <= BUDGET["C0"] == 800 and c1.estimated_tokens <= BUDGET["C1"] == 2500
    assert c0.estimated_tokens == estimate_tokens(c0.task_message)
    assert "minimal_repro" in c1.sections and "localization" in c1.sections and "test_assertions" in c1.sections
    assert not {"minimal_repro", "localization", "test_assertions", "fingerprint", "step_roles"} & set(c0.sections)
    assert "ticket" in c0.sections and "steps" in c0.sections


def test_same_editable_pool_in_both_conditions_sorted(builder):
    c0, c1 = builder.build(bundle(), "C0"), builder.build(bundle(), "C1")
    assert c0.editable_files == c1.editable_files == ["src/demo_shop/services/a.py", "src/demo_shop/services/b.py"]


def test_redaction_removes_credentials(builder):
    for c in ("C0", "C1"):
        t = builder.build(bundle(minimized=[{"step": 0, "method": "POST", "path": "/login", "payload": {"password": "hunter2-very-secret"}}]), c).task_message
        assert "hunter2-very-secret" not in t and "REDACTED" in t


def test_c1_trims_evidence_by_priority_when_over_budget(builder, monkeypatch):
    import replaysmith.engine.repair.spec_builder as sb
    monkeypatch.setitem(sb.BUDGET, "C1", 330)
    s = builder.build(bundle(), "C1")
    assert s.estimated_tokens <= 330 and s.dropped_sections
    assert "step_roles" in s.dropped_sections                    # lowest priority goes first
    assert "ticket" in s.sections and "steps" in s.sections      # mandatory content is never dropped


def test_mandatory_content_over_budget_raises(builder, monkeypatch):
    import replaysmith.engine.repair.spec_builder as sb
    monkeypatch.setitem(sb.BUDGET, "C0", 20)
    with pytest.raises(SpecBudgetError):
        builder.build(bundle(), "C0")


def test_hash_is_stable_and_sensitive(builder):
    a, b = builder.build(bundle(), "C1"), builder.build(bundle(), "C1")
    assert a.content_hash == b.content_hash and len(a.content_hash) == 64
    assert builder.build(bundle(), "C0").content_hash != a.content_hash
    assert builder.build(bundle(title="Different title"), "C1").content_hash != a.content_hash
    assert builder.build(bundle(editable_pool=["src/demo_shop/services/a.py"]), "C1").content_hash != a.content_hash


def test_unknown_condition_rejected(builder):
    with pytest.raises(ValueError):
        builder.build(bundle(), "C9")


# ------------------------------------------------------------------ C2 (oracle-localized; evaluator-only arm)
def test_c2_replaces_localization_with_oracle_location_and_keeps_other_evidence(builder):
    b = bundle(oracle_location={"file": "src/demo_shop/services/checkout_service.py", "function": "process_checkout"})
    c1, c2 = builder.build(b, "C1"), builder.build(b, "C2")
    assert "Defect location (supplied by the evaluator" in c2.task_message and "process_checkout()" in c2.task_message
    assert "spectrum-based" not in c2.task_message and "spectrum-based" in c1.task_message
    assert [s for s in c1.sections if s != "localization"] == [s for s in c2.sections if s != "localization"]
    assert c2.budget_tokens == BUDGET["C2"] == BUDGET["C1"] and c2.content_hash != c1.content_hash


def test_c2_requires_oracle_location_and_never_trims_it(builder, monkeypatch):
    with pytest.raises(ValueError):
        builder.build(bundle(), "C2")
    b = bundle(oracle_location={"file": "src/demo_shop/services/a.py", "function": "f"})
    monkeypatch.setitem(BUDGET, "C2", 150)
    try:
        spec = builder.build(b, "C2")
        assert "localization" in spec.sections          # evidence dropped first, oracle kept
    except SpecBudgetError:
        pass                                            # or refused outright; never silently dropped


# ------------------------------------------------------------------ leak scanner
def test_leak_scanner_flags_markers_ids_and_secrets(tmp_path):
    fake_key = "AIza" + "Sy" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r"
    assert any("marker" in l for l in scan_leaks("see the heldout suite", tmp_path))
    assert any("marker" in l for l in scan_leaks("GROUND_TRUTH_EVALUATOR_ONLY", tmp_path))
    assert any("identifier" in l for l in scan_leaks("this is BUG-001 again", tmp_path))
    assert any("secret" in l for l in scan_leaks(f'key = "{fake_key}"', tmp_path))
    assert scan_leaks("Checkout returned HTTP 500 for a coupon order.", tmp_path) == []


def test_leak_scanner_flags_copied_ground_truth_lines_but_not_recorded_evidence(tmp_path):
    gt = tmp_path / "storage" / "benchmarks" / "ground_truth" / "BUG-9" / "patches"
    gt.mkdir(parents=True)
    (gt / "fix.patch").write_text("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-    discount = subtotal * value / 100  # wrong formula here\n"
                                  "+    discount = min(subtotal, coupon.discount_value)  # the actual repair line\n", encoding="utf-8")
    leaked = "Try this: discount = min(subtotal, coupon.discount_value)  # the actual repair line"
    assert any("ground-truth" in l for l in scan_leaks(leaked, tmp_path))
    # a line that is itself recorded production evidence must not count as a leak
    evid = "discount = subtotal * value / 100  # wrong formula here"
    assert scan_leaks("Server said: " + evid, tmp_path, evidence_text=evid) == []


def test_builder_raises_on_leak(builder):
    with pytest.raises(SpecLeakError):
        builder.build(bundle(title="The heldout tests fail"), "C0")


# ------------------------------------------------------------------ real artifacts (skipped when evaluator-side data is absent)
ROOT = Path(__file__).resolve().parents[3]
GT = ROOT / "storage/benchmarks/ground_truth"


@pytest.mark.skipif(not (GT / "BUG-002/pipeline_results.json").is_file(), reason="stored pipeline results not present")
@pytest.mark.parametrize("bug", ["BUG-001", "BUG-002", "BUG-003"])
def test_real_specs_within_budget_and_leak_free(bug):
    from replaysmith.engine.repair.evidence_loader import bundle_from_artifacts
    from replaysmith.engine.validation.bugs import BUGS
    pr = json.loads((GT / bug / "pipeline_results.json").read_text(encoding="utf-8"))
    ev = bundle_from_artifacts(ROOT / BUGS[bug].har, pr, None, ["src/demo_shop/services/a.py"], "Some symptom-level title")
    b = RepairSpecificationBuilder(ROOT)
    for c in ("C0", "C1"):
        s = b.build(ev, c)                       # raises on leak / budget
        assert s.estimated_tokens <= BUDGET[c]
