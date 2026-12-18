"""Summarise storage/research/minimization_comparison/results.jsonl as pre-registered (docs/research/PREREG_minimization_comparison.md).

Per workflow: probdd = median over its 3 reps (as pre-registered); other algorithms have one rep. Budget-exhausted runs are kept, counted as
their executed evaluations (a lower bound, flagged as censored) and listed. Paired Wilcoxon signed-rank (two-sided, exact when no ties/zeros)
of ReplayDD vs each baseline on evaluations (H1) and on dependency-violating candidates and invalid-by-outcome candidates (H2); effect size =
median paired difference and matched-pairs rank-biserial correlation. Descriptive: N is small; no multiplicity correction is claimed.
"""
import argparse
import hashlib
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy import stats

ALGOS = ["replaydd", "ddmin", "probdd", "cdd_lite"]
METRICS = [("evaluations", "evaluations"), ("dependency_violating", "dependency-violating candidates executed"),
           ("invalid_by_outcome", "invalid-by-outcome candidates executed"), ("final_length", "final length"), ("search_seconds", "wall-clock s")]


def q(v, p):
    return float(np.percentile(v, p))


def collapse(rows):
    """one record per (workflow, algorithm): median across reps for numeric metrics; 1-minimal = all reps."""
    g = defaultdict(list)
    for r in rows:
        g[(r["workflow"], r["algorithm"])].append(r)
    out = {}
    for k, rs in g.items():
        o = {"workflow": k[0], "algorithm": k[1], "band": rs[0]["band"], "length": rs[0]["length"], "n_reps": len(rs),
             "censored": any(r["budget_exhausted"] for r in rs)}
        for m, _ in METRICS:
            o[m] = float(st.median(r[m] for r in rs))
        o["minimal_rate"] = sum(1 for r in rs if r["is_1_minimal"] is True) / len(rs)
        o["minimal_known"] = sum(1 for r in rs if r["is_1_minimal"] is not None)
        out[k] = o
    return out


def describe(vals):
    v = np.array(vals, float)
    return {"n": int(len(v)), "mean": float(v.mean()), "median": float(np.median(v)), "q1": q(v, 25), "q3": q(v, 75), "min": float(v.min()), "max": float(v.max())}


