"""PR package for the demo: two-commit plan, body content, leak check. No network, no push, no model."""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from replaysmith.demo import pr_package as PR

ROOT = Path(__file__).resolve().parents[3]
VAL = {"verdict": "ACCEPTED", "stages": {k: "PASS" for k in PR.VALIDATION_ORDER}}
REP = {"origin": "real", "model": "m", "cost_inr": 0.825036, "input_tokens": 7933, "output_tokens": 778, "thinking_tokens": 0, "patch_summary": {"files": ["a.py"], "added": 2, "removed": 2, "sha256": "ab" * 32}}
RP = {"buggy": {"http_status": 409, "failing_path": "/api/v1/cart/items", "fingerprint_short": "abc123"}}
EV = {"estimated_tokens": 885, "sections": ["ticket"], "leak_scan": "clean"}
AN = {"regression_test": {"steps": 5, "buggy_runs_failed": 5, "fixed_runs_passed": 5}, "localization": {"top1": "f.py:10", "top_tie_group": 3}}


def plan(**kw):
    a = dict(scenario="hb002", title="Cannot add items", branch="replaysmith/demo-hb002-261221120000", has_test=True, has_patch=True, origin="real")
    a.update(kw)
    return PR.build_plan(**a)


def test_branch_name_format_and_validation():
    b = PR.branch_name("hb002", datetime(2026, 12, 21, 11, 5, 32, tzinfo=timezone.utc))
    assert b == "replaysmith/demo-hb002-261221110532"
    for bad in ("../x", "HB 2", ""):
        with pytest.raises(ValueError):
            PR.branch_name(bad)


def test_two_commits_test_first_then_patch_and_the_ci_expectation():
    p = plan()
    assert [c["kind"] for c in p["commits"]] == ["regression_test", "patch"]
    assert [c["ci_expected"] for c in p["commits"]] == ["red", "green"]
    assert p["commits"][0]["add"][0]["dest"] == "tests/regression/test_replaysmith_hb002.py" and "patch" not in p["commits"][0]
    assert p["dry_run"] is True and p["human_line"] == "AI-generated; human review required; ReplaySmith never merges."


def test_a_mock_or_unaccepted_run_has_no_patch_commit():
    p = plan(has_patch=False, origin="mock")
    assert [c["kind"] for c in p["commits"]] == ["regression_test"] and "evaluator-side" in p["note"]


def test_body_has_evidence_seven_stages_cost_label_risks_and_the_human_line():
    b = PR.render_body(title="T", label="AI-generated patch (model: m)", replay=RP, evidence=EV, analysis=AN, repair=REP, validation=VAL, plan=plan(), accepted=True)
    for k in PR.VALIDATION_ORDER:
        assert f"| {k.replace('_', ' ')} | PASS |" in b
    assert "locally computed, not Google-verified" in b and "INR 0.825" in b
    assert "AI-generated; human review required; ReplaySmith never merges." in b and "## Risks" in b and "weaker isolation than Docker" in b
    assert "no claim is made that ReplaySmith evidence improves repair" in b.lower() or "No claim is made that ReplaySmith evidence improves repair" in b
    assert "Needs human review" in b and "nothing was pushed" in b


def test_a_rejected_patch_is_marked_do_not_merge():
    v = dict(VAL, verdict="REJECTED_SCOPE"); v["stages"] = dict(VAL["stages"], independent_suite="FAIL")
    b = PR.render_body(title="T", label="x", replay=RP, evidence=EV, analysis=AN, repair=REP, validation=v, plan=plan(has_patch=False), accepted=False)
    assert "do not merge" in b and "| independent suite | FAIL |" in b


def test_write_package_files_and_check_clean(tmp_path):
    t = tmp_path / "rt.py"; t.write_text("def test_x():\n    assert True\n", encoding="utf-8")
    rels = PR.write_package(tmp_path, plan=plan(), body="body\n", regression_test=t, patch_text="diff --git a/x b/x\n")
    assert set(rels) == {"pr/PR_BODY.md", "pr/branch.txt", "pr/regression_test.py", "pr/patch.diff", "pr/plan.json"}
    assert json.loads((tmp_path / "pr" / "plan.json").read_text(encoding="utf-8"))["branch"].startswith("replaysmith/demo-hb002-")
    assert PR.check_clean({"PR_BODY.md": "body", "patch.diff": "diff --git a/x b/x\n"}, ROOT) == []


@pytest.mark.parametrize("text", ["key AIza" + "A" * 35, "C:\\Users\\someone\\x", "token ghp_" + "a" * 36])
def test_check_clean_refuses_keys_and_user_paths(text):
    assert PR.check_clean({"PR_BODY.md": text}, ROOT)
