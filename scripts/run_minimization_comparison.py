"""Run the pre-registered minimization comparison (ReplayDD vs ddmin, probdd, cdd_lite) on DemoShop BUG-001 workloads.

Resumable: results.jsonl is append-only and keyed by (workflow, algorithm, rep); completed keys are skipped. Sequential only
(one shared buggy DemoShop on port 8001). Never touches the network beyond 127.0.0.1, never reads any API key.

    python scripts/run_minimization_comparison.py --out storage/research/minimization_comparison --workflows 20
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore                       # noqa: E402
from replaysmith.engine.minimization.algorithm.replaydd_engine import ReplayDDEngine                         # noqa: E402
from replaysmith.engine.minimization.baselines import algorithms as A                                        # noqa: E402
from replaysmith.engine.minimization.baselines.harness import BudgetExhausted, CountingOracle, Meter, classify, shared_http_client  # noqa: E402
from replaysmith.engine.minimization.baselines.workload import LENGTH_BANDS, build_steps, record, workload_meta  # noqa: E402
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder                  # noqa: E402
from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper                  # noqa: E402
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration                   # noqa: E402
from replaysmith.engine.validation.replay_check import ORIGIN, WorkspaceProcessEnvironment, ingest_har, replay_once  # noqa: E402

WS = ROOT / "demo-shop"
PW = "AlicePassword123!"
CANON_HAR = ROOT / "apps" / "backend" / "tests" / "fixtures" / "har" / "demoshop_coupon_benchmark.har"
MAX_EVALS, MAX_SECONDS = 300, 1500.0
REPS = {"replaydd": 1, "ddmin": 1, "probdd": 3, "cdd_lite": 1}
SEED_BASE = 31000                                     # evaluation seeds; the pilot used 20260-20262 and is NOT part of the evaluation
ALGS = ["replaydd", "ddmin", "probdd", "cdd_lite"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


async def fresh_env() -> WorkspaceProcessEnvironment:
    env = WorkspaceProcessEnvironment(WS, 8001, force_bug_mode=True)
    await env.prepare(); await env.start(bug_mode=True)
    assert await env.wait_ready(60), "DemoShop not ready"
    return env


async def make_workloads(out: Path, n: int) -> list[dict]:
    wdir = out / "workloads"; wdir.mkdir(parents=True, exist_ok=True)
    plan_path = out / "workloads.json"
    if plan_path.exists():
        return json.loads(plan_path.read_text())["workloads"]
    accepted, discarded, seed = [], [], SEED_BASE
    bands = list(LENGTH_BANDS)
    while len(accepted) < n:
        band = bands[len(accepted) % len(bands)]
        steps = build_steps(seed, band)
        har = wdir / f"w{len(accepted):02d}_seed{seed}_{band}.har"
        env = await fresh_env()
        try:
            record("http://localhost:8001", steps, har)
        finally:
            await env.stop()
        store, tmpl = await ingest_har(har, out / "work" / f"gen_{seed}", f"gen-{seed}")
        r = await replay_once(store, tmpl, WS, True, f"gen-{seed}")
        ok = bool(r.reproduced) and r.failing_step == len(steps) - 1
        meta = workload_meta(seed, band, steps)
        if ok:
            meta.update({"id": har.stem, "har": har.name, "har_sha256": sha(har), "target_failure_hash": r.structural_hash})
            accepted.append(meta)
        else:
            discarded.append({"seed": seed, "band": band, "reproduced": bool(r.reproduced), "failing_step": r.failing_step, "expected_failing_step": len(steps) - 1})
            har.unlink(missing_ok=True)
        print(f"[gen] seed {seed} {band} len {len(steps)} -> {'ACCEPT' if ok else 'DISCARD'}", flush=True)
        seed += 1
    # canonical 9-request workflow
    canon_meta = {"id": "canonical", "har": str(CANON_HAR.relative_to(ROOT)).replace("\\", "/"), "har_sha256": sha(CANON_HAR), "seed": None, "band": "canonical", "length": 9,
                  "target_failure_hash": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
                  "steps": [{"i": i, "key": f"c{i}", "needs": [] if i == 0 else ["c0"], "role": "canonical"} for i in range(9)]}
    plan_path.write_text(json.dumps({"workloads": accepted + [canon_meta], "discarded": discarded, "seed_base": SEED_BASE}, indent=1))
    return accepted + [canon_meta]


def needs_by_index(meta: dict) -> dict[int, set[int]]:
    key2i = {s["key"]: s["i"] for s in meta["steps"]}
    return {s["i"]: {key2i[k] for k in s["needs"] if k in key2i} for s in meta["steps"]}


async def run_one(env, client, out: Path, meta: dict, alg: str, rep: int, git: str) -> dict:
    wid = meta["id"]
    har = (ROOT / meta["har"]) if meta["id"] == "canonical" else (out / "workloads" / meta["har"])
    store, tmpl = await ingest_har(har, out / "work" / f"run_{wid}", wid)
    vg = store.load_value_graph(tmpl.workflow_id)
    ids = [i.interaction_id for i in tmpl.interactions]
    pos = {iid: k for k, iid in enumerate(ids)}
    needs = needs_by_index(meta)
    cfg = MinimizationConfiguration(minimization_id=f"cmp-{wid}-{alg}-{rep}", workflow_id=tmpl.workflow_id, authorized_target_origin=ORIGIN,
                                    target_failure_hash=meta["target_failure_hash"], target_interaction_id=ids[-1], algorithm="replaydd" if alg == "replaydd" else "ddmin",
                                    initial_partitions=2, max_evaluations=MAX_EVALS, max_duration_seconds=MAX_SECONDS, candidate_timeout_seconds=30.0,
                                    dependency_grouping_enabled=(alg == "replaydd"), probability_ranking_enabled=(alg == "replaydd"),
                                    verify_1_minimality=False, secret_bindings={"password": PW})
    oracle = CountingOracle(config=cfg, environment=env, http_client=client)
    builder = CandidateBuilder(tmpl)
    meter = Meter(cfg, oracle, builder, MAX_EVALS, MAX_SECONDS)
    producers = {}
    if alg == "cdd_lite":
        g = DependencyGrouper(vg)
        producers = {i: set(g.get_producers(i)) for i in ids}
    t0 = time.perf_counter()
    exhausted, final, internal = False, None, {}
    try:
        if alg == "replaydd":
            methods = {i.interaction_id: getattr(i.request, "method", "POST") for i in tmpl.interactions}
            rpt = await ReplayDDEngine(config=cfg, base_workflow=tmpl, oracle=oracle, value_graph=vg, interaction_methods=methods).minimize()
            final = list(rpt.minimized_interaction_ids)
            internal = {"engine_total_evaluations": rpt.total_evaluations, "engine_oracle_executions": rpt.oracle_executions,
                        "invalid_candidates_avoided_statically": rpt.invalid_candidates_avoided, "cached_evaluations": rpt.cached_evaluations}
            exhausted = len(oracle.log) >= MAX_EVALS
        elif alg == "ddmin":
            final = await A.ddmin(ids, meter.test, MAX_EVALS)
        elif alg == "probdd":
            final = await A.probdd(ids, meter.test, random.Random(1000 + rep), max_tests=MAX_EVALS)
        else:
            final = await A.cdd_lite(ids, meter.test, producers, MAX_EVALS)
    except BudgetExhausted:
        exhausted, final = True, meter.best or ids
    search_secs = time.perf_counter() - t0
    n_search = len(oracle.log)
    inv, dep = classify(oracle.log, pos, needs)
    # independent 1-minimality pass, identical for all algorithms (separately counted; cache-aware via the meter)
    for e in oracle.log:                                                     # seed the meter cache with what the search already learned
        meter.cache.setdefault(frozenset(e["ids"]), e["outcome"] == "TARGET_FAILURE_PRESERVED")
    before = len(oracle.log)
    one_min, verify_exhausted = True, False
    try:
        for x in list(final):
            rest = [y for y in final if y != x]
            if rest and await meter.test(rest):
                one_min = False
                break
    except BudgetExhausted:
        verify_exhausted = True
    final_ok = bool(final) and await _still_fails(meter, final)
    rec = {"workflow": wid, "band": meta["band"], "length": meta["length"], "algorithm": alg, "rep": rep, "code_commit": git,
           "evaluations": n_search, "invalid_by_outcome": inv, "dependency_violating": dep,
           "verification_evaluations": len(oracle.log) - before, "final_length": len(final), "final_fails": final_ok,
           "is_1_minimal": (None if (verify_exhausted or exhausted) else one_min), "budget_exhausted": exhausted or verify_exhausted,
           "search_seconds": round(search_secs, 2), "oracle_seconds": round(sum(e["ms"] for e in oracle.log[:n_search]) / 1000.0, 2),
           "final_keys": sorted(pos[i] for i in final), "outcome_counts": _counts(oracle.log[:n_search]), **internal}
    return rec


async def _still_fails(meter: Meter, final) -> bool:
    return meter.cache.get(frozenset(final), False) or await meter.test(final)


def _counts(log):
    c = {}
    for e in log:
        c[e["outcome"]] = c.get(e["outcome"], 0) + 1
    return c


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="storage/research/minimization_comparison")
    ap.add_argument("--workflows", type=int, default=20)
    ap.add_argument("--limit-workflows", type=int, default=None, help="pilot: only the first K workloads (+ none)")
    ap.add_argument("--algorithms", default=",".join(ALGS))
    ap.add_argument("--prereg-commit", default=None, help="git hash of the commit that contains the pre-registration")
    ap.add_argument("--allow-dirty", action="store_true", help="pilot only; the real run refuses a dirty code tree")
    a = ap.parse_args()
    out = (ROOT / a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "apps", "demo-shop", "scripts/run_minimization_comparison.py"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    if dirty and not a.allow_dirty:
        sys.exit("refusing to run: the code under test (apps/, demo-shop/, this script) has uncommitted changes")
    meta_path = out / "meta.json"
    if not meta_path.exists():
        meta_path.write_text(json.dumps({"code_commit_tested": git, "prereg_commit": a.prereg_commit, "max_evaluations": MAX_EVALS, "max_seconds": MAX_SECONDS, "reps": REPS,
                                         "seed_base": SEED_BASE, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "python": sys.version.split()[0]}, indent=1))
    works = await make_workloads(out, a.workflows)
    if a.limit_workflows:
        works = works[: a.limit_workflows]
    res_path = out / "results.jsonl"
    done = set()
    if res_path.exists():
        for line in res_path.read_text().splitlines():
            r = json.loads(line); done.add((r["workflow"], r["algorithm"], r["rep"]))
    algs = a.algorithms.split(",")
    env = await fresh_env()
    client = shared_http_client()
    try:
        for meta in works:
            for alg in algs:
                for rep in range(REPS[alg]):
                    if (meta["id"], alg, rep) in done:
                        continue
                    rec = await run_one(env, client, out, meta, alg, rep, git)
                    rec["code_dirty"] = dirty
                    with res_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(rec) + "\n")
                    print(f"[run] {meta['id']:<28} {alg:<9} rep{rep} len{meta['length']:>3} -> {rec['final_length']:>2} evals {rec['evaluations']:>3} invalid {rec['invalid_by_outcome']:>3} dep {rec['dependency_violating']:>3} 1min {rec['is_1_minimal']} {rec['search_seconds']}s", flush=True)
    finally:
        await client.aclose()
        await env.stop()


if __name__ == "__main__":
    asyncio.run(main())
