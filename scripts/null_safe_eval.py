"""DEVELOPMENT-data evaluation of the opt-in null-safe synthesis flag (Prompt 32, Task B). Never reads the final test set.

For each development workload: replay the full workflow on the buggy app (target fingerprint), then synthesize the visible regression test twice
from the SAME workflow, flag off and flag on, each with the library's dual buggy/fixed verification (5 repetitions). Records whether the
synthesized test discriminates buggy from fixed. The workflow is NOT minimized here (both conditions are identical in that respect).
    python scripts/null_safe_eval.py --app taskboard [--per-bug 10]      python scripts/null_safe_eval.py --app demoshop --limit 6
"""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("--app", choices=["taskboard", "demoshop"], required=True)
ap.add_argument("--per-bug", type=int, default=10); ap.add_argument("--limit", type=int, default=6)
ap.add_argument("--out", default="storage/research/null_safe_dev")
ap.add_argument("--flow-mode", choices=["v1", "v2"], default="v1", help="value-flow mode used to ingest (v2 is needed to rebind opaque ids at all)")
ap.add_argument("--workloads-json", default=None, help="explicit list [{bug, har_path, regime}] (used by the guarded final evaluation)")
A = ap.parse_args()
os.environ["DEMOSHOP_PASSWORD"] = "AlicePass123!" if A.app == "taskboard" else "AlicePassword123!"
os.environ["TEST_PASSWORD"] = os.environ["DEMOSHOP_PASSWORD"]
sys.path[:0] = [str(ROOT / "apps/backend/src"), str(ROOT / "scripts")]
import taskboard_validate as tv                                             # noqa: E402
from replaysmith.engine.validation import replay_check                       # noqa: E402
if A.app == "taskboard":
    import taskboard_pipeline as P                                           # noqa: E402
    P.install_glue(); ENV = P.TBEnv
else:
    ENV = replay_check.WorkspaceProcessEnvironment
from replaysmith.engine.synthesis.models.synthesis_report import SynthesisConfiguration   # noqa: E402
from replaysmith.engine.synthesis.services.synthesis_service import SynthesisService      # noqa: E402


async def synth(store, wf_id, target_hash, buggy_ws, fixed_ws, buggy_mode, null_safe, work):
    be = ENV(buggy_ws, 8031, force_bug_mode=buggy_mode); fe = ENV(fixed_ws, 8032, force_bug_mode=False)
    try:
        cfg = SynthesisConfiguration(test_framework="pytest", output_async=True, include_traceability_comments=True, enable_verification=True,
                                     verification_repetitions=5, null_safe=null_safe)
        r = await SynthesisService(artifact_store=store).synthesize_regression_test(
            workflow_id=wf_id, target_failure_hash=target_hash, config=cfg, candidate_interaction_ids=None, authorized_target_origin="http://127.0.0.1:8031",
            buggy_environment=be, fixed_environment=fe, persist_report=True)
    finally:
        await be.stop(); await fe.stop()
    v = r.verification
    code = r.generated_code
    return {"verification": v.outcome.value if v else None, "discriminating": bool(getattr(v, "is_discriminating", False)),
            "buggy_runs_failed": sum(1 for x in (v.buggy_runs if v else []) if not x.passed), "fixed_runs_passed": sum(1 for x in (v.fixed_runs if v else []) if x.passed),
            "assertions": len(r.test_case.assertions), "code_sha256": hashlib.sha256(code.encode()).hexdigest()}


async def main():
    out = ROOT / A.out; out.mkdir(parents=True, exist_ok=True)
    resf = out / f"{A.app}.jsonl"
    done = {json.loads(l)["workload"] for l in resf.read_text().splitlines()} if resf.exists() else set()
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    regimes = {}
    if A.workloads_json:
        import final_guard
        items = json.loads(Path(A.workloads_json).read_text())
        final_guard.check_paths([i["har_path"] for i in items])
        jobs = [(i["bug"], Path(i["har_path"])) for i in items]
        regimes = {Path(i["har_path"]).name: i.get("regime") for i in items}
    elif A.app == "taskboard":
        wls = json.loads((ROOT / "storage/research/taskboard/workloads/workloads.json").read_text())["workloads"]
        jobs = [(w["bug"], ROOT / "storage/research/taskboard/workloads" / w["har"]) for bug in tv.BUGS for w in [x for x in wls if x["bug"] == bug][: A.per_bug]]
    else:
        wls = json.loads((ROOT / "storage/research/minimization_comparison/workloads.json").read_text())["workloads"]
        pick = [w for w in wls if w["id"] != "canonical"]
        pick = [w for b in ("short", "medium", "long") for w in [x for x in pick if x["band"] == b][: A.limit // 3]]
        jobs = [("BUG-001", ROOT / "storage/research/minimization_comparison/workloads" / w["har"]) for w in pick]
    fixed_ws = tv.workspace() if A.app == "taskboard" else ROOT / "demo-shop"
    buggy_cache = {}
    for bug, har in jobs:
        if har.name in done:
            continue
        if A.app == "taskboard":
            if bug not in buggy_cache:
                ws = tv.workspace(); tv.apply(ws, tv.APP / "benchmarks" / "injected" / f"{bug.replace('-', '_')}_inject.patch"); buggy_cache[bug] = ws
            buggy_ws, mode = buggy_cache[bug], False
        else:
            buggy_ws, mode = ROOT / "demo-shop", True
        work = out / "work" / har.stem; shutil.rmtree(work, ignore_errors=True)
        t0 = time.monotonic()
        import flow_eval_lib as FL
        store, tmpl = FL.ingest_mode(har, work / "store", har.stem[:30], A.flow_mode)
        rep = await replay_check.replay_once(store, tmpl, buggy_ws, mode, "nsafe")
        rec = {"app": A.app, "bug": bug, "workload": har.name, "regime": regimes.get(har.name, "sequential"), "flow_mode": A.flow_mode, "code_commit": git, "reproduced": bool(rep.reproduced)}
        if rep.reproduced:
            for label, flag in (("off", False), ("on", True)):
                try:
                    rec[label] = await synth(store, tmpl.workflow_id, rep.structural_hash, buggy_ws, fixed_ws, mode, flag, work)
                except Exception as e:
                    rec[label] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        rec["seconds"] = round(time.monotonic() - t0, 1)
        with resf.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"[ns] {bug} {har.name[:40]} off={rec.get('off', {}).get('discriminating')} on={rec.get('on', {}).get('discriminating')} {rec['seconds']}s", flush=True)
        shutil.rmtree(work, ignore_errors=True)
    for ws in buggy_cache.values():
        shutil.rmtree(ws, ignore_errors=True)
    if A.app == "taskboard":
        shutil.rmtree(fixed_ws, ignore_errors=True)

asyncio.run(main())
