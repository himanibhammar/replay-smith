"""Generate the FINAL test set (fresh seeds, never used in development), in both id regimes. Run once, before any method code.

    python scripts/generate_final_test_set.py --final           (DemoShop BUG-001 x20 and TaskBoard TB-001/2/3 x10, each in sequential and opaque)

Writes storage/research/final_test_set/{demoshop,taskboard}/<regime>/*.har and manifest.json (SHA-256 of every HAR).
Each workload is verified by RE-EXECUTION: the same steps run twice on fresh buggy apps and must give identical statuses with exactly one failing step (the last). This check does not depend on any value-flow inference, so it cannot favor a method; whether a given replay graph mode can replay the opaque workload is measured later and reported.
Sequential replays only. The replay target is always the normal app on 127.0.0.1:8001.
"""
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(ROOT / "apps/backend/src"))
from final_guard import FINAL_DIR, require_final            # noqa: E402

DEMOSHOP_SEEDS = {"sequential": 61000, "opaque": 62000}      # fresh: development used 31000+ and a 20260 pilot
TASKBOARD_SEEDS = {"sequential": 71000, "opaque": 72000}     # development used 52000+
BANDS = ["short", "medium", "long"]
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def true_flows(steps_meta):
    """Ground-truth id flows (consumer index, producer index) from the generator's explicit `needs`, excluding the login token."""
    key2i = {s["key"]: s["i"] for s in steps_meta}
    return sorted({(s["i"], key2i[k]) for s in steps_meta for k in s["needs"] if k in key2i and k != "login"})


async def demoshop(regime: str, n: int, out: Path, final: str) -> dict:
    os.environ.setdefault("DEMOSHOP_PASSWORD", "AlicePassword123!")
    import run_minimization_comparison as R
    from replaysmith.engine.minimization.baselines.workload import build_steps, record, workload_meta
    from replaysmith.engine.validation.replay_check import WorkspaceProcessEnvironment, ingest_har, replay_once

    class OpaqueEnv(WorkspaceProcessEnvironment):
        async def start(self, bug_mode: bool = False) -> str:
            import asyncio as aio
            await self.stop()
            env = os.environ.copy()
            env.update(BUG_MODE="true", ENVIRONMENT="testing", RS_APP="demoshop", PYTHONPATH=str(self.workspace / "src") + os.pathsep + str(ROOT / "scripts"),
                       DATABASE_URL=f"sqlite+aiosqlite:///{Path(self._tmp, 'e.db').as_posix()}")
            self._log = open(Path(self._tmp, "uvicorn.log"), "wb")
            self._proc = await aio.create_subprocess_exec(sys.executable, "-m", "uvicorn", "opaque_asgi:app", "--host", self.host, "--port", str(self.port),
                                                          "--log-level", "warning", env=env, cwd=self._tmp, stdout=self._log, stderr=aio.subprocess.STDOUT)
            return self.base_url
    wdir = out / "demoshop" / regime; wdir.mkdir(parents=True, exist_ok=True)
    accepted, discarded, seed = [], [], DEMOSHOP_SEEDS[regime]
    while len(accepted) < n:
        band = BANDS[len(accepted) % 3]
        steps = build_steps(seed, band)
        har = wdir / f"f_ds_{regime[:3]}_{len(accepted):02d}_seed{seed}_{band}.har"
        statuses = []
        for rep in range(2):                                    # verify by re-execution on a fresh buggy app (independent of any value-flow inference)
            env = (OpaqueEnv if regime == "opaque" else WorkspaceProcessEnvironment)(R.WS, 8001, force_bug_mode=True)
            await env.prepare(); await env.start(bug_mode=True)
            assert await env.wait_ready(60)
            try:
                rec = record("http://localhost:8001", steps, har if rep == 0 else har.with_suffix(".rerun"))
            finally:
                await env.stop()
            statuses.append(rec["statuses"])
        har.with_suffix(".rerun").unlink(missing_ok=True)
        ok = statuses[0] == statuses[1] and [i for i, c in enumerate(statuses[0]) if c >= 400] == [len(steps) - 1]
        meta = workload_meta(seed, band, steps)
        r = type("R", (), {"reproduced": ok, "failing_step": len(steps) - 1, "structural_hash": None})
        if ok:
            meta.update({"id": har.stem, "har": har.name, "har_sha256": sha(har), "target_failure_hash": r.structural_hash, "id_regime": regime,
                         "true_flows": true_flows(meta["steps"]), "max_recorded_id_in_paths": None})
            accepted.append(meta)
        else:
            discarded.append({"seed": seed, "statuses": statuses}); har.unlink(missing_ok=True)
        print(f"[ds {regime}] seed {seed} {band} len {len(steps)} -> {'ACCEPT' if ok else 'DISCARD'}", flush=True)
        seed += 1
    shutil.rmtree(wdir / "work", ignore_errors=True)
    return {"app": "demoshop", "bug": "BUG-001", "regime": regime, "workloads": accepted, "discarded": discarded}


