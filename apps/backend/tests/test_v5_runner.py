"""v5 runner, freeze tooling, selection, E8 plan model and reporter separation. A FAKE orchestrator and fake ledger: no model, no network, no Docker, no ports."""
import asyncio
import json
import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from replaysmith.engine.experiment import freeze_v5 as FZ
from replaysmith.engine.experiment import plan_v5 as PL
from replaysmith.engine.experiment import policy_v5 as P
from replaysmith.engine.experiment.reporter import MixedRecords
from replaysmith.engine.experiment.runner import StopRun
from replaysmith.engine.experiment.runner_v5 import V5Runner, V5Settings, select_from_pilot, write_report
from replaysmith.engine.validation.ground_truth import repo_root_from

ROOT = repo_root_from()
TODAY = date(2026, 12, 21)
BUGS = ["HB-001", "HB-002", "HB-003", "HB-004"]


@pytest.fixture(scope="module")
def freezes(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setattr("replaysmith.engine.repair.ablation_freeze.aider_version", lambda p: "0.86.2")      # no subprocess in unit tests
    d = tmp_path_factory.mktemp("v5freeze")
    pilot = FZ.compute_freeze_v5("pilot", ROOT, version="test-v5a", model_id="gemini-3.8-flash")
    (d / "pilot.json").write_text(json.dumps(pilot), encoding="utf-8")
    sel = {"study_runs": True, "selected": ["HB-002", "HB-003", "HB-004"], "rows": []}
    (d / "sel.json").write_text(json.dumps(sel), encoding="utf-8")
    main = FZ.compute_freeze_v5("main", ROOT, version="test-v5b", model_id="gemini-3.8-flash", k_main=5, selection_path=d / "sel.json", pilot_freeze_path=d / "pilot.json")
    (d / "main.json").write_text(json.dumps(main), encoding="utf-8")
    yield {"dir": d, "pilot": pilot, "main": main}
    mp.undo()


class FakeLedger:
    def __init__(self, spent=0.0, reserved=0.0):
        self.spent, self.reserved = spent, reserved

    def state(self):
        return SimpleNamespace(spent_inr=self.spent, reserved_inr=self.reserved)


class FakeOrch:
    """run_attempt returns a scripted record; a value that is an Exception instance is raised instead."""

    def __init__(self, script=None, cost=1.0, arm_cost=None):
        self.script, self.cost, self.arm_cost, self.calls = script or {}, cost, arm_cost or {}, []

    async def run_attempt(self, bug, arm, attempt, run_id, seed=None):
        self.calls.append(run_id)
        beh = self.script.get(run_id, "ACCEPTED")
        if isinstance(beh, Exception):
            raise beh
        cost = self.arm_cost.get(arm, self.cost)
        return {"run_id": run_id, "bug": bug, "arm": arm, "attempt": attempt, "seed": seed, "study": "x", "failure_category": beh, "accepted": beh == "ACCEPTED", "iterations_used": 1,
                "input_tokens": 9000, "output_tokens": 500, "thinking_tokens": 0, "ledger_inr": cost, "inr": cost, "plumbing_only": False, "billing_mode": "paid",
                "model_id": "gemini-3.8-flash", "evidence_contains_defect": False}


def make_runner(freezes, tmp_path, phase="pilot", orch=None, ledger=None, today=TODAY, git=("v5-runner", False), verifier=None, key=True, settings_kw=None, usage=None, pilot_dir=None):
    fz = FZ.FrozenConfigV5.load_v5(freezes["dir"] / ("pilot.json" if phase == "pilot" else "main.json"), "v5_pilot" if phase == "pilot" else "v5_main")
    manager = SimpleNamespace(config=P.v5_budget_config())
    kw = dict(experiment="t", phase=phase, results_dir=tmp_path / "res", model_id="gemini-3.8-flash", pace_attempt_s=0.0, pilot_results_dir=pilot_dir)
    kw.update(settings_kw or {})

    async def nosleep(_):
        return None
    r = V5Runner(V5Settings(**kw), fz, orch or FakeOrch(), manager, ledger or FakeLedger(37.4), root=ROOT, git_probe=lambda root, d: git, today=lambda: today,
                 freeze_verifier=verifier or (lambda: []), sleep=nosleep, key_present=lambda: key, usage_records=lambda: usage or [])
    return r


def write_pilot_records(d: Path, bugs=("HB-002", "HB-003", "HB-004"), cost=0.9):
    (d / "runs").mkdir(parents=True, exist_ok=True)
    for b in bugs:
        for a in range(1, 5):
            (d / "runs" / f"{b}-C0-a{a}.json").write_text(json.dumps({"run_id": f"{b}-C0-a{a}", "bug": b, "arm": "C0", "failure_category": "WRONG_LOGIC", "accepted": False, "ledger_inr": cost,
                                                                     "plumbing_only": False, "study": "v5_pilot"}), encoding="utf-8")


# ---------------------------------------------------------------------------------------------------- policy hash and plan-lock fields
def test_policy_v5_hash_changes_when_the_policy_changes_and_the_frozen_view_notices(freezes, monkeypatch):
    fz = FZ.FrozenConfigV5.load_v5(freezes["dir"] / "pilot.json", "v5_pilot")
    assert fz.policy_matches_code()
    before = P.policy_v5_sha256()
    monkeypatch.setitem(P.POLICY_V5, "rerun", "automatic")
    assert P.policy_v5_sha256() != before and not fz.policy_matches_code()


def test_plan_lock_carries_study_iterations_feedback_arms_and_k_and_a_wrong_study_cannot_start(freezes, tmp_path):
    r = make_runner(freezes, tmp_path, "pilot")
    plan = r.build_plan()
    assert (plan["phase"], plan["study"], plan["max_iterations"], plan["feedback_enabled"], plan["k"], plan["arms"], plan["n_runs"]) == ("pilot", "v5_pilot", 1, False, 4, ["C0"], 16)
    m = make_runner(freezes, tmp_path / "m", "main").build_plan()
    assert (m["study"], m["k"], m["arms"], m["n_runs"], m["bugs"]) == ("v5_main", 5, ["C0", "C0R", "C1"], 45, ["HB-002", "HB-003", "HB-004"])
    with pytest.raises(ValueError):            # a main-study freeze cannot be run as the pilot
        fz = FZ.FrozenConfigV5.load_v5(freezes["dir"] / "main.json", "v5_main")
        V5Runner(V5Settings(experiment="t", phase="pilot", results_dir=tmp_path / "x", model_id="m"), fz, FakeOrch(), SimpleNamespace(config=P.v5_budget_config()), FakeLedger(), root=ROOT)


def test_plan_lock_mismatch_with_the_freeze_is_a_hard_stop(freezes, tmp_path):
    r = make_runner(freezes, tmp_path)
    r.f.freeze["plan_lock_sha256"] = "0" * 64
    with pytest.raises(StopRun):
        r.build_plan()


def test_changing_the_plan_after_it_was_locked_is_refused(freezes, tmp_path):
    r = make_runner(freezes, tmp_path)
    asyncio.run(r.run())
    r2 = make_runner(freezes, tmp_path, settings_kw={"model_id": "another-model"})          # same directory, different model => different plan hash
    out = asyncio.run(r2.run())
    assert "plan.lock" in out["stopped"] or "price" in out["stopped"]


# ---------------------------------------------------------------------------------------------------------------- freeze tooling
def test_freeze_hashes_the_specs_exactly_as_the_orchestrator_verifies_them(freezes):
    for b in BUGS:
        specs = json.loads((ROOT / f"storage/research/v5/pipeline/{b}_specs.json").read_text(encoding="utf-8"))["specs"]
        assert freezes["pilot"]["spec_packages"][f"{b}/C0"] == specs["C0"]["hash"]
    assert set(freezes["main"]["spec_packages"]) == {f"{b}/{a}" for b in ("HB-002", "HB-003", "HB-004") for a in ("C0", "C0R", "C1")}
    assert freezes["main"]["pilot_freeze_sha256"] and freezes["main"]["selection_record_sha256"] and freezes["main"]["k"] == 5
    for key in ("code_sha256", "aider", "price_entry", "fx_entry", "plan_lock_sha256", "analysis_rules_sha256", "model", "run_order", "validation_engine"):
        assert freezes["pilot"][key]


def test_verify_freeze_reports_nothing_when_unchanged_and_names_the_key_when_something_changed(freezes):
    assert FZ.verify_freeze_v5a(freezes["pilot"], ROOT) == []
    tampered = json.loads(json.dumps(freezes["pilot"]))
    tampered["code_sha256"]["experiment/policy_v5.py"] = "0" * 64
    tampered["price_entry"]["input_usd_per_mtok"] = 9.99
    assert FZ.verify_freeze_v5a(tampered, ROOT) == ["code_sha256.experiment/policy_v5.py", "price_entry.input_usd_per_mtok"]
    assert FZ.verify_freeze_v5b(freezes["main"], ROOT, freezes["dir"] / "sel.json", freezes["dir"] / "pilot.json") == []
    assert FZ.verify_freeze_v5a(freezes["main"], ROOT) == ["phase"] and FZ.verify_freeze_v5b(freezes["pilot"], ROOT) == ["phase"]


def test_importing_or_computing_a_freeze_writes_no_freeze_file():
    # The owner has since written the real v5a freeze; what must hold is that computing a freeze writes nothing and no v5b exists yet.
    before = sorted(p.name for p in (ROOT / "docs" / "research").glob("ablation_freeze_*_v5*.json"))
    from replaysmith.engine.repair.ablation_freeze_v5 import compute_freeze_v5a
    compute_freeze_v5a(ROOT)
    after = sorted(p.name for p in (ROOT / "docs" / "research").glob("ablation_freeze_*_v5*.json"))
    assert before == after and not [n for n in after if n.endswith("_v5b.json")]


def test_the_main_freeze_refuses_when_fewer_than_two_bugs_are_eligible(tmp_path):
    sel = tmp_path / "sel.json"
    sel.write_text(json.dumps({"study_runs": False, "selected": [], "note": "no discriminating bug found"}), encoding="utf-8")
    with pytest.raises(ValueError, match="no discriminating bug"):
        FZ.compute_freeze_v5("main", ROOT, k_main=5, selection_path=sel)


# ------------------------------------------------------------------------------------------------------------------ selection rule
def test_selection_record_ceiling_ineligible_ordering_and_fewer_than_two(tmp_path):
    ref = tmp_path / "ref.json"
    ref.write_text(json.dumps({b: {"engine_docker": {"reference_fix": {"accepted": True}}} for b in BUGS}), encoding="utf-8")
    pil = tmp_path / "pilot"
    (pil / "runs").mkdir(parents=True)
    plan = {"HB-001": [True] * 4, "HB-002": [True, False, False, False], "HB-003": [True, True, False, None], "HB-004": [False] * 4}      # None = infra failure
    for b, outs in plan.items():
        for i, o in enumerate(outs, 1):
            cat = "INFRA_FAILURE" if o is None else ("ACCEPTED" if o else "WRONG_LOGIC")
            (pil / "runs" / f"{b}-C0-a{i}.json").write_text(json.dumps({"run_id": f"{b}-C0-a{i}", "bug": b, "arm": "C0", "failure_category": cat, "accepted": bool(o), "plumbing_only": False}), encoding="utf-8")
    sel = select_from_pilot(pil, ref, tmp_path / "sel.json")
    assert sel["selected"] == ["HB-004", "HB-002", "HB-003"] and sel["study_runs"]
    assert {r["bug"]: r["eligible"] for r in sel["rows"]}["HB-001"] is False
    assert json.loads((tmp_path / "sel.json").read_text(encoding="utf-8"))["selected"] == sel["selected"]
    for i in range(1, 5):                                           # make every bug but one sit at the ceiling: fewer than two eligible
        for b in ("HB-002", "HB-003", "HB-004"):
            p = pil / "runs" / f"{b}-C0-a{i}.json"
            d = json.loads(p.read_text(encoding="utf-8")); d.update(failure_category="ACCEPTED", accepted=True); p.write_text(json.dumps(d), encoding="utf-8")
    p = pil / "runs" / "HB-004-C0-a1.json"; d = json.loads(p.read_text(encoding="utf-8")); d.update(failure_category="WRONG_LOGIC", accepted=False); p.write_text(json.dumps(d), encoding="utf-8")
    sel2 = select_from_pilot(pil, ref, tmp_path / "sel2.json")
    assert sel2["selected"] == [] and sel2["study_runs"] is False and "NOT run" in sel2["note"]


def test_a_mock_pilot_cannot_drive_a_real_selection(tmp_path):
    pil = tmp_path / "pilot"
    (pil / "runs").mkdir(parents=True)
    (pil / "runs" / "HB-001-C0-a1.json").write_text(json.dumps({"run_id": "x", "bug": "HB-001", "arm": "C0", "failure_category": "ACCEPTED", "accepted": True, "plumbing_only": True}), encoding="utf-8")
    with pytest.raises(ValueError):
        select_from_pilot(pil, ROOT / "storage/research/v5/bug_validation_docker.json", tmp_path / "s.json")


# -------------------------------------------------------------------------------------------------------------------- E8 plan model
def test_e8_adds_the_measured_input_delta_per_arm_and_applies_the_multiplier():
    meas = PL.load_measured_inputs(ROOT / PL.MEASUREMENT_REL)
    pr, fx = (0.75, 3.75), 93.0431
    m = PL.e8_main_plan(1.0, meas, ["HB-002", "HB-003", "HB-004"], 5, 100.0, pr, fx, calibration=1.0)
    a = m["per_arm"]
    assert a["C0"]["input_delta_tokens"] == 0 and a["C0R"]["input_delta_tokens"] > 0 and a["C1"]["input_delta_tokens"] > a["C0R"]["input_delta_tokens"]
    assert m["attempts"] == 45 and abs(m["plan_cost_inr"] - sum(x["mean_attempt_inr"] * 1.5 * 15 for x in a.values())) < 1e-3
    assert PL.e8_main_plan(1.0, meas, ["HB-002"], 5, 5.0, pr, fx)["fits"] is False


def test_mid_main_checkpoint_stops_only_above_one_point_two_five_times_the_projection():
    assert PL.mid_main_checkpoint(10.0, 12.5)["stop"] is False and PL.mid_main_checkpoint(10.0, 12.51)["stop"] is True


def test_thinking_gap_reports_a_corrected_column_requirement():
    assert PL.thinking_gap([{"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}])["needs_corrected_cost_column"] is False
    g = PL.thinking_gap([{"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 40}])
    assert g["needs_corrected_cost_column"] is True and g["max_gap"] == 25


# ---------------------------------------------------------------------------------------------------------------------- runner behaviour
def test_pilot_pauses_after_three_attempts_writes_the_checkpoint_and_continues_only_after_approval(freezes, tmp_path):
    usage = [{"experiment_id": "t", "bug_id": "HB-004", "arm": "C0", "ts_epoch": 9e9, "request_id": "r", "prompt_tokens": 9000, "completion_tokens": 500, "total_tokens": 9800}]
    r = make_runner(freezes, tmp_path, usage=usage)
    out = asyncio.run(r.run())
    assert out["completed_now"] == 3 and "CHECKPOINT 3" in out["stopped"]
    cp = json.loads((tmp_path / "res" / "checkpoint_3.json").read_text(encoding="utf-8"))
    assert len(cp["attempts"]) == 3 and cp["mean_inr"] == 1.0 and "thinking_gap" in cp and cp["label"] == P.COST_LABEL
    again = asyncio.run(make_runner(freezes, tmp_path).run())                           # no approval yet: still paused, nothing new runs
    assert again["completed_now"] == 0 and "CHECKPOINT 3" in again["stopped"]
    (tmp_path / "res" / "checkpoint_3.approved").write_text("ok", encoding="utf-8")
    done = asyncio.run(make_runner(freezes, tmp_path).run())
    assert done["completed_now"] == 13 and done["stopped"] is None
    assert len(list((tmp_path / "res" / "runs").glob("*.json"))) == 16


def test_kill_mid_attempt_becomes_incomplete_and_is_not_rerun_and_resume_skips_finished_runs(freezes, tmp_path):
    r = make_runner(freezes, tmp_path, settings_kw={"checkpoint_pilot_after": 99})
    plan = r.write_plan()
    runs = tmp_path / "res" / "runs"
    first, second = plan["runs"][0], plan["runs"][1]
    (runs / f"{first['run_id']}.json").write_text(json.dumps({"run_id": first["run_id"], "bug": first["bug"], "arm": "C0", "failure_category": "ACCEPTED", "accepted": True, "ledger_inr": 1.0}), encoding="utf-8")
    (runs / f"{second['run_id']}.incomplete").write_text(json.dumps({"started_at": "2026-12-21T10:00:00"}), encoding="utf-8")     # the runner was killed here
    orch = FakeOrch()
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, settings_kw={"checkpoint_pilot_after": 99}).run())
    assert out["settled_incomplete"] == [second["run_id"]]
    assert first["run_id"] not in orch.calls and second["run_id"] not in orch.calls and len(orch.calls) == 14
    rec = json.loads((runs / f"{second['run_id']}.json").read_text(encoding="utf-8"))
    assert rec["failure_category"] == "INCOMPLETE" and rec["needs_manual_review"] is True


def test_stop_file_is_honoured_before_the_next_attempt(freezes, tmp_path):
    (tmp_path / "res").mkdir(parents=True)
    (tmp_path / "res" / "STOP").write_text("x", encoding="utf-8")
    orch = FakeOrch()
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch).run())
    assert out["stopped"] == "STOP file present" and orch.calls == []


@pytest.mark.parametrize("kw,needle", [
    ({"git": ("main", False)}, "refusing to run on branch"),
    ({"git": ("v5-runner", True)}, "dirty"),
    ({"verifier": lambda: ["code_sha256.experiment/policy_v5.py"]}, "frozen-hash mismatch"),
    ({"today": date(2027, 1, 1)}, "expired"),
    ({"key": False}, "GEMINI_API_KEY is not present"),
])
def test_every_stop_condition_prevents_any_attempt(freezes, tmp_path, kw, needle):
    orch = FakeOrch()
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, **kw).run())
    assert needle in out["stopped"] and orch.calls == []


def test_per_attempt_budget_stop_fires_when_the_next_worst_case_plus_margin_no_longer_fits(freezes, tmp_path):
    ledger = FakeLedger(spent=37.4)

    class Spender(FakeOrch):
        async def run_attempt(self, *a, **k):
            ledger.spent += 190.0                                       # a (hypothetical) runaway cost: the next attempt's worst case + margin no longer fits
            return await super().run_attempt(*a, **k)
    orch = Spender()
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, ledger=ledger, settings_kw={"checkpoint_pilot_after": 99}).run())
    assert out["completed_now"] == 1 and "remaining budget" in out["stopped"] and "worst-case next attempt" in out["stopped"]


