"""RepairOrchestrator: ONE attempt = (bug, arm, attempt index) -> a result record.

spec (hash-verified) -> fresh guarded workspace -> up to N iterations of [Aider through the per-attempt budget proxy -> agent-visible
checks -> redacted feedback] -> final cumulative diff -> evaluator-side scoring (held-out run once) -> deterministic category.
Records contain hashes and counts only (no prompts, no model replies).
"""
from __future__ import annotations

import asyncio
import hashlib
import secrets
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from replaysmith.engine.budget import BudgetLedger, BudgetManager
from replaysmith.engine.budget.config import BudgetConfig
from replaysmith.engine.budget.proxy import ProxyConfig, create_proxy_app
from replaysmith.engine.budget.serving import ThreadedServer
from replaysmith.engine.budget.upstreams import Upstream
from replaysmith.engine.experiment.categorize import (categorize_attempt, classify_iteration, edited_locations, location_matches)
from replaysmith.engine.experiment.checks import ERROR, FAIL, PASS, AgentVisibleChecker
from replaysmith.engine.experiment.config import FrozenConfig
from replaysmith.engine.experiment.feedback import NO_EDIT_FEEDBACK, build_feedback
from replaysmith.engine.experiment.policy import AGENT_VISIBLE_STAGES, HELDOUT_STAGE, POLICY
from replaysmith.engine.experiment.spec_store import load_spec
from replaysmith.engine.repair.aider import AiderAdapter, AiderRunConfig
from replaysmith.engine.repair.aider.adapter import _DIFF_EXCLUDES
from replaysmith.engine.validation.bugs import BUGS, heldout_file
from replaysmith.engine.validation.evidence_validity import defect_truth
from replaysmith.engine.validation.workspace import build_agent_workspace
from replaysmith.engine.experiment import v5_hooks                                   # v5 additions (no effect for BUG-001..003)
from replaysmith.engine.validation.v5_registry import V5_BUGS

AgentFn = Callable[[str, Path, list], Any]


