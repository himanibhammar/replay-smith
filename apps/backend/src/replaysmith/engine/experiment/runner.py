"""ExperimentRunner: the whole pre-registered plan (bugs x arms x K), strictly sequential, resumable, with hard stop conditions.

Results directory layout:   <results_dir>/plan.json  plan.lock  runs/<run_id>.json  runs/<run_id>.incomplete  STOP  runner_state.json
Nothing is ever rerun automatically; reruns need --allow-rerun RUN_ID --reason and are stored next to (never over) the original.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from replaysmith.engine.budget.upstreams import Upstream
from replaysmith.engine.experiment.config import FrozenConfig, cost_table, worst_case_attempt_inr
from replaysmith.engine.experiment.policy import POLICY, canonical
from replaysmith.engine.experiment.spec_store import SpecHashMismatch
from replaysmith.engine.repair.ablation_freeze import run_order, verify_freeze_v4
from replaysmith.engine.validation.ground_truth import repo_root_from

BILLING_MODES = ("paid", "free_tier_shadow")
SHADOW_NOTE = ("SHADOW BILLING MODE: actual cost was recorded as 0 and a shadow cost at the verified paid price was used for the same caps. "
               "Provider-side data-use terms (for example use of content to improve products) may differ from paid usage.")


class StopRun(RuntimeError):
    """A stop condition fired; `reason` is recorded in runner_state.json."""


class PacedUpstream(Upstream):
    """Wraps an upstream; enforces a minimum delay between model requests (rate-limit friendliness). No retry, ever."""

    def __init__(self, inner: Upstream, min_delay_s: float = 0.0, sleep: Callable[[float], Any] = asyncio.sleep) -> None:
        self.inner, self.min_delay_s, self._sleep, self._last = inner, float(min_delay_s), sleep, 0.0
        self.provider_label = inner.provider_label
        self.thinking_reserve_tokens = getattr(inner, "thinking_reserve_tokens", 0)

    async def chat(self, payload, timeout):
        wait = self.min_delay_s - (time.monotonic() - self._last)
        if self._last and wait > 0:
            await self._sleep(wait)
        try:
            return await self.inner.chat(payload, timeout)
        finally:
            self._last = time.monotonic()


@dataclass
class RunnerSettings:
    experiment: str
    results_dir: Path
    k: Optional[int]                       # None = the frozen K of the study
    model_id: str
    study: str = "primary"
    primary_results_dir: Optional[Path] = None
    allow_secondary_without_primary: bool = False
    billing_mode: str = "paid"
    plumbing_only: bool = False
    pace_attempt_s: float = 0.0
    safety_margin_inr: Optional[float] = None
    worst_case_input_tokens: int = 16000
    enforce_git: bool = True
    allow_rerun: Optional[str] = None
    rerun_reason: Optional[str] = None


def git_state(root: Path, results_dir: Path) -> tuple[str, bool]:
    branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    args = ["git", "status", "--porcelain"]
    try:
        rel = results_dir.resolve().relative_to(root.resolve()).as_posix()
        args += ["--", ".", f":(exclude){rel}"]
    except ValueError:
        pass
    dirty = bool(subprocess.run(args, cwd=root, capture_output=True, text=True).stdout.strip())
    return branch, dirty


class ExperimentRunner:
    def __init__(self, settings: RunnerSettings, frozen: FrozenConfig, orchestrator, manager, ledger, root: Optional[Path] = None,
                 git_probe: Callable[[Path, Path], tuple[str, bool]] = git_state, today: Callable[[], date] = date.today,
                 freeze_verifier: Optional[Callable[[], list]] = None, sleep: Callable[[float], Any] = asyncio.sleep,
                 on_attempt_start: Optional[Callable[[dict], None]] = None, thinking_reserve_tokens: int = 0) -> None:
        if settings.billing_mode not in BILLING_MODES:
            raise ValueError(f"billing_mode must be one of {BILLING_MODES}")
        if frozen.study != settings.study:
            raise ValueError(f"runner study '{settings.study}' differs from the frozen configuration's study '{frozen.study}'")
        if settings.k is None:
            settings.k = frozen.study_k
        self.s, self.f, self.orch, self.manager, self.ledger = settings, frozen, orchestrator, manager, ledger
        self.root = Path(root) if root else repo_root_from()
        self.git_probe, self.today, self.sleep, self.on_attempt_start = git_probe, today, sleep, on_attempt_start
        self.freeze_verifier = freeze_verifier or (lambda: verify_freeze_v4(json.loads(frozen.path.read_text(encoding="utf-8")), self.root))
        self.thinking_reserve = thinking_reserve_tokens
        self.dir = Path(settings.results_dir)
        self.runs_dir = self.dir / "runs"
        self.consecutive_infra = 0

    # ---- plan ----------------------------------------------------------------------------------------------
    def build_plan(self) -> dict:
        order = run_order(self.f.bugs, tuple(self.f.arms), self.s.k, self.f.seed)
        runs = [{"run_id": f"{b}-{a}-a{i}", "bug": b, "arm": a, "attempt": i} for b, a, i in order]
        # study, iterations, feedback, arms and K are explicit plan-lock fields: a run cannot start under the wrong study
        body = {"experiment": self.s.experiment, "study": self.f.study, "study_label": self.f.study_label, "max_iterations": self.f.max_iterations,
                "feedback_enabled": self.f.feedback_enabled, "purpose_tag": self.f.purpose_tag,
                "freeze_version": self.f.freeze["freeze_version"], "config_hash": self.f.config_hash(), "seed": self.f.seed,
                "k": self.s.k, "bugs": self.f.bugs, "arms": self.f.arms, "model_id": self.s.model_id, "billing_mode": self.s.billing_mode,
                "plumbing_only": self.s.plumbing_only, "n_runs": len(runs), "runs": runs}
        body["plan_sha256"] = hashlib.sha256(canonical(body).encode()).hexdigest()
        return body

    def costs(self) -> dict:
        cfg = self.manager.config
        return cost_table(cfg, self.s.model_id, self.thinking_reserve, self.s.worst_case_input_tokens)

    def _check_study_rules(self) -> None:
        """Rules fixed by the study (checked before the plan is written or any run starts)."""
        if not self.s.plumbing_only and self.s.k != self.f.study_k:
            raise StopRun(f"K={self.s.k} differs from the frozen K={self.f.study_k} of the {self.f.study} study")
        if self.f.study == "primary":
            c = self.costs()["primary"]
            if not self.s.plumbing_only and not c["fits_allocation"]:
                raise StopRun(f"primary plan worst case INR {c['plan_worst_inr']} exceeds the INR {c['allocation_inr']} allocation")
            return
        # secondary (exploratory) study: only after a complete primary result set, unless explicitly overridden
        if not self.s.allow_secondary_without_primary:
            pd = Path(self.s.primary_results_dir) if self.s.primary_results_dir else None
            plan = json.loads((pd / "plan.json").read_text(encoding="utf-8")) if pd and (pd / "plan.json").exists() else None
            done = len(list((pd / "runs").glob("*.json"))) if pd and (pd / "runs").exists() else 0
            n = sum(1 for p in (pd / "runs").glob("*.json") if ".rerun" not in p.name) if done else 0
            if not plan or plan.get("study") != "primary" or n < plan.get("n_runs", 1 << 30):
                raise StopRun("secondary study refused: no complete primary-study result set found "
                              "(pass --primary-results-dir, or --allow-secondary-without-primary to override explicitly)")
        sec = self.costs()["secondary"]
        st = self.ledger.state()
        remaining = self.manager.config.project_cap_inr - st.spent_inr - st.reserved_inr
        margin = self.manager.config.safety_margin_fraction * self.manager.config.project_cap_inr
        if not self.s.plumbing_only and remaining < sec["plan_worst_inr"] + margin:
            raise StopRun(f"secondary study refused: remaining budget INR {remaining:.2f} < its worst case INR {sec['plan_worst_inr']} + margin INR {margin:.2f}")

    def write_plan(self) -> dict:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._check_study_rules()
        plan = self.build_plan()
        lock = self.dir / "plan.lock"
        if lock.exists():
            if lock.read_text(encoding="utf-8").strip() != plan["plan_sha256"]:
                raise StopRun("plan differs from the frozen plan.lock (K, seed, model, arms or billing mode changed); start a new experiment directory")
            return json.loads((self.dir / "plan.json").read_text(encoding="utf-8"))
        (self.dir / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
        lock.write_text(plan["plan_sha256"], encoding="utf-8")
        return plan

    # ---- stop conditions ------------------------------------------------------------------------------------
    def check_stop(self) -> None:
        if (self.dir / "STOP").exists():
            raise StopRun("STOP file present")
        if self.s.enforce_git:
            branch, dirty = self.git_probe(self.root, self.dir)
            if branch in ("main", "master", "HEAD"):
                raise StopRun(f"refusing to run on branch '{branch}'")
            if dirty:
                raise StopRun("git working tree is dirty")
        mism = self.freeze_verifier()
        if mism:
            raise StopRun(f"frozen-hash mismatch: {', '.join(mism[:4])}")
        if not self.f.policy_matches_code():
            raise StopRun("policy object in code differs from the frozen policy hash")
        cfg = self.manager.config
        price = cfg.price_for(self.s.model_id)
        if price is None or not price.is_usable(self.today()) or not cfg.fx.is_usable():
            raise StopRun("price entry missing, unverified or expired (or FX unverified)")
        worst = worst_case_attempt_inr(cfg, self.s.model_id, self.thinking_reserve, self.s.worst_case_input_tokens, iterations=self.f.max_iterations)
        margin = self.s.safety_margin_inr if self.s.safety_margin_inr is not None else cfg.safety_margin_fraction * cfg.project_cap_inr
        st = self.ledger.state()
        remaining = cfg.project_cap_inr - st.spent_inr - st.reserved_inr
        if remaining < worst + margin:
            raise StopRun(f"remaining budget INR {remaining:.2f} < worst-case next attempt INR {worst:.2f} + margin INR {margin:.2f}")
        if self.consecutive_infra >= 2:
            raise StopRun("2 consecutive INFRA_FAILURE records")

    # ---- execution ------------------------------------------------------------------------------------------
    def _record_path(self, run_id: str) -> Path:
        return self.runs_dir / f"{run_id}.json"

    def _settle_incomplete(self, plan: dict) -> list[str]:
        """Crash recovery: any leftover marker becomes an INCOMPLETE record (flagged, never rerun automatically)."""
        out = []
        for r in plan["runs"]:
            marker = self.runs_dir / f"{r['run_id']}.incomplete"
            if marker.exists() and not self._record_path(r["run_id"]).exists():
                started = json.loads(marker.read_text(encoding="utf-8"))
                rec = {**{k: r[k] for k in ("run_id", "bug", "arm", "attempt")}, "failure_category": "INCOMPLETE", "incomplete": True,
                       "needs_manual_review": True, "accepted": False, "plumbing_only": self.s.plumbing_only, "billing_mode": self.s.billing_mode,
                       "model_id": self.s.model_id, "started_at": started.get("started_at"), "note": "runner stopped or crashed during this run; not rerun automatically"}
                self._record_path(r["run_id"]).write_text(json.dumps(rec, indent=1), encoding="utf-8")
                marker.unlink()
                out.append(r["run_id"])
        return out

    async def _execute(self, r: dict, path: Path, extra: Optional[dict] = None) -> dict:
        marker = self.runs_dir / f"{r['run_id']}.incomplete"
        marker.write_text(json.dumps({"started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}), encoding="utf-8")
        if self.on_attempt_start:
            self.on_attempt_start(r)
        try:
            rec = await self.orch.run_attempt(r["bug"], r["arm"], r["attempt"], r["run_id"], seed=self.f.seed)
        except SpecHashMismatch as e:                     # raised before any request: not a run, a hard stop
            marker.unlink(missing_ok=True)
            raise StopRun(f"spec hash mismatch: {e}") from None
        rec.update(extra or {})
        rec["experiment"] = self.s.experiment
        path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        marker.unlink(missing_ok=True)
        return rec

    def _state(self, **kw) -> None:
        p = self.dir / "runner_state.json"
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        cur.update(kw, updated_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        p.write_text(json.dumps(cur, indent=1), encoding="utf-8")

    async def run(self) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            plan = self.write_plan()
        except StopRun as e:
            self._state(stopped_reason=str(e))
            return {"stopped": str(e), "completed": 0}
        self._state(experiment=self.s.experiment, study=self.f.study, study_label=self.f.study_label, cost_table=self.costs(), billing_mode=self.s.billing_mode, plumbing_only=self.s.plumbing_only, started_at=time.strftime("%Y-%m-%dT%H:%M:%S"), stopped_reason=None)
        settled = self._settle_incomplete(plan)
        if self.s.allow_rerun:
            return await self._manual_rerun(plan)
        done = skipped = 0
        stopped: Optional[str] = None
        for r in plan["runs"]:
            if self._record_path(r["run_id"]).exists():
                skipped += 1
                prev = json.loads(self._record_path(r["run_id"]).read_text(encoding="utf-8"))
                self.consecutive_infra = self.consecutive_infra + 1 if prev.get("failure_category") == "INFRA_FAILURE" else 0
                continue
            try:
                self.check_stop()
            except StopRun as e:
                stopped = str(e)
                break
            try:
                rec = await self._execute(r, self._record_path(r["run_id"]))
            except StopRun as e:
                stopped = str(e)
                break
            done += 1
            self.consecutive_infra = self.consecutive_infra + 1 if rec["failure_category"] == "INFRA_FAILURE" else 0
            self._state(last_run=r["run_id"], last_category=rec["failure_category"])
            if self.s.pace_attempt_s:
                await self.sleep(self.s.pace_attempt_s)
        self._state(stopped_reason=stopped, finished=stopped is None)
        return {"completed_now": done, "already_done": skipped, "settled_incomplete": settled, "stopped": stopped, "n_runs": plan["n_runs"]}

    async def _manual_rerun(self, plan: dict) -> dict:
        rid = self.s.allow_rerun
        r = next((x for x in plan["runs"] if x["run_id"] == rid), None)
        if r is None or not self._record_path(rid).exists():
            raise StopRun(f"unknown run id or no original record to keep: {rid}")
        if not (self.s.rerun_reason or "").strip():
            raise StopRun("--allow-rerun requires --reason")
        self.check_stop()
        n = 1 + sum(1 for _ in self.runs_dir.glob(f"{rid}.rerun*.json"))
        path = self.runs_dir / f"{rid}.rerun{n}.json"
        rec = await self._execute({**r, "run_id": f"{rid}.rerun{n}"}, path, {"rerun_of": rid, "rerun_reason": self.s.rerun_reason.strip(), "run_id": f"{rid}.rerun{n}"})
        return {"rerun": rec["run_id"], "category": rec["failure_category"], "original_kept": str(self._record_path(rid))}


def main(argv=None) -> int:
    """REAL run entry point (hosted model). Refuses unless --i-have-approval is given; reads no key itself (GeminiUpstream reads it in the
    proxy process). Rehearsals use replaysmith.engine.experiment.rehearsal instead."""
    ap = argparse.ArgumentParser(description="Run the pre-registered ablation (bugs x arms x K) sequentially through the budget proxy.")
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--study", choices=["primary", "secondary"], default="primary")
    ap.add_argument("--k", type=int, default=None, help="default: the frozen K of the study (primary 5, secondary 1)")
    ap.add_argument("--primary-results-dir", default=None, help="required for the secondary study: the complete primary result set")
    ap.add_argument("--allow-secondary-without-primary", action="store_true")
    ap.add_argument("--model", required=True)
    ap.add_argument("--billing-mode", choices=BILLING_MODES, default="paid")
    ap.add_argument("--results-dir", default=None)
    ap.add_argument("--pace-request", type=float, default=0.0, help="minimum seconds between model requests")
    ap.add_argument("--pace-attempt", type=float, default=0.0, help="minimum seconds between attempts")
    ap.add_argument("--allow-rerun", default=None, metavar="RUN_ID")
    ap.add_argument("--reason", default=None)
    ap.add_argument("--i-have-approval", action="store_true", help="required: the owner approved model, K, billing mode and budget in chat")
    a = ap.parse_args(argv)
    if not a.i_have_approval:
        print("Refusing: a real run needs --i-have-approval (model, K, billing mode and budget must be approved by the owner first).", file=sys.stderr)
        return 2
    from replaysmith.engine.budget import BudgetLedger, BudgetManager
    from replaysmith.engine.budget.upstreams import GeminiUpstream, NotConfigured
    from replaysmith.engine.experiment.config import ablation_budget_config
    from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
    root = repo_root_from()
    cfg = ablation_budget_config()
    try:
        inner = GeminiUpstream(cfg, a.model)
    except NotConfigured as e:
        print(f"NOT STARTED: {e}", file=sys.stderr)
        return 3
    upstream = PacedUpstream(inner, a.pace_request)
    ledger = BudgetLedger(root / "storage/budget/ledger")
    manager = BudgetManager(ledger, cfg)
    frozen = FrozenConfig.load(root=root, study=a.study)
    ev = json.loads((root / "docs/research/evidence_validity_v2.json").read_text(encoding="utf-8"))
    flags = {f"{b}/{c}": v["conditions"][c]["evidence_contains_defect"] for b, v in ev.items() for c in v["conditions"]}
    deps = OrchestratorDeps(frozen=frozen, root=root, spec_dir=root / "storage/benchmarks/ablation_specs_27d", manager=manager, ledger=ledger, upstream=upstream,
                            model_id=a.model, billing_mode=a.billing_mode, plumbing_only=False, evidence_flags=flags)
    settings = RunnerSettings(experiment=a.experiment, results_dir=Path(a.results_dir) if a.results_dir else root / "results" / a.experiment, k=a.k, study=a.study,
                              primary_results_dir=Path(a.primary_results_dir) if a.primary_results_dir else None,
                              allow_secondary_without_primary=a.allow_secondary_without_primary, model_id=a.model, billing_mode=a.billing_mode, pace_attempt_s=a.pace_attempt, allow_rerun=a.allow_rerun, rerun_reason=a.reason)
    runner = ExperimentRunner(settings, frozen, RepairOrchestrator(deps), manager, ledger, root=root, thinking_reserve_tokens=inner.thinking_reserve_tokens)
    print("Worst-case plan cost per study (verified price, thinking reserve included):")
    print(json.dumps(runner.costs(), indent=1))
    try:
        out = asyncio.run(runner.run())
    except StopRun as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 4
    print(json.dumps(out, indent=1))
    return 0 if not out.get("stopped") else 4


if __name__ == "__main__":
    raise SystemExit(main())
