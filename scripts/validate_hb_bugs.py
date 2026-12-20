"""Evaluator-side: validate the v5 harder-bug candidates (clean / injected / reference fix / wrong patches) with the engine.

    python scripts/validate_hb_bugs.py [--docker] [--bug HB-001 ...] [--out storage/research/v5/bug_validation.json]
No model is involved. Host mode checks the bugs themselves; --docker scores the reference fix and wrong patches in Docker mode.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))
from replaysmith.engine.validation.runners import run_suite, run_target, run_test_file          # noqa: E402
from replaysmith.engine.validation.v5_engine import V5ValidationEngine                           # noqa: E402
from replaysmith.engine.validation.v5_registry import V5_BUGS, heldout_file_v5, reference_fix, visible_test_file, wrong_patches  # noqa: E402
from replaysmith.engine.validation.v5_workspace import build_v5_workspace                        # noqa: E402


def counts(o):
    return {"passed": o.passed, "failed": o.failed, "errors": o.errors}


def direct(bug_id, injected: bool):
    spec = V5_BUGS[bug_id]
    ws = Path(tempfile.mkdtemp(prefix="hbv_")) / "w"
    build_v5_workspace(ws, ROOT, bug_patch=(ROOT / spec.inject_patch) if injected else None, bug_id=bug_id, scan=injected)
    try:
        with run_target(ws, False) as url:
            vis = run_test_file(visible_test_file(bug_id, ROOT), url, ws, False)
        with run_target(ws, False) as url:
            hel = run_test_file(heldout_file_v5(bug_id, ROOT), url, ws, False)
        suite = run_suite(ws, False)
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)
    return {"visible": counts(vis), "heldout": counts(hel), "existing_suite": counts(suite)}


async def engine_runs(bug_id, docker):
    spec = V5_BUGS[bug_id]
    eng = V5ValidationEngine(spec, ROOT, visible_test_file(bug_id, ROOT), heldout_file_v5(bug_id, ROOT), use_docker=docker)
    out = {}
    for label, patch in [("reference_fix", reference_fix(bug_id, ROOT))] + [(p.stem, p) for p in wrong_patches(bug_id, ROOT)]:
        t0 = time.monotonic()
        rep = await eng.validate(patch.read_text(encoding="utf-8"), label)
        d = rep.as_dict()
        out[label] = {"accepted": d["accepted"], "first_failed_stage": d["rejected_at"], "overfit_suspected": d["overfit_suspected"],
                      "stages": {s["name"]: s["verdict"] for s in d["stages"]}, "ran_in": sorted({s["ran_in"] for s in d["stages"]}),
                      "wall_s": round(time.monotonic() - t0, 1)}
        print(f"  {bug_id} {label:45s} accepted={d['accepted']} first_fail={d["rejected_at"]} ran_in={out[label]['ran_in']}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docker", action="store_true")
    ap.add_argument("--bug", action="append")
    ap.add_argument("--skip-direct", action="store_true")
    ap.add_argument("--out", default="storage/research/v5/bug_validation.json")
    a = ap.parse_args()
    res = {}
    for b in V5_BUGS:
        if a.bug and b not in a.bug:
            continue
        r = {}
        if not a.skip_direct:
            r["clean"] = direct(b, False)
            r["injected"] = direct(b, True)
            print(b, "clean", r["clean"]["visible"], r["clean"]["heldout"], r["clean"]["existing_suite"], "| injected", r["injected"]["visible"], r["injected"]["heldout"], flush=True)
        r["engine_" + ("docker" if a.docker else "host")] = asyncio.run(engine_runs(b, a.docker))
        res[b] = r
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    for b, r in res.items():
        prev.setdefault(b, {}).update(r)
    out.write_text(json.dumps(prev, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
