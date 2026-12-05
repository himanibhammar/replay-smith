"""ValidationEngine: independent, fail-soft validation stages for a candidate patch.

Stage / where it runs:
  1 patch_inspection      host      (deterministic PatchInspector; stops everything if the patch is unsafe or does not apply)
  2 static_checks         host      (ast + py_compile of changed files; ruff is NOT installed here, so no linter is claimed)
  3 visible_test          docker|host  (synthesized regression test; docker = DockerExecutionSandbox.run_regression_in_sandbox)
  4 demoshop_suite        docker|host  (workspace tests; docker = run_existing_suite_in_sandbox, --network none)
  5 failure_reproduction  host      (replay engine on the original HAR against the patched app; needs 127.0.0.1:8001)
  6 heldout_suite         docker|host  (evaluator-side file, mounted/run from the evaluator location, never copied into a workspace)
  7 final_tree_secret_scan host     (pattern+entropy scan of the patched tree; only NEW findings vs the pristine tree count)

After stage 1 passes, stages 2-7 ALL run even when an earlier one fails (fail-soft) so every candidate has a full
per-stage table; ``rejected_at`` names the FIRST failing stage. ACCEPT only if every stage passes.
``overfit_suspected`` is a separate flag: overfit heuristic WARN, or visible stage passed while held-out failed.
"""
from __future__ import annotations

import asyncio
import py_compile
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.bugs import BugSpec
from replaysmith.engine.validation.patch_inspector import FAIL as I_FAIL, PatchInspector, PatchPolicy, parse_unified_diff
from replaysmith.engine.validation.replay_check import reproduce
from replaysmith.engine.validation.runners import PytestOutcome, run_suite, run_target, run_test_file
from replaysmith.engine.validation.workspace import apply_patch, build_agent_workspace

