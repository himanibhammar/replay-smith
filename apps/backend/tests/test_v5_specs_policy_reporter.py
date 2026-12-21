"""v5 spec builder (C0/C0R/C1), pilot selection, reporter, cost model, attribution wiring, freeze code (Prompt 38). No model, no network."""
import json
import re

import pytest

from replaysmith.engine.budget import usage_log
from replaysmith.engine.experiment import pilot_v5, policy_v5, reporter_v5, v5_hooks
from replaysmith.engine.experiment.policy import policy_sha256
from replaysmith.engine.experiment.reporter import MixedRecords
from replaysmith.engine.repair.ablation_freeze_v5 import compute_freeze_v5a, verify_freeze_v5a
from replaysmith.engine.repair.spec_builder import EvidenceBundle, SpecLeakError
from replaysmith.engine.repair.spec_builder_v5 import BUDGET_V5, RawObservation, V5Evidence, V5SpecBuilder, scan_leaks_v5
from replaysmith.engine.validation.ground_truth import repo_root_from

ROOT = repo_root_from()
FILES = ["src/demo_shop/services/a.py", "src/demo_shop/services/b.py", "src/demo_shop/services/c.py", "src/demo_shop/services/d.py"]


def evidence(with_bundle=True, roles=None):
    raw = [RawObservation("POST", "/api/v1/auth/login", 200, {"email": "alice@example.com", "password": "S3cretPass!"}),
           RawObservation("POST", "/api/v1/cart/items", 200, {"product_id": 1, "quantity": 1}),
           RawObservation("POST", "/api/v1/checkout", 400, None)]
    trace = [f"{r.method} {r.path} -> {r.status}" for r in raw]
    bundle = EvidenceBundle(title="t", symptom={"method": "POST", "path": "/api/v1/checkout", "status": 400, "message": "SERVER-MESSAGE-TEXT"}, trace=trace,
                            minimized=[{"step": 1, "method": "POST", "path": "/api/v1/cart/items", "payload": {"product_id": 1}}], roles=roles or {"i0": "ESSENTIAL", "i1": "NOISE", "i2": "TRIGGER"},
                            fingerprint="ab" * 32, test_assertions=["the checkout responds 201"], localization=[{"file": "src/demo_shop/services/a.py", "line": 12, "score": 0.9, "tie_group": 3}]) if with_bundle else None
    return V5Evidence("Checkout is rejected", {"method": "POST", "path": "/api/v1/checkout", "status": 400}, trace, raw, {"detail": "SERVER-MESSAGE-TEXT"}, bundle)


def test_arms_are_nested_and_contain_exactly_what_the_protocol_says():
    b, e = V5SpecBuilder(ROOT), evidence()
    c0, c0r, c1 = (b.build(e, a, FILES) for a in ("C0", "C0R", "C1"))
    assert "SERVER-MESSAGE-TEXT" not in c0.task_message and "S3cretPass" not in c0.task_message and "quantity" not in c0.task_message
    assert "1. POST /api/v1/cart/items -> 200" in c0.task_message
    assert "quantity" in c0r.task_message and "SERVER-MESSAGE-TEXT" in c0r.task_message and "S3cretPass" not in c0r.task_message
    assert "fingerprint" not in c0r.task_message.lower() and "Suspicious locations" not in c0r.task_message and "minimal reproduction" not in c0r.task_message.lower()
    assert "Failure fingerprint" in c1.task_message and "Suspicious locations" in c1.task_message and "Minimal reproduction" in c1.task_message
    assert c0.estimated_tokens < c0r.estimated_tokens < c1.estimated_tokens
    assert c0.estimated_tokens <= BUDGET_V5["C0"] and c0r.estimated_tokens <= BUDGET_V5["C0R"] and c1.estimated_tokens <= BUDGET_V5["C1"]
    assert c0.editable_files == c0r.editable_files == c1.editable_files == sorted(FILES)       # identical file set across arms


def test_retired_trigger_label_is_never_shown():
    c1 = V5SpecBuilder(ROOT).build(evidence(), "C1", FILES)
    assert "TRIGGER" not in c1.task_message and "i2=UNCLEAR" in c1.task_message


def test_content_hash_is_stable_and_arm_specific():
    b = V5SpecBuilder(ROOT)
    h = [b.build(evidence(), a, FILES).content_hash for a in ("C0", "C0R", "C1")]
    assert len(set(h)) == 3 and h == [b.build(evidence(), a, FILES).content_hash for a in ("C0", "C0R", "C1")]


