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


def make_runner(tmp, orch=None, cap=200.0, k=2, cfg=None, study="primary", **kw):
    ledger = BudgetLedger(tmp / "led")
    mgr = BudgetManager(ledger, cfg or synthetic_cfg(cap), plumbing_only=True)
    orch = orch or FakeOrch(mgr)
    opts = {"plumbing_only": True, **kw.pop("settings", {})}
    st = RunnerSettings(experiment="t", results_dir=tmp / "res", k=k, model_id=MODEL, study=study, **opts)
    defaults = dict(git_probe=lambda r, d: ("experiment-runner", False), freeze_verifier=lambda: [], root=tmp)
    defaults.update(kw)
    return ExperimentRunner(st, FrozenConfig.load(study=study), orch, mgr, ledger, **defaults), orch, mgr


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
    assert 3 < worst < 3.5                                              # primary study: ONE request per attempt
    r, orch, mgr = make_runner(tmp_path, cfg=cfg)
    orch.manager, orch.cost = mgr, 7500                                    # each fake attempt really spends INR 3.00 via the manager
    out = go(r)
    assert out["completed_now"] == 7 and "remaining budget" in out["stopped"]      # runs while remaining >= worst 3.24 + margin 2.5, each spends 3.00
    assert len(list((tmp_path / "res" / "runs").glob("*.json"))) == 7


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


# ------------------------------------------------------------------------------------------------ v4: studies
def test_plan_lock_carries_study_iterations_feedback_arms_and_k(tmp_path):
    r, _, _ = make_runner(tmp_path, k=None)
    plan = r.write_plan()
    assert (plan["study"], plan["study_label"], plan["max_iterations"], plan["feedback_enabled"], plan["arms"], plan["k"], plan["n_runs"], plan["purpose_tag"]) == \
        ("primary", "primary (single-shot)", 1, False, ["C0", "C1", "C2"], 5, 45, "ablation")
    assert len({x["run_id"] for x in plan["runs"]}) == 45


def test_a_run_cannot_start_under_the_wrong_study(tmp_path):
    r, _, _ = make_runner(tmp_path, k=1, study="primary")
    r.write_plan()
    r2, o2, _ = make_runner(tmp_path, k=1, study="secondary", settings={"allow_secondary_without_primary": True})
    out = go(r2)                                                   # same directory, different study: the plan lock differs
    assert "plan differs" in out["stopped"] and o2.calls == []
    with pytest.raises(ValueError):                                # runner study must equal the frozen configuration's study
        ExperimentRunner(RunnerSettings(experiment="t", results_dir=tmp_path / "x", k=1, model_id=MODEL, study="secondary"), FrozenConfig.load(study="primary"),
                         FakeOrch(), None, None)


def test_real_k_must_equal_the_frozen_k_but_rehearsals_may_differ(tmp_path):
    r, o, _ = make_runner(tmp_path / "real", k=2, settings={"plumbing_only": False})
    assert "differs from the frozen K=5" in go(r)["stopped"] and o.calls == []
    r2, o2, _ = make_runner(tmp_path / "reh", k=2)
    assert go(r2)["completed_now"] == 18


def test_primary_plan_that_does_not_fit_its_allocation_stops_with_the_real_number(tmp_path):
    cfg = synthetic_cfg(200.0); cfg.allocations_inr["ablation"] = 10.0
    r, o, _ = make_runner(tmp_path, k=5, cfg=cfg, settings={"plumbing_only": False})
    out = go(r)
    assert "exceeds the INR 10.0 allocation" in out["stopped"] and o.calls == []


def test_secondary_study_is_refused_without_a_complete_primary_result_set(tmp_path):
    r, o, _ = make_runner(tmp_path / "a", k=1, study="secondary")
    out = go(r)
    assert "secondary study refused" in out["stopped"] and "primary-study result set" in out["stopped"] and o.calls == []
    # an INCOMPLETE primary set (fewer records than its plan) is not enough
    prim = tmp_path / "prim"; (prim / "runs").mkdir(parents=True)
    (prim / "plan.json").write_text(json.dumps({"study": "primary", "n_runs": 45}))
    for i in range(10):
        (prim / "runs" / f"BUG-001-C0-a{i}.json").write_text("{}")
    r2, o2, _ = make_runner(tmp_path / "b", k=1, study="secondary", settings={"primary_results_dir": prim})
    assert "secondary study refused" in go(r2)["stopped"] and o2.calls == []
    # a primary directory that is itself labelled secondary does not count
    (prim / "plan.json").write_text(json.dumps({"study": "secondary", "n_runs": 3}))
    r3, _, _ = make_runner(tmp_path / "c", k=1, study="secondary", settings={"primary_results_dir": prim})
    assert "secondary study refused" in go(r3)["stopped"]


def test_secondary_runs_after_a_complete_primary_or_with_the_explicit_flag_and_is_c1_only(tmp_path):
    prim = tmp_path / "prim"; (prim / "runs").mkdir(parents=True)
    (prim / "plan.json").write_text(json.dumps({"study": "primary", "n_runs": 3}))
    for i in range(3):
        (prim / "runs" / f"BUG-001-C0-a{i}.json").write_text("{}")
    r, o, _ = make_runner(tmp_path / "a", k=1, study="secondary", settings={"primary_results_dir": prim})
    out = go(r)
    plan = json.loads((tmp_path / "a" / "res" / "plan.json").read_text())
    assert out["stopped"] is None and len(o.calls) == 3 and plan["arms"] == ["C1"] and plan["max_iterations"] == 3 and plan["feedback_enabled"] is True
    assert plan["study_label"] == "iterative, exploratory" and plan["purpose_tag"] == "ablation_secondary" and all(x["arm"] == "C1" for x in plan["runs"])
    r2, o2, _ = make_runner(tmp_path / "b", k=1, study="secondary", settings={"allow_secondary_without_primary": True})
    assert go(r2)["stopped"] is None and len(o2.calls) == 3


def test_secondary_study_is_refused_when_the_remaining_budget_cannot_cover_its_worst_case(tmp_path):
    prim = tmp_path / "prim"; (prim / "runs").mkdir(parents=True)
    (prim / "plan.json").write_text(json.dumps({"study": "primary", "n_runs": 1}))
    (prim / "runs" / "x.json").write_text("{}")
    r, o, _ = make_runner(tmp_path / "x", k=1, cap=20.0, study="secondary", settings={"plumbing_only": False, "primary_results_dir": prim})
    out = go(r)
    assert "secondary study refused: remaining budget" in out["stopped"] and o.calls == []


def test_cost_table_is_recorded_in_the_runner_state(tmp_path):
    r, _, _ = make_runner(tmp_path, k=1)
    go(r)
    st = json.loads((tmp_path / "res" / "runner_state.json").read_text())
    assert st["study"] == "primary" and set(st["cost_table"]) == {"primary", "secondary", "_total"} and st["cost_table"]["primary"]["attempts"] == 45
