"""Post-hoc trace analysis of the minimization comparison (exploratory, NOT pre-registered; it explains the pre-registered results).

(1) Which irrelevant ("noise") steps does each algorithm leave in its final workflow, by generator group type.
(2) How many of the generator's true id-flow dependencies (add -> patch/delete) does ReplayDD's value graph recover, and where do its edges come from.
Writes storage/research/minimization_comparison/trace_analysis.json. Static: no application is started.
"""
import asyncio
import collections
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/backend/src"))
from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper   # noqa: E402
from replaysmith.engine.validation.replay_check import ingest_har                              # noqa: E402

OUT = ROOT / "storage/research/minimization_comparison"


def main():
    W = [w for w in json.load(open(OUT / "workloads.json"))["workloads"] if w.get("seed") is not None]      # generated workloads only
    names = {f"w{i:02d}_seed{w['seed']}_{w['band']}": w for i, w in enumerate(W)}
    R = [json.loads(l) for l in open(OUT / "results.jsonl")]
    res = {"extra_noise_kept": {}, "value_graph": {}}
    for al in ("replaydd", "ddmin", "probdd", "cdd_lite"):
        c, groups, n, tot = collections.Counter(), collections.Counter(), 0, 0
        for r in R:
            if r["algorithm"] != al or r["workflow"] not in names:
                continue
            st, keep, n = names[r["workflow"]]["steps"], set(r["final_keys"]), n + 1
            extra = [s for s in st if s["i"] in keep and s["role"] == "noise"]
            tot += len(extra)
            byg = collections.defaultdict(list)
            for s in extra:
                c[re.sub(r"_n?\d+$", "", s["key"])] += 1
                byg[s["group"]].append(s["key"])
            for ks in byg.values():
                a, d = any(k.startswith("add") for k in ks), any(k.startswith("del") for k in ks)
                groups["add+del kept together" if a and d else "add kept without its delete" if a else "delete kept without its add" if d else "other"] += 1
        res["extra_noise_kept"][al] = {"runs": n, "extra_noise_steps_total": tot, "mean_per_run": round(tot / max(n, 1), 2), "by_type": dict(c), "groups": dict(groups)}

    async def vg():
        tot = found = 0
        miss, ok, producers = collections.Counter(), collections.Counter(), collections.Counter()
        for i, w in enumerate(W):
            wid = f"w{i:02d}_seed{w['seed']}_{w['band']}"
            store, t = await ingest_har(OUT / "workloads" / f"{wid}.har", Path(tempfile.mkdtemp()), wid)
            g = DependencyGrouper(store.load_value_graph(t.workflow_id))
            ids = [x.interaction_id for x in t.interactions]
            idx = {k: n for n, k in enumerate(ids)}
            keys = {s["i"]: s["key"] for s in w["steps"]}
            for s in w["steps"]:
                prods = {idx[p] for p in g.get_producers(ids[s["i"]])}
                for p in prods:
                    producers[keys[p].split("_")[0]] += 1
                for tr in {x["i"] for x in w["steps"] if x["key"] in s["needs"] and x["key"] != "login"}:
                    tot += 1
                    typ = f"{keys[tr].split('_')[0]}->{s['key'].split('_')[0]}"
                    if tr in prods:
                        found += 1; ok[typ] += 1
                    else:
                        miss[typ] += 1
        return {"workflows": len(W), "true_id_flow_edges": tot, "recovered": found, "recovered_by_type": dict(ok), "missed_by_type": dict(miss),
                "producer_types_of_all_edges_found": dict(producers)}
    res["value_graph"] = asyncio.run(vg())
    (OUT / "trace_analysis.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
