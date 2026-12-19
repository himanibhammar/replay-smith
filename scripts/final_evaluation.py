"""ONE-SHOT final evaluation on the frozen final test set (Prompt 32, Task F). Reads the set only through scripts/final_guard.py.

    python scripts/final_evaluation.py --final --prereg-commit <hash> [--ds-per-regime N] [--synth-ds-per-regime N] [--stage-per-bug-regime N]

Refuses without --final or with a dirty tree, writes the exact method commit into every output, and is resumable (every sub-step appends to its
own results file). Sub-steps (all sequential; ports 8001/8011/8031/8032/8041 must be free):
  1 minimization: seven variants on DemoShop BUG-001 (run_flow_comparison.py --set final), both id regimes
  2 synthesis: visible-test discrimination, null-safe off vs on (null_safe_eval.py), TaskBoard and DemoShop
  3 flow recall/precision v1 vs v2 for every TaskBoard workload (offline; DemoShop comes from step 1)
  4 stage table: the existing pipeline with flags off and on on TaskBoard (taskboard_pipeline.py)
Do NOT re-run after looking at results (see docs/research/FINAL_TEST_SET_RULES.md).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from final_guard import FINAL_DIR, require_final            # noqa: E402

PY = sys.executable


def run(cmd, log):
    print("[final] " + " ".join(str(c) for c in cmd), flush=True)
    with open(log, "a", encoding="utf-8") as f:
        r = subprocess.run([str(c) for c in cmd], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    print(f"[final]   exit {r.returncode}", flush=True)
    return r.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true"); ap.add_argument("--prereg-commit", required=True)
    ap.add_argument("--out", default="storage/research/final_evaluation")
    ap.add_argument("--ds-per-regime", type=int, default=20, help="DemoShop workloads per regime for the minimization comparison")
    ap.add_argument("--synth-ds-per-regime", type=int, default=10)
    ap.add_argument("--stage-per-bug-regime", type=int, default=4)
    ap.add_argument("--skip", default="", help="comma list of steps to skip (1..4), for resuming only")
    a = ap.parse_args()
    commit = require_final(a.final)
    os.environ["RS_FINAL_GUARD_COMMIT"] = commit
    out = ROOT / a.out; out.mkdir(parents=True, exist_ok=True)
    (out / "run_meta.json").write_text(json.dumps({"method_commit": commit, "prereg_commit": a.prereg_commit, "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                   "args": vars(a), "manifest_sha256": __import__("hashlib").sha256((FINAL_DIR / "manifest.json").read_bytes()).hexdigest()}, indent=1))
    man = json.loads((FINAL_DIR / "manifest.json").read_text())
    log = out / "run.log"
    skip = set(a.skip.split(","))
    tb = [(g, w) for g in man["groups"] if g["app"] == "taskboard" for w in g["workloads"]]
    ds = [(g, w) for g in man["groups"] if g["app"] == "demoshop" for w in g["workloads"]]

    def items(rows, per_key):
        cnt, o = {}, []
        for g, w in rows:
            k = (g["bug"], g["regime"])
            cnt[k] = cnt.get(k, 0) + 1
            if cnt[k] <= per_key:
                o.append({"bug": g["bug"], "regime": g["regime"], "har": w["har"], "har_path": str(FINAL_DIR / g["app"] / g["regime"] / w["har"]), "length": w["length"], "steps": w["steps"], "seed": w["seed"]})
        return o

    if "1" not in skip:
        run([PY, "scripts/run_flow_comparison.py", "--set", "final", "--final", "--out", f"{a.out}/minimization", "--prereg-commit", a.prereg_commit, "--limit", a.ds_per_regime], log)
    if "2" not in skip:
        (out / "synth_tb.json").write_text(json.dumps(items(tb, 10), indent=1)); (out / "synth_ds.json").write_text(json.dumps(items(ds, a.synth_ds_per_regime), indent=1))
        run([PY, "scripts/null_safe_eval.py", "--app", "taskboard", "--flow-mode", "v1", "--workloads-json", out / "synth_tb.json", "--out", f"{a.out}/synthesis_tb"], log)
        run([PY, "scripts/null_safe_eval.py", "--app", "demoshop", "--flow-mode", "v1", "--workloads-json", out / "synth_ds.json", "--out", f"{a.out}/synthesis_ds"], log)
    if "3" not in skip:
        import flow_eval_lib as F
        import tempfile, shutil
        rows, td = [], Path(tempfile.mkdtemp())
        for g, w in tb:
            true = {tuple(x) for x in w["true_flows"]}
            rec = {"app": "taskboard", "bug": g["bug"], "regime": g["regime"], "workload": w["har"], "true": len(true), "method_commit": commit}
            for mode in ("v1", "v2"):
                s, t = F.ingest_mode(FINAL_DIR / "taskboard" / g["regime"] / w["har"], td / f"{mode}_{w['har'][:-4]}", "x", mode)
                rec[mode] = F.flow_scores(F.predicted_flows(s.load_value_graph(t.workflow_id)), true)
            rows.append(rec)
        shutil.rmtree(td, ignore_errors=True)
        (out / "flow_scores_taskboard.json").write_text(json.dumps(rows, indent=1))
    if "4" not in skip:
        st = items(tb, a.stage_per_bug_regime)
        (out / "stage_items.json").write_text(json.dumps(st, indent=1))
        for flag in ("off", "nullsafe"):
            run([PY, "scripts/taskboard_pipeline.py", "--workloads-json", out / "stage_items.json", "--flags", flag, "--out", f"{a.out}/stage_{flag}", "--per-bug", "100"], log)
    (out / "run_meta.json").write_text(json.dumps({**json.loads((out / "run_meta.json").read_text()), "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=1))
    print("[final] done; summarise with scripts/final_report.py")


if __name__ == "__main__":
    main()
