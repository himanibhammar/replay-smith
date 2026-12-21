"""Demo end-to-end chain: stage order, resume and idempotence, leak abort, the real-repair guard, golden bundles, events. No model, no key, no network:
the stages are stubbed except in the explicit mock end-to-end tests, which use the scripted local mock upstream (host validation mode, plumbing only)."""
import json
import os
from datetime import date
from pathlib import Path

import pytest

from replaysmith.demo import bundle as B
from replaysmith.demo import e2e as E
from replaysmith.demo.events import EventLog, scrub
from replaysmith.demo.scenarios import SCENARIOS
from replaysmith.engine.validation.ground_truth import repo_root_from

ROOT = repo_root_from()
TODAY = date(2026, 12, 22)


# --------------------------------------------------------------------------------------------------------------------- events
def test_events_are_append_only_sequenced_labelled_and_scrubbed(tmp_path):
    log = EventLog(tmp_path, "DEMO-X")
    a = log.emit("stage_started", "replay", {}, "live")
    b = log.emit("stage_completed", "replay", {"note": "key AIzaSyFAKE_0123456789abcdefghijk at C:\\Users\\someone\\x"}, "stored")
    assert (a["seq"], b["seq"]) == (1, 2) and a["stage"] == "replay" and a["demo_stage"] == "replay" and b["source"] == "stored"
    assert "AIza" not in json.dumps(b) and "Users" not in json.dumps(b)
    with open(log.path, "a", encoding="utf-8") as f:
        f.write('{"run_id":"DEMO-X","seq":3,')                                  # a torn last line
    assert [e["seq"] for e in EventLog(tmp_path, "DEMO-X").read()] == [1, 2]       # ignored, never invented
    assert EventLog(tmp_path, "DEMO-X").emit("log", None, {}, "mock")["seq"] == 3            # the sequence continues after the last COMPLETE line
    for bad in (("nope", "setup", "live"), ("log", "setup", "hosted")):
        with pytest.raises(ValueError):
            log.emit(bad[0], bad[1], {}, bad[2])
    assert scrub({"a": ["ghp_" + "x" * 30]}) == {"a": ["[redacted]"]}


# --------------------------------------------------------------------------------------------------------------- real-repair guard
GOOD = dict(approved=True, key_present=True, remaining_inr=150.0, per_request_inr=4.3321, demo_spent_inr=0.0, demo_requests=0, docker_ok=True,
            price_valid_until="2026-12-31", today=TODAY)


def test_the_real_repair_guard_passes_only_when_every_precondition_holds():
    assert E.real_repair_guard(**GOOD) == []
    cases = {"approved": False, "key_present": False, "docker_ok": False}
    for k, v in cases.items():
        assert len(E.real_repair_guard(**{**GOOD, k: v})) == 1, k
    assert "does not fit" in E.real_repair_guard(**{**GOOD, "remaining_inr": 4.0})[0]
    assert "demo cap" in E.real_repair_guard(**{**GOOD, "demo_spent_inr": 38.0})[0]
    assert "request limit" in E.real_repair_guard(**{**GOOD, "demo_requests": 6})[0]
    assert "expired" in E.real_repair_guard(**{**GOOD, "today": date(2027, 1, 2)})[0]
    assert len(E.real_repair_guard(**{**GOOD, "approved": False, "key_present": False, "docker_ok": False})) == 3      # every reason is reported


def test_the_worst_case_reservation_at_the_demo_ceiling_is_the_unified_figure():
    from replaysmith.engine.experiment import policy_v5 as P
    assert E.worst_case_inr(P.v5_budget_config(), "gemini-3.8-flash") == pytest.approx(4.332087, abs=1e-6)


def test_the_cli_refuses_a_real_repair_before_any_stage_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(E, "key_present", lambda: False)                      # independent of the user's real environment
    monkeypatch.setattr(E, "docker_up", lambda: True)
    out = tmp_path / "run"
    assert E.main(["run", "--scenario", "hb002", "--repair", "real", "--out", str(out)]) == E.EXIT["usage"]
    err = capsys.readouterr().err
    assert "refused" in err and "--i-have-approval" in err and "GEMINI_API_KEY" in err
    assert not (out / "manifest.json").exists()                                    # no stage ran, no manifest, nothing started
    assert not (out / "events.jsonl").read_text(encoding="utf-8").strip()          # and no event was written