def test_planted_ground_truth_and_marker_in_a_package_abort_the_build():
    gt5 = ROOT / "storage/benchmarks/ground_truth_v5"
    if not gt5.is_dir():
        pytest.skip("ground_truth_v5 not present")
    line = next(l[1:].strip() for p in sorted(gt5.glob("HB-*/fix.patch")) for l in p.read_text(encoding="utf-8").splitlines()
                if l.startswith("+") and not l.startswith("+++") and len(l[1:].strip()) >= 45)
    e = evidence()
    e.title = "Checkout rejected " + line
    with pytest.raises(SpecLeakError):
        V5SpecBuilder(ROOT).build(e, "C0", FILES)
    assert scan_leaks_v5("see HB-002 and BUG_MODE", ROOT)


# ---- pilot selection
def test_selection_rule_orders_by_lowest_c0_then_candidate_number():
    r = pilot_v5.select_bugs({"HB-001": {"reference_ok": True, "c0_accepted": 3, "n_valid": 4}, "HB-002": {"reference_ok": True, "c0_accepted": 1, "n_valid": 4},
                              "HB-003": {"reference_ok": True, "c0_accepted": 1, "n_valid": 4}, "HB-004": {"reference_ok": True, "c0_accepted": 0, "n_valid": 4}})
    assert r["study_runs"] and r["selected"] == ["HB-004", "HB-002", "HB-003"]


def test_ceiling_and_unvalidated_reference_are_ineligible_and_fewer_than_two_means_not_run():
    r = pilot_v5.select_bugs({"HB-001": {"reference_ok": True, "c0_accepted": 4, "n_valid": 4}, "HB-002": {"reference_ok": False, "c0_accepted": 0, "n_valid": 4},
                              "HB-003": {"reference_ok": True, "c0_accepted": 2, "n_valid": 4}, "HB-004": {"reference_ok": True, "c0_accepted": 4, "n_valid": 4}})
    assert not r["study_runs"] and r["selected"] == [] and {x["bug"]: x["eligible"] for x in r["rows"]} == {"HB-001": False, "HB-002": False, "HB-003": True, "HB-004": False}


def test_pilot_plan_is_c0_only_seeded_and_complete():
    p = pilot_v5.pilot_plan(["HB-001", "HB-002"], 4, 7)
    assert len(p) == 8 and {a for _, a, _ in p} == {"C0"} and p == pilot_v5.pilot_plan(["HB-001", "HB-002"], 4, 7) and p != pilot_v5.pilot_plan(["HB-001", "HB-002"], 4, 8)


# ---- reporter
def rec(bug, arm, accepted, study="v5_main", cat=None, flag=False, **kw):
    return {"run_id": f"{bug}-{arm}-{accepted}-{kw.get('n', 0)}", "bug": bug, "arm": arm, "study": study, "accepted": accepted, "evidence_contains_defect": flag,
            "failure_category": cat or ("ACCEPTED" if accepted else "WRONG_LOGIC"), "inr": 1.0, "plumbing_only": kw.get("plumbing_only", False)}


def test_reporter_separates_pilot_and_computes_intervals():
    recs = [rec("HB-001", "C0", i < 2, "v5_main") for i in range(10)] + [rec("HB-001", "C1", i < 8, "v5_main", flag=True) for i in range(10)] + \
           [rec("HB-001", "C0", False, "v5_pilot") for _ in range(4)]
    rep = reporter_v5.build_report_v5(recs)
    assert rep["main"]["per_arm"]["C0"]["n_attempted"] == 10 and "HB-001" in rep["pilot"] and rep["pilot"]["HB-001"]["n_attempted"] == 4
    d = rep["main"]["risk_differences_pooled"]["C1-C0"]
    assert d["difference"] == 0.6 and d["ci95"][0] < 0.6 < d["ci95"][1] and d["n"] == (10, 10)
    assert "C0R-C0" not in {k for k, v in rep["main"]["risk_differences_pooled"].items() if v}
    assert rep["main"]["stratified_by_evidence_contains_defect"]["C1/evidence_contains_defect=True"]["n_attempted"] == 10


def test_reporter_refuses_mock_records_and_unknown_studies():
    with pytest.raises(MixedRecords):
        reporter_v5.build_report_v5([rec("HB-001", "C0", True, plumbing_only=True)])
    with pytest.raises(MixedRecords):
        reporter_v5.build_report_v5([rec("HB-001", "C0", True, study="primary")])


