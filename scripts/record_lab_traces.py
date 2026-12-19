"""Additive observer: records the per-candidate trace of each minimization algorithm on the canonical 9-request DemoShop workflow, for the Algorithm Lab.

It changes no algorithm module. It uses the same harness as scripts/run_minimization_comparison.py (CountingOracle already logs every executed candidate) and
the same settings (budget 300 evaluations, probdd seed 1000), and writes storage/research/lab_traces/canonical/<algorithm>.json plus index.json.
Every record is a real oracle execution against the local DemoShop app (seeded bug on). Sequential, port 8001. No model, no network beyond loopback.

usage: python scripts/record_lab_traces.py            (needs port 8001 free)"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_minimization_comparison as R                                  # noqa: E402  (reused helpers; module is not modified)

ROOT = R.ROOT
OUT = ROOT / "storage" / "research" / "lab_traces" / "canonical"
TARGET = "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3"


async def record(env, client, alg: str) -> dict:
    A, ReplayDDEngine, Meter, CountingOracle, classify, BudgetExhausted = R.A, R.ReplayDDEngine, R.Meter, R.CountingOracle, R.classify, R.BudgetExhausted
    store, tmpl = await R.ingest_har(R.CANON_HAR, OUT.parent / "work" / alg, f"lab-{alg}")
    vg = store.load_value_graph(tmpl.workflow_id)
    ids = [i.interaction_id for i in tmpl.interactions]
    pos = {iid: k for k, iid in enumerate(ids)}
    needs = {i: ({0} if i else set()) for i in range(len(ids))}                 # same static "needs" the comparison used for the canonical workflow
    cfg = R.MinimizationConfiguration(minimization_id=f"lab-{alg}", workflow_id=tmpl.workflow_id, authorized_target_origin=R.ORIGIN, target_failure_hash=TARGET, target_interaction_id=ids[-1],
                                      algorithm="replaydd" if alg == "replaydd" else "ddmin", initial_partitions=2, max_evaluations=R.MAX_EVALS, max_duration_seconds=R.MAX_SECONDS,
                                      candidate_timeout_seconds=30.0, dependency_grouping_enabled=(alg == "replaydd"), probability_ranking_enabled=(alg == "replaydd"),
                                      verify_1_minimality=False, secret_bindings={"password": R.PW})
    oracle = CountingOracle(config=cfg, environment=env, http_client=client)
    meter = Meter(cfg, oracle, R.CandidateBuilder(tmpl), R.MAX_EVALS, R.MAX_SECONDS)
    producers = {}
    if alg == "cdd_lite":
        g = R.DependencyGrouper(vg)
        producers = {i: set(g.get_producers(i)) for i in ids}
    final, exhausted = None, False
    try:
        if alg == "replaydd":
            methods = {i.interaction_id: getattr(i.request, "method", "POST") for i in tmpl.interactions}
            rpt = await ReplayDDEngine(config=cfg, base_workflow=tmpl, oracle=oracle, value_graph=vg, interaction_methods=methods).minimize()
            final = list(rpt.minimized_interaction_ids)
        elif alg == "ddmin":
            final = await A.ddmin(ids, meter.test, R.MAX_EVALS)
        elif alg == "probdd":
            final = await A.probdd(ids, meter.test, random.Random(1000), max_tests=R.MAX_EVALS)
        else:
            final = await A.cdd_lite(ids, meter.test, producers, R.MAX_EVALS)
    except BudgetExhausted:
        exhausted, final = True, meter.best or ids
    n_search = len(oracle.log)
    for e in oracle.log:
        meter.cache.setdefault(frozenset(e["ids"]), e["outcome"] == "TARGET_FAILURE_PRESERVED")
    one_min = True
    for x in list(final):
        rest = [y for y in final if y != x]
        if rest and await meter.test(rest):
            one_min = False
            break
    best = len(ids) + 1
    steps = []
    for n, e in enumerate(oracle.log, 1):
        kept = sorted(pos[i] for i in e["ids"] if i in pos)
        valid = all(needs.get(p, set()) <= set(kept) for p in kept)
        preserved = e["outcome"] == "TARGET_FAILURE_PRESERVED"
        phase = "search" if n <= n_search else "verification"
        reduces = phase == "search" and preserved and len(kept) < best
        if reduces:
            best = len(kept)
        steps.append({"n": n, "phase": phase, "retained": kept, "size": len(kept), "outcome": e["outcome"], "failure_preserved": preserved, "dependencies_valid": valid, "duration_ms": e["ms"],
                      "new_smallest_preserving": reduces})
    inv, dep = classify(oracle.log[:n_search], pos, needs)
    return {"algorithm": alg, "workflow": "canonical", "length": len(ids), "target_failure_hash": TARGET, "budget": R.MAX_EVALS, "budget_exhausted": exhausted,
            "evaluations": n_search, "invalid_by_outcome": inv, "dependency_violating": dep, "verification_evaluations": len(oracle.log) - n_search, "final_retained": sorted(pos[i] for i in final),
            "is_1_minimal": None if exhausted else one_min, "steps": steps,
            "provenance": {"harness": "scripts/run_minimization_comparison.py (CountingOracle, Meter)", "oracle": "live replay against the local DemoShop app, seeded bug on",
                           "probdd_seed": 1000 if alg == "probdd" else None, "recorded": time.strftime("%Y-%m-%dT%H:%M:%S")}}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    env = await R.fresh_env()
    client = R.shared_http_client()
    index = {"code_commit": git, "har_sha256": R.sha(R.CANON_HAR), "algorithms": {}}
    try:
        for alg in R.ALGS:
            rec = await record(env, client, alg)
            p = OUT / f"{alg}.json"
            p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
            index["algorithms"][alg] = {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "evaluations": rec["evaluations"], "final": rec["final_retained"], "is_1_minimal": rec["is_1_minimal"]}
            print(f"[trace] {alg:<9} evals {rec['evaluations']:>3} verify {rec['verification_evaluations']} final {rec['final_retained']} 1-minimal {rec['is_1_minimal']}", flush=True)
    finally:
        await client.aclose()
        await env.stop()
    (OUT / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
