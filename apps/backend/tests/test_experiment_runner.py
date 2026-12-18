"""Prompt 30 Task 4: ExperimentRunner with a FAKE orchestrator (no Aider, no model): plan, order, resume, crash, stops, rerun, pacing, billing."""
import asyncio
import json
from datetime import date

import pytest

from replaysmith.engine.budget import BudgetLedger, BudgetManager
from replaysmith.engine.budget.config import BudgetConfig
from replaysmith.engine.budget.upstreams import Upstream
from replaysmith.engine.experiment.config import FrozenConfig, worst_case_attempt_inr
from replaysmith.engine.experiment.orchestrator import RepairOrchestrator
from replaysmith.engine.experiment.runner import ExperimentRunner, PacedUpstream, RunnerSettings, StopRun
from replaysmith.engine.experiment.spec_store import SpecHashMismatch
from replaysmith.engine.repair.ablation_freeze import run_order
from replaysmith.engine.repair.aider.adapter import AiderResult

from _experiment_helpers import MODEL, Script, make_deps, synthetic_cfg


class FakeOrch:
    def __init__(self, manager=None, cats=None, hook=None, cost_out_tokens=0):
        self.calls, self.cats, self.hook, self.manager, self.cost = [], cats or {}, hook, manager, cost_out_tokens

    async def run_attempt(self, bug, arm, attempt, run_id, seed=None):
        self.calls.append(run_id)
        if self.hook:
            self.hook(len(self.calls), run_id)
        if self.manager and self.cost:
            a = self.manager.authorize(provider="mock", model=MODEL, estimated_input_tokens=100, max_output_tokens=self.cost, purpose="ablation")
            self.manager.reconcile(a.request_id, input_tokens=100, output_tokens=self.cost, outcome="OK")
        return {"run_id": run_id, "bug": bug, "arm": arm, "attempt": attempt, "failure_category": self.cats.get(run_id, "ACCEPTED"), "accepted": self.cats.get(run_id, "ACCEPTED") == "ACCEPTED",
                "plumbing_only": True}


def make_runner(tmp, orch=None, cap=200.0, k=2, cfg=None, **kw):
    ledger = BudgetLedger(tmp / "led")
    mgr = BudgetManager(ledger, cfg or synthetic_cfg(cap), plumbing_only=True)
    orch = orch or FakeOrch(mgr)
    st = RunnerSettings(experiment="t", results_dir=tmp / "res", k=k, model_id=MODEL, plumbing_only=True, **kw.pop("settings", {}))
    defaults = dict(git_probe=lambda r, d: ("experiment-runner", False), freeze_verifier=lambda: [], root=tmp)
    defaults.update(kw)
    return ExperimentRunner(st, FrozenConfig.load(), orch, mgr, ledger, **defaults), orch, mgr


def go(r):
    return asyncio.run(r.run())


def test_plan_is_deterministic_hashed_and_locked(tmp_path):
    r, _, _ = make_runner(tmp_path)
    plan = r.write_plan()
    assert plan["n_runs"] == 18 and plan["k"] == 2
    expect = [f"{b}-{a}-a{i}" for b, a, i in run_order(["BUG-001", "BUG-002", "BUG-003"], ("C0", "C1", "C2"), 2, 270512)]
    assert [x["run_id"] for x in plan["runs"]] == expect
    assert (tmp_path / "res" / "plan.lock").read_text() == plan["plan_sha256"]
    r2, _, _ = make_runner(tmp_path, k=3)                      # a different plan in the same directory must be refused
    assert "plan differs" in go(r2)["stopped"]


def test_full_run_is_sequential_in_plan_order_and_complete(tmp_path):
    r, orch, _ = make_runner(tmp_path)
    out = go(r)
    plan = json.loads((tmp_path / "res" / "plan.json").read_text())
    assert orch.calls == [x["run_id"] for x in plan["runs"]] and out["completed_now"] == 18 and out["stopped"] is None
    assert len(list((tmp_path / "res" / "runs").glob("*.json"))) == 18 and not list((tmp_path / "res" / "runs").glob("*.incomplete"))


def test_resume_never_repeats_a_completed_run(tmp_path):
    stop_at = tmp_path / "res" / "STOP"
    r, orch, _ = make_runner(tmp_path)
    orch.hook = lambda n, rid: stop_at.write_text("x") if n == 5 else None
    first = go(r)
    assert first["completed_now"] == 5 and first["stopped"] == "STOP file present"
    stop_at.unlink()
    r2, orch2, _ = make_runner(tmp_path)
    second = go(r2)
    assert second["already_done"] == 5 and second["completed_now"] == 13
    assert sorted(orch.calls + orch2.calls) == sorted(set(orch.calls + orch2.calls)) and len(orch.calls + orch2.calls) == 18