# -------------------------------------------------------------------------------------------------------------- chain mechanics (stages stubbed)
class FakeRun(E.Run):
    calls: list

    def _stub(self, name, source="mock", fail=None, summary=None):
        self.calls.append(name)
        if fail:
            raise E.RunFailed(fail[0], fail[1])
        p = self.out / "state" / f"{name}.json"
        p.write_text(json.dumps({"stage": name, "n": len(self.calls)}), encoding="utf-8")
        return source, summary or {"stage": name}, [f"state/{name}.json"]


def _fake(tmp_path, name="run", fail_at=None, fail=("boom", "stage_failed"), final="AWAITING_HUMAN_APPROVAL"):
    run = FakeRun(tmp_path / name, SCENARIOS["hb002"], "mock")
    run.calls = []
    for st in E.STAGES:
        def make(st):
            def f():
                if st == "final":
                    self_calls = run.calls
                    self_calls.append("final")
                    (run.out / "state" / "final.json").write_text(json.dumps({"final_state": final, "source": "mock"}), encoding="utf-8")
                    return "mock", {"final_state": final}, ["state/final.json"]
                return run._stub(st, fail=fail if st == fail_at else None)
            return f
        setattr(run, "stage_" + st, make(st))
    return run


def test_stages_run_in_the_documented_order_and_write_one_labelled_event_each(tmp_path):
    run = _fake(tmp_path)
    assert run.execute() == E.EXIT["ok"]
    assert run.calls == E.STAGES == ["setup", "har", "detect", "replay", "minimize", "analysis", "evidence", "repair", "validate", "pr_package", "final"]
    ev = run.events.read()
    done = [e for e in ev if e["kind"] == "stage_completed"]
    assert [e["demo_stage"] for e in done] == E.STAGES and all(e["source"] == "mock" for e in done)
    assert [e["seq"] for e in ev] == list(range(1, len(ev) + 1))
    assert ev[-1]["kind"] == "run_completed" and any(e["kind"] == "awaiting_approval" for e in ev)
    assert json.loads((run.out / "manifest.json").read_text(encoding="utf-8"))["final_state"] == "AWAITING_HUMAN_APPROVAL"


def test_stop_after_and_resume_continue_where_the_run_stopped_without_repeating_work(tmp_path):
    run = _fake(tmp_path)
    assert run.execute(stop_after="evidence") == 0 and run.calls == E.STAGES[:7]
    again = _fake(tmp_path)                                                       # a new process on the same directory
    assert again.execute() == 0
    assert again.calls == E.STAGES[7:]                                            # setup..evidence are not repeated
    skipped = [e["demo_stage"] for e in again.events.read() if e["kind"] == "stage_status" and e["payload"].get("status") == "skipped_already_completed"]
    assert skipped == E.STAGES[:7]
    with pytest.raises(E.RunFailed):
        _fake(tmp_path, "x").execute(stop_after="nonsense")


def test_an_edited_artifact_invalidates_its_stage_and_every_later_stage_reruns(tmp_path):
    run = _fake(tmp_path)
    run.execute()
    (run.out / "state" / "analysis.json").write_text('{"tampered": true}', encoding="utf-8")
    again = _fake(tmp_path)
    again.execute()
    assert again.calls == E.STAGES[5:]                                            # analysis and everything after it; earlier stages stay done


def test_a_failed_stage_stops_the_chain_with_a_clear_exit_code_and_events(tmp_path):
    run = _fake(tmp_path, fail_at="replay")
    assert run.execute() == E.EXIT["stage_failed"] and run.calls == E.STAGES[:4]
    kinds = [e["kind"] for e in run.events.read()]
    assert "stage_failed" in kinds and kinds[-1] == "run_failed"
    assert E.status(run.out)["final_state"] == "FAILED" and E.status(run.out)["stages"]["replay"]["status"] == "failed"


def test_a_leak_in_the_evidence_package_aborts_the_run_with_the_leak_exit_code(tmp_path):
    run = _fake(tmp_path, fail_at="evidence", fail=("evidence package failed the leak scan (1 finding(s)); run aborted", "leak"))
    assert run.execute() == E.EXIT["leak"] and run.calls[-1] == "evidence" and "repair" not in run.calls


