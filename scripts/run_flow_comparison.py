"""Task C/F runner: ReplayDD v1/v2, ddmin, ddmin-pinned, ProbDD, cdd_lite (v1 graph), cdd_lite (v2 graph) on DemoShop BUG-001 workloads.

Identical ORACLE for every variant: the replay template is built with the v2 value flows (so opaque ids can be rebound at all) and the same
real replays/fingerprint match/counting rules as Prompt 31 Task 1. What differs is only what a variant may SEARCH with: no graph (ddmin,
ddmin-pinned, ProbDD), the v1 graph (replaydd_v1, cdd_lite_v1) or the v2 graph (replaydd_v2, cdd_lite_v2).

    python scripts/run_flow_comparison.py --set dev   --out storage/research/flow_comparison_dev  [--prereg-commit H]
    python scripts/run_flow_comparison.py --set final --final --out storage/research/final_evaluation/minimization [--prereg-commit H]
The final set is read only through scripts/final_guard.py (needs --final and a clean tree; writes the method commit into the output).
Sequential, resumable (results.jsonl is append-only). Port 8001 must be free.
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
sys.path[:0] = [str(ROOT / "apps/backend/src"), str(ROOT / "scripts")]
import flow_eval_lib as F                                                                                     # noqa: E402
import run_minimization_comparison as R                                                                      # noqa: E402
from final_guard import FINAL_DIR, require_final                                                            # noqa: E402
from replaysmith.engine.minimization.algorithm.replaydd_engine import ReplayDDEngine                         # noqa: E402
from replaysmith.engine.minimization.baselines import algorithms as A                                        # noqa: E402
from replaysmith.engine.minimization.baselines.harness import BudgetExhausted, CountingOracle, Meter, classify, shared_http_client  # noqa: E402
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder                  # noqa: E402
from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper                  # noqa: E402
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration                   # noqa: E402
from replaysmith.engine.validation.replay_check import ORIGIN                                                # noqa: E402

VARIANTS = ["replaydd_v1", "replaydd_v2", "ddmin", "ddmin_pinned", "probdd", "cdd_lite_v1", "cdd_lite_v2"]
REPS = {"probdd": 2}
MAX_EVALS, MAX_SECONDS = R.MAX_EVALS, R.MAX_SECONDS
PW = R.PW


def load_workloads(which: str, regime: str | None, limit: int | None):
    if which == "dev":
        d = ROOT / "storage/research/minimization_comparison"
        ws = json.loads((d / "workloads.json").read_text())["workloads"]
        out = [dict(w, base=d / "workloads", har_path=(ROOT / w["har"]) if w["id"] == "canonical" else d / "workloads" / w["har"], regime="sequential") for w in ws]
    else:
        man = json.loads((FINAL_DIR / "manifest.json").read_text())
        out = []
        for g in man["groups"]:
            if g["app"] == "demoshop" and (regime is None or g["regime"] == regime):
                out += [dict(w, har_path=FINAL_DIR / "demoshop" / g["regime"] / w["har"], regime=g["regime"]) for w in (g["workloads"][:limit] if limit else g["workloads"])]
    return out[:limit] if (limit and which == "dev") else out


async def run_one(env, client, work: Path, meta: dict, variant: str, rep: int, git: str, target_hash: str, parts) -> dict:
    store, tmpl, vg1, vg2 = parts
    ids = [i.interaction_id for i in tmpl.interactions]
    pos = {iid: k for k, iid in enumerate(ids)}
    needs = R.needs_by_index(meta)
    alg_kind = "replaydd" if variant.startswith("replaydd") else "other"
    cfg = MinimizationConfiguration(minimization_id=f"cmp-{meta['id']}-{variant}-{rep}", workflow_id=tmpl.workflow_id, authorized_target_origin=ORIGIN,
                                    target_failure_hash=target_hash, target_interaction_id=ids[-1], algorithm="replaydd" if alg_kind == "replaydd" else "ddmin",
                                    initial_partitions=2, max_evaluations=MAX_EVALS, max_duration_seconds=MAX_SECONDS, candidate_timeout_seconds=30.0,
                                    dependency_grouping_enabled=(alg_kind == "replaydd"), probability_ranking_enabled=(alg_kind == "replaydd"),
                                    verify_1_minimality=False, secret_bindings={"password": PW})
    oracle = CountingOracle(config=cfg, environment=env, http_client=client)
    builder = CandidateBuilder(tmpl)
    meter = Meter(cfg, oracle, builder, MAX_EVALS, MAX_SECONDS)
    vg = vg1 if variant.endswith("_v1") else vg2
    t0 = time.perf_counter()
    exhausted, final, internal = False, None, {}
    try:
        if variant.startswith("replaydd"):
            methods = {i.interaction_id: getattr(i.request, "method", "POST") for i in tmpl.interactions}
            rpt = await ReplayDDEngine(config=cfg, base_workflow=tmpl, oracle=oracle, value_graph=vg, interaction_methods=methods).minimize()
            final = list(rpt.minimized_interaction_ids)
            internal = {"engine_total_evaluations": rpt.total_evaluations, "invalid_candidates_avoided_statically": rpt.invalid_candidates_avoided}
            exhausted = len(oracle.log) >= MAX_EVALS
        elif variant == "ddmin":
            final = await A.ddmin(ids, meter.test, MAX_EVALS)
        elif variant == "ddmin_pinned":
            final = await A.ddmin_pinned(ids, meter.test, [ids[-1]], MAX_EVALS)
        elif variant == "probdd":
            final = await A.probdd(ids, meter.test, random.Random(1000 + rep), max_tests=MAX_EVALS)
        else:
            g = DependencyGrouper(vg)
            final = await A.cdd_lite(ids, meter.test, {i: set(g.get_producers(i)) for i in ids}, MAX_EVALS)
    except BudgetExhausted:
        exhausted, final = True, meter.best or ids
    search_secs = time.perf_counter() - t0
    n_search = len(oracle.log)
    inv, dep = classify(oracle.log, pos, needs)
    for e in oracle.log:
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
    final_ok = bool(final) and (meter.cache.get(frozenset(final), False) or await meter.test(final))
    return {"workflow": meta["id"], "regime": meta.get("regime"), "band": meta["band"], "length": meta["length"], "algorithm": variant, "rep": rep, "code_commit": git,
            "evaluations": n_search, "invalid_by_outcome": inv, "dependency_violating": dep, "verification_evaluations": len(oracle.log) - before,
            "final_length": len(final), "final_fails": final_ok, "is_1_minimal": (None if (verify_exhausted or exhausted) else one_min),
            "budget_exhausted": exhausted or verify_exhausted, "search_seconds": round(search_secs, 2),
            "final_keys": sorted(pos[i] for i in final), "outcome_counts": R._counts(oracle.log[:n_search]), **internal}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["dev", "final"], required=True)
    ap.add_argument("--final", action="store_true"); ap.add_argument("--out", required=True)
    ap.add_argument("--prereg-commit", default=None); ap.add_argument("--regime", choices=["sequential", "opaque"], default=None)
    ap.add_argument("--limit", type=int, default=None, help="dev: first N workflows; final: first N per regime"); ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--allow-dirty", action="store_true", help="development smoke tests only; refused with --set final")
    a = ap.parse_args()
    if a.set == "final":
        git = require_final(a.final)
    else:
        git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        if subprocess.run(["git", "status", "--porcelain", "--", "apps", "demo-shop", "scripts"], cwd=ROOT, capture_output=True, text=True).stdout.strip() and not a.allow_dirty:
            sys.exit("refusing: code under test has uncommitted changes (pass --allow-dirty for a smoke test only)")
    out = (ROOT / a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    meta_path = out / "meta.json"
    if not meta_path.exists():
        meta_path.write_text(json.dumps({"method_commit": git, "prereg_commit": a.prereg_commit, "set": a.set, "variants": a.variants.split(","), "reps": REPS,
                                         "max_evaluations": MAX_EVALS, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=1))
    works = load_workloads(a.set, a.regime, a.limit)
    resf, flowf = out / "results.jsonl", out / "flow_scores.jsonl"
    done = {(json.loads(l)["workflow"], json.loads(l)["algorithm"], json.loads(l)["rep"]) for l in resf.read_text().splitlines()} if resf.exists() else set()
    skipped = {json.loads(l)["workflow"] for l in (out / "not_evaluable.jsonl").read_text().splitlines()} if (out / "not_evaluable.jsonl").exists() else set()
    env = await R.fresh_env()
    client = shared_http_client()
    try:
        for meta in works:
            if meta["id"] in skipped:
                continue
            todo = [(v, r) for v in a.variants.split(",") for r in range(REPS.get(v, 1)) if (meta["id"], v, r) not in done]
            if not todo:
                continue
            work = out / "work" / meta["id"]
            parts = F.ingest_both(meta["har_path"], work, meta["id"][:30])
            store, tmpl, vg1, vg2 = parts
            ids = [i.interaction_id for i in tmpl.interactions]
            probe_cfg = MinimizationConfiguration(minimization_id="probe", workflow_id=tmpl.workflow_id, authorized_target_origin=ORIGIN, target_failure_hash="probe",
                                                  target_interaction_id=ids[-1], algorithm="ddmin", initial_partitions=2, max_evaluations=5, max_duration_seconds=120.0,
                                                  candidate_timeout_seconds=30.0, verify_1_minimality=False, secret_bindings={"password": PW})
            ev = await CountingOracle(config=probe_cfg, environment=env, http_client=client).evaluate_candidate(CandidateBuilder(tmpl).build_candidate(retained_interaction_ids=ids))
            target = ev.observed_failure_hash
            if not target or str(getattr(ev.outcome, "value", ev.outcome)) in ("SUCCESS", "EXECUTION_ERROR", "UNRESOLVED_REFERENCE", "INVALID_WORKFLOW"):
                with (out / "not_evaluable.jsonl").open("a") as f:
                    f.write(json.dumps({"workflow": meta["id"], "regime": meta.get("regime"), "outcome": str(getattr(ev.outcome, "value", ev.outcome))}) + "\n")
                print(f"[skip] {meta['id']}: full workflow did not reproduce under the oracle ({ev.outcome})", flush=True)
                continue
            if meta.get("target_failure_hash") and meta["target_failure_hash"] != target:
                print(f"[note] {meta['id']}: fingerprint differs from the one recorded at generation", flush=True)
            true = F_true(meta)
            if not flowf.exists() or meta["id"] not in flowf.read_text():
                with flowf.open("a") as f:
                    f.write(json.dumps({"workflow": meta["id"], "regime": meta.get("regime"), "true": len(true), "v1": F.flow_scores(F.predicted_flows(vg1), true),
                                        "v2": F.flow_scores(F.predicted_flows(vg2), true), "method_commit": git}) + "\n")
            for v, r in todo:
                rec = await run_one(env, client, work, meta, v, r, git, target, parts)
                with resf.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
                print(f"[run] {meta['id'][:30]:<30} {v:<13} rep{r} len{meta['length']:>3} -> {rec['final_length']:>2} evals {rec['evaluations']:>3} dep {rec['dependency_violating']:>3} 1min {rec['is_1_minimal']} {rec['search_seconds']}s", flush=True)
    finally:
        await client.aclose(); await env.stop()


def F_true(meta):
    key2i = {s["key"]: s["i"] for s in meta["steps"]}
    return {(s["i"], key2i[k]) for s in meta["steps"] for k in s["needs"] if k in key2i and k != "login"}


if __name__ == "__main__":
    asyncio.run(main())
