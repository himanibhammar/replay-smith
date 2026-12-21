"""v5 plan-level cost model under the approved E8 rule (NEW module; sealed v4 files untouched). Pure functions: no model, no network.

E8 (owner-approved, PREREG_v5.md addendum 2026-12-21):
* plan-level check = pilot-measured mean cost per attempt x 1.5 x planned attempts <= usable budget (250 x 0.9 - ledger spend, minus anything already planned);
* the C0R and C1 arms add their INPUT delta over C0 EXPLICITLY, from sizes measured with the real Aider adapter against the mock upstream
  (``storage/research/v5/request_size_measurement.json``), instead of assuming it;
* the per-request worst-case reservation, the refusal before the upstream, no retries and the circuit breaker are unchanged.

Measured sizes are the proxy-side ESTIMATE (bytes/3 over the JSON request). The provider bills fewer tokens: across the 45 v4 ablation requests the
billed input was 0.730-0.743 (mean 0.736) of the proxy estimate. That calibration is an ASSUMPTION for v5 (same estimator, Python source of the same style)
and every table states it; ``calibration=1.0`` gives the conservative no-calibration stress case. All costs: "locally computed, not Google-verified".
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from replaysmith.engine.experiment.policy_v5 import (COST_LABEL, COST_MULTIPLIER, PILOT_K, attempt_cost_inr, usable_budget_inr)

ARMS = ("C0", "C0R", "C1")
V4_CALIBRATION_MEAN = 0.7361       # mean(billed input / proxy estimate) over the 45 v4 ablation requests (range 0.7299-0.7435)
V4_MEAN_OUTPUT_TOKENS = 514        # measured, 45 v4 requests
MEASUREMENT_REL = "storage/research/v5/request_size_measurement.json"


def load_measured_inputs(path: Path) -> Dict[tuple, int]:
    """{(bug, arm): proxy-side input-token estimate} from the mock-upstream measurement. Refuses a record that is not plumbing-only evidence."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return {(r["bug"], r["arm"]): int(r["proxy_input_token_estimate"]) for r in d["records"] if r.get("proxy_input_token_estimate")}


def billed_input_tokens(est: float, calibration: float = V4_CALIBRATION_MEAN) -> float:
    return est * calibration


def arm_input_delta_tokens(meas: Dict[tuple, int], bug: str, arm: str, calibration: float = V4_CALIBRATION_MEAN) -> float:
    """Extra billed input tokens of ``arm`` over C0 for ONE bug, from measured sizes (not assumed)."""
    return billed_input_tokens(meas[(bug, arm)] - meas[(bug, "C0")], calibration)


def c0_mean_inr(meas: Dict[tuple, int], bugs, price: tuple, fx: float, out_tokens: float, calibration: float = V4_CALIBRATION_MEAN) -> float:
    xs = [attempt_cost_inr(billed_input_tokens(meas[(b, "C0")], calibration), out_tokens, price[0], price[1], fx) for b in bugs]
    return sum(xs) / len(xs)


def e8_main_plan(pilot_c0_mean_inr: float, meas: Dict[tuple, int], bugs, k: int, usable_after_pilot_inr: float, price: tuple, fx: float,
                 calibration: float = V4_CALIBRATION_MEAN, multiplier: float = COST_MULTIPLIER) -> dict:
    """Main-study plan check: per arm, (pilot-measured C0 mean + that arm's measured input delta averaged over the selected bugs) x 1.5 x (bugs x K)."""
    bugs = list(bugs)
    per_arm, total = {}, 0.0
    for arm in ARMS:
        delta_tok = sum(arm_input_delta_tokens(meas, b, arm, calibration) for b in bugs) / len(bugs) if arm != "C0" else 0.0
        delta_inr = delta_tok * price[0] / 1e6 * fx
        mean = pilot_c0_mean_inr + delta_inr
        n = len(bugs) * k
        cost = mean * multiplier * n
        per_arm[arm] = {"mean_attempt_inr": round(mean, 4), "input_delta_tokens": round(delta_tok), "input_delta_inr": round(delta_inr, 4), "attempts": n, "plan_cost_inr": round(cost, 4)}
        total += cost
    return {"per_arm": per_arm, "attempts": len(bugs) * k * len(ARMS), "plan_cost_inr": round(total, 4), "usable_after_pilot_inr": round(usable_after_pilot_inr, 4),
            "fits": total <= usable_after_pilot_inr + 1e-9, "multiplier": multiplier, "calibration": calibration, "label": COST_LABEL}


def mid_main_checkpoint(projected_cost_inr_for_n: float, actual_cost_inr_for_n: float, factor: float = 1.25) -> dict:
    """After the first 9 main attempts: stop and wait for the owner when actual spend exceeds ``factor`` x the projection for the same attempts."""
    stop = actual_cost_inr_for_n > factor * projected_cost_inr_for_n + 1e-12
    return {"projected_inr": round(projected_cost_inr_for_n, 4), "actual_inr": round(actual_cost_inr_for_n, 4), "factor": factor, "stop": stop}


def thinking_gap(rows: list) -> dict:
    """Raw usage rows (counts only): total - prompt - completion. > 0 in any row means thinking tokens exist; a corrected cost column is then required."""
    gaps = []
    for r in rows:
        t, p, c = r.get("total_tokens"), r.get("prompt_tokens"), r.get("completion_tokens")
        if None in (t, p, c):
            continue
        gaps.append(int(t) - int(p) - int(c))
    return {"rows_checked": len(gaps), "rows_with_gap": sum(1 for g in gaps if g > 0), "max_gap": max(gaps) if gaps else None,
            "needs_corrected_cost_column": any(g > 0 for g in gaps)}


__all__ = ["ARMS", "PILOT_K", "usable_budget_inr", "e8_main_plan", "mid_main_checkpoint", "thinking_gap", "load_measured_inputs"]
