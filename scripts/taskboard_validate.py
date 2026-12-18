"""EVALUATOR-SIDE validation of TaskBoard candidate patches (a deliberately small stand-in; NOT the ValidationEngine).

The repository's ValidationEngine is hardwired to DemoShop (workspace builder copies demo-shop, runners start demo_shop.main:app,
stage 5 replays on 127.0.0.1:8001). Generalising it is a change in a protected area and is listed under "Needs approval".
This script covers only what the TaskBoard generalization test needs: for each bug,
  clean app           : app suite passes, visible test passes, held-out passes
  buggy app           : app suite passes, visible test FAILS, held-out FAILS
  correct fix         : all pass
  each wrong patch    : app suite passes, visible test PASSES, held-out FAILS  (the overfitting property)
Ground truth lives in storage/benchmarks/ground_truth_taskboard/ and is never copied into the agent workspace it builds.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "taskboard-app"
GT = ROOT / "storage" / "benchmarks" / "ground_truth_taskboard"
BUGS = ["TB-001", "TB-002", "TB-003"]


def workspace() -> Path:
    ws = Path(tempfile.mkdtemp(prefix="tbws_"))
    shutil.copytree(APP / "src", ws / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(APP / "tests", ws / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(APP / "pyproject.toml", ws / "pyproject.toml")
    for p in ws.rglob("*"):
        assert "ground_truth" not in str(p).lower() and "heldout" not in p.name.lower(), p       # guard: nothing evaluator-only in the workspace
    return ws


def apply(ws: Path, patch: Path, reverse=False):
    args = ["git", "apply", "--whitespace=nowarn"] + (["-R"] if reverse else []) + [str(patch)]
    r = subprocess.run(args, cwd=ws, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"patch {patch.name} does not apply: {r.stderr[:300]}")


def pytest(ws: Path, target: str) -> bool:
    env = {**os.environ, "PYTHONPATH": str(ws / "src"), "TASKBOARD_DB": ":memory:"}
    r = subprocess.run([sys.executable, "-m", "pytest", target, "-q", "-p", "no:cacheprovider", "-W", "ignore", "--rootdir", str(ws)], cwd=ws, capture_output=True, text=True, env=env)
    return r.returncode == 0


def evaluate(bug: str, candidate: str | None) -> dict:
    """candidate: None=clean app, 'buggy', or a patch name applied on top of the buggy app."""
    ws = workspace()
    try:
        if candidate is not None:
            apply(ws, APP / "benchmarks" / "injected" / f"{bug.replace('-', '_')}_inject.patch")
        if candidate not in (None, "buggy"):
            apply(ws, GT / bug / "patches" / f"{candidate}.patch")
        vis = APP / "benchmarks" / "visible" / f"test_visible_{bug.lower().replace('-', '')}.py"
        held = next((GT / bug / "heldout").glob("test_heldout_*.py"))
        shutil.copy2(vis, ws / vis.name)
        shutil.copy2(held, ws / held.name)                          # evaluator-side copy used only for scoring
        return {"app_suite": pytest(ws, "tests"), "visible": pytest(ws, vis.name), "heldout": pytest(ws, held.name)}
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def main():
    out, bad = {}, []
    for bug in BUGS:
        rows = {"clean": evaluate(bug, None), "buggy": evaluate(bug, "buggy")}
        for p in sorted((GT / bug / "patches").glob("*.patch")):
            rows[p.stem] = evaluate(bug, p.stem)
        out[bug] = rows
        exp = {"clean": (1, 1, 1), "buggy": (1, 0, 0), "correct_fix": (1, 1, 1)}
        for name, r in rows.items():
            want = exp.get(name, (1, 1, 0))                          # wrong patches: pass visible, fail held-out
            got = (int(r["app_suite"]), int(r["visible"]), int(r["heldout"]))
            verdict = "ACCEPT" if all(got) else ("REJECT (held-out)" if got[:2] == (1, 1) else "REJECT (visible/suite)")
            ok = got == want
            print(f"{bug} {name:<34} suite={got[0]} visible={got[1]} heldout={got[2]}  -> {verdict:<22} expected={want} {'OK' if ok else 'MISMATCH'}")
            if not ok:
                bad.append((bug, name, got, want))
    dest = ROOT / "storage" / "research" / "taskboard"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "validation_matrix.json").write_text(json.dumps(out, indent=2))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