def test_the_real_evidence_stage_aborts_on_a_leak_scan_finding(tmp_path, monkeypatch):
    run = E.Run(tmp_path / "r", SCENARIOS["hb002"], "mock")
    monkeypatch.setattr("replaysmith.engine.repair.spec_builder_v5.scan_leaks_v5", lambda text, root=None, evidence_text="": ["planted: reference fix line"])
    with pytest.raises(E.RunFailed) as ei:
        run.stage_evidence()
    assert ei.value.code == "leak"
    assert not (run.out / "evidence").exists()                                    # nothing was written for the agent


def test_final_state_decides_the_exit_code_not_accepted_and_cap_hit_are_never_approvable(tmp_path):
    assert _fake(tmp_path, "a").execute() == E.EXIT["ok"]
    assert _fake(tmp_path, "b", final="NOT_ACCEPTED_BY_VALIDATION").execute() == E.EXIT["not_accepted"]
    r = _fake(tmp_path, "c", final="CAP_HIT")
    assert r.execute() == E.EXIT["cap_hit"] and not any(e["kind"] == "awaiting_approval" for e in r.events.read())


# ------------------------------------------------------------------------------------------------------------------ golden bundles
def _bundle(origin="mock", diff=False):
    return {"scenario": "hb002", "bug": "HB-002", "origin": origin, "created_at": "2026-12-22T00:00:00Z", "label": "ReplaySmith evidence package",
            "repair": {"model": "mock-model", "category": "ACCEPTED", "cost_inr": 0.0, "cap_hit": False, "input_tokens": 9000, "output_tokens": 140, "thinking_tokens": 0},
            "patch_summary": B.patch_summary("--- a/x\n+++ b/x\n-a\n+b\n", keep_diff=diff, withheld_reason="mock"), "validation": {"verdict": "ACCEPTED", "stages": {"visible_test": "PASS"}},
            "evidence": {"text": "ticket text only"}, "timeline": []}


def test_a_bundle_round_trips_and_a_tampered_bundle_is_refused(tmp_path):
    p = B.save(tmp_path, _bundle())
    b = B.load(tmp_path, "hb002")
    assert b["origin"] == "mock" and b["format"] == B.FORMAT and p.name == "hb002.mock.golden.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["repair"]["cost_inr"] = 99.0
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(B.BundleError, match="integrity"):
        B.load(tmp_path, "hb002")
    with pytest.raises(B.BundleError, match="no golden bundle"):
        B.load(tmp_path, "hb004")


def test_a_real_bundle_is_preferred_over_a_mock_one(tmp_path):
    B.save(tmp_path, _bundle("mock"))
    B.save(tmp_path, _bundle("real"), private_diff="--- a/x\n+++ b/x\n")
    assert B.load(tmp_path, "hb002")["origin"] == "real"
    assert B.private_diff(tmp_path, "hb002") is not None
    assert B.private_diff(tmp_path, "hb004") is None


def test_a_bundle_with_a_key_a_user_path_or_a_mock_diff_is_refused(tmp_path):
    for field, val in (("note", "AIzaSyFAKE_0123456789abcdefghijk"), ("note", "C:\\Users\\someone\\project"), ("note", "ghp_" + "a" * 30)):
        b = _bundle()
        b[field] = val
        with pytest.raises(B.BundleError):
            B.save(tmp_path, b)
    b = _bundle("mock", diff=True)
    with pytest.raises(B.BundleError, match="mock bundle must not carry a diff"):
        B.save(tmp_path, b)


def test_a_bundle_containing_ground_truth_fix_lines_is_refused(tmp_path):
    fix = next(ROOT.glob("storage/benchmarks/ground_truth_v5/HB-002/fix.patch"))
    added = [ln[1:] for ln in fix.read_text(encoding="utf-8").splitlines() if ln.startswith("+") and not ln.startswith("+++") and len(ln.strip()) > 12]
    assert added, "the ground-truth fix must have a non-trivial added line (derived at test time, not copied into the test)"
    b = _bundle()
    b["evidence"] = {"text": "\n".join(added[:3])}
    with pytest.raises(B.BundleError, match="leak scan"):
        B.save(tmp_path, b)


