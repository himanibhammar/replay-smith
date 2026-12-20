"""Evaluator-side: turn storage/benchmarks/ground_truth_v5/author_specs.py into patches for the v5 harder-bug candidates.

    python scripts/author_hb_bugs.py [--bug HB-001 ...]

Writes (per bug):
  demo-shop-l/benchmarks/injected/<id>_inject.patch        tracked: clean tree -> buggy tree (like demo-shop/benchmarks/injected)
  storage/benchmarks/ground_truth_v5/<id>/fix.patch        evaluator-only: buggy tree -> clean tree (the exact inverse)
  storage/benchmarks/ground_truth_v5/<id>/patches/wrong_*.patch   evaluator-only: plausible wrong patches against the buggy tree
No model is involved and nothing here is ever copied into an agent workspace.
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "demo-shop-l"
GT = ROOT / "storage" / "benchmarks" / "ground_truth_v5"


def _git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[:400]}")
    return p.stdout


def _apply_edits(tree: Path, edits: list) -> None:
    for rel, old, new in edits:
        f = tree / rel
        text = f.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise RuntimeError(f"{rel}: expected exactly one occurrence of the old text, found {text.count(old)}")
        f.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def _fresh_tree(parent: Path, name: str) -> Path:
    tree = parent / name
    shutil.copytree(APP / "src", tree / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for f in tree.rglob("*.py"):
        f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n"))
    _git(tree, "init", "-q")
    _git(tree, "add", "-A")
    _git(tree, "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-q", "-m", "base")
    return tree


def _diff(tree: Path) -> str:
    return _git(tree, "diff", "--no-color")


def author(bug_id: str, spec: dict, work: Path) -> dict:
    out = {}
    clean = _fresh_tree(work, f"{bug_id}_clean")
    _apply_edits(clean, spec["inject"])
    inject = _diff(clean)
    inj_path = APP / "benchmarks" / "injected" / f"{bug_id.replace('-', '_')}_inject.patch"
    inj_path.parent.mkdir(parents=True, exist_ok=True)
    inj_path.write_text(inject, encoding="utf-8", newline="\n")
    out["inject"] = inj_path
    # the reference fix is the inverse of the injection: commit the buggy tree, then revert the edits
    _git(clean, "add", "-A")
    _git(clean, "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-q", "-m", "buggy")
    for rel, old, new in reversed(spec["inject"]):
        f = clean / rel
        f.write_text(f.read_text(encoding="utf-8").replace(new, old), encoding="utf-8", newline="\n")
    fix = _diff(clean)
    (GT / bug_id).mkdir(parents=True, exist_ok=True)
    (GT / bug_id / "fix.patch").write_text(fix, encoding="utf-8", newline="\n")
    out["fix"] = GT / bug_id / "fix.patch"
    for name, edits in spec["wrong"].items():
        buggy = _fresh_tree(work, f"{bug_id}_{name}")
        _apply_edits(buggy, spec["inject"])
        _git(buggy, "add", "-A")
        _git(buggy, "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-q", "-m", "buggy")
        _apply_edits(buggy, edits)
        p = GT / bug_id / "patches" / f"wrong_{name}.patch"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_diff(buggy), encoding="utf-8", newline="\n")
        out[f"wrong_{name}"] = p
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bug", action="append")
    a = ap.parse_args(argv)
    spec_file = GT / "author_specs.py"
    spec = importlib.util.spec_from_file_location("hb_author_specs", spec_file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    work = Path(tempfile.mkdtemp(prefix="hb_author_"))
    try:
        for bug_id, s in mod.BUGS.items():
            if a.bug and bug_id not in a.bug:
                continue
            produced = author(bug_id, s, work)
            print(bug_id, {k: v.relative_to(ROOT).as_posix() for k, v in produced.items()})
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
