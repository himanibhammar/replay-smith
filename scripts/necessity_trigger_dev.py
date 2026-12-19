"""Task D (development data only): what do the stored Necessity labels support?  Offline; reads storage/research/taskboard/run_v2 and the generator manifest.

(1) ESSENTIAL vs NOISE: predicted essential = label != NOISE; truth essential = generator role in {login, essential, trigger, symptom}.
(2) Candidate redefinition (a), reported as a POST-HOC DIAGNOSTIC only: 'trigger = the last state-changing (POST/PUT/PATCH/DELETE) interaction labelled
    not-NOISE that comes before the symptom (the final, failing step)'. A position heuristic over the existing labels; not new causal evidence.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
wl = {w["har"]: w for w in json.loads((ROOT / "storage/research/taskboard/workloads/workloads.json").read_text())["workloads"]}
STATE = {"POST", "PUT", "PATCH", "DELETE"}
rows, per = [], {}
for f in sorted((ROOT / "storage/research/taskboard/run_v2/pipeline").glob("TB-*_TB-*_w*.json")):
    d = json.loads(f.read_text()); w = wl[d["workload"]]
    nec = d.get("stages", {}).get("necessity", {})
    if nec.get("status") != "OK":
        continue
    roles = nec["roles"]; steps = w["steps"]; bug = w["bug"]
    tp = fp = fn = tn = 0
    for s in steps:
        pred_ess = roles.get(f"i{s['i']}") != "NOISE"; true_ess = s["role"] != "noise"
        tp += pred_ess and true_ess; fp += pred_ess and not true_ess; fn += (not pred_ess) and true_ess; tn += (not pred_ess) and not true_ess
    sym = len(steps) - 1
    cand = [s["i"] for s in steps[:sym] if s["method"] in STATE and roles.get(f"i{s['i']}") != "NOISE"]
    guess = cand[-1] if cand else None
    naive = [x["i"] for x in steps[:sym] if x["method"] in STATE]
    naive_guess = naive[-1] if naive else None                       # same rule WITHOUT the Necessity labels (does the Necessity Map add anything?)
    truth = [s["i"] for s in steps if s["role"] == "trigger"]
    per.setdefault(bug, []).append({"tp": tp, "fp": fp, "fn": fn, "tn": tn, "trigger_truth": truth, "guess": guess, "hit": (guess in truth) if truth else None, "naive_hit": (naive_guess in truth) if truth else None,
                                    "labelled_TRIGGER": sum(1 for v in roles.values() if v == "TRIGGER")})
out = {"note": "development data only; TaskBoard run_v2; N = workloads with a completed Necessity stage", "per_bug": {}}
for bug, rs in per.items():
    tp, fp, fn = (sum(r[k] for r in rs) for k in ("tp", "fp", "fn"))
    hits = [r["hit"] for r in rs if r["hit"] is not None]
    nh = [r["naive_hit"] for r in rs if r["naive_hit"] is not None]
    out["per_bug"][bug] = {"n": len(rs), "essential_recall": tp / (tp + fn), "essential_precision": tp / (tp + fp), "labelled_TRIGGER_total": sum(r["labelled_TRIGGER"] for r in rs),
                           "naive_position_hits_without_labels": f"{sum(nh)}/{len(nh)}" if nh else None, "position_heuristic_hits": f"{sum(hits)}/{len(hits)}" if hits else "no declared trigger (TB-003: the defect is a quota, the symptom is itself a creation)"}
(ROOT / "storage/research/necessity_trigger_dev.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