async def taskboard(regime: str, n: int, out: Path, final: str) -> list:
    import taskboard_workloads as W
    import taskboard_validate as tv
    res = []
    for bi, bug in enumerate(tv.BUGS):
        wdir = out / "taskboard" / regime; wdir.mkdir(parents=True, exist_ok=True)
        acc, disc = [], []
        for i in range(n):
            seed = TASKBOARD_SEEDS[regime] + bi * 100 + i
            steps = W.build(bug, seed)
            ws = tv.workspace(); tv.apply(ws, tv.APP / "benchmarks" / "injected" / W.BUG_FILES[bug])
            proc = W.serve(ws, 8011, regime)
            har = wdir / f"f_tb_{bug}_{regime[:3]}_{i:02d}_seed{seed}.har"
            try:
                st = W.record(steps, "http://127.0.0.1:8011", har)
            finally:
                proc.terminate(); proc.wait(10)
            fail_idx = [k for k, s in enumerate(st) if s >= 400]
            rec_ok = fail_idx == [len(steps) - 1]
            ok = False; rinfo = {}
            if rec_ok:                                          # re-execute the same steps on a fresh buggy app: same statuses, same single failing step
                proc = W.serve(ws, 8011, regime)
                har2 = har.with_suffix(".rerun")
                try:
                    st2 = W.record(steps, "http://127.0.0.1:8011", har2)
                finally:
                    proc.terminate(); proc.wait(10)
                har2.unlink(missing_ok=True)
                ok = st2 == st
                rinfo = {"failing_http_status": st[-1]}
            shutil.rmtree(ws, ignore_errors=True)
            meta = {"seed": seed, "bug": bug, "id_regime": regime, "length": len(steps),
                    "steps": [{"i": k, "key": s["key"], "method": s["method"], "role": s["role"], "needs": s["needs"]} for k, s in enumerate(steps)]}
            if ok:
                meta.update({"id": har.stem, "har": har.name, "har_sha256": sha(har), "true_flows": true_flows(meta["steps"]), **rinfo}); acc.append(meta)
            else:
                disc.append({"seed": seed, "recorded_ok": rec_ok}); har.unlink(missing_ok=True)
            print(f"[tb {bug} {regime}] seed {seed} len {len(steps)} -> {'ACCEPT' if ok else 'DISCARD'}", flush=True)
        res.append({"app": "taskboard", "bug": bug, "regime": regime, "workloads": acc, "discarded": disc})
        shutil.rmtree(wdir / "work", ignore_errors=True)
    return res


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--smoke-out", default=None, help="write to this scratch directory instead (code smoke test; never the final directory; the guard is not applied)")
    ap.add_argument("--ds-n", type=int, default=20); ap.add_argument("--tb-n", type=int, default=10)
    a = ap.parse_args()
    if a.smoke_out:
        commit, out = "smoke", Path(a.smoke_out).resolve()
        assert FINAL_DIR not in out.parents and out != FINAL_DIR
    else:
        commit = require_final(a.final); out = FINAL_DIR
    if (out / "manifest.json").exists():
        sys.exit("manifest.json exists: the final set is frozen and is not regenerated")
    out.mkdir(parents=True, exist_ok=True)
    groups = []
    for regime in ("sequential", "opaque"):                  # all DemoShop first: the TaskBoard glue patches the shared replay environment globally
        groups.append(await demoshop(regime, a.ds_n, out, commit))
    for regime in ("sequential", "opaque"):
        groups += await taskboard(regime, a.tb_n, out, commit)
    man = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "generator_commit": commit, "demoshop_seed_bases": DEMOSHOP_SEEDS, "taskboard_seed_bases": TASKBOARD_SEEDS,
           "groups": groups,
           "counts": {f"{g['app']}/{g['bug']}/{g['regime']}": len(g["workloads"]) for g in groups}}
    (out / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    print(json.dumps(man["counts"], indent=1))


if __name__ == "__main__":
    asyncio.run(main())
