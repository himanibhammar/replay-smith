"""v5 policy object and cost model (PROPOSAL until the owner approves it and a v5a/v5b freeze is written).

New module: the v4 policy (``experiment/policy.py``, sealed by the v4 freeze) is not edited. Differences from v4, in plain words:
* arms are C0, C0R, C1 (C2 stays in the v4 code but is not planned);
* two studies: a C0-only calibration pilot and the main study, both single-shot (one request per attempt, no feedback);
* the application cap is INR 250 for the whole project with a 10% safety margin; remaining usable budget is computed from the ledger;
* the PLAN-level check uses the pilot-MEASURED mean cost x 1.5 x attempts (the 1.5 covers the unresolved thinking-token question and
  context growth). This replaces the v4 plan-level rule "worst-case reservation x attempts <= allocation", which fails for any plan
  above about 49 attempts at INR 2.9 per reservation although the measured cost is about INR 0.83 per attempt. Per-request protection is
  unchanged: the budget manager still reserves the worst case of every call against the remaining budget and refuses before the upstream.
All costs are "locally computed, not Google-verified".
"""
from __future__ import annotations

import hashlib
import json
from typing import Optional

POLICY_V5_VERSION = "v5-proposal-2026-12-20"
ARMS = ("C0", "C0R", "C1")
PROJECT_CAP_INR = 250.0
SAFETY_MARGIN_FRACTION = 0.10
COST_MULTIPLIER = 1.5                      # conservative until the thinking-token question is resolved
PILOT_K = 4
COST_LABEL = "locally computed, not Google-verified"

STUDIES_V5 = {
    "v5_pilot": {"label": "calibration pilot (C0 only, never pooled)", "arms": ["C0"], "k": PILOT_K, "max_iterations": 1, "feedback": False,
                 "purpose_tag": "v5_pilot", "inferential": False},
    "v5_main": {"label": "main (single-shot, arms C0/C0R/C1)", "arms": list(ARMS), "k": None, "max_iterations": 1, "feedback": False,
                "purpose_tag": "v5_main", "inferential": True},
}

POLICY_V5 = {
    "version": POLICY_V5_VERSION,
    "supersedes": "none (v4 stays valid for the v4 study only; v5 results are never pooled with v4)",
    "studies": STUDIES_V5,
    "arms": list(ARMS),
    "workspace": "v5 builder from demo-shop-l: no seeded-bug gate, no annotations, single-commit history, runtime-derived leak scan before every attempt",
    "editable_files": "fixed per bug, identical across arms, defect files plus at least three non-defective neighbours, recorded with a hash",
    "max_requests_per_iteration": 1,
    "validation_mode": "docker",
    "cost": {"project_cap_inr": PROJECT_CAP_INR, "safety_margin_fraction": SAFETY_MARGIN_FRACTION, "multiplier": COST_MULTIPLIER, "label": COST_LABEL,
             "plan_check": "measured_mean_inr x multiplier x attempts <= usable budget (cap x (1 - margin) - ledger spend)",
             "runtime_check": "unchanged: worst-case reservation per request against the remaining budget, refuse before the upstream"},
    "rerun": "never automatic; manual only with --allow-rerun RUN_ID --reason",
    "infra_failure": "recorded, flagged for manual review, never retried",
}


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def policy_v5_sha256() -> str:
    return hashlib.sha256(canonical(POLICY_V5).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------------------ cost model
def usable_budget_inr(spent_inr: float, cap_inr: float = PROJECT_CAP_INR, margin: float = SAFETY_MARGIN_FRACTION) -> float:
    """cap x (1 - margin) - spent. Example: 250 x 0.9 - 37.44 = 187.56."""
    return round(cap_inr * (1.0 - margin) - spent_inr, 4)


def attempt_cost_inr(input_tokens: float, output_tokens: float, in_usd_per_mtok: float, out_usd_per_mtok: float, fx: float) -> float:
    """Output tokens include any thinking tokens (the verified price has no separate thinking price)."""
    return (input_tokens * in_usd_per_mtok + output_tokens * out_usd_per_mtok) / 1e6 * fx


def plan_attempts(arms: int, bugs: int, k: int) -> int:
    return arms * bugs * k


def plan_cost_inr(mean_attempt_inr: float, attempts: int, multiplier: float = COST_MULTIPLIER) -> float:
    return round(mean_attempt_inr * multiplier * attempts, 4)


def plan_fits(mean_attempt_inr: float, attempts: int, usable_inr: float, multiplier: float = COST_MULTIPLIER, already_planned_inr: float = 0.0) -> dict:
    cost = plan_cost_inr(mean_attempt_inr, attempts, multiplier)
    return {"attempts": attempts, "plan_cost_inr": cost, "usable_inr": round(usable_inr - already_planned_inr, 4), "fits": cost <= usable_inr - already_planned_inr + 1e-9,
            "label": COST_LABEL}


def v5_budget_config(spent_pilot_alloc_inr: Optional[float] = None, main_alloc_inr: Optional[float] = None):
    """The verified price entry with the v5 cap and soft allocations (purposes ``v5_pilot`` and ``v5_main``)."""
    from replaysmith.engine.budget.config import gemini_budget_config
    cfg = gemini_budget_config()
    cfg.project_cap_inr = PROJECT_CAP_INR
    cfg.safety_margin_fraction = SAFETY_MARGIN_FRACTION
    alloc = {"smoke": 10.0, "reserve": 10.0}
    if spent_pilot_alloc_inr is not None:
        alloc["v5_pilot"] = spent_pilot_alloc_inr
    if main_alloc_inr is not None:
        alloc["v5_main"] = main_alloc_inr
    cfg.allocations_inr = alloc
    return cfg