def test_two_consecutive_infrastructure_failures_stop_the_run(freezes, tmp_path):
    r0 = make_runner(freezes, tmp_path, settings_kw={"checkpoint_pilot_after": 99})
    ids = [x["run_id"] for x in r0.build_plan()["runs"]]
    orch = FakeOrch({ids[0]: "INFRA_FAILURE", ids[1]: "INFRA_FAILURE"})
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, settings_kw={"checkpoint_pilot_after": 99}).run())
    assert out["completed_now"] == 2 and "2 consecutive INFRA_FAILURE" in out["stopped"]
    rec = json.loads((tmp_path / "res" / "runs" / f"{ids[0]}.json").read_text(encoding="utf-8"))
    assert rec["failure_category"] == "INFRA_FAILURE"


def test_an_unexpected_orchestrator_exception_is_recorded_as_infrastructure_and_never_rerun(freezes, tmp_path):
    ids = [x["run_id"] for x in make_runner(freezes, tmp_path).build_plan()["runs"]]
    orch = FakeOrch({ids[0]: RuntimeError("boom")})
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, settings_kw={"checkpoint_pilot_after": 99}).run())
    rec = json.loads((tmp_path / "res" / "runs" / f"{ids[0]}.json").read_text(encoding="utf-8"))
    assert rec["failure_category"] == "INFRA_FAILURE" and rec["needs_manual_review"] and "RuntimeError" in rec["infra_reason"] and out["completed_now"] == 15 + 1


