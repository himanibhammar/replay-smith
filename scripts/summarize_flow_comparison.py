"""Summarise a seven-variant comparison directory (results.jsonl, flow_scores.jsonl, meta.json), per id regime, as pre-registered in PREREG_method_v2.md.

Per workflow ProbDD = median of its reps. Paired two-sided Wilcoxon signed-rank (A minus B; NEGATIVE = A lower). Descriptive: no multiplicity correction.
Also evaluates the pre-registered adoption rule for ReplayDD v2 (dev) / its replication (final). Workflows that a variant could not replay at all
(`not_evaluable.jsonl`) are listed separately, never dropped silently.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize_minimization_comparison import collapse, describe, paired            # noqa: E402

V = ["replaydd_v1", "replaydd_v2", "ddmin", "ddmin_pinned", "probdd", "cdd_lite_v1", "cdd_lite_v2"]
PAIRS = [("replaydd_v2", "replaydd_v1"), ("replaydd_v2", "cdd_lite_v2"), ("cdd_lite_v2", "cdd_lite_v1"), ("replaydd_v1", "ddmin_pinned"),
         ("ddmin_pinned", "ddmin"), ("replaydd_v2", "probdd"), ("replaydd_v2", "ddmin_pinned")]
M = ["evaluations", "dependency_violating", "invalid_by_outcome", "final_length"]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dir", required=True)
    d = Path(ap.parse_args().dir)
    raw = [json.loads(l) for l in (d / "results.jsonl").read_text().splitlines() if l.strip()]
    meta = json.loads((d / "meta.json").read_text())
    flows = [json.loads(l) for l in (d / "flow_scores.jsonl").read_text().splitlines() if l.strip()] if (d / "flow_scores.jsonl").exists() else []
    ne = [json.loads(l) for l in (d / "not_evaluable.jsonl").read_text().splitlines() if l.strip()] if (d / "not_evaluable.jsonl").exists() else []
    summary = {"results_sha256": hashlib.sha256((d / "results.jsonl").read_bytes()).hexdigest(), "meta": meta, "not_evaluable": ne, "regimes": {}}
    L = ["# Flow-mode comparison: summary", "", f"Method commit `{meta['method_commit']}`; pre-registration `{meta['prereg_commit']}`; set `{meta['set']}`; results sha256 `{summary['results_sha256']}`.",
         "Oracle identical for all variants (v2 replay template). v1/v2 = the value graph a variant may search with. Descriptive statistics, small N.", ""]
    regimes = sorted({r.get("regime") for r in raw})
    for reg in regimes:
        rows = [r for r in raw if r.get("regime") == reg]
        col = collapse(rows)
        wfs = sorted({k[0] for k in col})
        complete = [w for w in wfs if all((w, v) in col for v in V)]
        S = {"n_complete": len(complete), "n_started": len(wfs), "variants": {}, "paired": {}, "censored": []}
        for v in V:
            S["variants"][v] = {m: describe([col[(w, v)][m] for w in complete]) for m in M} if complete else {}
            if complete:
                mk = [col[(w, v)] for w in complete]
                S["variants"][v]["one_minimal"] = {"verified": sum(1 for x in mk if x["minimal_rate"] == 1.0 and x["minimal_known"] == x["n_reps"]), "of": len(mk)}
                S["censored"] += [{"workflow": w, "variant": v} for w in complete if col[(w, v)]["censored"]]
        for a, b in PAIRS:
            if complete:
                S["paired"][f"{a} vs {b}"] = {m: paired([col[(w, a)][m] for w in complete], [col[(w, b)][m] for w in complete]) for m in M}
        if complete:
            e1, e2 = S["variants"]["replaydd_v1"], S["variants"]["replaydd_v2"]
            S["adoption_rule"] = {"median_evals_lower": e2["evaluations"]["median"] < e1["evaluations"]["median"],
                                  "median_final_size_not_larger": e2["final_length"]["median"] <= e1["final_length"]["median"],
                                  "one_minimal_rate_not_lower": e2["one_minimal"]["verified"] >= e1["one_minimal"]["verified"]}
            S["adoption_rule"]["all_hold"] = all(S["adoption_rule"].values())
        fl = [f for f in flows if f.get("regime") == reg]
        S["flows"] = {m: {"tp": sum(f[m]["tp"] for f in fl), "true": sum(f["true"] for f in fl), "pred": sum(f[m]["pred"] for f in fl), "n_workflows": len(fl)} for m in ("v1", "v2")} if fl else {}
        summary["regimes"][reg] = S
        L += [f"## id regime: {reg}  (workflows complete for all 7 variants: {len(complete)} of {len(wfs)} started)", ""]
        if complete:
            L += ["| variant | evaluations median [IQR] | dep-violating median | invalid-by-outcome median | final size median | 1-minimal verified |", "|---|---|---|---|---|---|"]
            for v in V:
                A = S["variants"][v]; f = lambda m: f"{A[m]['median']:.1f} [{A[m]['q1']:.1f}, {A[m]['q3']:.1f}]"
                L.append(f"| {v} | {f('evaluations')} | {A['dependency_violating']['median']:.1f} | {A['invalid_by_outcome']['median']:.1f} | {A['final_length']['median']:.1f} | {A['one_minimal']['verified']}/{A['one_minimal']['of']} |")
            L += ["", "Paired Wilcoxon (A minus B; negative = A lower; N pairs; rank-biserial r):", "", "| A vs B | metric | N | median diff | A lower/higher/tie | p | r |", "|---|---|---|---|---|---|---|"]
            for k, ms in S["paired"].items():
                for m in M:
                    p = ms[m]
                    L.append(f"| {k} | {m} | {p['n_pairs']} | {p['median_diff']:+.1f} | {p['replaydd_lower']}/{p['replaydd_higher']}/{p['n_ties']} | {p.get('wilcoxon_p', float('nan')):.4f} | {p.get('rank_biserial', float('nan')):+.2f} |")
            L += ["", f"Adoption rule for ReplayDD v2 (all three must hold): {S['adoption_rule']}", ""]
        if S["flows"]:
            L += ["Flow recovery vs the generator's declared id flows (pooled; precision is a lower bound):", ""]
            for m in ("v1", "v2"):
                x = S["flows"][m]
                L.append(f"- {m}: recall {x['tp']}/{x['true']} = {x['tp'] / x['true']:.2f}; precision {x['tp']}/{x['pred']} = {(x['tp'] / x['pred']) if x['pred'] else float('nan'):.2f} ({x['n_workflows']} workflows)")
            L.append("")
        if S["censored"]:
            L += ["Censored (hit the budget): " + ", ".join(f"{c['workflow']}/{c['variant']}" for c in S["censored"]), ""]
    if ne:
        L += ["## Not evaluable (the full workflow did not reproduce under the oracle)", ""] + [f"- {x['workflow']} ({x['regime']}): {x['outcome']}" for x in ne]
    (d / "summary.json").write_text(json.dumps(summary, indent=1)); (d / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    main()
