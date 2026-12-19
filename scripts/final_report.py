"""Summarise storage/research/final_evaluation (read-only over its own outputs; never reads the final set itself).
Writes storage/research/final_evaluation/final_tables.{json,md}.  Run after scripts/final_evaluation.py has finished."""
import collections
import hashlib
import json
from pathlib import Path

D = Path(__file__).resolve().parents[1] / "storage/research/final_evaluation"


def jl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def main():
    meta = json.loads((D / "run_meta.json").read_text())
    L = [f"# Final evaluation tables", "", f"Method commit `{meta['method_commit']}`, pre-registration `{meta['prereg_commit']}`, final-set manifest sha256 `{meta['manifest_sha256']}`. Each cell is a single run; N is shown.", ""]
    out = {"meta": meta}
    # 1 synthesis
    syn = jl(D / "synthesis_tb/taskboard.jsonl") + jl(D / "synthesis_ds/demoshop.jsonl")
    c = collections.defaultdict(lambda: {"n": 0, "off": 0, "on": 0, "off_ver": collections.Counter(), "on_ver": collections.Counter()})
    for r in syn:
        k = (r["bug"], r["regime"]); x = c[k]; x["n"] += 1; x["off"] += bool(r["off"].get("discriminating")); x["on"] += bool(r["on"].get("discriminating"))
        x["off_ver"][r["off"].get("verification") or r["off"].get("error", "ERR")[:30]] += 1; x["on_ver"][r["on"].get("verification") or r["on"].get("error", "ERR")[:30]] += 1
    L += ["## Visible-test discrimination (null-safe off vs on; v1 ingest; full un-minimised workflows)", "", "| bug | id regime | N | discriminating off | discriminating on | off verdicts | on verdicts |", "|---|---|---|---|---|---|---|"]
    out["synthesis"] = {}
    for (b, rg), x in sorted(c.items()):
        L.append(f"| {b} | {rg} | {x['n']} | {x['off']}/{x['n']} | {x['on']}/{x['n']} | {dict(x['off_ver'])} | {dict(x['on_ver'])} |")
        out["synthesis"][f"{b}/{rg}"] = {"n": x["n"], "off": x["off"], "on": x["on"]}
    # 3 flows
    fl = json.loads((D / "flow_scores_taskboard.json").read_text()) if (D / "flow_scores_taskboard.json").exists() else []
    L += ["", "## Flow recall/precision, TaskBoard (v1 vs v2 graph, against declared flows; precision is a lower bound)", "", "| bug | id regime | N | true | v1 recall | v1 precision | v2 recall | v2 precision |", "|---|---|---|---|---|---|---|---|"]
    agg = collections.defaultdict(lambda: collections.Counter())
    for r in fl:
        a = agg[(r["bug"], r["regime"])]; a["n"] += 1; a["true"] += r["true"]
        for m in ("v1", "v2"):
            a[m + "tp"] += r[m]["tp"]; a[m + "pred"] += r[m]["pred"]
    for (b, rg), a in sorted(agg.items()):
        pr = lambda m: f"{a[m + 'tp']}/{a[m + 'pred']}"
        L.append(f"| {b} | {rg} | {a['n']} | {a['true']} | {a['v1tp']}/{a['true']} | {pr('v1')} | {a['v2tp']}/{a['true']} | {pr('v2')} |")
    # 4 stage table
    L += ["", "## Pipeline stage table, TaskBoard (first 4 workloads per bug and regime)", "", "| flags | bug | regime | N | reproduced | ReplayDD OK | Necessity OK | synthesis discriminating | C1 evidence_contains_defect | C1 named file has defect | leaks |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    out["stages"] = {}
    for flag in ("off", "nullsafe"):
        recs = [json.loads(p.read_text()) for p in sorted((D / f"stage_{flag}/pipeline").glob("TB-*_*.json")) if "_localization" not in p.name]
        key = collections.defaultdict(list)
        sel = {w["har"]: w["regime"] for w in json.loads((D / "stage_items.json").read_text())} if (D / "stage_items.json").exists() else {}
        for r in recs:
            key[(r["bug"], sel.get(r["workload"], "?"))].append(r)
        for (b, rg), rs in sorted(key.items()):
            ok = lambda r, s: r["stages"].get(s, {}).get("status") == "OK"
            n = len(rs); rep = sum(r["stages"].get("reproduction", {}).get("assessment") == "REPRODUCED" for r in rs)
            sp = [r["specs"]["C1"] for r in rs if "evidence_contains_defect" in r.get("specs", {}).get("C1", {})]
            leaks = sum(len(r["specs"].get(c, {}).get("leaks_builder", [])) + len(r["specs"].get(c, {}).get("leaks_taskboard", [])) for r in rs for c in ("C0", "C1"))
            row = [n, rep, sum(ok(r, "replaydd") for r in rs), sum(ok(r, "necessity") for r in rs), sum(bool(r["stages"].get("synthesis", {}).get("discriminating")) for r in rs),
                   sum(x["evidence_contains_defect"] for x in sp), sum(x["named_file_contains_defect"] for x in sp), leaks]
            L.append(f"| {flag} | {b} | {rg} | {row[0]} | {row[1]} | {row[2]} | {row[3]} | {row[4]} | {row[5]}/{len(sp)} | {row[6]}/{len(sp)} | {row[7]} |")
            out["stages"][f"{flag}/{b}/{rg}"] = row
    (D / "final_tables.json").write_text(json.dumps(out, indent=1)); (D / "final_tables.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