def test_plan_cost_that_does_not_fit_the_usable_budget_stops_before_any_attempt(freezes, tmp_path):
    orch = FakeOrch()
    out = asyncio.run(make_runner(freezes, tmp_path, orch=orch, ledger=FakeLedger(spent=205.0)).run())
    assert "does not fit" in out["stopped"] or "remaining budget" in out["stopped"]
    assert orch.calls == []


def test_main_phase_needs_the_pilot_measured_cost_and_stops_on_a_cost_spike_at_attempt_nine(freezes, tmp_path):
    pil = tmp_path / "pilot"
    write_pilot_records(pil, cost=0.9)
    spike = FakeOrch(cost=0.9, arm_cost={"C0": 5.0, "C0R": 5.0, "C1": 5.0})
    r = make_runner(freezes, tmp_path, "main", orch=spike, pilot_dir=pil)
    out = asyncio.run(r.run())
    assert out["completed_now"] == 9 and "CHECKPOINT 9" in out["stopped"]
    cp = json.loads((tmp_path / "res" / "checkpoint_9.json").read_text(encoding="utf-8"))
    assert cp["stop"] is True and cp["actual_inr"] > 1.25 * cp["projected_inr"]
    (tmp_path / "res" / "checkpoint_9.approved").write_text("ok", encoding="utf-8")
    out2 = asyncio.run(make_runner(freezes, tmp_path, "main", orch=FakeOrch(cost=0.9), pilot_dir=pil).run())
    assert out2["completed_now"] == 36 and out2["stopped"] is None