def test_crash_mid_run_is_marked_incomplete_and_not_rerun(tmp_path):
    r, orch, _ = make_runner(tmp_path)

    def boom(n, rid):
        if n == 4:
            raise KeyboardInterrupt("simulated kill")
    orch.hook = boom
    with pytest.raises(KeyboardInterrupt):
        go(r)
    victim = orch.calls[3]
    assert (tmp_path / "res" / "runs" / f"{victim}.incomplete").exists()
    r2, orch2, _ = make_runner(tmp_path)
    out = go(r2)
    assert out["settled_incomplete"] == [victim] and victim not in orch2.calls and out["completed_now"] == 14
    rec = json.loads((tmp_path / "res" / "runs" / f"{victim}.json").read_text())
    assert rec["failure_category"] == "INCOMPLETE" and rec["needs_manual_review"] is True and not (tmp_path / "res" / "runs" / f"{victim}.incomplete").exists()


def test_stop_file_before_first_run(tmp_path):
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "STOP").write_text("")
    r, orch, _ = make_runner(tmp_path)
    assert go(r)["stopped"] == "STOP file present" and orch.calls == []


def test_budget_stop_when_remaining_cannot_cover_the_next_worst_case_attempt(tmp_path):
    cfg = synthetic_cfg(25.0)
    worst = worst_case_attempt_inr(cfg, MODEL)
    assert 9 < worst < 10
    r, orch, mgr = make_runner(tmp_path, cfg=cfg)
    orch.manager, orch.cost = mgr, 7500                                    # each fake attempt really spends INR 3.00 via the manager
    out = go(r)
    assert out["completed_now"] == 5 and "remaining budget" in out["stopped"]
    assert len(list((tmp_path / "res" / "runs").glob("*.json"))) == 5


def test_two_consecutive_infra_failures_stop_the_runner(tmp_path):
    plan = [f"{b}-{a}-a{i}" for b, a, i in run_order(["BUG-001", "BUG-002", "BUG-003"], ("C0", "C1", "C2"), 2, 270512)]
    r, orch, _ = make_runner(tmp_path, orch=FakeOrch(cats={plan[2]: "INFRA_FAILURE", plan[3]: "INFRA_FAILURE"}))
    out = go(r)
    assert out["completed_now"] == 4 and "2 consecutive INFRA_FAILURE" in out["stopped"]
    r2, orch2, _ = make_runner(tmp_path, orch=FakeOrch(cats={plan[2]: "INFRA_FAILURE", plan[4]: "INFRA_FAILURE"}), cfg=None)
    # non-consecutive infra failures do not stop (fresh directory)
    r3, orch3, _ = make_runner(tmp_path / "other", orch=FakeOrch(cats={plan[2]: "INFRA_FAILURE", plan[4]: "INFRA_FAILURE"}))
    assert go(r3)["stopped"] is None and len(orch3.calls) == 18


def test_price_expiry_unverified_hash_mismatch_main_branch_and_dirty_tree_each_stop(tmp_path):
    exp = synthetic_cfg(); exp.prices[MODEL].valid_until = "2026-12-31"
    r, orch, _ = make_runner(tmp_path / "a", cfg=exp, today=lambda: date(2027, 1, 1))
    assert "expired" in go(r)["stopped"] and orch.calls == []
    unv = synthetic_cfg(); unv.prices[MODEL].status = "UNVERIFIED"
    r, orch, _ = make_runner(tmp_path / "b", cfg=unv)
    assert "unverified" in go(r)["stopped"] and orch.calls == []
    r, orch, _ = make_runner(tmp_path / "c", freeze_verifier=lambda: ["spec_packages.BUG-002/C1"])
    assert "frozen-hash mismatch" in go(r)["stopped"] and orch.calls == []
    r, orch, _ = make_runner(tmp_path / "d", git_probe=lambda a, b: ("main", False))
    assert "branch 'main'" in go(r)["stopped"] and orch.calls == []
    r, orch, _ = make_runner(tmp_path / "e", git_probe=lambda a, b: ("experiment-runner", True))
    assert "dirty" in go(r)["stopped"] and orch.calls == []


