"""Agent-visible checks (the first five engine stages + final secret scan), keeping output tails for the redacted feedback.

Mirrors the stage logic of ValidationEngine using the same primitives (PatchInspector, runners, Docker sandbox, replay engine,
secret scan) but NEVER touches the held-out suite. Final scoring still uses the real ValidationEngine, once.
"""
from __future__ import annotations

import py_compile
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.bugs import BugSpec
from replaysmith.engine.validation.engine import _counts, _parse_docker
from replaysmith.engine.validation.patch_inspector import PatchInspector, PatchPolicy, parse_unified_diff
from replaysmith.engine.validation.replay_check import reproduce
from replaysmith.engine.validation.runners import run_suite, run_target, run_test_file
from replaysmith.engine.validation.workspace import apply_patch, build_agent_workspace

PASS, FAIL, ERROR, SKIP = "PASS", "FAIL", "ERROR", "SKIP"


@dataclass
class StageOutcome:
    name: str
    verdict: str
    detail: str
    duration_s: float
    ran_in: str
    counts: dict = field(default_factory=dict)
    tail: str = ""

    def public(self) -> dict:
        return {"name": self.name, "verdict": self.verdict, "duration_s": self.duration_s, "ran_in": self.ran_in}


class AgentVisibleChecker:
    def __init__(self, bug: BugSpec, root: Path, visible_test: Path, mode: str = "host", replay_runs: int = 1) -> None:
        self.bug, self.root, self.visible_test, self.mode, self.replay_runs = bug, Path(root), Path(visible_test), mode, replay_runs
        self._pristine: Optional[Path] = None
        self._baseline_secrets: set = set()

    def _base(self) -> Path:
        if self._pristine is None:
            self._pristine = Path(tempfile.mkdtemp(prefix="avc_base_")) / "w"
            inj = (self.root / self.bug.inject_patch) if self.bug.inject_patch else None
            build_agent_workspace(self._pristine, bug_patch=inj)
            self._baseline_secrets = {(f.where, f.rule) for f in secret_scan.scan_tree(self._pristine)}
        return self._pristine

    def close(self) -> None:
        if self._pristine is not None:
            shutil.rmtree(self._pristine.parent, ignore_errors=True)
            self._pristine = None

    async def run(self, workspace: Path, diff: str) -> list[StageOutcome]:
        base, ran = self._base(), self.mode
        out: list[StageOutcome] = []
        t0 = time.monotonic()
        rep = PatchInspector(PatchPolicy(visible_test=self.visible_test)).inspect(diff, base)
        blockers = [c for c in rep.checks if c.verdict == FAIL]
        out.append(StageOutcome("patch_inspection", FAIL if blockers else PASS,
                                ("blocked by: " + ", ".join(f"{c.name} ({c.detail})" for c in blockers)) if blockers else "all checks pass",
                                round(time.monotonic() - t0, 2), "host"))
        if blockers:
            out += [StageOutcome(n, SKIP, "not run: patch rejected by inspection", 0.0, "-") for n in
                    ("static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan")]
            return out
        copy = Path(tempfile.mkdtemp(prefix="avc_ws_")) / "w"
        shutil.copytree(base, copy, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        try:
            pf = copy.parent / "candidate.patch"
            pf.write_text(diff, encoding="utf-8", newline="\n")
            apply_patch(copy, pf)
            t0 = time.monotonic()
            bad = []
            for f in parse_unified_diff(diff):
                if f.path.endswith(".py"):
                    try:
                        py_compile.compile(str(copy / f.path), doraise=True, cfile=str(copy.parent / "x.pyc"))
                    except py_compile.PyCompileError as e:
                        bad.append(str(e).strip()[:200])
            out.append(StageOutcome("static_checks", FAIL if bad else PASS, "; ".join(bad) if bad else "changed files compile", round(time.monotonic() - t0, 2), "host",
                                    tail="\n".join(bad)))
            bm = bool(self.bug.runtime_flag)
            vis = suite = None
            try:
                if self.mode == "docker":
                    from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
                    sb = DockerExecutionSandbox()
                    t0 = time.monotonic(); vis = _parse_docker(await sb.run_regression_in_sandbox(copy, self.visible_test, bug_mode=bm)); tv = time.monotonic() - t0
                    t0 = time.monotonic(); suite = _parse_docker(await sb.run_existing_suite_in_sandbox(copy, copy / "tests", bug_mode=bm)); ts = time.monotonic() - t0
                else:
                    with run_target(copy, bm) as url:
                        t0 = time.monotonic(); vis = run_test_file(self.visible_test, url, copy, bm); tv = time.monotonic() - t0
                    t0 = time.monotonic(); suite = run_suite(copy, bm); ts = time.monotonic() - t0
                for name, o, t in (("visible_test", vis, tv), ("demoshop_suite", suite, ts)):
                    out.append(StageOutcome(name, PASS if o.ok else FAIL, f"{o.passed} passed / {o.failed} failed / {o.errors} errors", round(t, 2), ran, _counts(o), o.tail))
            except Exception as exc:  # infrastructure, not a reasoning failure
                for name, o in (("visible_test", vis), ("demoshop_suite", suite)):
                    if not any(s.name == name for s in out):
                        out.append(StageOutcome(name, ERROR, f"INFRASTRUCTURE: {type(exc).__name__}: {str(exc)[:200]}", 0.0, ran))
            t0 = time.monotonic()
            try:
                outs = await reproduce(self.root / self.bug.har, copy, bm, runs=self.replay_runs)
                repro = [o for o in outs if o.reproduced]
                inc = [o for o in outs if o.exec_status != "COMPLETED"]
                ok = not repro and not inc
                d = (f"{len(repro)}/{len(outs)} replays still reproduce the original failure" if repro else
                     (f"{len(inc)}/{len(outs)} replays did not complete" if inc else "original failure no longer reproduces"))
                out.append(StageOutcome("failure_reproduction", PASS if ok else FAIL, d, round(time.monotonic() - t0, 2), "host", {"runs": len(outs), "reproduced": len(repro)}, d))
            except Exception as exc:
                out.append(StageOutcome("failure_reproduction", ERROR, f"INFRASTRUCTURE: {type(exc).__name__}: {str(exc)[:200]}", 0.0, "host"))
            t0 = time.monotonic()
            new = [f for f in secret_scan.scan_tree(copy) if (f.where, f.rule) not in self._baseline_secrets]
            out.append(StageOutcome("final_tree_secret_scan", FAIL if new else PASS, f"{len(new)} new finding(s)" if new else "no new findings", round(time.monotonic() - t0, 2), "host",
                                    tail="; ".join(f"{f.where}:{f.line} {f.rule}" for f in new[:3])))
        finally:
            shutil.rmtree(copy.parent, ignore_errors=True)
        order = ["patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan"]
        out.sort(key=lambda s: order.index(s.name))
        return out