def test_infra_failures_are_not_in_the_denominator_and_newcombe_matches_the_hand_computed_value():
    recs = [rec("HB-001", "C0", True), rec("HB-001", "C0", False, cat="INFRA_FAILURE", n=1), rec("HB-001", "C1", True), rec("HB-001", "C1", True, n=2)]
    rep = reporter_v5.build_report_v5(recs)
    assert rep["main"]["per_arm"]["C0"]["n_completed"] == 1 and rep["separate_lists"]["infra_failures"]
    nd = reporter_v5.newcombe_diff(8, 10, 2, 10)
    # hand computation of Newcombe's hybrid-score interval from the two Wilson intervals (8/10: 0.4902-0.9433, 2/10: 0.0567-0.5098):
    # lower = 0.6 - sqrt(0.3098^2 + 0.3098^2) = 0.1619, upper = 0.6 + sqrt(0.1433^2 + 0.1433^2) = 0.8027
    assert nd["difference"] == 0.6 and abs(nd["ci95"][0] - 0.1619) < 0.002 and abs(nd["ci95"][1] - 0.8027) < 0.002


def test_suggestive_rule_needs_separation_and_the_same_direction_in_every_bug():
    good = [rec(b, "C0", False, n=i) for b in ("HB-001", "HB-002") for i in range(8)] + [rec(b, "C1", True, n=i) for b in ("HB-001", "HB-002") for i in range(8)]
    assert reporter_v5.suggestive(good, "C1", "C0")["suggestive"] is True
    mixed = [rec("HB-001", "C0", False, n=i) for i in range(8)] + [rec("HB-001", "C1", True, n=i) for i in range(8)] + \
            [rec("HB-002", "C0", True, n=i) for i in range(8)] + [rec("HB-002", "C1", False, n=i) for i in range(8)]
    assert reporter_v5.suggestive(mixed, "C1", "C0")["suggestive"] is False


# ---- policy and cost model
def test_v4_policy_hash_is_unchanged_and_v5_hash_is_stable():
    frozen = json.loads((ROOT / "docs/research/ablation_freeze_2026-12-18_v4.json").read_text(encoding="utf-8"))
    assert policy_sha256() == frozen["policy"]["sha256"]
    assert policy_v5.policy_v5_sha256() == policy_v5.policy_v5_sha256() and policy_v5.policy_v5_sha256() != policy_sha256()


def test_cost_model_numbers():
    assert policy_v5.usable_budget_inr(37.44366) == 187.5563
    assert policy_v5.plan_cost_inr(0.8307, 100) == pytest.approx(124.605, abs=1e-3)           # 0.8307 x 1.5 x 100
    fits = policy_v5.plan_fits(0.8307, 100, 187.5563)
    assert fits["fits"] and policy_v5.plan_fits(0.8307, 160, 187.5563)["fits"] is False and "not Google-verified" in fits["label"]
    assert policy_v5.attempt_cost_inr(1_000_000, 0, 0.75, 3.75, 93.0431) == pytest.approx(69.782, abs=1e-3)
    cfg = policy_v5.v5_budget_config(10.0, 100.0)
    assert cfg.project_cap_inr == 250.0 and cfg.allocations_inr["v5_main"] == 100.0 and cfg.price_for("gemini-3.8-flash").is_usable() in (True, False)


# ---- attribution wiring
def test_attribution_registers_for_the_attempt_and_clears_afterwards():
    usage_log.clear_run()
    assert usage_log.current_run()["attribution"] == usage_log.UNATTRIBUTED
    with v5_hooks.attributed("v5-pilot", "HB-002", "C0R"):
        cur = usage_log.current_run()
        assert (cur["experiment_id"], cur["bug_id"], cur["arm"], cur["attribution"]) == ("v5-pilot", "HB-002", "C0R", usage_log.REGISTERED)
    assert usage_log.current_run()["attribution"] == usage_log.UNATTRIBUTED


# ---- freeze code (never executed as a freeze here)
def test_freeze_v5a_code_round_trips_without_writing_any_file(tmp_path):
    listing = lambda: sorted(p.name for p in (ROOT / "docs/research").glob("ablation_freeze*v5*"))   # noqa: E731  the owner's real v5a freeze may exist; computing must not add or change any
    before = listing()
    f = compute_freeze_v5a(ROOT)
    assert verify_freeze_v5a(f, ROOT) == [] and f["freeze_version"] == "v5a"
    f["code_sha256"]["experiment/policy_v5.py"] = "0" * 64
    assert verify_freeze_v5a(f, ROOT) == ["code_sha256.experiment/policy_v5.py"]
    assert listing() == before
