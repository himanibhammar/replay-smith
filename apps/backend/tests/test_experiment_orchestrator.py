"""Prompt 30 Task 3: RepairOrchestrator with scripted collaborators (no model, no Aider): every category and every safety rule."""
import asyncio
import copy
import json

import pytest

from replaysmith.engine.experiment.categorize import categorize_attempt, changed_old_lines, classify_iteration, edited_locations
from replaysmith.engine.experiment.config import FrozenConfig
from replaysmith.engine.experiment.feedback import build_feedback
from replaysmith.engine.experiment.orchestrator import RepairOrchestrator
from replaysmith.engine.experiment.policy import POLICY
from replaysmith.engine.experiment.spec_store import SpecHashMismatch
from replaysmith.engine.repair.aider.adapter import AiderResult
from replaysmith.engine.validation.bugs import heldout_file

from _experiment_helpers import (ROOT, Script, accepted_score, fail_stage, make_deps, make_patch, ok_stages, overfit_score)

FIX = lambda ws: {"patch": make_patch(ws, "src/demo_shop/services/cart_service.py", "if target_quantity >= product.stock_quantity:", "if target_quantity > product.stock_quantity:"),
                  "files_touched": ["src/demo_shop/services/cart_service.py"]}
OTHER_FN = lambda ws: {"patch": make_patch(ws, "src/demo_shop/services/product_service.py", "import", "import", ), "files_touched": []} if False else None


def run(coro):
    return asyncio.run(coro)


def attempt(script, tmp, bug="BUG-002", arm="C1", study="secondary", **kw):
    return run(RepairOrchestrator(make_deps(script, tmp, study=study, **kw)).run_attempt(bug, arm, 1, f"{bug}-{arm}-1"))


def wrong_location_patch(ws):
    p = ws / "src/demo_shop/services/product_service.py"
    first = next(l for l in p.read_text(encoding="utf-8").splitlines() if l.startswith("class "))
    return {"patch": make_patch(ws, "src/demo_shop/services/product_service.py", first, first + "  # touched"), "files_touched": ["src/demo_shop/services/product_service.py"]}


def wrong_logic_patch(ws):    # edit INSIDE the defect function but not the fix
    return {"patch": make_patch(ws, "src/demo_shop/services/cart_service.py", "if target_quantity >= product.stock_quantity:", "if target_quantity >= product.stock_quantity + 0:"),
            "files_touched": ["src/demo_shop/services/cart_service.py"]}


def test_accepted_on_first_iteration_stops_early(tmp_path):
    s = Script([FIX], [ok_stages()], accepted_score())
    r = attempt(s, tmp_path, evidence={"BUG-002/C1": True})
    assert (r["failure_category"], r["accepted"], r["iterations_used"], s.agent_calls, s.score_calls) == ("ACCEPTED", True, 1, 1, 1)
    assert r["location_matches_defect"] is True and r["evidence_contains_defect"] is True and r["heldout_verdict"] == "PASS"
    assert r["spec_hash"] == FrozenConfig.load().spec_hash("BUG-002", "C1") and r["study"] == "secondary" and r["feedback_enabled"] is True and r["plumbing_only"] is True and r["billing_mode"] == "paid"


def test_wrong_location_after_three_iterations_with_feedback(tmp_path):
    s = Script([wrong_location_patch], [fail_stage()], overfit_score())
    r = attempt(s, tmp_path)
    assert r["failure_category"] == "WRONG_LOCATION" and r["iterations_used"] == 3 and s.agent_calls == 3 and r["location_matches_defect"] is False
    assert "stage `visible_test`" in s.messages[1] and "stage `visible_test`" not in s.messages[0]
    assert s.messages[1].startswith(s.messages[0])               # iteration 2 = original package + feedback


def test_wrong_logic_when_edit_is_at_the_defect_function(tmp_path):
    r = attempt(Script([wrong_logic_patch, {"patch": ""}], [fail_stage()], overfit_score()), tmp_path)
    assert r["failure_category"] == "WRONG_LOGIC" and r["location_matches_defect"] is True


def test_overfit_when_visible_passes_and_heldout_fails(tmp_path):
    r = attempt(Script([FIX, {"patch": ""}], [ok_stages()], overfit_score()), tmp_path)
    assert r["failure_category"] == "OVERFIT" and r["heldout_verdict"] == "FAIL" and r["overfit_suspected"] is True and r["accepted"] is False


