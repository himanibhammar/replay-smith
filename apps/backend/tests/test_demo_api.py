"""Demo runner API: stored/mock/live/real modes, the paid-step gate, fallback, one-job-at-a-time, path safety, and that the API never touches the model key."""
import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from replaysmith.workspace_api import demo_api
from replaysmith.workspace_api.app import create_app
from replaysmith.workspace_api.config import ROOT

PF_OK = {"ok": True, "ready_for_real": True, "docker_up": True, "blocking_reasons": [], "key_present": True}


@pytest.fixture()
def api(tmp_path):
    return TestClient(create_app(tmp_path / "runs", demo_dir=tmp_path / "demo"))


def _fake_preflight(monkeypatch, **over):
    out = {**PF_OK, **over}

    def run_py(args, timeout, cwd=ROOT):
        if args and args[0] == "preflight":
            return subprocess.CompletedProcess(args, 0, json.dumps({k: v for k, v in out.items() if k != "ok"}), "")
        return real_run_py(args, timeout, cwd)
    real_run_py = demo_api._run_py
    monkeypatch.setattr(demo_api, "_run_py", run_py)


def _forbid_live_spawn(monkeypatch, record=None):
    """Offline stored runs (the fallback) may start; any other runner process must not."""
    real = subprocess.Popen

    def popen(cmd, *a, **k):
        if isinstance(cmd, list) and "--offline" in cmd or (isinstance(cmd, list) and "preflight" in cmd):
            return real(cmd, *a, **k)
        if record is not None:
            record.append(cmd)
        raise AssertionError("no live runner process may start")
    monkeypatch.setattr(demo_api.subprocess, "Popen", popen)


def test_scenarios_list_both_bundles_with_honest_labels(api):
    r = api.get("/api/ui/demo/scenarios").json()
    assert [s["id"] for s in r["scenarios"]] == ["hb002", "hb004"]
    for s in r["scenarios"]:
        assert s["bundle"]["origin"] == "real" and s["bundle"]["label"] == "STORED RESULT" and s["bundle"]["model"] == "gemini-3.8-flash"
    modes = {m["id"]: m for m in r["modes"]}
    assert modes["stored"]["offline"] and not modes["stored"]["paid"] and modes["real"]["paid"] and r["confirm_word"] == "approve"
    assert "DemoShop, TaskBoard and demo-shop-l only" in r["supported_targets"]


@pytest.mark.parametrize("scenario", ["hb002", "hb004"])
def test_a_stored_run_is_labelled_stored_never_live_and_ends_at_the_approval_gate(api, scenario):
    r = api.post("/api/ui/demo/runs", json={"scenario": scenario, "mode": "stored"})
    assert r.status_code == 201
    rid = r.json()["id"]
    v = api.get(f"/api/ui/demo/runs/{rid}").json()
    assert v["status"] == "completed" and v["final_state"] == "AWAITING_HUMAN_APPROVAL" and v["offline"] and v["banner"] is None
    by = {s["id"]: s for s in v["stages"]}
    assert all(by[i]["status"] == "completed" for i in by if i != "ci")
    assert by["har"]["source"] == by["detect"]["source"] == "fixture"
    assert all(by[i]["source"] == "stored" for i in ("setup", "replay", "minimize", "analysis", "evidence", "repair", "validate", "pr_package", "final"))
    assert not any(s["source"] == "live" for s in v["stages"])
    assert by["ci"]["status"] == "deferred" and by["ci"]["source"] == "deferred"
    assert set(by["validate"]["summary"]["stages"]) == {"patch_inspection", "static_checks", "visible_test", "demoshop_suite", "failure_reproduction", "final_tree_secret_scan", "independent_suite"}
    assert all(e["source"] != "live" for e in v["events"] if e["kind"] in ("stage_completed", "awaiting_approval", "run_completed"))
    assert any(e["kind"] == "awaiting_approval" for e in v["events"])