def _git(cwd: Path, *args: str, stdin: Optional[bytes] = None, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, input=stdin, capture_output=True,
                       env={"PATH": __import__("os").environ.get("PATH", ""), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""),
                            "GIT_CONFIG_GLOBAL": __import__("os").devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p.stdout.decode("utf-8", "replace")


_TEXT_SUFFIXES = {".py", ".md", ".toml", ".txt", ".json", ".cfg", ".ini", ".yml", ".yaml"}


def normalize_line_endings(ws: Path) -> int:
    """CRLF -> LF for text files of the agent workspace (git apply of the bug-injection patch can leave CRLF files on Windows). Without this,
    Aider's LF rewrite becomes a whole-file diff and a strict apply of that diff fails."""
    n = 0
    for p in ws.rglob("*"):
        if p.is_file() and p.suffix in _TEXT_SUFFIXES and ".git" not in p.parts:
            b = p.read_bytes()
            if b"\r\n" in b:
                p.write_bytes(b.replace(b"\r\n", b"\n"))
                n += 1
    return n


@dataclass
class OrchestratorDeps:
    """Everything the orchestrator needs from outside; tests inject fakes for agent/checker/scorer."""
    frozen: FrozenConfig
    root: Path
    spec_dir: Path
    manager: BudgetManager
    ledger: BudgetLedger
    upstream: Upstream
    model_id: str
    billing_mode: str = "paid"
    plumbing_only: bool = False
    evidence_flags: Optional[dict] = None                # {"BUG-001/C1": True, ...} evaluator-side
    agent_factory: Optional[Callable[..., AgentFn]] = None
    checker_factory: Optional[Callable[[str], Any]] = None
    scorer_factory: Optional[Callable[[str], Callable[[str, str], Awaitable[dict]]]] = None
    proxy_overrides: Optional[dict] = None               # rehearsal only (e.g. a short request deadline); the frozen policy is the default
    patch_store: Optional[Path] = None                   # v5: evaluator-side directory for the final patch text (git-ignored, never agent-readable)
    experiment_id: Optional[str] = None                  # v5: attribution of usage-log rows (None keeps v4 behaviour: no registration)


def usage_since(ledger: BudgetLedger, t0: float, purpose: str) -> dict:
    es = [e for e in ledger.read_entries() if e.get("ts", 0) >= t0 - 1 and e.get("purpose") == purpose]
    rec = [e for e in es if e.get("kind") == "reconcile"]
    return {"input_tokens": sum(e.get("input_tokens", 0) for e in rec), "output_tokens": sum(e.get("output_tokens", 0) for e in rec),
            "thinking_tokens": sum(e.get("thinking_tokens", 0) for e in rec), "cost_inr": round(sum(e.get("cost_inr", 0.0) for e in rec), 6),
            "reconciled": len(rec), "refusals": sum(1 for e in es if e.get("kind") == "deny"),
            "outcomes": sorted({e.get("outcome", "") for e in es if e.get("kind") != "reserve"})}


class RepairOrchestrator:
    def __init__(self, deps: OrchestratorDeps) -> None:
        self.d = deps

    # ---- default collaborators ---------------------------------------------------------------------------
    def _default_agent(self, proxy_url: str, token: str, timeout_s: float) -> AgentFn:
        f = self.d.frozen
        aider_py = self.d.root / "storage/tools/aider-venv/Scripts/python.exe"
        run = AiderRunConfig(aider_python=aider_py, model=self.d.model_id, edit_format=f.edit_format, map_tokens=f.map_tokens,
                             max_requests=f.max_requests_per_iteration, subprocess_timeout_seconds=timeout_s)
        return AiderAdapter(run, proxy_url=proxy_url, proxy_token=token, ledger=self.d.ledger).run_sync

    def _checker(self, bug: str):
        if self.d.checker_factory:
            return self.d.checker_factory(bug)
        if v5_hooks.is_v5(bug):
            from replaysmith.engine.validation.v5_engine import V5AgentVisibleChecker
            from replaysmith.engine.validation.v5_registry import visible_test_file
            return V5AgentVisibleChecker(V5_BUGS[bug], self.d.root, visible_test_file(bug, self.d.root), mode=self.d.frozen.validation_mode)
        from replaysmith.engine.repair.ablation_specs import TEST_FILES_27D
        return AgentVisibleChecker(BUGS[bug], self.d.root, self.d.root / TEST_FILES_27D[bug], mode=self.d.frozen.validation_mode)

    def _scorer(self, bug: str):
        if self.d.scorer_factory:
            return self.d.scorer_factory(bug)
        if v5_hooks.is_v5(bug):
            from replaysmith.engine.validation.v5_engine import V5ValidationEngine
            from replaysmith.engine.validation.v5_registry import heldout_file_v5, visible_test_file
            eng5 = V5ValidationEngine(V5_BUGS[bug], self.d.root, visible_test_file(bug, self.d.root), heldout_file_v5(bug, self.d.root),
                                      use_docker=(self.d.frozen.validation_mode == "docker"))

            async def score5(diff: str, label: str) -> dict:
                r = await eng5.validate(diff, label)
                return r.as_dict()
            return score5
        from replaysmith.engine.repair.ablation_specs import TEST_FILES_27D
        from replaysmith.engine.validation.engine import ValidationEngine
        eng = ValidationEngine(BUGS[bug], self.d.root, self.d.root / TEST_FILES_27D[bug], heldout_file(bug, self.d.root),
                               use_docker=(self.d.frozen.validation_mode == "docker"))

        async def score(diff: str, label: str) -> dict:
            r = await eng.validate(diff, label)
            return r.as_dict()
        return score

    # ---- one attempt -------------------------------------------------------------------------------------
    async def run_attempt(self, bug: str, arm: str, attempt: int, run_id: str, seed: Optional[int] = None) -> dict:
        d, f = self.d, self.d.frozen
        spec = load_spec(d.spec_dir, bug, arm, f.spec_hash(bug, arm))          # raises SpecHashMismatch BEFORE any request
        t_attempt, wall0 = time.time(), time.monotonic()
        tmp = Path(tempfile.mkdtemp(prefix="attempt_"))
        ws = tmp / "ws"
        v5 = v5_hooks.is_v5(bug)
        if v5:           # clean derived app, no gate/annotations, runtime-derived leak scan BEFORE any request (raises V5LeakError -> attempt aborts)
            from replaysmith.engine.validation.v5_workspace import build_v5_workspace
            build_v5_workspace(ws, d.root, bug_patch=d.root / V5_BUGS[bug].inject_patch, bug_id=bug)
            baseline_hash = v5_hooks.baseline_tree_hash(ws)
        else:
            inj = (d.root / BUGS[bug].inject_patch) if BUGS[bug].inject_patch else None
            build_agent_workspace(ws, repo_root=d.root, bug_patch=inj)
            baseline_hash = None
        normalize_line_endings(ws)
        _git(ws, "init", "-q"); _git(ws, "config", "user.email", "attempt@localhost"); _git(ws, "config", "user.name", "attempt")
        _git(ws, "config", "core.autocrlf", "false"); _git(ws, "add", "-A"); _git(ws, "commit", "-q", "-m", "baseline")
        base = _git(ws, "rev-parse", "HEAD").strip()
        if v5:
            locs5 = v5_hooks.defect_locations(d.root, bug, ws)
            truth = {"file": locs5[0]["file"], "function": locs5[0]["function"]}
        else:
            locs5 = None
            truth = defect_truth(d.root, bug, ws)                              # evaluator-side; never shown to the agent
        baseline_src = lambda p: (_git(ws, "show", f"{base}:{p}", check=False) or None)  # noqa: E731

        token = secrets.token_urlsafe(24)
        pol = {**POLICY["proxy"], **(d.proxy_overrides or {})}
        app = create_proxy_app(d.manager, d.upstream, ProxyConfig(token=token, max_tokens_ceiling=pol["max_tokens_ceiling"], max_requests=0,
                               request_deadline_seconds=float(pol["request_deadline_s"]), purpose=f.purpose_tag, plumbing_only=d.plumbing_only,
                               max_consecutive_failures=pol["max_consecutive_failures"]))
        srv = ThreadedServer(app).start()
        agent = (d.agent_factory(srv.url, token, f.iteration_timeout_s) if d.agent_factory else self._default_agent(srv.url, token, f.iteration_timeout_s))
        checker, scorer = self._checker(bug), self._scorer(bug)

        rec: dict[str, Any] = {"run_id": run_id, "bug": bug, "arm": arm, "attempt": attempt, "seed": seed if seed is not None else f.seed,
                               "spec_hash": spec.content_hash, "frozen_config_hash": f.config_hash(), "freeze_version": f.freeze["freeze_version"],
                               "policy_sha256": f.policy_sha256, "study": f.study, "study_label": f.study_label, "max_iterations": f.max_iterations,
                               "feedback_enabled": f.feedback_enabled, "model_id": d.model_id, "billing_mode": d.billing_mode, "plumbing_only": d.plumbing_only,
                               "evidence_contains_defect": bool((d.evidence_flags or {}).get(f"{bug}/{arm}", False)), "iterations": [],
                               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if baseline_hash:
            rec["baseline_tree_hash"] = baseline_hash
        attribution = v5_hooks.attributed(d.experiment_id, bug, arm) if (v5 or d.experiment_id) else None
        if attribution is not None:
            attribution.__enter__()
        infra = budget = malformed_seen = False
        reason = ""
        feedback_text = ""
        last_stages: list = []
        try:
            for i in range(1, f.max_iterations + 1):
                remaining = f.attempt_limit_s - (time.monotonic() - wall0)
                if remaining < 10:
                    infra, reason = True, "attempt wall-clock limit reached"
                    break
                app.state.config.max_requests = app.state.request_count + f.max_requests_per_iteration     # exactly one request per iteration
                msg = spec.task_message + (("\n\n" + feedback_text) if feedback_text else "")
                it: dict[str, Any] = {"i": i, "feedback_chars": len(feedback_text), "feedback_sha256": hashlib.sha256(feedback_text.encode()).hexdigest() if feedback_text else None}
                t_it, u0 = time.monotonic(), time.time()
                res = await asyncio.to_thread(agent, msg, ws, spec.editable_files)
                sig = classify_iteration(res)
                u = usage_since(d.ledger, u0, f.purpose_tag)
                it.update({"agent_seconds": round(time.monotonic() - t_it, 1), "signal": sig.kind, "signal_reason": sig.reason, "aider_exit": getattr(res, "exit_status", None),
                           "requests_reconciled": u["reconciled"], "refusals": u["refusals"], "input_tokens": u["input_tokens"], "output_tokens": u["output_tokens"],
                           "thinking_tokens": u["thinking_tokens"], "cost_inr": u["cost_inr"], "patch_empty": not (res.patch or "").strip()})
                rec["iterations"].append(it)
                if sig.kind == "INFRA":
                    infra, reason = True, sig.reason
                    break
                if sig.kind == "BUDGET":
                    budget, reason = True, sig.reason
                    break
                if (res.patch or "").strip():
                    try:
                        _git(ws, "apply", "--index", "--whitespace=nowarn", "-", stdin=res.patch.encode("utf-8"))
                        _git(ws, "commit", "-q", "-m", f"iteration {i}")
                    except RuntimeError:
                        malformed_seen = True
                        it["patch_applied"] = False
                malformed_seen = malformed_seen or sig.malformed
                diff = _git(ws, "diff", "--no-color", "--binary", base, "HEAD", "--", ".", *_DIFF_EXCLUDES)
                if not diff.strip():
                    feedback_text = NO_EDIT_FEEDBACK if f.feedback_enabled else ""
                    it["stages"] = {}
                    continue
                t_chk = time.monotonic()
                stages = await checker.run(ws, diff)
                last_stages = stages
                it["stages"] = {s.name: s.verdict for s in stages}
                it["check_seconds"] = round(time.monotonic() - t_chk, 1)
                if any(s.verdict == ERROR for s in stages):
                    infra, reason = True, "agent-visible check infrastructure error"
                    break
                if all(s.verdict == PASS for s in stages if s.name in AGENT_VISIBLE_STAGES):
                    break                                                  # the agent is "done"
                feedback_text = (build_feedback([{"name": s.name, "verdict": s.verdict, "detail": s.detail, "tail": s.tail} for s in stages if s.verdict == FAIL])
                                 if f.feedback_enabled else "")      # the primary (single-shot) study never builds feedback
            final_diff = _git(ws, "diff", "--no-color", "--binary", base, "HEAD", "--", ".", *_DIFF_EXCLUDES)
            files = [l for l in _git(ws, "diff", "--name-only", base, "HEAD", "--", ".", *_DIFF_EXCLUDES).splitlines() if l]
            out_of_pool = [x for x in files if x not in spec.editable_files]
            visible_pass = bool(last_stages) and all(s.verdict == PASS for s in last_stages if s.name in AGENT_VISIBLE_STAGES)
            inspection_blocked = any(s.name == "patch_inspection" and s.verdict == FAIL for s in last_stages)

            scored: Optional[dict] = None
            if final_diff.strip() and not infra and not budget:
                try:
                    scored = await scorer(final_diff, run_id)
                    if any(s["verdict"] == "ERROR" for s in scored["stages"]):
                        infra, reason = True, "scoring infrastructure error"
                except Exception as exc:  # noqa: BLE001
                    infra, reason = True, f"scoring failed: {type(exc).__name__}"
            edits = edited_locations(final_diff, baseline_src) if final_diff.strip() else []
            if locs5 is not None:         # a multi-file defect: an edit at ANY defect location counts as the right place
                loc_ok = any(location_matches(edits, l["file"].replace("\\", "/"), l["function"]) for l in locs5) if edits else None
            else:
                loc_ok = location_matches(edits, truth["file"].replace("\\", "/"), truth["function"]) if edits else None
            category = categorize_attempt(
                infra=infra, budget_stop=budget, final_diff_empty=not final_diff.strip(), malformed_seen=malformed_seen,
                scope_blocked=inspection_blocked or bool(out_of_pool), accepted=bool(scored and scored["accepted"]),
                rejected_at=(scored or {}).get("rejected_at"), visible_pass=visible_pass, location_ok=loc_ok)
            hs = next((s for s in (scored or {}).get("stages", []) if s["name"] == HELDOUT_STAGE), None)
            if v5:
                rec["final_patch_sha256"] = v5_hooks.store_patch_text(d.patch_store, run_id, final_diff)
                rec["defect_locations"] = locs5
            use = usage_since(d.ledger, t_attempt, f.purpose_tag)
            cost = use["cost_inr"]
            rec.update({
                "iterations_used": len(rec["iterations"]), "final_diff_sha256": hashlib.sha256(final_diff.encode()).hexdigest() if final_diff else None,
                "files_touched": files, "scope_violations": sorted(set(out_of_pool) | ({"patch_inspection"} if inspection_blocked else set())),
                "edited_locations": [list(e) for e in edits], "defect_location": {"file": truth["file"], "function": truth["function"]},
                "location_matches_defect": loc_ok,
                "input_tokens": use["input_tokens"], "output_tokens": use["output_tokens"], "thinking_tokens": use["thinking_tokens"],
                "inr": cost if d.billing_mode == "paid" else 0.0, "shadow_inr": cost if d.billing_mode == "free_tier_shadow" else None,
                "ledger_inr": cost, "proxy_request_count": app.state.request_count, "upstream_attempts": app.state.upstream_attempts,
                "refusals": use["refusals"], "circuit_breaker": {"consecutive_failures": app.state.consecutive_failures,
                                                                 "open": app.state.consecutive_failures >= pol["max_consecutive_failures"]},
                "heldout_verdict": hs["verdict"] if hs else "NOT_RUN", "accepted": bool(scored and scored["accepted"]),
                "overfit_suspected": bool(scored and scored.get("overfit_suspected")), "agent_visible_pass": visible_pass,
                "failure_category": category, "infra_reason": reason if infra else None, "budget_reason": reason if budget else None,
                "wall_seconds": round(time.monotonic() - wall0, 1), "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "needs_manual_review": bool(infra)})
            return rec
        finally:
            if attribution is not None:
                attribution.__exit__(None, None, None)
            srv.stop()
            try:
                checker.close()
            except Exception:
                pass
            shutil.rmtree(tmp, ignore_errors=True)
