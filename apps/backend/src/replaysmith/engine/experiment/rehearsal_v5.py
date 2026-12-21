"""EVALUATOR-SIDE rehearsal of the v5 pilot -> selection -> main pipeline against a scripted MOCK model. Never a hosted model, never a key.

Reads evaluator-side fixtures (v5 reference fixes and wrong patches) to script replies; nothing here is imported by the real upstream adapters, every record it
produces carries plumbing_only=true, and its output lives under storage/rehearsal/v5/<id>/, apart from research results.

    python -m replaysmith.engine.experiment.rehearsal_v5 pilot  --id r1 [--validation-mode docker|host]
    python -m replaysmith.engine.experiment.rehearsal_v5 select --id r1
    python -m replaysmith.engine.experiment.rehearsal_v5 main   --id r1 [--k 2]
    python -m replaysmith.engine.experiment.rehearsal_v5 verify --id r1
    python -m replaysmith.engine.experiment.rehearsal_v5 drive  --id r1       # pilot, select, main with a kill, a STOP file and resume, budget stop, verify
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from replaysmith.engine.budget import BudgetConfig, BudgetLedger, BudgetManager, FxRate, ModelPrice
from replaysmith.engine.budget.mock_upstream import MockUpstream
from replaysmith.engine.budget.upstreams import mock_upstream
from replaysmith.engine.experiment import freeze_v5 as FZ
from replaysmith.engine.experiment.categorize import edited_locations, location_matches
from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
from replaysmith.engine.experiment.rehearsal import BAD_EDIT, CHAT, NEW_FILE, udiff_to_edit
from replaysmith.engine.experiment.runner import PacedUpstream
from replaysmith.engine.experiment.runner_v5 import V5Runner, V5Settings, select_from_pilot
from replaysmith.engine.validation import v5_registry as R
from replaysmith.engine.validation.ground_truth import repo_root_from

MODEL = "mock-model"
PILOT_SEED_NOTE = "seeds are the frozen constants of freeze_v5.py"
# ---- behaviours fixed BY DESIGN before any run: (bug, attempt) for the C0 pilot, (bug, arm, attempt) for the main study
DESIGN_PILOT = {
    ("HB-001", 1): "correct", ("HB-001", 2): "correct", ("HB-001", 3): "correct", ("HB-001", 4): "correct",
    ("HB-002", 1): "correct", ("HB-002", 2): "wrong_restore_two_lines", ("HB-002", 3): "no_edit", ("HB-002", 4): "malformed",
    ("HB-003", 1): "correct", ("HB-003", 2): "correct", ("HB-003", 3): "wrong_round_shares_half_up", ("HB-003", 4): "infra_429",
    ("HB-004", 1): "wrong_drop_session_check", ("HB-004", 2): "scope", ("HB-004", 3): "wrong_keep_the_same_session", ("HB-004", 4): "no_edit",
}
EXPECTED_SELECTION = ["HB-004", "HB-002", "HB-003"]       # HB-001 at ceiling (4/4) is ineligible; then lowest C0 acceptance first: 0/4, 1/4, 2/3
FIRST_WRONG = {"HB-002": "wrong_restore_at_most_two_units", "HB-003": "wrong_spread_only_discount", "HB-004": "wrong_skip_check_for_coupon_carts"}


def design_main(bug: str, arm: str, attempt: int) -> str:
    if arm == "C1":
        return "correct"
    if arm == "C0R":
        return "correct" if attempt == 1 else ("infra_timeout" if bug == "HB-003" else "no_edit")
    return FIRST_WRONG[bug] if attempt == 1 else "malformed"


def rehearsal_base(root: Path, rid: str) -> Path:
    return root / "storage" / "rehearsal" / "v5" / rid


def synthetic_budget_v5(cap: float) -> BudgetConfig:
    return BudgetConfig(project_cap_inr=cap, allocations_inr={"smoke": 10.0, "v5_pilot": 10_000.0, "v5_main": 10_000.0, "reserve": 50.0},
                        prices={MODEL: ModelPrice(input_usd_per_mtok=1.0, output_usd_per_mtok=4.0, price_source_url="REHEARSAL-ONLY", verified_on="2000-01-01", status="VERIFIED")},
                        fx=FxRate(usd_to_inr=100.0, source_url="REHEARSAL-ONLY", verified_on="2000-01-01", status="VERIFIED"))


def _git_state_ignoring(allowed_dirty: tuple):
    def probe(root: Path, results_dir: Path):
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        lines = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True).stdout.splitlines()
        return branch, any(ln[3:].strip().strip('"') not in allowed_dirty for ln in lines)
    return probe


OWNER_FILES = ("scripts/real_pr_allowlist.txt", "scripts/real_pr_demo.ps1")      # the owner's own uncommitted edits (not part of this work)


class Harness:
    """Scripted mock model: one MockUpstream whose script is swapped at the start of every attempt."""

    def __init__(self, root: Path, phase: str, usage_prompt: int = 9000) -> None:
        self.root, self.phase, self.up = root, phase, MockUpstream([{"content": CHAT}]).start()
        self.usage = {"prompt_tokens": usage_prompt, "completion_tokens": 140}
        self.log: list = []

    def reply(self, text: str) -> dict:
        return {"content": text, "usage": dict(self.usage)}

    def script_for(self, bug: str, beh: str) -> list:
        gt = R.ground_truth_v5_dir(self.root) / bug
        if beh == "correct":
            return [self.reply(udiff_to_edit((gt / "fix.patch").read_text(encoding="utf-8"))), self.reply(CHAT)]
        if beh.startswith("wrong_"):
            return [self.reply(udiff_to_edit((gt / "patches" / f"{beh}.patch").read_text(encoding="utf-8"))), self.reply(CHAT)]
        if beh == "no_edit":
            return [self.reply(CHAT)]
        if beh == "malformed":
            # the v4 BAD_EDIT names cart_service.py, a file that is not in these bugs' Aider context (Aider then treats it as a new file and reports no match marker);
            # aim the unmatched SEARCH block at a file this bug's agent really has, so the "edit attempted but could not be applied" signal is exercised as designed
            first = next(l[6:].strip() for l in (gt / "fix.patch").read_text(encoding="utf-8").splitlines() if l.startswith("--- a/"))
            return [self.reply(BAD_EDIT.replace("src/demo_shop/services/cart_service.py", first)), self.reply(CHAT)]
        if beh == "scope":
            return [self.reply(NEW_FILE), self.reply(CHAT)]
        if beh == "infra_429":
            return [{"status": 429}]
        if beh == "infra_timeout":
            return [{"content": CHAT, "delay": 60}]
        raise KeyError(beh)

    def behaviour(self, r: dict) -> str:
        return DESIGN_PILOT[(r["bug"], r["attempt"])] if self.phase == "pilot" else design_main(r["bug"], r["arm"], r["attempt"])

    def on_attempt_start(self, r: dict) -> None:
        beh = self.behaviour(r)
        self.up.requests.clear()
        self.up.script = self.script_for(r["bug"], beh)
        self.log.append({"run_id": r["run_id"], "behaviour": beh})

    def stop(self) -> None:
        self.up.stop()


def expected_category(root: Path, bug: str, beh: str, validation: dict) -> str:
    """Category implied BY DESIGN. Fixed behaviours are fixed; for a wrong patch it is derived from the stored Docker validation of that very patch
    (visible stages passed => OVERFIT) and, otherwise, from where the patch edits (a defect location => WRONG_LOGIC, elsewhere => WRONG_LOCATION)."""
    static = {"correct": "ACCEPTED", "no_edit": "NO_EDIT", "malformed": "MALFORMED_EDIT", "scope": "SCOPE_VIOLATION", "infra_429": "INFRA_FAILURE", "infra_timeout": "INFRA_FAILURE"}
    if beh in static:
        return static[beh]
    from replaysmith.engine.experiment import v5_hooks
    from replaysmith.engine.experiment.policy import AGENT_VISIBLE_STAGES
    import tempfile
    stages = validation[bug]["engine_docker"][beh]["stages"]
    if all(v == "PASS" for k, v in stages.items() if k in AGENT_VISIBLE_STAGES):
        return "OVERFIT"
    from replaysmith.engine.validation.v5_workspace import build_v5_workspace
    tmp = Path(tempfile.mkdtemp(prefix="exp5_"))
    try:
        ws = build_v5_workspace(tmp / "ws", root, bug_patch=root / R.V5_BUGS[bug].inject_patch, bug_id=bug)
        patch = (R.ground_truth_v5_dir(root) / bug / "patches" / f"{beh}.patch").read_text(encoding="utf-8")
        edits = edited_locations(patch, lambda p: (ws / p).read_text(encoding="utf-8") if (ws / p).exists() else None)
        locs = v5_hooks.defect_locations(root, bug, ws)
        return "WRONG_LOGIC" if any(location_matches(edits, l["file"].replace("\\", "/"), l["function"]) for l in locs) else "WRONG_LOCATION"
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def run_phase(rid: str, phase: str, k: int, cap: float, validation_mode: str, deadline: float, usage_prompt: int = 9000) -> dict:
    root = repo_root_from()
    base = rehearsal_base(root, rid)
    base.mkdir(parents=True, exist_ok=True)
    ledger_dir = base / "ledger"
    fpath = base / f"freeze_{phase}.json"
    sel_path = base / "selection_record.json"
    pil_freeze = base / "freeze_pilot.json"
    if not fpath.exists():
        fz = FZ.compute_freeze_v5(phase, root, version=f"rehearsal-{rid}-{phase}", model_id=MODEL, k_main=k if phase == "main" else None,
                                 selection_path=sel_path if phase == "main" else None, pilot_freeze_path=pil_freeze if phase == "main" else None, allow_any_k=True)
        fz["rehearsal"] = True
        fz["validation_mode"] = validation_mode                      # rehearsal-only override, recorded in the freeze copy (host mode is faster)
        fpath.write_text(json.dumps(fz, indent=1), encoding="utf-8")
    frozen = FZ.FrozenConfigV5.load_v5(fpath, "v5_pilot" if phase == "pilot" else "v5_main")
    h = Harness(root, phase, usage_prompt)
    ledger = BudgetLedger(ledger_dir)
    manager = BudgetManager(ledger, synthetic_budget_v5(cap), plumbing_only=True)
    spec_dir = FZ.write_spec_store(root, base / "_specs", frozen.bugs, frozen.arms)
    deps = OrchestratorDeps(frozen=frozen, root=root, spec_dir=spec_dir, manager=manager, ledger=ledger, upstream=PacedUpstream(mock_upstream(h.up.url)), model_id=MODEL,
                            plumbing_only=True, evidence_flags=FZ.evidence_flags_v5(root), proxy_overrides={"request_deadline_s": deadline},
                            patch_store=base / phase / "_patches", experiment_id=f"rehearsal-{rid}-{phase}")
    assert deps.upstream.inner.base_url.startswith("http://127.0.0.1:")               # the ONLY upstream is the local mock
    st = V5Settings(experiment=f"rehearsal-{rid}-{phase}", phase=phase, results_dir=base / phase, model_id=MODEL, mock=True, plumbing_only=True, pace_attempt_s=0.0,
                    pilot_results_dir=base / "pilot" if phase == "main" else None)
    if phase == "main":
        verifier = lambda: FZ.verify_freeze_v5b({k_: v for k_, v in frozen.freeze.items() if k_ not in ("rehearsal",)} | {"validation_mode": "docker"}, root, sel_path, pil_freeze, allow_any_k=True)  # noqa: E731
    else:
        verifier = lambda: FZ.verify_freeze_v5a({k_: v for k_, v in frozen.freeze.items() if k_ not in ("rehearsal",)} | {"validation_mode": "docker"}, root)               # noqa: E731
    # the rehearsal copy overrides validation_mode; verification compares the rest of the freeze with the current code and inputs
    verifier_ignoring_mode = lambda: [x for x in verifier() if x != "validation_mode"]  # noqa: E731
    runner = V5Runner(st, frozen, RepairOrchestrator(deps), manager, ledger, root=root, git_probe=_git_state_ignoring(OWNER_FILES), freeze_verifier=verifier_ignoring_mode,
                      on_attempt_start=h.on_attempt_start)
    try:
        out = asyncio.run(runner.run())
    finally:
        ev = base / "upstream_evidence.json"
        prev = json.loads(ev.read_text(encoding="utf-8")) if ev.exists() else {"mock_requests_total": 0}
        ev.write_text(json.dumps({"mock_requests_total": prev["mock_requests_total"] + len(h.up.requests), "upstream_url_prefix": "http://127.0.0.1", "hosted_model_calls": 0,
                                  "gemini_key_read": False, "validation_mode": validation_mode, "behaviours_log_last_run": h.log}, indent=1), encoding="utf-8")
        h.stop()
    return out


def do_select(rid: str) -> dict:
    root = repo_root_from()
    base = rehearsal_base(root, rid)
    sel = select_from_pilot(base / "pilot", root / "storage/research/v5/bug_validation_docker.json", base / "selection_record.json", allow_plumbing=True)
    return sel


def verify(rid: str) -> dict:
    root = repo_root_from()
    base = rehearsal_base(root, rid)
    val = json.loads((root / "storage/research/v5/bug_validation_docker.json").read_text(encoding="utf-8"))
    rows, bad, incomplete = [], 0, []
    for phase in ("pilot", "main"):
        d = base / phase / "runs"
        for p in sorted(d.glob("*.json")) if d.is_dir() else []:
            rec = json.loads(p.read_text(encoding="utf-8"))
            if rec.get("failure_category") == "INCOMPLETE":
                incomplete.append(rec["run_id"])
                continue
            beh = DESIGN_PILOT[(rec["bug"], rec["attempt"])] if phase == "pilot" else design_main(rec["bug"], rec["arm"], rec["attempt"])
            exp, got = expected_category(root, rec["bug"], beh, val), rec.get("failure_category")
            rows.append({"phase": phase, "run_id": rec["run_id"], "behaviour": beh, "expected": exp, "got": got, "match": exp == got, "plumbing_only": rec.get("plumbing_only")})
            bad += exp != got
    return {"rows": rows, "mismatches": bad, "n": len(rows), "incomplete_by_design": incomplete, "all_plumbing_only": all(r["plumbing_only"] for r in rows)}


def _run_sub(rid: str, phase: str, k: int, mode: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "replaysmith.engine.experiment.rehearsal_v5", phase, "--id", rid, "--k", str(k), "--validation-mode", mode],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _kill_tree(p: subprocess.Popen) -> None:
    subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pilot", "main", "select", "verify", "drive"):
        s = sub.add_parser(name); s.add_argument("--id", required=True); s.add_argument("--k", type=int, default=2); s.add_argument("--cap-inr", type=float, default=200.0)
        s.add_argument("--validation-mode", default="docker", choices=["docker", "host"]); s.add_argument("--deadline", type=float, default=8.0); s.add_argument("--usage-prompt", type=int, default=9000)
    a = ap.parse_args(argv)
    if a.cmd in ("pilot", "main"):
        out = run_phase(a.id, a.cmd, a.k, a.cap_inr, a.validation_mode, a.deadline, a.usage_prompt)
        print(json.dumps(out, indent=1))
        return 4 if out.get("stopped") else 0
    if a.cmd == "select":
        print(json.dumps(do_select(a.id), indent=1))
        return 0
    if a.cmd == "verify":
        res = verify(a.id)
        print(json.dumps(res, indent=1))
        return 0 if res["mismatches"] == 0 else 1
    # drive: whole plan with a kill, a STOP file, resume, then a budget stop, then verification
    root = repo_root_from()
    base = rehearsal_base(root, a.id)
    log: dict = {}
    p = _run_sub(a.id, "pilot", a.k, a.validation_mode)
    log["pilot_output_tail"] = (p.communicate()[0] or "")[-600:]
    cp = base / "pilot" / "checkpoint_3.json"
    assert cp.exists() and len(list((base / "pilot" / "runs").glob("*.json"))) == 3, "the pilot must pause after exactly 3 attempts"
    log["pilot_checkpoint_3"] = {k: json.loads(cp.read_text(encoding="utf-8")).get(k) for k in ("mean_inr", "label", "thinking_gap")}
    (base / "pilot" / "checkpoint_3.approved").write_text("rehearsal: synthetic owner approval", encoding="utf-8")      # stands in for the owner's typed 'continue'
    p = _run_sub(a.id, "pilot", a.k, a.validation_mode)
    log["pilot_output_tail"] = (p.communicate()[0] or "")[-600:]
    log["selection"] = do_select(a.id)
    assert log["selection"]["selected"] == EXPECTED_SELECTION, log["selection"]
    # the pilot freeze copy is the one the main freeze chains to
    pf = base / "freeze_pilot.json"
    assert pf.exists()
    p = _run_sub(a.id, "main", a.k, a.validation_mode)
    runs = base / "main" / "runs"
    t0 = time.time()
    while time.time() - t0 < 3 * 3600:
        time.sleep(3)
        if p.poll() is not None:
            break
        done = list(runs.glob("*.json")) if runs.is_dir() else []
        if len(done) >= 4 and list(runs.glob("*.incomplete")):           # kill mid-attempt
            _kill_tree(p)
            log["killed_after_records"] = len(done)
            log["killed_marker"] = [x.stem for x in runs.glob("*.incomplete")]
            break
    p.wait()
    (base / "main" / "STOP").write_text("rehearsal STOP", encoding="utf-8")
    q = _run_sub(a.id, "main", a.k, a.validation_mode)
    log["stop_run_output_tail"] = (q.communicate()[0] or "")[-400:]
    (base / "main" / "STOP").unlink()
    q = _run_sub(a.id, "main", a.k, a.validation_mode)                    # resume to completion
    log["resume_output_tail"] = (q.communicate()[0] or "")[-600:]
    # budget stop with a tiny cap (no attempt starts)
    bs = run_phase(a.id + "-budget", "pilot", a.k, 5.0, a.validation_mode, a.deadline)
    log["budget_stop"] = bs
    log["verify"] = verify(a.id)
    (base / "drive_log.json").write_text(json.dumps(log, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k_: log[k_] for k_ in ("killed_after_records", "killed_marker", "budget_stop") if k_ in log}, indent=1, default=str))
    print(json.dumps({"mismatches": log["verify"]["mismatches"], "n": log["verify"]["n"], "incomplete": log["verify"]["incomplete_by_design"]}))
    return 0 if log["verify"]["mismatches"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