def test_events_can_be_polled_from_a_cursor(api):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored"}).json()["id"]
    first = api.get(f"/api/ui/demo/runs/{rid}").json()
    again = api.get(f"/api/ui/demo/runs/{rid}?after={first['last_seq']}").json()
    assert first["events"] and again["events"] == [] and again["last_seq"] == first["last_seq"]
    mid = api.get(f"/api/ui/demo/runs/{rid}?after=10").json()
    assert mid["events"] and mid["events"][0]["seq"] == 11


def test_artifacts_are_available_scanned_and_the_patch_is_local_only(api):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored"}).json()["id"]
    got = {n: api.get(f"/api/ui/demo/runs/{rid}/artifact/{n}").json() for n in demo_api.ARTIFACTS}
    for n, a in got.items():
        assert a["available"] and a["withheld"] is None and a["source"] in ("stored", "fixture"), (n, a["withheld"])
    assert got["evidence"]["text"].startswith("BUG REPORT")
    assert got["patch"]["local_only"] and got["patch"]["text"].startswith("diff --git") and "Needs human review" in got["pr_body"]["text"]
    assert "ACCEPTED" in got["validation"]["text"] and "def test_" in got["regression_test"]["text"]
    assert api.get(f"/api/ui/demo/runs/{rid}/artifact/manifest").status_code == 404                # only the allow-listed names
    assert api.get(f"/api/ui/demo/runs/{rid}/artifact/..%2Fmanifest").status_code in (404, 422)


def test_an_artifact_that_fails_the_leak_scan_is_withheld_not_shown(api, monkeypatch):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored"}).json()["id"]
    monkeypatch.setattr(demo_api.B, "private_diff", lambda root, sc: "+ token = 'AIzaSyFAKE_0123456789abcdefghijk'\n+ path C:\\Users\\someone\\x\n")
    a = api.get(f"/api/ui/demo/runs/{rid}/artifact/patch").json()
    assert a["text"] is None and a["available"] is False and "key-like" in a["withheld"]
    d = api.app.state.demo.base / rid / "evidence" / "C1_replaysmith_evidence.txt"
    d.write_text(d.read_text(encoding="utf-8") + "\nheld-out tests live in ground_truth\n", encoding="utf-8")
    e = api.get(f"/api/ui/demo/runs/{rid}/artifact/evidence").json()
    assert e["text"] is None and "forbidden marker" in e["withheld"]


# ------------------------------------------------------------------------------------------------------------------- the paid-step gate
def test_a_real_run_is_refused_without_the_typed_confirmation_and_starts_nothing(api, monkeypatch):
    started = []
    _forbid_live_spawn(monkeypatch, started)
    for body in ({"scenario": "hb002", "mode": "real"}, {"scenario": "hb002", "mode": "real", "confirm": ""}, {"scenario": "hb002", "mode": "real", "confirm": "yes"},
                 {"scenario": "hb002", "mode": "real", "confirm": "approved please"}):
        r = api.post("/api/ui/demo/runs", json=body)
        assert r.status_code == 400 and "approve" in r.json()["detail"], body
    assert not started and not list(api.app.state.demo.base.iterdir())


def test_a_real_run_is_refused_when_a_runner_guard_fails_and_falls_back_visibly(api, monkeypatch):
    _fake_preflight(monkeypatch, ready_for_real=False, blocking_reasons=["the worst-case reservation does not fit the remaining budget"])
    _forbid_live_spawn(monkeypatch)
    r = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "real", "confirm": "approve"})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["refused"] and "does not fit" in d["reasons"][0] and d["fallback_run_id"]
    v = api.get(f"/api/ui/demo/runs/{d['fallback_run_id']}").json()
    assert v["mode"] == "stored" and v["requested_mode"] == "real" and v["banner"]["text"].startswith("STORED RESULT (live failed: preflight refused")
    assert not any(s["source"] == "live" for s in v["stages"])


@pytest.mark.parametrize("over", [{"key_present": False, "ready_for_real": False, "blocking_reasons": ["the key is not present"]}, {"docker_up": False, "ready_for_real": False, "blocking_reasons": ["Docker is not running"]},
                                   {"ready_for_real": False, "blocking_reasons": ["demo cap reached"]}])