def paired(a, b):
    """a = ReplayDD, b = baseline, aligned by workflow. Negative difference = ReplayDD lower (better)."""
    a, b = np.array(a, float), np.array(b, float)
    d = a - b
    nz = d[d != 0]
    res = {"n_pairs": int(len(d)), "n_ties": int((d == 0).sum()), "median_diff": float(np.median(d)), "mean_diff": float(d.mean()),
           "replaydd_lower": int((d < 0).sum()), "replaydd_higher": int((d > 0).sum())}
    if len(nz) >= 1:
        try:
            w = stats.wilcoxon(a, b, zero_method="wilcox", alternative="two-sided", method="auto")
            res["wilcoxon_p"], res["wilcoxon_stat"] = float(w.pvalue), float(w.statistic)
        except Exception as e:
            res["wilcoxon_error"] = str(e)
        ranks = stats.rankdata(np.abs(nz))
        wp, wm = float(ranks[nz > 0].sum()), float(ranks[nz < 0].sum())
        res["rank_biserial"] = (wp - wm) / (wp + wm)            # >0: ReplayDD tends HIGHER; <0: ReplayDD tends lower
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="storage/research/minimization_comparison")
    a = ap.parse_args()
    d = Path(a.dir)
    raw = [json.loads(l) for l in (d / "results.jsonl").read_text().splitlines() if l.strip()]
    meta = json.loads((d / "meta.json").read_text())
    col = collapse([r for r in raw if "error" not in r])
    wfs = sorted({k[0] for k in col})
    complete = [w for w in wfs if all((w, al) in col for al in ALGOS)]
    bands = {w: col[(w, "replaydd")]["band"] for w in complete}
    errors = [r for r in raw if "error" in r]

    summary = {"results_sha256": hashlib.sha256((d / "results.jsonl").read_bytes()).hexdigest(), "meta": meta,
               "n_workflows_complete": len(complete), "n_workflows_started": len(wfs), "n_error_records": len(errors),
               "algorithms": {}, "by_band": {}, "paired": {}, "censored": [], "minimality": {}}
    for al in ALGOS:
        summary["algorithms"][al] = {m: describe([col[(w, al)][m] for w in complete]) for m, _ in METRICS}
        mk = [col[(w, al)] for w in complete]
        summary["minimality"][al] = {"workflows_verified_1_minimal": sum(1 for x in mk if x["minimal_rate"] == 1.0 and x["minimal_known"] == x["n_reps"]),
                                     "workflows_not_minimal": sum(1 for x in mk if x["minimal_known"] and x["minimal_rate"] < 1.0),
                                     "workflows_unknown": sum(1 for x in mk if x["minimal_known"] < x["n_reps"]), "of": len(mk)}
        for w in complete:
            if col[(w, al)]["censored"]:
                summary["censored"].append({"workflow": w, "algorithm": al, "evaluations": col[(w, al)]["evaluations"]})
    for band in ("short", "medium", "long", "canonical"):
        ws = [w for w in complete if bands[w] == band]
        if not ws:
            continue
        summary["by_band"][band] = {"n": len(ws), "algorithms": {al: {m: describe([col[(w, al)][m] for w in ws]) for m in ("evaluations", "dependency_violating", "invalid_by_outcome", "final_length")} for al in ALGOS}}
    for base in ALGOS[1:]:
        summary["paired"][base] = {}
        for m in ("evaluations", "dependency_violating", "invalid_by_outcome", "final_length"):
            summary["paired"][base][m] = paired([col[(w, "replaydd")][m] for w in complete], [col[(w, base)][m] for w in complete])
    (d / "summary.json").write_text(json.dumps(summary, indent=1))

    L = ["# Minimization comparison: summary", "",
         f"Pre-registration commit `{meta['prereg_commit']}`; code tested `{meta['code_commit_tested']}` (the tested code is the `34a7571` baselines + runner, unchanged since; `e6dbb4c` added only the pre-registration document).",
         f"Results file sha256 `{summary['results_sha256']}`. Workflows complete for all four algorithms: **{len(complete)}** (started {len(wfs)}); error records: {len(errors)}.",
         "Counting rules and hypotheses are in the pre-registration; every number below is computed from `results.jsonl` by `scripts/summarize_minimization_comparison.py`.",
         "ReplayDD pins the failing request (and ddmin/probdd/cdd_lite do not): a confound declared in the pre-registration. N is small; the statistics are descriptive.", ""]
    L += ["## Headline (per-workflow values; probdd = median of 3 reps)", "", "| algorithm | evaluations median [IQR] | mean | dependency-violating median [IQR] | invalid-by-outcome median [IQR] | final length median | 1-minimal verified |", "|---|---|---|---|---|---|---|"]
    for al in ALGOS:
        A = summary["algorithms"][al]; M = summary["minimality"][al]
        f = lambda m: f"{A[m]['median']:.1f} [{A[m]['q1']:.1f}, {A[m]['q3']:.1f}]"
        L.append(f"| {al} | {f('evaluations')} | {A['evaluations']['mean']:.1f} | {f('dependency_violating')} | {f('invalid_by_outcome')} | {A['final_length']['median']:.1f} | {M['workflows_verified_1_minimal']}/{M['of']} (not minimal {M['workflows_not_minimal']}, unknown {M['workflows_unknown']}) |")
    L += ["", "## Paired comparison, ReplayDD vs each baseline (two-sided Wilcoxon signed-rank)", "",
          "Difference = ReplayDD minus baseline, so **negative means ReplayDD is lower**. Rank-biserial in [-1, 1]; negative means ReplayDD tends lower.", "",
          "| baseline | metric | N pairs | median diff | ReplayDD lower / higher / tie | Wilcoxon p | rank-biserial |", "|---|---|---|---|---|---|---|"]
    for base in ALGOS[1:]:
        for m in ("evaluations", "dependency_violating", "invalid_by_outcome", "final_length"):
            p = summary["paired"][base][m]
            L.append(f"| {base} | {m} | {p['n_pairs']} | {p['median_diff']:+.1f} | {p['replaydd_lower']} / {p['replaydd_higher']} / {p['n_ties']} | {p.get('wilcoxon_p', float('nan')):.4f} | {p.get('rank_biserial', float('nan')):+.2f} |")
    L += ["", "No multiplicity correction is applied; with N this small treat p-values as descriptive, not confirmatory.", "", "## By workflow length band", ""]
    for band, b in summary["by_band"].items():
        L += [f"### {band} (N={b['n']})", "", "| algorithm | evaluations median [IQR] | dep-violating median | invalid median | final length median |", "|---|---|---|---|---|"]
        for al in ALGOS:
            x = b["algorithms"][al]
            L.append(f"| {al} | {x['evaluations']['median']:.1f} [{x['evaluations']['q1']:.1f}, {x['evaluations']['q3']:.1f}] | {x['dependency_violating']['median']:.1f} | {x['invalid_by_outcome']['median']:.1f} | {x['final_length']['median']:.1f} |")
        L.append("")
    L += ["## Censored runs (hit the evaluation or time budget; evaluations are a lower bound)", ""]
    L += [f"- {c['workflow']} / {c['algorithm']}: {c['evaluations']:.0f} evaluations" for c in summary["censored"]] or ["- none"]
    if errors:
        L += ["", "## Error records", ""] + [f"- {e['workflow']} / {e['algorithm']}: {str(e.get('error'))[:160]}" for e in errors]
    (d / "summary.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
