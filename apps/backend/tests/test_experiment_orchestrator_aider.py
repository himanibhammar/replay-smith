"""Prompt 30 Task 3, integration: real Aider (isolated venv) + budget proxy + LOCAL mock upstream. No hosted model."""
import asyncio

import pytest

from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.upstreams import mock_upstream
from replaysmith.engine.experiment.orchestrator import RepairOrchestrator

from _experiment_helpers import ROOT, Script, make_deps, ok_stages

AIDER_PY = ROOT / "storage" / "tools" / "aider-venv" / "Scripts" / "python.exe"
pytestmark = pytest.mark.skipif(not AIDER_PY.exists(), reason="isolated Aider venv not installed")

BAD_EDIT = ("src/demo_shop/services/cart_service.py\n```python\n<<<<<<< SEARCH\ndef nothing_like_this():\n    pass\n=======\ndef x():\n    pass\n"
            ">>>>>>> REPLACE\n```\n")


def run_attempt(deps, bug="BUG-002", arm="C1"):
    return asyncio.run(RepairOrchestrator(deps).run_attempt(bug, arm, 1, "it-1"))


def test_malformed_edit_costs_exactly_one_request_per_iteration(tmp_path):
    up = MockUpstream([{"content": BAD_EDIT, "usage": {"prompt_tokens": 3000, "completion_tokens": 60}}]).start()
    try:
        s = Script([], [ok_stages()])
        deps = make_deps(s, tmp_path, upstream=mock_upstream(up.url), study="secondary")
        deps.agent_factory = None                                  # real Aider
        r = run_attempt(deps)
    finally:
        up.stop()
    assert r["failure_category"] == "MALFORMED_EDIT", r["failure_category"]
    assert r["iterations_used"] == 3 and r["proxy_request_count"] == 3 and len(up.requests) == 3     # never more than 1 per iteration
    assert all(i["requests_reconciled"] <= 1 for i in r["iterations"])
    assert r["heldout_verdict"] == "NOT_RUN" and r["final_diff_sha256"] is None and r["plumbing_only"] is True


def test_budget_refusal_ends_the_run_as_budget_stop_without_reaching_the_upstream(tmp_path):
    up = MockUpstream([{"content": BAD_EDIT}]).start()
    try:
        deps = make_deps(Script([], [ok_stages()]), tmp_path, cap=0.05, upstream=mock_upstream(up.url), study="secondary")   # INR 0.05: worst case can never fit
        deps.agent_factory = None
        r = run_attempt(deps)
    finally:
        up.stop()
    assert r["failure_category"] == "BUDGET_STOP" and r["iterations_used"] == 1 and len(up.requests) == 0
    assert r["refusals"] >= 1 and "DENIED_PROJECT_CAP_EXCEEDED" in r["budget_reason"] and r["needs_manual_review"] is False