def test_patch_summary_keeps_counts_and_hash_never_the_text():
    s = B.patch_summary("--- a/x.py\n+++ b/x.py\n-old\n+new\n+more\n", keep_diff=False, withheld_reason="why")
    assert s == {"files": ["x.py"], "added": 2, "removed": 1, "sha256": s["sha256"], "diff_available": False, "withheld_reason": "why"} and len(s["sha256"]) == 64


def test_stored_repair_replays_a_bundle_and_labels_a_mock_bundle_as_mock_never_live(tmp_path):
    run = E.Run(tmp_path / "r", SCENARIOS["hb002"], "stored")
    run.root = tmp_path / "root"
    B.save(run.root, _bundle("mock"))
    source, summary, rels = run._repair_stored()
    assert source == "mock" and summary["origin"] == "mock" and "MOCK" in summary["note"]
    B.save(run.root, _bundle("real"), private_diff="x")
    source, summary, _ = run._repair_stored()
    assert source == "stored" and "no model was called now" in summary["note"]
    empty = E.Run(tmp_path / "r2", SCENARIOS["hb004"], "stored")
    empty.root = tmp_path / "root"
    with pytest.raises(E.RunFailed, match="golden bundle"):
        empty._repair_stored()


# ----------------------------------------------------------------------------------------------------------- scenarios and exports
def test_only_clean_workspace_scenarios_are_offered_not_the_annotated_bug_001():
    assert sorted(SCENARIOS) == ["hb002", "hb004"] and all(s.bug.startswith("HB-") for s in SCENARIOS.values())


def test_export_refuses_a_failed_cap_hit_or_stored_run(tmp_path):
    out = tmp_path / "r"
    (out / "state").mkdir(parents=True)
    (out / "manifest.json").write_text(json.dumps({"final_state": "CAP_HIT", "repair": "real", "scenario": "hb002", "bug": "HB-002", "run_id": "X", "stages": {}}), encoding="utf-8")
    with pytest.raises(B.BundleError, match="only an accepted run"):
        E.export_bundle(out, root=tmp_path)
    (out / "manifest.json").write_text(json.dumps({"final_state": "AWAITING_HUMAN_APPROVAL", "repair": "stored", "scenario": "hb002", "bug": "HB-002", "run_id": "X", "stages": {}}), encoding="utf-8")
    with pytest.raises(B.BundleError, match="not exported again"):
        E.export_bundle(out, root=tmp_path)


# ------------------------------------------------------------------------------------------------------ mock end to end (both scenarios)
@pytest.mark.parametrize("scenario", ["hb002", "hb004"])
def test_the_mock_chain_runs_end_to_end_to_the_human_approval_gate(scenario, tmp_path, monkeypatch):
    """Whole chain on the clean workspace: live replay, stored analysis, scripted mock model through the real proxy and Aider, host-mode validation (the demo
    rehearsal uses Docker). Plumbing only: the result is labelled MOCK and never presented as a model repair."""
    out = tmp_path / f"e2e-{scenario}"
    code = E.main(["run", "--scenario", scenario, "--repair", "mock", "--validation-mode", "host", "--out", str(out)])
    st = E.status(out)
    assert code == E.EXIT["ok"], st
    assert st["final_state"] == "AWAITING_HUMAN_APPROVAL" and all(s["status"] == "completed" for s in st["stages"].values())
    sources = {n: s["source"] for n, s in st["stages"].items()}
    assert sources["repair"] == "mock" and sources["validate"] == "mock" and sources["replay"] == "live" and sources["analysis"] == "stored" and sources["har"] == "fixture"
    ev = EventLog(out, "x").read()
    text = (out / "events.jsonl").read_text(encoding="utf-8")
    assert "AIza" not in text and "GEMINI_API_KEY" not in text and "\\Users\\" not in text
    pr = (out / "pr" / "PR_BODY.md").read_text(encoding="utf-8")
    assert "MOCK" in pr and "Needs human review" in pr and "Dry run" in pr
    assert not (out / "pr" / "pushed").exists() and any(e["kind"] == "awaiting_approval" for e in ev)
    assert json.loads((out / "state" / "pr_package.json").read_text(encoding="utf-8"))["pushed"] is False
    p = E.export_bundle(out, allow_mock=True, root=tmp_path / "root")                                         # a mock bundle exports without a diff
    b = json.loads(p.read_text(encoding="utf-8"))
    assert b["origin"] == "mock" and b["patch_summary"]["diff_available"] is False and "text" in b["evidence"]