PASS, FAIL, SKIP, ERROR = "PASS", "FAIL", "SKIP", "ERROR"
STAGES = ["patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "heldout_suite", "final_tree_secret_scan"]


@dataclass
class StageResult:
    name: str
    verdict: str
    detail: str
    duration_s: float
    ran_in: str
    counts: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class ValidationReport:
    label: str
    bug_id: str
    accepted: bool
    rejected_at: Optional[str]
    overfit_suspected: bool
    overfit_reasons: list[str]
    stages: list[StageResult]
    total_s: float

    def stage(self, name: str) -> StageResult:
        return next(s for s in self.stages if s.name == name)

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d["stages"] = [s.as_dict() for s in self.stages]
        return d

    def render(self) -> str:
        head = f"{self.label} [{self.bug_id}]: {'ACCEPT' if self.accepted else 'REJECT at ' + str(self.rejected_at)} (overfit_suspected={self.overfit_suspected}, {self.total_s:.0f}s)"
        rows = [f"  {s.verdict:5} {s.name:24} {s.duration_s:6.1f}s  [{s.ran_in}] {s.detail}" for s in self.stages]
        return "\n".join([head, *rows])


def _counts(o: PytestOutcome) -> dict:
    return {"passed": o.passed, "failed": o.failed, "errors": o.errors, "skipped": o.skipped}


def _parse_docker(res: dict) -> PytestOutcome:
    if "passed_count" in res:  # run_existing_suite_in_sandbox reports counts directly
        rc = res.get("exit_code", 1)
        return PytestOutcome(int(res["passed_count"]), int(res.get("failed_count", 0)), 0, 0, rc if isinstance(rc, int) else 1,
                             float(res.get("duration_seconds", 0)), str(res.get("stdout_summary", ""))[-1500:])
    out = (res.get("stdout") or "") + "\n" + (res.get("stderr") or "") + (res.get("error") or "")
    g = lambda k: int(m.group(1)) if (m := re.search(rf"(\d+)\s+{k}", out)) else 0
    rc = res.get("exit_code", 1)
    return PytestOutcome(g("passed"), g("failed"), g("error"), g("skipped"), rc if isinstance(rc, int) else 1, float(res.get("duration_seconds", 0)), out[-1500:])


class ValidationEngine:
    def __init__(self, bug: BugSpec, repo_root: Path, visible_test: Path, heldout: Path, har: Optional[Path] = None,
                 use_docker: bool = False, policy: Optional[PatchPolicy] = None, replay_runs: int = 1) -> None:
        self.bug, self.root = bug, Path(repo_root)
        self.visible_test, self.heldout = Path(visible_test), Path(heldout)
        self.har = Path(har) if har else self.root / bug.har
        self.use_docker, self.replay_runs = use_docker, replay_runs
        self.policy = policy or PatchPolicy(visible_test=self.visible_test)
        self._base: Optional[Path] = None
        self._baseline_secrets: Optional[set] = None

    # the "bug_mode" the candidate is validated under: BUG-001 is a runtime switch (on); BUG-002/003 live in the injected source
    @property
    def runtime_bug_mode(self) -> bool:
        return bool(self.bug.runtime_flag)

    def _pristine(self) -> Path:
        if self._base is None:
            self._base = Path(tempfile.mkdtemp(prefix="ve_base_")) / "w"
            inj = (self.root / self.bug.inject_patch) if self.bug.inject_patch else None
            build_agent_workspace(self._base, bug_patch=inj)
            self._baseline_secrets = {(f.where, f.rule) for f in secret_scan.scan_tree(self._base)}
        return self._base

    async def validate(self, diff_text: str, label: str = "candidate") -> ValidationReport:
        t_all = time.monotonic()
        base = self._pristine()
        stages: list[StageResult] = []

        def add(name, verdict, detail, t0, ran_in="host", counts=None):
            stages.append(StageResult(name, verdict, detail, round(time.monotonic() - t0, 2), ran_in, counts or {}))

        # ---- 1. inspection
        t0 = time.monotonic()
        rep = PatchInspector(self.policy).inspect(diff_text, base)
        blockers = [c for c in rep.checks if c.verdict == I_FAIL]
        warns = [c.name for c in rep.checks if c.verdict == "WARN"]
        add("patch_inspection", FAIL if blockers else PASS,
            ("blocked by: " + ", ".join(f"{c.name} ({c.detail})" for c in blockers)) if blockers else f"all checks pass" + (f"; warnings: {', '.join(warns)}" if warns else ""), t0)
        overfit_reasons = []
        if rep.check("overfit_heuristic").verdict == "WARN" and rep.check("overfit_heuristic").findings:
            overfit_reasons.append("inspector overfit heuristic: " + "; ".join(rep.check("overfit_heuristic").findings[:2]))
        if blockers:
            for n in STAGES[1:]:
                stages.append(StageResult(n, SKIP, "not run: patch rejected by inspection (never executed)", 0.0, "-"))
            return self._finish(label, stages, overfit_reasons, t_all)

        # ---- apply to a fresh copy of the pristine workspace
        ws = Path(tempfile.mkdtemp(prefix="ve_ws_")) / "w"
        shutil.copytree(base, ws, ignore=shutil.ignore_patterns("__pycache__"))
        pf = ws.parent / "candidate.patch"
        pf.write_text(diff_text, encoding="utf-8", newline="\n")
        apply_patch(ws, pf)
        changed = [f.path for f in parse_unified_diff(diff_text)]

        # ---- 2. static
        t0 = time.monotonic()
        bad = []
        for rel in changed:
            if rel.endswith(".py"):
                try:
                    py_compile.compile(str(ws / rel), doraise=True, cfile=str(ws.parent / "x.pyc"))
                except py_compile.PyCompileError as e:
                    bad.append(str(e).strip()[:200])
        add("static_checks", FAIL if bad else PASS, "; ".join(bad) if bad else f"{len(changed)} changed file(s) compile (py_compile+ast); no linter available", t0)

        # ---- 3 & 6 (+4) test stages
        bm = self.runtime_bug_mode
        vis = hel = suite = None
        ran = "docker" if self.use_docker else "host"
        try:
            if self.use_docker:
                from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
                sb = DockerExecutionSandbox()
                t0 = time.monotonic(); vis = _parse_docker(await sb.run_regression_in_sandbox(ws, self.visible_test, bug_mode=bm)); t_vis = time.monotonic() - t0
                t0 = time.monotonic(); suite = _parse_docker(await sb.run_existing_suite_in_sandbox(ws, ws / "tests", bug_mode=bm)); t_suite = time.monotonic() - t0
            else:
                with run_target(ws, bm) as url:
                    t0 = time.monotonic(); vis = run_test_file(self.visible_test, url, ws, bm); t_vis = time.monotonic() - t0
                t0 = time.monotonic(); suite = run_suite(ws, bm); t_suite = time.monotonic() - t0
        except Exception as exc:  # infrastructure failure is reported as ERROR, not as a reasoning failure
            err = f"{type(exc).__name__}: {str(exc)[:300]}"
            vis = vis; t_vis = 0.0; t_suite = 0.0
            if vis is None:
                stages.append(StageResult("visible_test", ERROR, "INFRASTRUCTURE: " + err, 0.0, ran))
            if suite is None:
                stages.append(StageResult("demoshop_suite", ERROR, "INFRASTRUCTURE: " + err, 0.0, ran))
        if vis is not None and not any(s.name == "visible_test" for s in stages):
            stages.append(StageResult("visible_test", PASS if vis.ok else FAIL, f"{vis.passed} passed / {vis.failed} failed / {vis.errors} errors", round(t_vis, 2), ran, _counts(vis)))
        if suite is not None and not any(s.name == "demoshop_suite" for s in stages):
            stages.append(StageResult("demoshop_suite", PASS if suite.ok else FAIL, f"{suite.passed} passed / {suite.failed} failed / {suite.errors} errors", round(t_suite, 2), ran, _counts(suite)))

        # ---- 5. failure reproduction (host replay engine)
        t0 = time.monotonic()
        try:
            outs = await reproduce(self.har, ws, bm, runs=self.replay_runs)
            repro = [o for o in outs if o.reproduced]
            incomplete = [o for o in outs if o.exec_status != "COMPLETED"]
            ok = not repro and not incomplete
            d = (f"{len(repro)}/{len(outs)} replays reproduce the target fingerprint" if repro else
                 (f"fingerprint absent but {len(incomplete)}/{len(outs)} replays did not complete" if incomplete else f"0/{len(outs)} replays reproduce; workflow completed"))
            add("failure_reproduction", PASS if ok else FAIL, d, t0, "host", {"runs": len(outs), "reproduced": len(repro)})
        except Exception as exc:
            add("failure_reproduction", ERROR, f"INFRASTRUCTURE: {type(exc).__name__}: {str(exc)[:300]}", t0)

        # ---- 6. held-out suite
        t0 = time.monotonic()
        try:
            if self.use_docker:
                hel = _parse_docker(await sb.run_regression_in_sandbox(ws, self.heldout, bug_mode=bm))
            else:
                with run_target(ws, bm) as url:
                    hel = run_test_file(self.heldout, url, ws, bm)
            add("heldout_suite", PASS if hel.ok else FAIL, f"{hel.passed} passed / {hel.failed} failed / {hel.errors} errors", t0, ran, _counts(hel))
        except Exception as exc:
            add("heldout_suite", ERROR, f"INFRASTRUCTURE: {type(exc).__name__}: {str(exc)[:300]}", t0, ran)

        # ---- 7. final-tree secret scan (new findings only)
        t0 = time.monotonic()
        new = [f for f in secret_scan.scan_tree(ws) if (f.where, f.rule) not in (self._baseline_secrets or set())]
        add("final_tree_secret_scan", FAIL if new else PASS,
            (f"scanner={secret_scan.SCANNER}; {len(new)} NEW finding(s): " + "; ".join(f"{f.where}:{f.line} {f.rule}" for f in new[:3])) if new
            else f"scanner={secret_scan.SCANNER}; no new findings vs pristine tree ({len(self._baseline_secrets or ())} pre-existing seed-credential findings ignored)", t0)

        order = {n: i for i, n in enumerate(STAGES)}
        stages.sort(key=lambda s: order[s.name])
        vs, hs = next((s for s in stages if s.name == "visible_test"), None), next((s for s in stages if s.name == "heldout_suite"), None)
        if vs and hs and vs.verdict == PASS and hs.verdict == FAIL:
            overfit_reasons.append("visible test passes but held-out suite fails")
        return self._finish(label, stages, overfit_reasons, t_all)

    def _finish(self, label, stages, overfit_reasons, t_all) -> ValidationReport:
        order = {n: i for i, n in enumerate(STAGES)}
        stages.sort(key=lambda s: order[s.name])
        first_fail = next((s.name for s in stages if s.verdict != PASS), None)
        return ValidationReport(label, self.bug.bug_id, first_fail is None, first_fail, bool(overfit_reasons), overfit_reasons, stages, round(time.monotonic() - t_all, 1))
