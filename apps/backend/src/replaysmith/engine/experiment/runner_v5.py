"""v5 runner (NEW module; the sealed v4 ``runner.py`` is only imported from, never edited): pilot and main studies, sequential, resumable, bounded.

    python -m replaysmith.engine.experiment.runner_v5 run    --phase pilot|main --experiment ID --freeze FILE --i-have-approval [--selection FILE] [--pilot-results DIR]
    python -m replaysmith.engine.experiment.runner_v5 select --pilot-results DIR [--out FILE]
    python -m replaysmith.engine.experiment.runner_v5 report --pilot-results DIR [--main-results DIR] --out DIR
    python -m replaysmith.engine.experiment.runner_v5 approve-checkpoint --results DIR --n 3

One request per attempt, no feedback, no automatic reruns (a failed or killed attempt is recorded as INFRA_FAILURE / INCOMPLETE and flagged for manual review).
Results go to ``storage/experiments/v5/<experiment>/`` (git-ignored), never into tracked paths. Real mode needs ``--i-have-approval``, a valid freeze file, a GO
preflight and the key PRESENT (boolean check only: the value is never read here; the proxy's upstream reads it in this process, Aider never sees it).
Rehearsals (mock upstream, ``plumbing_only=true``) live in ``rehearsal_v5.py``.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from replaysmith.engine.experiment import freeze_v5 as FZ
from replaysmith.engine.experiment import plan_v5 as PL
from replaysmith.engine.experiment import policy_v5 as P
from replaysmith.engine.experiment.config import worst_case_attempt_inr
from replaysmith.engine.experiment.pilot_v5 import select_bugs, write_selection_record
from replaysmith.engine.experiment.policy import canonical
from replaysmith.engine.experiment.reporter_v5 import NON_REASONING, build_report_v5, wilson_exact
from replaysmith.engine.experiment.runner import StopRun, git_state
from replaysmith.engine.experiment.spec_store import SpecHashMismatch
from replaysmith.engine.validation.ground_truth import repo_root_from

PHASES = ("pilot", "main")
STUDY_OF = {"pilot": "v5_pilot", "main": "v5_main"}
RESULTS_ROOT_REL = Path("storage") / "experiments" / "v5"
ALLOCATION_INR = {"pilot": 40.0, "main": 150.0}       # soft per-purpose caps (the E8 plan check and the project cap are the real bounds)
CHECKPOINT_PILOT_AFTER = 3
CHECKPOINT_MAIN_AFTER = 9
MAIN_CHECKPOINT_FACTOR = 1.25
USAGE_FIELDS = ("request_id", "ts_epoch", "prompt_tokens", "completion_tokens", "thinking_tokens", "total_tokens", "unaccounted_tokens", "cost_inr", "status", "endpoint_type", "attribution")


@dataclass
class V5Settings:
    experiment: str
    phase: str
    results_dir: Path
    model_id: str
    billing_mode: str = "paid"
    mock: bool = False
    plumbing_only: bool = False
    pace_attempt_s: float = 20.0
    enforce_git: bool = True
    require_key: bool = True
    worst_case_input_tokens: int = 16000
    pilot_results_dir: Optional[Path] = None        # main phase: where the pilot's measured C0 cost comes from
    measurement_path: Optional[Path] = None
    checkpoint_pilot_after: int = CHECKPOINT_PILOT_AFTER
    checkpoint_main_after: int = CHECKPOINT_MAIN_AFTER
    main_checkpoint_factor: float = MAIN_CHECKPOINT_FACTOR


def usage_row(r: dict) -> dict:
    return {k: r.get(k) for k in USAGE_FIELDS}


class V5Runner:
    def __init__(self, settings: V5Settings, frozen, orchestrator, manager, ledger, root: Optional[Path] = None,
                 git_probe: Callable[[Path, Path], tuple] = git_state, today: Callable[[], date] = date.today,
                 freeze_verifier: Optional[Callable[[], list]] = None, sleep: Callable[[float], Any] = asyncio.sleep,
                 key_present: Callable[[], bool] = lambda: bool(os.environ.get("GEMINI_API_KEY")),
                 usage_records: Callable[[], list] = lambda: [], on_attempt_start: Optional[Callable[[dict], None]] = None, thinking_reserve_tokens: int = 0) -> None:
        if settings.phase not in PHASES:
            raise ValueError(f"phase must be one of {PHASES}")
        if frozen.study != STUDY_OF[settings.phase]:
            raise ValueError(f"phase '{settings.phase}' runs study '{STUDY_OF[settings.phase]}', but the frozen configuration is for '{frozen.study}'")
        self.s, self.f, self.orch, self.manager, self.ledger = settings, frozen, orchestrator, manager, ledger
        self.root = Path(root) if root else repo_root_from()
        self.git_probe, self.today, self.sleep, self.key_present = git_probe, today, sleep, key_present
        self.usage_records, self.on_attempt_start, self.thinking_reserve = usage_records, on_attempt_start, thinking_reserve_tokens
        self.freeze_verifier = freeze_verifier or (lambda: [])
        self.dir = Path(settings.results_dir)
        self.runs_dir = self.dir / "runs"
        self.consecutive_infra = 0
        self.projected_attempt_inr: dict = {}

    # ------------------------------------------------------------------------------------------------------------- plan
    def build_plan(self) -> dict:
        f = self.f
        k, seed = f.study_k, f.seed
        if FZ.plan_sha256(self.s.phase, f.bugs, f.arms, k, seed, f.study) != f.freeze.get("plan_lock_sha256"):
            raise StopRun("the plan implied by the frozen configuration differs from the frozen plan lock")
        runs = FZ.plan_runs(self.s.phase, f.bugs, f.arms, k, seed)
        # study label, iterations, feedback, arms, K and phase are explicit plan-lock fields: a run cannot start under the wrong study
        body = {"experiment": self.s.experiment, "phase": self.s.phase, "study": f.study, "study_label": f.study_label, "max_iterations": f.max_iterations,
                "feedback_enabled": f.feedback_enabled, "purpose_tag": f.purpose_tag, "freeze_version": f.freeze["freeze_version"], "config_hash": f.config_hash(),
                "plan_lock_sha256": f.freeze["plan_lock_sha256"], "seed": seed, "k": k, "bugs": sorted(f.bugs), "arms": list(f.arms), "model_id": self.s.model_id,
                "billing_mode": self.s.billing_mode, "plumbing_only": self.s.plumbing_only, "n_runs": len(runs), "runs": runs}
        body["plan_sha256"] = hashlib.sha256(canonical(body).encode()).hexdigest()
        return body

    def _pilot_mean_c0_inr(self) -> Optional[float]:
        d = self.s.pilot_results_dir
        if not d or not (Path(d) / "runs").is_dir():
            return None
        xs = []
        for p in sorted((Path(d) / "runs").glob("*.json")):
            r = json.loads(p.read_text(encoding="utf-8"))
            if r.get("bug") in self.f.bugs and r.get("arm") == "C0" and r.get("failure_category") not in NON_REASONING and r.get("ledger_inr") is not None:
                xs.append(float(r["ledger_inr"]))
        return sum(xs) / len(xs) if xs else None

    def _remaining_runs(self) -> int:
        runs = FZ.plan_runs(self.s.phase, self.f.bugs, self.f.arms, self.f.study_k, self.f.seed)
        return sum(1 for r in runs if not self._record_path(r["run_id"]).exists())

    def cost_check(self) -> dict:
        """E8 plan-level check (pre-registered addendum): measured mean x 1.5 x attempts against the usable budget, C0R/C1 deltas from measured sizes."""
        cfg = self.manager.config
        price = cfg.price_for(self.s.model_id)
        if price is None or not price.is_usable(self.today()) or not cfg.fx.is_usable():
            raise StopRun("price entry missing, unverified or expired (or FX unverified)")
        mp = self.s.measurement_path or (self.root / PL.MEASUREMENT_REL)
        if not Path(mp).exists():
            raise StopRun("request-size measurement file missing")
        meas = PL.load_measured_inputs(mp)
        st = self.ledger.state()
        usable = P.usable_budget_inr(st.spent_inr + st.reserved_inr, cfg.project_cap_inr, cfg.safety_margin_fraction)
        pr = (price.input_usd_per_mtok, price.output_usd_per_mtok)
        if self.s.phase == "pilot":
            mean = PL.c0_mean_inr(meas, self.f.bugs, pr, cfg.fx.usd_to_inr, PL.V4_MEAN_OUTPUT_TOKENS, calibration=1.0)      # no calibration: conservative
            n = self._remaining_runs()
            res = P.plan_fits(mean, n, usable)
            self.projected_attempt_inr = {"C0": mean}
            res["basis"] = "pre-pilot estimate from measured request sizes (no calibration, output = v4 mean)"
        else:
            mean = self._pilot_mean_c0_inr()
            if mean is None:
                raise StopRun("main phase needs the pilot-measured C0 cost for the selected bugs (--pilot-results)")
            m = PL.e8_main_plan(mean, meas, self.f.bugs, self.f.study_k, usable, pr, cfg.fx.usd_to_inr, calibration=1.0)
            self.projected_attempt_inr = {a: v["mean_attempt_inr"] for a, v in m["per_arm"].items()}
            total = max(1, len(FZ.plan_runs("main", self.f.bugs, self.f.arms, self.f.study_k, self.f.seed)))
            frac = self._remaining_runs() / total          # attempts already recorded are already in the ledger spend: only the remainder must fit
            m = {**m, "plan_cost_inr": round(m["plan_cost_inr"] * frac, 4), "fits": m["plan_cost_inr"] * frac <= usable + 1e-9, "remaining_fraction": round(frac, 4)}
            res = {**m, "basis": "pilot-measured C0 mean + explicit measured input deltas (E8)"}
        if not res["fits"]:
            raise StopRun(f"plan cost INR {res.get('plan_cost_inr')} does not fit the usable budget INR {res.get('usable_after_pilot_inr', res.get('usable_inr'))} under E8")
        return res

    def write_plan(self) -> dict:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        plan = self.build_plan()
        plan["cost_check"] = self.cost_check()
        lock = self.dir / "plan.lock"
        if lock.exists():
            if lock.read_text(encoding="utf-8").strip() != plan["plan_sha256"]:
                raise StopRun("plan differs from the existing plan.lock (K, seed, model, arms, bugs, study or billing mode changed); start a new experiment directory")
            return json.loads((self.dir / "plan.json").read_text(encoding="utf-8"))
        (self.dir / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
        lock.write_text(plan["plan_sha256"], encoding="utf-8")
        return plan

    # ---------------------------------------------------------------------------------------------------- stop conditions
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
        if self.s.require_key and not self.s.mock and not self.key_present():
            raise StopRun("GEMINI_API_KEY is not present in this process (real mode)")
        worst = worst_case_attempt_inr(cfg, self.s.model_id, self.thinking_reserve, self.s.worst_case_input_tokens, iterations=1)
        margin = cfg.safety_margin_fraction * cfg.project_cap_inr
        st = self.ledger.state()
        remaining = cfg.project_cap_inr - st.spent_inr - st.reserved_inr
        if remaining < worst + margin:
            raise StopRun(f"remaining budget INR {remaining:.2f} < worst-case next attempt INR {worst:.2f} + margin INR {margin:.2f}")
        if self.consecutive_infra >= 2:
            raise StopRun("2 consecutive INFRA_FAILURE records")

    # ----------------------------------------------------------------------------------------------------------- records
    def _record_path(self, run_id: str) -> Path:
        return self.runs_dir / f"{run_id}.json"

    def _records_in_plan_order(self, plan: dict) -> list:
        return [json.loads(self._record_path(r["run_id"]).read_text(encoding="utf-8")) for r in plan["runs"] if self._record_path(r["run_id"]).exists()]

    def _settle_incomplete(self, plan: dict) -> list:
        out = []
        for r in plan["runs"]:
            marker = self.runs_dir / f"{r['run_id']}.incomplete"
            if marker.exists() and not self._record_path(r["run_id"]).exists():
                started = json.loads(marker.read_text(encoding="utf-8"))
                rec = {**{k: r[k] for k in ("run_id", "bug", "arm", "attempt")}, "study": self.f.study, "phase": self.s.phase, "failure_category": "INCOMPLETE", "incomplete": True,
                       "needs_manual_review": True, "accepted": False, "plumbing_only": self.s.plumbing_only, "billing_mode": self.s.billing_mode, "model_id": self.s.model_id,
                       "started_at": started.get("started_at"), "note": "runner stopped or crashed during this attempt; not rerun automatically", "experiment": self.s.experiment}
                self._record_path(r["run_id"]).write_text(json.dumps(rec, indent=1), encoding="utf-8")
                marker.unlink()
                out.append(r["run_id"])
        return out

    def _state(self, **kw) -> None:
        p = self.dir / "runner_state.json"
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        cur.update(kw, updated_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        p.write_text(json.dumps(cur, indent=1), encoding="utf-8")

    async def _execute(self, r: dict) -> dict:
        path, marker = self._record_path(r["run_id"]), self.runs_dir / f"{r['run_id']}.incomplete"
        marker.write_text(json.dumps({"started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}), encoding="utf-8")
        if self.on_attempt_start:
            self.on_attempt_start(r)
        t0, leak = time.time(), False
        try:
            rec = await self.orch.run_attempt(r["bug"], r["arm"], r["attempt"], r["run_id"], seed=self.f.seed)
            rec.setdefault("leak_scan", "clean")                    # the v5 builder aborts the attempt BEFORE any request when the scan finds anything
        except SpecHashMismatch as e:
            marker.unlink(missing_ok=True)
            raise StopRun(f"spec hash mismatch: {e}") from None
        except Exception as exc:                                    # noqa: BLE001 - recorded, never swallowed silently
            leak = "Leak" in type(exc).__name__
            rec = {**{k: r[k] for k in ("run_id", "bug", "arm", "attempt")}, "study": self.f.study, "seed": self.f.seed, "plumbing_only": self.s.plumbing_only,
                   "billing_mode": self.s.billing_mode, "model_id": self.s.model_id, "accepted": False, "iterations_used": 0, "ledger_inr": 0.0, "inr": 0.0,
                   "evidence_contains_defect": False, "needs_manual_review": True,
                   "failure_category": "LEAK_ABORT" if leak else "INFRA_FAILURE", "leak_scan": "ABORTED" if leak else "unknown",
                   "infra_reason": None if leak else f"orchestrator exception: {type(exc).__name__}", "abort_reason": f"{type(exc).__name__}: {str(exc)[:200]}" if leak else None}
        rec.update({"phase": self.s.phase, "experiment": self.s.experiment, "freeze_version": self.f.freeze["freeze_version"],
                    "usage_log_rows": [usage_row(u) for u in self.usage_records() if u.get("experiment_id") == self.s.experiment and u.get("bug_id") == r["bug"]
                                       and u.get("arm") == r["arm"] and (u.get("ts_epoch") or 0) >= t0 - 1]})
        path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
        marker.unlink(missing_ok=True)
        if leak:
            raise StopRun("leak scan abort: evaluator-only or benchmark-revealing material was reachable from an agent workspace")
        return rec

    # ------------------------------------------------------------------------------------------------------- checkpoints
    def checkpoint_report(self, records: list) -> dict:
        rows = [u for r in records for u in r.get("usage_log_rows", [])]
        cfg = self.manager.config
        att = [{"run_id": r["run_id"], "bug": r["bug"], "arm": r["arm"], "category": r.get("failure_category"), "input_tokens": r.get("input_tokens"), "output_tokens": r.get("output_tokens"),
                "thinking_tokens": r.get("thinking_tokens"), "ledger_inr": r.get("ledger_inr"), "usage_log_rows": r.get("usage_log_rows", [])} for r in records]
        n = len(records) or 1
        return {"label": P.COST_LABEL, "attempts": att, "mean_input_tokens": round(sum((r.get("input_tokens") or 0) for r in records) / n),
                "mean_output_tokens": round(sum((r.get("output_tokens") or 0) for r in records) / n), "mean_inr": round(sum((r.get("ledger_inr") or 0) for r in records) / n, 4),
                "worst_case_reservation_per_attempt_inr": worst_case_attempt_inr(cfg, self.s.model_id, self.thinking_reserve, self.s.worst_case_input_tokens, 1),
                "categories": dict(Counter(r.get("failure_category") for r in records)), "thinking_gap": PL.thinking_gap(rows),
                "projected_attempt_inr": self.projected_attempt_inr, "raw_usage_rows_counts_only": rows}

    def _gate(self, completed: int, plan: dict) -> None:
        """Checkpoints that can stop the run BEFORE the next attempt starts."""
        s = self.s
        if s.phase == "pilot" and completed == s.checkpoint_pilot_after and not (self.dir / f"checkpoint_{completed}.approved").exists():
            (self.dir / f"checkpoint_{completed}.json").write_text(json.dumps(self.checkpoint_report(self._records_in_plan_order(plan)), indent=1), encoding="utf-8")
            raise StopRun(f"CHECKPOINT {completed}: pilot paused; read checkpoint_{completed}.json and wait for the owner to type 'continue' "
                          f"(then: runner_v5 approve-checkpoint --results <dir> --n {completed})")
        if s.phase == "main" and completed == s.checkpoint_main_after and not (self.dir / f"checkpoint_{completed}.approved").exists():
            recs = self._records_in_plan_order(plan)[:completed]
            projected = sum(self.projected_attempt_inr.get(r["arm"], 0.0) for r in recs)
            actual = sum(float(r.get("ledger_inr") or 0.0) for r in recs)
            chk = PL.mid_main_checkpoint(projected, actual, s.main_checkpoint_factor)
            (self.dir / f"checkpoint_{completed}.json").write_text(json.dumps({**chk, **self.checkpoint_report(recs)}, indent=1), encoding="utf-8")
            if chk["stop"]:
                raise StopRun(f"CHECKPOINT {completed}: actual INR {chk['actual_inr']} exceeds {s.main_checkpoint_factor} x projected INR {chk['projected_inr']}; "
                              f"waiting for the owner (then: approve-checkpoint --n {completed})")

    # ------------------------------------------------------------------------------------------------------------- run
    async def run(self) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            plan = self.write_plan()
        except StopRun as e:
            self._state(stopped_reason=str(e))
            return {"stopped": str(e), "completed_now": 0}
        self._state(experiment=self.s.experiment, phase=self.s.phase, study=self.f.study, billing_mode=self.s.billing_mode, plumbing_only=self.s.plumbing_only,
                    cost_check=plan.get("cost_check"), started_at=time.strftime("%Y-%m-%dT%H:%M:%S"), stopped_reason=None)
        settled = self._settle_incomplete(plan)
        if not self.projected_attempt_inr:
            try:
                self.cost_check()
            except StopRun as e:
                self._state(stopped_reason=str(e))
                return {"stopped": str(e), "completed_now": 0}
        done = skipped = 0
        stopped: Optional[str] = None
        ran_previous = False
        for r in plan["runs"]:
            if self._record_path(r["run_id"]).exists():
                skipped += 1
                prev = json.loads(self._record_path(r["run_id"]).read_text(encoding="utf-8"))
                self.consecutive_infra = self.consecutive_infra + 1 if prev.get("failure_category") == "INFRA_FAILURE" else 0
                continue
            try:
                self.check_stop()
                self._gate(skipped + done, plan)
                if ran_previous and self.s.pace_attempt_s:
                    await self.sleep(self.s.pace_attempt_s)
                rec = await self._execute(r)
            except StopRun as e:
                stopped = str(e)
                break
            done += 1
            ran_previous = True
            self.consecutive_infra = self.consecutive_infra + 1 if rec["failure_category"] == "INFRA_FAILURE" else 0
            self._state(last_run=r["run_id"], last_category=rec["failure_category"])
        self._state(stopped_reason=stopped, finished=stopped is None)
        return {"completed_now": done, "already_done": skipped, "settled_incomplete": settled, "stopped": stopped, "n_runs": plan["n_runs"]}


# =================================================================================================== selection and report
def _load_records(results_dir: Path) -> list:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((Path(results_dir) / "runs").glob("*.json")) if ".rerun" not in p.name]


def select_from_pilot(pilot_results: Path, reference_validation: Path, out: Path, allow_plumbing: bool = False) -> dict:
    """Write the selection record exactly per PREREG_v5 section 5 (candidate, C0 accepted/4, eligible, selected). Refuses mock records unless rehearsing."""
    recs = _load_records(pilot_results)
    if any(r.get("plumbing_only") for r in recs) and not allow_plumbing:
        raise ValueError("plumbing_only (mock) pilot records must not drive a real selection")
    ref = json.loads(Path(reference_validation).read_text(encoding="utf-8"))
    bugs = sorted({r["bug"] for r in recs} | set(ref))
    pilot = {}
    for b in bugs:
        mine = [r for r in recs if r["bug"] == b and r["arm"] == "C0"]
        valid = [r for r in mine if r.get("failure_category") not in NON_REASONING]
        pilot[b] = {"reference_ok": bool(ref.get(b, {}).get("engine_docker", {}).get("reference_fix", {}).get("accepted")), "c0_accepted": sum(1 for r in valid if r.get("accepted")),
                    "n_valid": len(valid)}
    sel = select_bugs(pilot)
    sel["plumbing_only"] = bool(allow_plumbing)
    sel["pilot_records_sha256"] = hashlib.sha256(canonical([{k: r.get(k) for k in ("run_id", "failure_category", "accepted", "final_patch_sha256")} for r in recs]).encode()).hexdigest()
    sel["reference_validation_sha256"] = hashlib.sha256(Path(reference_validation).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    sel["note"] = "" if sel["study_runs"] else "no discriminating bug found: the main study is NOT run"
    write_selection_record(out, sel)
    return sel


def _md_cell(c: dict) -> str:
    w = c.get("acceptance_wilson95")
    return f"{c['n_accepted']}/{c['n_completed']} (attempted {c['n_attempted']}), Wilson95 {w[0]}-{w[1]}" if w else f"0/{c['n_completed']} (attempted {c['n_attempted']})"


def write_report(pilot_results: Optional[Path], main_results: Optional[Path], out_dir: Path) -> dict:
    """Pilot and main reported separately and never pooled; ``plumbing_only`` records are refused by the reporter. report.json + report.md."""
    recs = (_load_records(pilot_results) if pilot_results else []) + (_load_records(main_results) if main_results else [])
    rep = build_report_v5(recs)
    state = {}
    for d in (pilot_results, main_results):
        if d and (Path(d) / "plan.json").exists():
            pl = json.loads((Path(d) / "plan.json").read_text(encoding="utf-8"))
            state[pl["phase"]] = {k: pl.get(k) for k in ("experiment", "model_id", "billing_mode", "freeze_version", "seed", "k", "plan_lock_sha256", "config_hash")}
    rep["header"] = {"phases": state, "cost_label": P.COST_LABEL}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf-8")
    L = ["# v5 results report", "", f"Costs are {P.COST_LABEL}.", "", "## Header", "```json", json.dumps(rep["header"], indent=1), "```", "", rep["caveat"], "",
         "## Calibration pilot (C0 only; excluded from the main analysis, never pooled)", "", "| bug | result |", "|---|---|"]
    L += [f"| {b} | {_md_cell(c)} |" for b, c in rep["pilot"].items()]
    L += ["", "## Main study", "", "| bug / arm | accepted / valid |", "|---|---|"]
    L += [f"| {k} | {_md_cell(c)} |" for k, c in rep["main"]["per_bug_arm"].items()]
    L += ["", "| arm (pooled) | accepted / valid |", "|---|---|"] + [f"| {k} | {_md_cell(c)} |" for k, c in rep["main"]["per_arm"].items()]
    L += ["", "Risk differences, pooled (Newcombe 95%): " + json.dumps(rep["main"]["risk_differences_pooled"]), "", "Suggestive (pre-registered rule): " + json.dumps(rep["main"]["suggestive"]),
          "", "C0 near ceiling: " + str(rep["main"]["c0_near_ceiling"]), "", "Infrastructure failures / budget stops / incomplete (listed, not in denominators): " + json.dumps(rep["separate_lists"])]
    (out / "report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    return rep


# ===================================================================================================================== CLI
def _preflight_go(root: Path, phase: str, freeze: Optional[Path] = None, selection: Optional[Path] = None, pilot_freeze: Optional[Path] = None,
                  pilot_results: Optional[Path] = None, k: Optional[int] = None) -> bool:
    """Run scripts/preflight_v5.ps1 (it sends no model request); GO means exit code 0. The main phase passes the paths its E8 plan check needs."""
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "scripts" / "preflight_v5.ps1"), "-Phase", phase]
    if freeze:
        cmd += ["-FreezeFile", str(freeze)]
    if phase == "main":
        for flag, val in (("-SelectionFile", selection), ("-PilotFreezeFile", pilot_freeze), ("-PilotResultsDir", pilot_results)):
            if val:
                cmd += [flag, str(val)]
        if k:
            cmd += ["-K", str(k)]
    p = subprocess.run(cmd,
                       capture_output=True, text=True, timeout=900, cwd=root)
    sys.stdout.write(p.stdout)
    return p.returncode == 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="v5 runner: pilot and main studies (real model only with explicit approval).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--phase", choices=PHASES, required=True); r.add_argument("--experiment", required=True); r.add_argument("--freeze", required=True)
    r.add_argument("--selection"); r.add_argument("--pilot-freeze"); r.add_argument("--pilot-results"); r.add_argument("--results-dir"); r.add_argument("--model", default="gemini-3.8-flash")
    r.add_argument("--billing-mode", default="paid", choices=["paid"]); r.add_argument("--pace-request", type=float, default=2.0); r.add_argument("--pace-attempt", type=float, default=20.0)
    r.add_argument("--i-have-approval", action="store_true", help="required: the owner typed 'approved' in chat for this phase")
    s = sub.add_parser("select"); s.add_argument("--pilot-results", required=True); s.add_argument("--out", required=True)
    s.add_argument("--reference-validation", default="storage/research/v5/bug_validation_docker.json")
    rp = sub.add_parser("report"); rp.add_argument("--pilot-results"); rp.add_argument("--main-results"); rp.add_argument("--out", required=True)
    ac = sub.add_parser("approve-checkpoint"); ac.add_argument("--results", required=True); ac.add_argument("--n", type=int, required=True)
    a = ap.parse_args(argv)
    root = repo_root_from()
    if a.cmd == "approve-checkpoint":
        (Path(a.results) / f"checkpoint_{a.n}.approved").write_text(time.strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")
        print(f"checkpoint {a.n} approved")
        return 0
    if a.cmd == "select":
        sel = select_from_pilot(Path(a.pilot_results), root / a.reference_validation, Path(a.out))
        print(json.dumps(sel, indent=1))
        return 0 if sel["study_runs"] else 5
    if a.cmd == "report":
        write_report(Path(a.pilot_results) if a.pilot_results else None, Path(a.main_results) if a.main_results else None, Path(a.out))
        print(f"wrote {a.out}/report.md")
        return 0
    # ---- real run
    if not a.i_have_approval:
        print("Refusing: a real run needs --i-have-approval (the owner must type 'approved' in chat for this phase).", file=sys.stderr)
        return 2
    study = STUDY_OF[a.phase]
    fz = FZ.FrozenConfigV5.load_v5(Path(a.freeze), study)
    sel_p = Path(a.selection) if a.selection else None
    pil_f = Path(a.pilot_freeze) if a.pilot_freeze else None
    mism = FZ.verify_freeze_v5a(fz.freeze, root) if a.phase == "pilot" else FZ.verify_freeze_v5b(fz.freeze, root, sel_p, pil_f)
    if mism:
        print("NOT STARTED: frozen-hash mismatch: " + ", ".join(mism[:6]), file=sys.stderr)
        return 3
    if not bool(os.environ.get("GEMINI_API_KEY")):
        print("NOT STARTED: GEMINI_API_KEY is not present in this process (presence only; its value is never read here).", file=sys.stderr)
        return 3
    if not _preflight_go(root, a.phase, Path(a.freeze), sel_p, pil_f, Path(a.pilot_results) if a.pilot_results else None, fz.freeze.get("k")):
        print("NOT STARTED: preflight is NO-GO", file=sys.stderr)
        return 3
    from replaysmith.engine.budget import BudgetLedger, BudgetManager
    from replaysmith.engine.budget.upstreams import GeminiUpstream, NotConfigured
    from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
    from replaysmith.engine.experiment.runner import PacedUpstream
    from replaysmith.engine.budget import usage_log
    cfg = P.v5_budget_config()
    try:
        inner = GeminiUpstream(cfg, a.model)
    except NotConfigured as e:
        print(f"NOT STARTED: {e}", file=sys.stderr)
        return 3
    results = Path(a.results_dir) if a.results_dir else root / RESULTS_ROOT_REL / a.experiment
    spec_dir = FZ.write_spec_store(root, results / "_specs", fz.bugs, fz.arms)
    # soft allocation of this phase: the E8 plan cost plus one worst-case request, from the run's own cost check (see V5Runner.cost_check)
    ledger = BudgetLedger(root / "storage/budget/ledger")
    cfg.allocations_inr = {"smoke": 10.0, "reserve": 10.0, fz.purpose_tag: ALLOCATION_INR[a.phase]}
    manager = BudgetManager(ledger, cfg)
    deps = OrchestratorDeps(frozen=fz, root=root, spec_dir=spec_dir, manager=manager, ledger=ledger, upstream=PacedUpstream(inner, a.pace_request), model_id=a.model,
                            billing_mode="paid", plumbing_only=False, patch_store=results / "_patches", experiment_id=a.experiment,
                            evidence_flags=FZ.evidence_flags_v5(root))
    st = V5Settings(experiment=a.experiment, phase=a.phase, results_dir=results, model_id=a.model, pace_attempt_s=a.pace_attempt,
                    pilot_results_dir=Path(a.pilot_results) if a.pilot_results else None)
    verifier = (lambda: FZ.verify_freeze_v5a(fz.freeze, root)) if a.phase == "pilot" else (lambda: FZ.verify_freeze_v5b(fz.freeze, root, sel_p, pil_f))
    runner = V5Runner(st, fz, RepairOrchestrator(deps), manager, ledger, root=root, freeze_verifier=verifier, thinking_reserve_tokens=inner.thinking_reserve_tokens,
                      usage_records=lambda: usage_log.get_default_logger().records())
    out = asyncio.run(runner.run())
    print(json.dumps(out, indent=1))
    return 0 if not out.get("stopped") else 4


if __name__ == "__main__":
    raise SystemExit(main())