def test_main_phase_continues_past_attempt_nine_when_cost_is_on_projection_and_refuses_without_a_pilot_measurement(freezes, tmp_path):
    pil = tmp_path / "pilot"
    write_pilot_records(pil, cost=0.9)
    out = asyncio.run(make_runner(freezes, tmp_path / "ok", "main", orch=FakeOrch(cost=0.9), pilot_dir=pil).run())
    assert out["completed_now"] == 45 and out["stopped"] is None
    assert (tmp_path / "ok" / "res" / "checkpoint_9.json").exists()
    out2 = asyncio.run(make_runner(freezes, tmp_path / "np", "main").run())
    assert "pilot-measured" in out2["stopped"]


def test_usage_rows_are_attributed_by_experiment_bug_and_arm_and_carry_counts_only(freezes, tmp_path):
    usage = [{"experiment_id": "t", "bug_id": "HB-004", "arm": "C0", "ts_epoch": 9e9, "request_id": "keep", "prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3, "usage_raw": {"a": 1}, "prompt_sha256": "h"},
             {"experiment_id": "other", "bug_id": "HB-004", "arm": "C0", "ts_epoch": 9e9, "request_id": "drop1"},
             {"experiment_id": "t", "bug_id": "HB-001", "arm": "C0", "ts_epoch": 9e9, "request_id": "drop2"}]
    asyncio.run(make_runner(freezes, tmp_path, usage=usage, settings_kw={"checkpoint_pilot_after": 99}).run())
    rec = json.loads(next((tmp_path / "res" / "runs").glob("HB-004-C0-a1.json")).read_text(encoding="utf-8"))
    assert [u["request_id"] for u in rec["usage_log_rows"]] == ["keep"] and "usage_raw" not in rec["usage_log_rows"][0] and "prompt_sha256" not in rec["usage_log_rows"][0]


def test_a_leak_found_by_the_real_workspace_scan_aborts_the_attempt_before_any_request_and_stops_the_run(freezes, tmp_path, monkeypatch):
    """Real orchestrator + real v5 builder: a copy of the reference fix planted in the workspace must abort BEFORE a proxy or upstream exists."""
    from replaysmith.engine.experiment.orchestrator import OrchestratorDeps, RepairOrchestrator
    from replaysmith.engine.validation import v5_workspace as W
    from replaysmith.engine.validation.v5_leakscan import assert_v5_workspace_clean
    from replaysmith.engine.validation.v5_registry import ground_truth_v5_dir
    if not (ground_truth_v5_dir(ROOT) / "HB-004" / "fix.patch").exists():
        pytest.skip("evaluator-only ground truth not present")
    real = W.build_v5_workspace

    def planted(dest, repo_root=None, bug_patch=None, bug_id=None, **kw):
        ws = real(dest, repo_root, bug_patch=bug_patch, bug_id=bug_id, scan=False)
        (ws / "NOTES.txt").write_text((ground_truth_v5_dir(ROOT) / bug_id / "fix.patch").read_text(encoding="utf-8"), encoding="utf-8")
        assert_v5_workspace_clean(ws, ROOT, bug_id=bug_id)
        return ws
    monkeypatch.setattr(W, "build_v5_workspace", planted)

    class Boom:
        def __getattr__(self, n):
            raise AssertionError("the upstream must never be touched when the leak scan aborts")
    fz = FZ.FrozenConfigV5.load_v5(freezes["dir"] / "pilot.json", "v5_pilot")
    spec_dir = FZ.write_spec_store(ROOT, tmp_path / "specs", fz.bugs, fz.arms)
    mgr = SimpleNamespace(config=P.v5_budget_config())
    orch = RepairOrchestrator(OrchestratorDeps(frozen=fz, root=ROOT, spec_dir=spec_dir, manager=mgr, ledger=FakeLedger(), upstream=Boom(), model_id="gemini-3.8-flash", plumbing_only=True,
                                               experiment_id="t", patch_store=tmp_path / "patches"))
    runner = V5Runner(V5Settings(experiment="t", phase="pilot", results_dir=tmp_path / "res", model_id="gemini-3.8-flash", pace_attempt_s=0.0, plumbing_only=True), fz, orch, mgr, FakeLedger(37.4),
                      root=ROOT, git_probe=lambda r, d: ("v5-runner", False), today=lambda: TODAY, key_present=lambda: True)
    out = asyncio.run(runner.run())
    assert "leak scan abort" in out["stopped"] and len(list((tmp_path / "res" / "runs").glob("*.json"))) == 1
    rec = json.loads(next((tmp_path / "res" / "runs").glob("*.json")).read_text(encoding="utf-8"))
    assert rec["failure_category"] == "LEAK_ABORT" and rec["leak_scan"] == "ABORTED" and rec["needs_manual_review"] and rec["ledger_inr"] == 0.0


# --------------------------------------------------------------------------------------------------------------------------- reporter
def _real_rec(study, bug, arm, i, acc, cat=None, flag=False):
    return {"run_id": f"{bug}-{arm}-a{i}", "bug": bug, "arm": arm, "attempt": i, "study": study, "failure_category": cat or ("ACCEPTED" if acc else "WRONG_LOGIC"), "accepted": acc,
            "plumbing_only": False, "evidence_contains_defect": flag, "iterations_used": 1, "inr": 1.0, "input_tokens": 9000, "output_tokens": 500, "wall_seconds": 60.0, "billing_mode": "paid"}


def _write(d: Path, recs):
    (d / "runs").mkdir(parents=True, exist_ok=True)
    for r in recs:
        (d / "runs" / f"{r['run_id']}.json").write_text(json.dumps(r), encoding="utf-8")


def test_report_keeps_pilot_and_main_in_separate_tables_with_denominators_and_contrasts(tmp_path):
    pil, main = tmp_path / "p", tmp_path / "m"
    _write(pil, [_real_rec("v5_pilot", "HB-002", "C0", i, i == 1) for i in range(1, 5)])
    recs = [_real_rec("v5_main", b, a, i, acc) for b in ("HB-002", "HB-003") for a, acc_n in (("C0", 1), ("C0R", 2), ("C1", 4)) for i, acc in [(j, j <= acc_n) for j in range(1, 5)]]
    recs.append(_real_rec("v5_main", "HB-002", "C0", 9, False, cat="INFRA_FAILURE"))
    _write(main, recs)
    rep = write_report(pil, main, tmp_path / "out")
    assert set(rep["pilot"]) == {"HB-002"} and rep["pilot"]["HB-002"]["n_completed"] == 4
    c0 = rep["main"]["per_arm"]["C0"]
    assert c0["n_attempted"] == 9 and c0["n_completed"] == 8 and c0["n_accepted"] == 2                           # the infra failure is outside the denominator
    assert set(rep["main"]["risk_differences_pooled"]) == {"C1-C0", "C1-C0R", "C0R-C0"}
    assert rep["separate_lists"]["infra_failures"] == ["HB-002-C0-a9"]
    md = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "Calibration pilot" in md and "Main study" in md and "Wilson95" in md and "locally computed" in md


def test_report_refuses_plumbing_only_records(tmp_path):
    main = tmp_path / "m"
    r = _real_rec("v5_main", "HB-002", "C0", 1, True); r["plumbing_only"] = True
    _write(main, [r])
    with pytest.raises(MixedRecords):
        write_report(None, main, tmp_path / "out")


def test_report_stratifies_by_evidence_contains_defect(tmp_path):
    main = tmp_path / "m"
    _write(main, [_real_rec("v5_main", "HB-002", "C1", 1, True, flag=True), _real_rec("v5_main", "HB-003", "C1", 1, False, flag=False)])
    rep = write_report(None, main, tmp_path / "out")
    s = rep["main"]["stratified_by_evidence_contains_defect"]
    assert "C1/evidence_contains_defect=True" in s and "C1/evidence_contains_defect=False" in s