def test_every_blocking_reason_stops_a_real_run(api, monkeypatch, over):
    _fake_preflight(monkeypatch, **over)
    _forbid_live_spawn(monkeypatch)
    assert api.post("/api/ui/demo/runs", json={"scenario": "hb004", "mode": "real", "confirm": "approve"}).status_code == 409


def test_a_confirmed_and_ready_real_run_starts_exactly_one_runner_with_the_approval_flag(api, monkeypatch):
    _fake_preflight(monkeypatch)
    seen = {}
    real_popen = subprocess.Popen
    sleeper = real_popen([demo_api.sys.executable, "-c", "import time; time.sleep(120)"])          # a process THIS test started: the only thing stop may signal

    def popen(cmd, *a, **k):
        if isinstance(cmd, list) and cmd[:1] == [demo_api.sys.executable] and "replaysmith.demo.e2e" in cmd:
            seen["cmd"], seen["env_has_key_var"] = cmd, "GEMINI_API_KEY" in k.get("env", {})
            return sleeper
        return real_popen(cmd, *a, **k)
    monkeypatch.setattr(demo_api.subprocess, "Popen", popen)
    try:
        r = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "real", "confirm": "Approve"})
        assert r.status_code == 201
        assert seen["cmd"][-5:] == ["--repair", "real", "--i-have-approval", "--validation-mode", "docker"] and "--scenario" in seen["cmd"]
        again = api.post("/api/ui/demo/runs", json={"scenario": "hb004", "mode": "stored"})
        assert again.status_code == 409 and "already in progress" in again.json()["detail"]                       # jobs are sequential
        assert api.post(f"/api/ui/demo/runs/{r.json()['id']}/stop").json()["stopped"] is True
        assert sleeper.poll() is not None                                                                         # the job it started is gone
    finally:
        if sleeper.poll() is None:
            sleeper.kill()


def test_there_is_no_key_or_token_field_and_extra_input_is_ignored_or_rejected(api):
    r = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored", "api_key": "AIzaSyFAKE_0123456789abcdefghijk", "token": "ghp_" + "a" * 30})
    assert r.status_code == 201
    assert "AIza" not in r.text and "ghp_" not in r.text
    assert api.post("/api/ui/demo/runs", json={"scenario": "bug001", "mode": "stored"}).status_code == 422
    assert api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "other"}).status_code == 422


def test_the_api_code_never_references_the_model_key_variable():
    for f in ("demo_api.py", "app.py"):
        src = (Path(demo_api.__file__).parent / f).read_text(encoding="utf-8")
        assert "GEMINI_API_KEY" not in src and "GEMINI_KEY" not in src, f
        assert not re.search(r"environ\s*(\.get\(|\[)\s*['\"][A-Z_]*KEY", src), f


# ------------------------------------------------------------------------------------------------------------------------- fallback
def test_a_live_replay_without_docker_falls_back_to_a_stored_run_with_a_banner(api, monkeypatch):
    _fake_preflight(monkeypatch, docker_up=False)
    r = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "live_replay"})
    assert r.status_code == 409 and r.json()["detail"]["fallback_run_id"]
    v = api.get(f"/api/ui/demo/runs/{r.json()['detail']['fallback_run_id']}").json()
    assert v["banner"]["text"] == "STORED RESULT (live failed: preflight: Docker is not running)" and v["final_state"] == "AWAITING_HUMAN_APPROVAL"


def test_a_runner_that_dies_mid_run_triggers_a_visible_stored_fallback(api, monkeypatch, tmp_path):
    _fake_preflight(monkeypatch)
    dead = subprocess.Popen([demo_api.sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"], stdout=subprocess.DEVNULL)
    dead.wait()
    real_popen = subprocess.Popen
    monkeypatch.setattr(demo_api.subprocess, "Popen", lambda *a, **k: dead)
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "mock"}).json()["id"]
    monkeypatch.setattr(demo_api.subprocess, "Popen", real_popen)
    v = api.get(f"/api/ui/demo/runs/{rid}").json()
    assert v["status"] == "failed_live" and v["fallback_run_id"] and v["banner"]["open"] == v["fallback_run_id"]
    assert api.get(f"/api/ui/demo/runs/{v['fallback_run_id']}").json()["banner"]["text"].startswith("STORED RESULT (live failed:")
    assert api.get(f"/api/ui/demo/runs/{rid}").json()["fallback_run_id"] == v["fallback_run_id"]               # settled once, idempotent


