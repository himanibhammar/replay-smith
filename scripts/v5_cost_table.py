"""Evaluator-side cost table for the v5 plan (no model, no network). Every number is an ESTIMATE, labelled 'locally computed, not Google-verified'.

Per-attempt input tokens = tokens of the files given to Aider (project estimator, bytes/3) + the task package (budget CEILING per arm, or the measured size
from storage/research/v5/pipeline when it exists) + a fixed Aider overhead assumption. Output tokens = the v4 measured mean per request, with a 2x sensitivity
(multi-file edits are longer). Prices and FX are the frozen entries in budget/config.py (intro price until 2026-12-31; Google lists 2x from 2027-01-01).
The remaining budget is read from the append-only ledger. Nothing is written to the ledger.

    python scripts/v5_cost_table.py [--out docs/research/V5_COST_PLAN.md]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))
from replaysmith.engine.budget.config import GEMINI_MODEL, gemini_budget_config      # noqa: E402
from replaysmith.engine.budget.tokens import estimate_tokens                         # noqa: E402
from replaysmith.engine.experiment import policy_v5 as P                              # noqa: E402
from replaysmith.engine.repair.spec_builder_v5 import BUDGET_V5                       # noqa: E402
from replaysmith.engine.validation.v5_registry import EDITABLE_FILES                  # noqa: E402

AIDER_OVERHEAD_TOKENS = 2000        # ASSUMPTION: Aider system prompt + edit-format instructions + chat framing (not measured separately)
LEDGER = ROOT / "storage/budget/ledger/ledger.jsonl"


def ledger_spend_and_v4_means():
    rows = [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]
    rec = [r for r in rows if r.get("kind") == "reconcile"]
    abl = [r for r in rec if r.get("purpose") == "ablation"]
    spent = sum(r.get("cost_inr", 0) for r in rec)
    return rec, abl, spent


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=None); a = ap.parse_args()
    rec, abl, spent = ledger_spend_and_v4_means()
    v4_in = sum(r.get("input_tokens", 0) for r in abl) / len(abl); v4_out = sum(r.get("output_tokens", 0) for r in abl) / len(abl)
    v4_cost = sum(r.get("cost_inr", 0) for r in abl) / len(abl)
    cfg = gemini_budget_config(); pr = cfg.price_for(GEMINI_MODEL); fx = cfg.fx.usd_to_inr
    usable = P.usable_budget_inr(spent)
    measured = {}
    pdir = ROOT / "storage/research/v5/pipeline"
    for bug, files in EDITABLE_FILES.items():
        ft = sum(estimate_tokens((ROOT / "demo-shop-l" / f).read_text(encoding="utf-8")) for f in files)
        arms = {}
        for arm in P.ARMS:
            f = pdir / f"{bug}_specs.json"
            size = None
            if f.exists():
                size = json.loads(f.read_text(encoding="utf-8")).get("specs", {}).get(arm, {}).get("estimated_tokens")
            arms[arm] = size if size is not None else BUDGET_V5[arm]
        measured[bug] = {"file_tokens": ft, "spec_tokens": arms, "spec_source": "measured" if (pdir / f"{bug}_specs.json").exists() else "budget ceiling"}
    out = {"label": P.COST_LABEL, "ledger_spent_inr": round(spent, 5), "usable_inr": usable, "v4_mean_input": round(v4_in), "v4_mean_output": round(v4_out), "v4_mean_inr": round(v4_cost, 4),
           "fx": fx, "price_intro_usd": [pr.input_usd_per_mtok, pr.output_usd_per_mtok], "bugs": measured, "aider_overhead_tokens": AIDER_OVERHEAD_TOKENS}

    def per_attempt(bug, arm, price_mult, out_mult):
        m = measured[bug]; i = m["file_tokens"] + m["spec_tokens"][arm] + AIDER_OVERHEAD_TOKENS; o = v4_out * out_mult
        return P.attempt_cost_inr(i, o, pr.input_usd_per_mtok * price_mult, pr.output_usd_per_mtok * price_mult, fx)

    def mean_over(bugs, arms, price_mult, out_mult):
        xs = [per_attempt(b, a, price_mult, out_mult) for b in bugs for a in arms]
        return sum(xs) / len(xs)
    bugs = sorted(measured)
    rows = []
    for price_label, pm in (("intro price (to 2026-12-31)", 1.0), ("2027 price (2x)", 2.0)):
        for out_label, om in (("output = v4 mean", 1.0), ("output = 2x v4 mean", 2.0)):
            pil_mean = mean_over(bugs, ["C0"], pm, om)
            pilot = P.plan_fits(pil_mean, len(bugs) * P.PILOT_K, usable)
            for k in (4, 5, 6, 7):
                n = 3 * 3 * k
                main_mean = mean_over(bugs[:3], P.ARMS, pm, om)
                m = P.plan_fits(main_mean, n, usable, already_planned_inr=pilot["plan_cost_inr"])
                rows.append({"price": price_label, "output": out_label, "K": k, "pilot_attempts": pilot["attempts"], "pilot_cost_inr": pilot["plan_cost_inr"],
                             "main_attempts": n, "main_mean_inr": round(main_mean, 3), "main_cost_inr": m["plan_cost_inr"], "total_inr": round(pilot["plan_cost_inr"] + m["plan_cost_inr"], 2),
                             "usable_inr": usable, "fits": m["fits"]})
    out["rows"] = rows
    print(json.dumps(out, indent=1)[:200000])
    if a.out:
        L = ["# v5 cost plan (estimates; " + P.COST_LABEL + ")", "",
             f"Ledger spend so far INR {spent:.2f}; usable budget = 250 x 0.9 - spent = INR {usable:.2f}. v4 measured mean per attempt INR {v4_cost:.4f} "
             f"({v4_in:.0f} input / {v4_out:.0f} output tokens per request). Multiplier {P.COST_MULTIPLIER} on every plan cost. Aider overhead assumed {AIDER_OVERHEAD_TOKENS} tokens (not measured).", "",
             "| bug | file tokens | C0 | C0R | C1 | spec sizes from |", "|---|---|---|---|---|---|"]
        for b in bugs:
            m = measured[b]; L.append(f"| {b} | {m['file_tokens']} | {m['spec_tokens']['C0']} | {m['spec_tokens']['C0R']} | {m['spec_tokens']['C1']} | {m['spec_source']} |")
        L += ["", "| price | output | K | pilot (n, INR) | main (n, INR) | total INR | usable | fits |", "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            L.append(f"| {r['price']} | {r['output']} | {r['K']} | {r['pilot_attempts']}, {r['pilot_cost_inr']} | {r['main_attempts']}, {r['main_cost_inr']} | {r['total_inr']} | {r['usable_inr']} | {'yes' if r['fits'] else 'NO'} |")
        Path(a.out).write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
