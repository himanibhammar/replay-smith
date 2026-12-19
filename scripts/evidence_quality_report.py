"""Task E (Prompt 32): evidence quality for the six known bugs, computed from stored records, nothing retuned.

TaskBoard: flags OFF = storage/research/taskboard/run_v2 (the first 3 workloads per bug, for like-for-like with the flags-ON run);
           flags ON  = storage/research/taskboard/run_v3_flags (value-flow v2 + null-safe + control-dependence, --flags on; synthesis FAILS here, see docs) and run_v3_nullsafe (null-safe + control-dependence, v1 ingest, --flags nullsafe).
DemoShop:  flags OFF = storage/benchmarks/ablation_specs_27d + docs/research/evidence_validity_v2.json (27D, frozen); control-dependence localization flag from
           storage/research/http_class_improvement/summary.json (Prompt 31). C1 specs with null-safe/v2 were NOT rebuilt for DemoShop (see the report).
"""
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def tb(run):
    recs = [json.loads(p.read_text()) for p in sorted((ROOT / run / "pipeline").glob("TB-*_TB-*_w*.json"))]
    locs = {p.name.split("_")[0]: json.loads(p.read_text()) for p in (ROOT / run / "pipeline").glob("*_localization.json")}
    out = {}
    for bug in ("TB-001", "TB-002", "TB-003"):
        rs = [r for r in recs if r["bug"] == bug][:3]
        if not rs:
            continue
        c0 = [r["specs"]["C0"].get("estimated_tokens") for r in rs if "estimated_tokens" in r["specs"].get("C0", {})]
        c1 = [r["specs"]["C1"] for r in rs if "estimated_tokens" in r["specs"].get("C1", {})]
        la = (locs.get(bug) or {}).get("tie_aware") or {}
        out[bug] = {"n": len(rs), "c0_tokens": c0, "c1_tokens": [c["estimated_tokens"] for c in c1],
                    "c1_evidence_contains_defect": f"{sum(c['evidence_contains_defect'] for c in c1)}/{len(c1)}",
                    "c1_named_file_contains_defect": f"{sum(c['named_file_contains_defect'] for c in c1)}/{len(c1)}",
                    "c1_has_failing_test_section": f"{sum(c['has_failing_test_section'] for c in c1)}/{len(c1)}",
                    "synthesis_discriminating": f"{sum(1 for r in rs if r['stages'].get('synthesis', {}).get('discriminating'))}/{len(rs)}",
                    "leaks": sum(len(c["leaks_builder"]) + len(c["leaks_taskboard"]) for c in c1) + sum(len(r["specs"]["C0"].get("leaks_builder", [])) + len(r["specs"]["C0"].get("leaks_taskboard", [])) for r in rs),
                    "defect_rank_interval": la.get("rank_interval"), "tie_group_size": la.get("tie_group_size"), "defect_in_top_tie_group": la.get("in_top_tie_group")}
    return out


def main():
    res = {"taskboard_flags_off": tb("storage/research/taskboard/run_v2"), "taskboard_flags_on": tb("storage/research/taskboard/run_v3_flags"), "taskboard_nullsafe": tb("storage/research/taskboard/run_v3_nullsafe")}
    ev = json.loads((ROOT / "docs/research/evidence_validity_v2.json").read_text())
    man = json.loads((ROOT / "storage/benchmarks/ablation_specs_27d/manifest.json").read_text())
    hc = json.loads((ROOT / "storage/research/http_class_improvement/summary.json").read_text())["rows"]
    ds = {}
    for b, e in ev.items():
        ds[b] = {"c0_tokens": man[f"{b}/C0"]["estimated_tokens"], "c1_tokens": man[f"{b}/C1"]["estimated_tokens"],
                 "c1_evidence_contains_defect": e["conditions"]["C1"]["evidence_contains_defect"], "c1_named_file_contains_defect": e["conditions"]["C1"]["named_file_contains_defect"],
                 "c1_has_failing_test_section": e["conditions"]["C1"]["has_failing_test_section"], "visible_test_discriminates": e["visible_test_discrimination"]["discriminates"],
                 "defect_rank_interval_off": e["localization"]["rank_interval"], "tie_group_off": e["localization"]["tie_group_size"],
                 "control_dependence_flag": [{"rank_interval": r.get("rank_interval"), "tie_group": r.get("tie_group"), "in_top_tie_group": r.get("defect_in_top_tie_group")} for r in hc if r.get("set") == "demoshop" and r.get("bug") == b and r.get("mode") == "new" and r.get("metric") == "localization"]}
    res["demoshop_27d_frozen"] = ds
    (ROOT / "storage/research/evidence_quality_six_bugs.json").write_text(json.dumps(res, indent=1))
    L = ["| bug | flags | C0 tokens | C1 tokens | C1 evidence_contains_defect | failing-test section | defect rank interval (tie) | leaks |", "|---|---|---|---|---|---|---|---|"]
    for b, d in ds.items():
        cd = d["control_dependence_flag"][0] if d["control_dependence_flag"] else {}
        L.append(f"| {b} | off (27D, frozen) | {d['c0_tokens']} | {d['c1_tokens']} | {d['c1_evidence_contains_defect']} | {d['c1_has_failing_test_section']} | {d['defect_rank_interval_off']} ({d['tie_group_off']}) | 0 |")
        if cd:
            L.append(f"| {b} | control-dependence loc. flag only | n/r | n/r | n/r | n/r | {cd['rank_interval']} ({cd['tie_group']}) | n/r |")
    for k, name in (("taskboard_flags_off", "off"), ("taskboard_flags_on", "v2 flows + null-safe + control-dep"), ("taskboard_nullsafe", "null-safe + control-dep (v1 ingest)")):
        for b, d in res[k].items():
            L.append(f"| {b} | {name} (n={d['n']}) | {d['c0_tokens']} | {d['c1_tokens']} | {d['c1_evidence_contains_defect']} | {d['c1_has_failing_test_section']} | {d['defect_rank_interval']} ({d['tie_group_size']}) | {d['leaks']} |")
    (ROOT / "storage/research/evidence_quality_six_bugs.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