def test_a_cap_hit_or_a_rejected_patch_is_a_real_outcome_not_a_fallback(api, monkeypatch):
    _fake_preflight(monkeypatch)
    real_popen = subprocess.Popen
    for code, outcome in ((6, "cap_hit"), (5, "not_accepted")):
        done = real_popen([demo_api.sys.executable, "-c", f"import sys; sys.exit({code})"])
        done.wait()
        monkeypatch.setattr(demo_api.subprocess, "Popen", lambda *a, _d=done, **k: _d)
        rid = api.post("/api/ui/demo/runs", json={"scenario": "hb004", "mode": "mock"}).json()["id"]
        v = api.get(f"/api/ui/demo/runs/{rid}").json()
        assert v["status"] == outcome and v["fallback_run_id"] is None
        assert outcome.replace("_", " ").upper().split()[0] in v["banner"]["text"]


# --------------------------------------------------------------------------------------------------------------------------- safety
@pytest.mark.parametrize("rid", ["..", "../x", "%2e%2e", "a" * 40, "HB002S1", "hb002;rm", "x", "..%5c..%5cwindows"])
def test_run_ids_are_a_fixed_shape_and_path_traversal_is_rejected(api, rid):
    for path in (f"/api/ui/demo/runs/{rid}", f"/api/ui/demo/runs/{rid}/artifact/evidence"):
        assert api.get(path).status_code in (404, 422)
    assert api.post(f"/api/ui/demo/runs/{rid}/stop").status_code in (404, 422)


def test_stop_only_signals_the_job_this_api_started(api):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored"}).json()["id"]
    r = api.post(f"/api/ui/demo/runs/{rid}/stop").json()
    assert r["stopped"] is False and "no job of this runner" in r["reason"]


def test_a_finished_run_cannot_be_resumed_and_a_stored_run_is_replayed_instead(api):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb002", "mode": "stored"}).json()["id"]
    assert api.post(f"/api/ui/demo/runs/{rid}/resume", json={"scenario": "hb002"}).status_code == 400


def test_the_listener_binding_is_loopback_only():
    from replaysmith.workspace_api import config
    assert config.HOST == "127.0.0.1" and all("127.0.0.1" in o or "localhost" in o for o in config.FRONTEND_ORIGINS)


def test_every_response_of_a_stored_run_is_free_of_keys_and_user_paths(api):
    rid = api.post("/api/ui/demo/runs", json={"scenario": "hb004", "mode": "stored"}).json()["id"]
    texts = [api.get(f"/api/ui/demo/runs/{rid}").text, api.get("/api/ui/demo/scenarios").text, api.get("/api/ui/demo/runs").text]
    texts += [api.get(f"/api/ui/demo/runs/{rid}/artifact/{n}").text for n in demo_api.ARTIFACTS]
    for t in texts:
        assert not re.search(r"AIza[0-9A-Za-z_\-]{10,}|ghp_[0-9A-Za-z]{10,}|github_pat_|\bsk-[A-Za-z0-9_\-]{16,}", t)
        assert not re.search(r"[A-Za-z]:[\\/]+(?:Users|data)", t.replace("\\\\", "\\"))


def test_handlers_that_wait_for_subprocesses_do_not_block_the_event_loop():
    """Regression: preflight (about 6 s) and run start/stop were `async def` and stalled every other API call, which made the UI e2e flaky and would freeze the page in the room."""
    import inspect
    app = create_app()
    wanted = {("/api/ui/demo/preflight", "GET"), ("/api/ui/demo/runs", "POST"), ("/api/ui/demo/runs/{run_id}/stop", "POST"), ("/api/ui/demo/runs/{run_id}/resume", "POST")}
    seen = set()
    for r in app.routes:
        for m in getattr(r, "methods", None) or ():
            if (r.path, m) in wanted:
                seen.add((r.path, m))
                assert not inspect.iscoroutinefunction(r.endpoint), r.path
    assert seen == wanted