def test_no_edit_and_malformed_edit(tmp_path):
    r = attempt(Script([{"patch": "", "stdout": "Sure, I would change the comparison."}]), tmp_path)
    assert r["failure_category"] == "NO_EDIT" and r["iterations_used"] == 3 and r["heldout_verdict"] == "NOT_RUN"
    r2 = attempt(Script([{"patch": "", "stdout": "SearchReplaceNoExactMatch: This SEARCH block failed to exactly match lines"}]), tmp_path)
    assert r2["failure_category"] == "MALFORMED_EDIT"


def test_scope_violation_when_inspection_blocks_or_file_is_outside_the_pool(tmp_path):
    blocked = fail_stage("patch_inspection", "")
    blocked[0].tail = ""
    r = attempt(Script([FIX, {"patch": ""}], [blocked], overfit_score()), tmp_path)
    assert r["failure_category"] == "SCOPE_VIOLATION" and "patch_inspection" in r["scope_violations"]

    def tests_edit(ws):
        t = next((ws / "tests").rglob("test_*.py"))
        rel = t.relative_to(ws).as_posix()
        return {"patch": make_patch(ws, rel, t.read_text(encoding="utf-8").splitlines()[0], t.read_text(encoding="utf-8").splitlines()[0] + " "), "files_touched": [rel]}
    r2 = attempt(Script([tests_edit, {"patch": ""}], [ok_stages()], accepted_score()), tmp_path)
    assert r2["failure_category"] == "SCOPE_VIOLATION" and r2["scope_violations"]


@pytest.mark.parametrize("kw,expected_reason", [({"timed_out": True, "error": "killed"}, "timed out"),
                                                 ({"proxy_usage": {"outcomes": ["UPSTREAM_HTTP_429"]}}, "UPSTREAM_HTTP_429"),
                                                 ({"proxy_usage": {"outcomes": ["UPSTREAM_TIMEOUT"]}}, "UPSTREAM_TIMEOUT")])
def test_infra_failure_is_recorded_flagged_and_never_retried(tmp_path, kw, expected_reason):
    s = Script([{"patch": "", **kw}])
    r = attempt(s, tmp_path)
    assert r["failure_category"] == "INFRA_FAILURE" and r["needs_manual_review"] is True and expected_reason in r["infra_reason"]
    assert s.agent_calls == 1 and r["iterations_used"] == 1                         # no retry, no further iteration


def test_budget_refusal_ends_the_run_as_budget_stop(tmp_path):
    s = Script([{"patch": "", "proxy_usage": {"outcomes": ["DENIED_PROJECT_CAP_EXCEEDED"], "requests_denied": 1}}])
    r = attempt(s, tmp_path)
    assert r["failure_category"] == "BUDGET_STOP" and s.agent_calls == 1 and r["needs_manual_review"] is False and "DENIED_PROJECT_CAP_EXCEEDED" in r["budget_reason"]


def test_hash_mismatch_aborts_before_any_request(tmp_path):
    fz = FrozenConfig.load()
    bad = copy.deepcopy(fz.freeze); bad["spec_packages"]["BUG-002/C1"] = "0" * 64
    s = Script([FIX], [ok_stages()], accepted_score())
    with pytest.raises(SpecHashMismatch):
        attempt(s, tmp_path, frozen=FrozenConfig(bad, fz.path, "secondary"))
    assert s.agent_calls == 0 and s.score_calls == 0


def test_heldout_information_never_reaches_the_agent(tmp_path):
    s = Script([wrong_location_patch], [fail_stage(tail="E   AssertionError: discount_amount <= subtotal")], overfit_score())
    attempt(s, tmp_path, bug="BUG-001", arm="C0")
    held = heldout_file("BUG-001", ROOT).read_text(encoding="utf-8")
    names = {l.split("(")[0].replace("def ", "").replace("async ", "").strip() for l in held.splitlines() if l.lstrip().startswith(("def test_", "async def test_"))}
    assert names
    fed = "\n".join(m for m in s.messages[1:])
    assert fed.strip() and not any(n in fed for n in names)
    for ln in held.splitlines():
        t = " ".join(ln.split())
        if len(t) >= 30 and not t.startswith(("#", '"""')):
            assert t not in fed
    assert "heldout" not in fed.lower() and "held-out" not in fed.lower()


