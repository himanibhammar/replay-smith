"""DEVELOPMENT-data flow recall/precision: value-flow v1 (default) vs v2 against the generators' declared id flows. Offline (no server). Never reads the final set."""
import json
import shutil
import statistics as st
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow_eval_lib as F                                                      # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DS = ROOT / "storage/research/minimization_comparison"
TB = ROOT / "storage/research/taskboard/workloads"


def true_flows(meta):
    key2i = {s["key"]: s["i"] for s in meta["steps"]}
    return {(s["i"], key2i[k]) for s in meta["steps"] for k in s["needs"] if k in key2i and k != "login"}


rows = []
td = Path(tempfile.mkdtemp())
sets = [("DemoShop BUG-001", DS / "workloads", [w for w in json.loads((DS / "workloads.json").read_text())["workloads"] if w["id"] != "canonical"])]
tb = json.loads((TB / "workloads.json").read_text())["workloads"]
for bug in ("TB-001", "TB-002", "TB-003"):
    sets.append((f"TaskBoard {bug}", TB, [w for w in tb if w["bug"] == bug]))
for label, base, wls in sets:
    for w in wls:
        true = true_flows(w)
        rec = {"set": label, "workload": w["har"], "true": len(true)}
        for mode in ("v1", "v2"):
            s, t = F.ingest_mode(base / w["har"], td / f"{mode}_{w['har'][:-4]}", "x", mode)
            sc = F.flow_scores(F.predicted_flows(s.load_value_graph(t.workflow_id)), true)
            rec[mode] = sc
        rows.append(rec)
shutil.rmtree(td, ignore_errors=True)
out = ROOT / "storage/research/flow_v2_dev"; out.mkdir(parents=True, exist_ok=True)
(out / "flow_scores.json").write_text(json.dumps(rows, indent=1))
print(f"{'set':<18} {'n':>3} {'true':>5} | v1 recall prec | v2 recall prec  (pooled over workloads)")
for label in dict.fromkeys(r["set"] for r in rows):
    rs = [r for r in rows if r["set"] == label]
    line = f"{label:<18} {len(rs):>3} {sum(r['true'] for r in rs):>5} |"
    for m in ("v1", "v2"):
        tp = sum(r[m]["tp"] for r in rs); tr = sum(r["true"] for r in rs); pr = sum(r[m]["pred"] for r in rs)
        line += f" {tp}/{tr}={tp / tr:.2f} {tp}/{pr}={(tp / pr if pr else float('nan')):.2f} |"
    print(line)