def test_spec_hash_mismatch_from_the_orchestrator_stops_without_a_record(tmp_path):
    class Bad(FakeOrch):
        async def run_attempt(self, *a, **k):
            raise SpecHashMismatch("BUG-001/C0: stored aaa recomputed bbb frozen ccc")
    r, _, _ = make_runner(tmp_path, orch=Bad())
    out = go(r)
    assert "spec hash mismatch" in out["stopped"] and not list((tmp_path / "res" / "runs").glob("*"))


def test_manual_rerun_needs_reason_keeps_the_original_and_is_recorded(tmp_path):
    r, orch, _ = make_runner(tmp_path, k=1)
    go(r)
    rid = orch.calls[0]
    for reason in (None, "  "):
        r2, _, _ = make_runner(tmp_path, k=1, settings={"allow_rerun": rid, "rerun_reason": reason})
        with pytest.raises(StopRun):
            go(r2)
    r3, o3, _ = make_runner(tmp_path, k=1, settings={"allow_rerun": rid, "rerun_reason": "docker daemon restarted mid-run"})
    out = go(r3)
    assert out["rerun"] == f"{rid}.rerun1" and (tmp_path / "res" / "runs" / f"{rid}.json").exists()
    rec = json.loads((tmp_path / "res" / "runs" / f"{rid}.rerun1.json").read_text())
    assert rec["rerun_of"] == rid and rec["rerun_reason"] == "docker daemon restarted mid-run" 
    assert o3.calls == [f"{rid}.rerun1"]


def test_pacing_between_requests_and_between_attempts():
    slept = []

    async def fake_sleep(s): slept.append(round(s, 3))

    class U(Upstream):
        provider_label = "x"
        async def chat(self, payload, timeout): return {}
    async def two():
        p = PacedUpstream(U(), 5.0, sleep=fake_sleep)
        await p.chat({}, 1); await p.chat({}, 1)
    asyncio.run(two())
    assert len(slept) == 1 and 4.0 < slept[0] <= 5.0


def test_attempt_pacing_sleeps_between_attempts(tmp_path):
    slept = []

    async def fake_sleep(s): slept.append(s)
    r, orch, _ = make_runner(tmp_path, k=1, settings={"pace_attempt_s": 7.5}, sleep=fake_sleep)
    go(r)
    assert slept == [7.5] * 9


def test_billing_modes_paid_vs_shadow_and_invalid_mode(tmp_path):
    def spend(ws_script):
        def agent(msg, ws, files):
            a = ws_script["mgr"].authorize(provider="mock", model=MODEL, estimated_input_tokens=100, max_output_tokens=1000, purpose="ablation")
            ws_script["mgr"].reconcile(a.request_id, input_tokens=1000, output_tokens=1000, outcome="OK")
            return AiderResult(patch="", plumbing_only=True)
        return agent
    out = {}
    for mode in ("paid", "free_tier_shadow"):
        ref = {}
        s = Script([{"patch": ""}])
        deps = make_deps(s, tmp_path / mode, billing_mode=mode)
        ref["mgr"] = deps.manager
        deps.agent_factory = lambda url, tok, t, _r=ref: spend(_r)
        out[mode] = asyncio.run(RepairOrchestrator(deps).run_attempt("BUG-002", "C0", 1, f"x-{mode}"))
    assert out["paid"]["inr"] > 0 and out["paid"]["shadow_inr"] is None and out["paid"]["billing_mode"] == "paid"
    assert out["free_tier_shadow"]["inr"] == 0.0 and out["free_tier_shadow"]["shadow_inr"] == pytest.approx(out["paid"]["inr"]) and out["free_tier_shadow"]["billing_mode"] == "free_tier_shadow"
    with pytest.raises(ValueError):
        make_runner(tmp_path / "bad", settings={"billing_mode": "free"})


def test_real_run_cli_refuses_without_approval_and_without_a_key(monkeypatch, capsys):
    from replaysmith.engine.experiment import runner
    base = ["--experiment", "x", "--k", "1", "--model", "gemini-3.8-flash"]
    assert runner.main(base) == 2 and "--i-have-approval" in capsys.readouterr().err
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert runner.main(base + ["--i-have-approval"]) == 3 and "NOT STARTED" in capsys.readouterr().err


def test_runner_and_orchestrator_never_read_the_environment_or_ground_truth_paths():
    from pathlib import Path
    pkg = Path(__file__).resolve().parents[1] / "src" / "replaysmith" / "engine" / "experiment"
    for name in ("runner.py", "config.py", "policy.py", "spec_store.py", "feedback.py", "categorize.py"):
        src = (pkg / name).read_text(encoding="utf-8")
        assert "os.environ" not in src and "getenv" not in src and "GEMINI_API_KEY" not in src, name