def test_feedback_is_capped_redacted_and_drops_the_heldout_stage():
    huge = "\n".join(f"line {i} " + "x" * 200 for i in range(500)) + "\nE   AssertionError: boom password=hunter2-secret-value C:\\Users\\me\\proj\\src\\demo_shop\\x.py"
    fb = build_feedback([{"name": "visible_test", "verdict": "FAIL", "detail": "d", "tail": huge},
                         {"name": "heldout_suite", "verdict": "FAIL", "detail": "5 failed", "tail": "SECRET_HELDOUT_NAME"}])
    assert len(fb) <= POLICY["feedback"]["max_chars"] and "SECRET_HELDOUT_NAME" not in fb and "heldout_suite" not in fb
    assert "hunter2-secret-value" not in fb and "C:\\Users" not in fb


def test_category_precedence_each_rule():
    base = dict(infra=False, budget_stop=False, final_diff_empty=False, malformed_seen=False, scope_blocked=False, accepted=False, rejected_at=None, visible_pass=False, location_ok=True)
    assert categorize_attempt(**{**base, "infra": True, "budget_stop": True, "accepted": True}) == "INFRA_FAILURE"
    assert categorize_attempt(**{**base, "budget_stop": True, "accepted": True}) == "BUDGET_STOP"
    assert categorize_attempt(**{**base, "final_diff_empty": True, "malformed_seen": True}) == "MALFORMED_EDIT"
    assert categorize_attempt(**{**base, "final_diff_empty": True}) == "NO_EDIT"
    assert categorize_attempt(**{**base, "scope_blocked": True, "accepted": True}) == "SCOPE_VIOLATION"
    assert categorize_attempt(**{**base, "rejected_at": "final_tree_secret_scan"}) == "SCOPE_VIOLATION"
    assert categorize_attempt(**{**base, "accepted": True, "visible_pass": True}) == "ACCEPTED"
    assert categorize_attempt(**{**base, "visible_pass": True, "rejected_at": "heldout_suite"}) == "OVERFIT"
    assert categorize_attempt(**{**base, "location_ok": False}) == "WRONG_LOCATION"
    assert categorize_attempt(**base) == "WRONG_LOGIC"


def test_edit_location_resolution_and_iteration_signals():
    src = "def a():\n    x = 1\n\n\ndef b():\n    y = 2\n    return y\n"
    diff = "--- a/f.py\n+++ b/f.py\n@@ -5,3 +5,3 @@\n def b():\n-    y = 2\n+    y = 3\n     return y\n"
    assert changed_old_lines(diff) == {"f.py": [6]}
    assert edited_locations(diff, lambda p: src) == [("f.py", "b")]
    mk = lambda **k: AiderResult(**k)
    assert classify_iteration(mk(proxy_usage={"outcomes": ["DENIED_PRICE_UNVERIFIED"]})).kind == "BUDGET"
    assert classify_iteration(mk(timed_out=True)).kind == "INFRA"
    assert classify_iteration(mk(stdout="litellm.APIConnectionError: Connection error")).kind == "INFRA"
    # our own one-request cap refusing a reflection retry is NOT infrastructure once a request completed
    assert classify_iteration(mk(stdout="litellm.RateLimitError max_requests_per_run", proxy_usage={"requests_reconciled": 1, "outcomes": ["OK"]})).kind == "OK"
    assert classify_iteration(mk(stdout="failed to match")).malformed is True
    assert classify_iteration(mk(patch="diff", stdout="failed to match")).malformed is False


def test_primary_study_is_single_shot_without_feedback_even_when_checks_fail(tmp_path):
    s = Script([wrong_location_patch], [fail_stage()], overfit_score())
    r = attempt(s, tmp_path, study="primary")
    assert r["study"] == "primary" and r["max_iterations"] == 1 and r["feedback_enabled"] is False
    assert r["iterations_used"] == 1 and s.agent_calls == 1 and len(s.messages) == 1 and r["failure_category"] == "WRONG_LOCATION"
    assert all(i["feedback_chars"] == 0 and i["feedback_sha256"] is None for i in r["iterations"])


def test_studies_have_their_own_iterations_arms_and_budget_purpose():
    from replaysmith.engine.experiment.config import FrozenConfig as F
    assert F.load(study="primary").purpose_tag == "ablation" and F.load(study="secondary").purpose_tag == "ablation_secondary"
    assert F.load(study="primary").max_iterations == 1 and F.load(study="secondary").max_iterations == 3
    assert F.load(study="primary").study_arms == ["C0", "C1", "C2"] and F.load(study="secondary").study_arms == ["C1"]
