"""The iteration / feedback / failure policy (protocol addendum v3, 2026-12-18) as ONE canonical object.

Its canonical-JSON sha256 is part of the frozen configuration (ablation_freeze v3), so any change here is a visible protocol change.
Everything the orchestrator and runner enforce is read from this object (or from the frozen freeze file), not from scattered constants.
"""
from __future__ import annotations

import hashlib
import json

POLICY_VERSION = "v3-2026-12-18"

# agent-visible stages of ValidationEngine (everything except the evaluator-only held-out suite)
AGENT_VISIBLE_STAGES = ["patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan"]
HELDOUT_STAGE = "heldout_suite"

# precedence: the FIRST matching rule decides the category (documented and tested in categorize.py)
CATEGORY_PRECEDENCE = [
    "INFRA_FAILURE",     # proxy/upstream/Docker/Aider crash/timeouts/rate limit (never budget refusals)
    "BUDGET_STOP",       # the budget proxy refused (402 budget_*): worst case would exceed cap/allocation, price unverified/expired
    "MALFORMED_EDIT",    # empty final diff and the model's edit could not be applied
    "NO_EDIT",           # empty final diff and the model produced no edit block
    "SCOPE_VIOLATION",   # patch inspection blocked the diff (scope, size, secrets, denied constructs) or files outside the editable pool
    "ACCEPTED",          # every ValidationEngine stage passed, held-out included
    "OVERFIT",           # all agent-visible checks pass at the end, held-out fails
    "WRONG_LOCATION",    # visible checks fail and the edited file or function differs from the evaluator-side defect location
    "WRONG_LOGIC",       # visible checks fail and the edit is at the defect location
]

POLICY = {
    "version": POLICY_VERSION,
    "workspace": "fresh isolated agent workspace per attempt via build_agent_workspace (guard-checked); never reused",
    "task_package": "frozen C0/C1/C2 package; its content hash must equal the frozen hash or the run aborts before any request",
    "max_iterations": 3,
    "max_requests_per_iteration": 1,
    "iteration_timeout_s": 240,
    "attempt_wall_clock_limit_s": 900,
    "validation_mode": "docker",
    "purpose_tag": "ablation",
    "proxy": {"max_tokens_ceiling": 4096, "request_deadline_s": 120, "max_consecutive_failures": 2, "one_proxy_and_token_per_attempt": True},
    "agent_visible_checks": AGENT_VISIBLE_STAGES,
    "stop_iterating_when": "all agent-visible checks pass",
    "feedback": {
        "contents": ["failing stage name", "failing assertion line", "last lines of the failing output", "verdict"],
        "tail_lines_max": 15,
        "max_chars": 1500,
        "redaction": "secret scrubber + credential patterns; paths shortened to workspace-relative",
        "heldout_in_feedback": False,
    },
    "heldout": {"runs": "exactly once, evaluator-side, after the agent has stopped", "used_for": "scoring only (accepted, overfit_suspected)"},
    "final_patch": "cumulative diff against the baseline commit at the moment the agent stopped, or after iteration 3, whichever is first",
    "rerun": "never automatic; manual only with --allow-rerun RUN_ID --reason; the original record is kept and linked",
    "infra_failure": "recorded as INFRA_FAILURE, flagged for manual review, never retried",
    "records": "hashes and counts only: prompts and model replies are not stored",
    "category_precedence": CATEGORY_PRECEDENCE,
}


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def policy_sha256() -> str:
    return hashlib.sha256(canonical(POLICY).encode("utf-8")).hexdigest()
