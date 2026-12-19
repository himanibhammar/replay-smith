"""Workspace API (Prompt 33, phases 1-2): HAR validation/redaction, repository validation, run lifecycle, persisted events, SSE, queue, stored analyses."""
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from replaysmith.workspace_api import har, repo, runner as runner_mod, stored
from replaysmith.workspace_api.app import create_app
from replaysmith.workspace_api.config import MAX_HAR_BYTES, ROOT
from replaysmith.workspace_api.runs import RunError, RunStore

FIX = ROOT / "apps/backend/tests/fixtures/har"
CANON = (FIX / "demoshop_coupon_benchmark.har").read_bytes()
NOREPLAY = {"run_replay": False}
ISSUE = "A fixed 200 coupon on a cart worth 1200 breaks checkout."


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(tmp_path / "runs"))


def upload(client, raw=CANON, name="a.har"):
    r = client.post(f"/api/ui/har/validate?filename={name}", content=raw)
    assert r.status_code == 200
    return r.json()


def wait(client, rid, states=("completed", "failed", "cancelled", "not_analysable"), timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = client.get(f"/api/ui/analyses/{rid}").json()
        if s["overall_status"] in states:
            return s
        time.sleep(0.2)
    raise AssertionError("run did not finish")


# ---- HAR
def test_har_report_for_real_fixture(client):
    r = upload(client)
    assert r["valid"] and r["entries"] == 9 and r["failing_entries"] == 1 and r["first_failure_index"] == 8
    assert r["target"]["target"] == "demoshop" and r["upload_id"] and r["redactions"] > 0


@pytest.mark.parametrize("raw,msg", [(b"", "empty"), (b"not json", "not valid JSON"), (b'{"a":1}', "log"), (b'{"log":{"entries":[]}}', "no entries"),
                                       (b'{"log":{"entries":[{"request":{}}]}}', "lacks"), (b"\xff\xfe\x00bad", "UTF-8")])
def test_har_rejects_malformed(client, raw, msg):
    r = upload(client, raw)
    assert r["valid"] is False and msg in r["errors"][0] and r["upload_id"] is None


def test_har_depth_and_size_limits(client):
    deep = '{"log":{"entries":[{"request":{"method":"GET","url":"http://x/a"},"response":{"status":200,"x":' + "[" * 100 + "]" * 100 + "}}]}}"
    assert "deeper" in upload(client, deep.encode())["errors"][0] or "too deeply" in upload(client, deep.encode())["errors"][0]
    r = client.post("/api/ui/har/validate", content=b"x" * (MAX_HAR_BYTES + 1))
    assert r.status_code == 413


def test_redaction_removes_secrets_and_keeps_equality():
    doc = har.parse(CANON)
    red, n = har.redact(doc, "salt")
    s = json.dumps(red)
    assert n > 0 and "AlicePassword123!" not in s
    for e in red["log"]["entries"]:
        for h in e["request"]["headers"]:
            if h["name"].lower() == "authorization":
                assert h["value"].startswith("[REDACTED:") or h["value"].startswith("Bearer [REDACTED")
    tok = json.loads(doc["log"]["entries"][0]["response"]["content"]["text"])["data"]["access_token"]
    assert tok not in s
    assert json.dumps(doc) != s and "AlicePassword123!" in json.dumps(doc)         # input untouched
    assert har.Redactor("k").pseudo("a") == har.Redactor("k").pseudo("a") != har.Redactor("k").pseudo("b")


def test_redaction_of_query_form_and_text():
    r = har.Redactor("s")
    assert "secretvalue" not in r.url("http://h/p?api_key=secretvalue&x=1") and "x=1" in r.url("http://h/p?api_key=secretvalue&x=1")
    assert "pw1" not in r.body("user=a&password=pw1", "application/x-www-form-urlencoded")
    assert "abcdefghijk" not in r.text("Authorization: Bearer abcdefghijk1234")
    assert har.Redactor("s").walk({"token_type": "bearer", "access_token": "zzz"}) == {"token_type": "bearer", "access_token": r.pseudo("zzz").replace(r.pseudo("zzz"), har.Redactor("s").pseudo("zzz"))}


def test_target_compat_unsupported(client):
    other = json.dumps({"log": {"entries": [{"request": {"method": "GET", "url": "http://shop.example/home", "headers": []}, "response": {"status": 200, "headers": [], "content": {}}}]}})
    r = upload(client, other.encode())
    assert r["valid"] and r["target"]["supported"] is False and "not analysable" in r["target"]["reason"]


# ---- repository
def test_repo_validation_offline_and_local(monkeypatch):
    monkeypatch.delenv("REPLAYSMITH_UI_GITHUB_READ", raising=False)
    v = repo.validate("https://github.com/owner/repository")
    assert v["valid"] and v["access_status"] == "unchecked_offline" and v["analysable"] is False and v["default_branch"] is None
    assert repo.validate("local:demoshop")["analysable"] is True
    for bad in ("https://user:pw@github.com/o/r", "git@github.com:o/r.git", "http://github.com/o/r", "https://gitlab.com/o/r", "https://github.com/o", ""):
        assert repo.validate(bad)["valid"] is False


def test_repo_check_is_opt_in_and_sends_no_token(monkeypatch):
    calls = []
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_FAKE0123456789")
    monkeypatch.delenv("REPLAYSMITH_UI_GITHUB_READ", raising=False)
    repo.validate("https://github.com/o/r", lambda o, n: calls.append((o, n)))
    assert calls == []
    monkeypatch.setenv("REPLAYSMITH_UI_GITHUB_READ", "1")
    v = repo.validate("https://github.com/o/r", lambda o, n: {"default_branch": "trunk", "private": False})
    assert v["access_status"] == "public" and v["default_branch"] == "trunk"
    assert repo.validate("https://github.com/o/r", lambda o, n: None)["access_status"] == "not_found_or_private"
    def boom(o, n): raise TimeoutError("x")
    assert repo.validate("https://github.com/o/r", boom)["access_status"] == "check_failed"


# ---- lifecycle, events
def test_live_run_end_to_end_with_real_engine(client):
    u = upload(client)
    r = client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY})
    assert r.status_code == 201 and r.json()["analysable"]
    rid = r.json()["id"]
    run = wait(client, rid)
    assert run["overall_status"] == "completed" and run["scope"] == "ingestion_only"
    st = {k: v["status"] for k, v in run["stages"].items()}
    assert st["har_ingestion"] == st["workflow"] == st["dependency_inference"] == "completed"
    assert st["replay"] == st["minimization"] == "not_started" and st["repair"] == "deferred" and st["sandbox"] == st["github_pr"] == st["ci"] == "blocked"
    assert run["stages"]["workflow"]["summary"]["interactions"] == 9 and run["stages"]["dependency_inference"]["summary"]["edges_total"] == 12
    evs = client.get(f"/api/ui/analyses/{rid}/events").json()
    seqs = [e["seq"] for e in evs["events"]]
    assert seqs == list(range(1, len(seqs) + 1)) and evs["terminal"] and evs["events"][-1]["kind"] == "run_completed"
    assert client.get(f"/api/ui/analyses/{rid}/events?after=5").json()["events"][0]["seq"] == 6
    # the raw secret never reached the run folder
    blob = "".join(p.read_text(errors="ignore") for p in (Path(client.app.state.store.base) / rid).rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl"))
    assert "AlicePassword123!" not in blob


def test_sse_stream_resumes_and_ends(client):
    u = upload(client)
    rid = client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"]
    wait(client, rid)
    with client.stream("GET", f"/api/ui/analyses/{rid}/stream") as s:
        full = s.read().decode()
    ids = [int(l[4:]) for l in full.splitlines() if l.startswith("id: ")]
    assert ids == sorted(set(ids)) and full.rstrip().endswith("data: {}") and "event: end" in full
    with client.stream("GET", f"/api/ui/analyses/{rid}/stream", headers={"Last-Event-ID": str(ids[-2])}) as s:
        part = s.read().decode()
    assert [int(l[4:]) for l in part.splitlines() if l.startswith("id: ")] == [ids[-1]]


def test_unsupported_target_creates_no_pretend_run(client):
    other = json.dumps({"log": {"entries": [{"request": {"method": "GET", "url": "http://shop.example/home", "headers": []}, "response": {"status": 500, "headers": [], "content": {}}}]}})
    u = upload(client, other.encode())
    r = client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "https://github.com/o/r", "issue": ISSUE, "config": NOREPLAY})
    j = r.json()
    assert r.status_code == 201 and j["analysable"] is False and j["overall_status"] == "not_analysable" and j["scope"] == "validated_only"
    assert all(s["status"] == "unavailable" for s in j["stages"].values())
    assert client.app.state.runner.state() == {"busy": False, "current": None, "queue": []}


def test_input_validation(client):
    u = upload(client)
    assert client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": "short"}).status_code == 422
    assert client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "ftp://x", "issue": ISSUE, "config": NOREPLAY}).status_code == 422
    assert client.post("/api/ui/analyses", json={"upload_id": "0" * 16, "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).status_code == 404
    assert client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": {"timeout_seconds": 5}}).status_code == 422
    assert client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": {"flow_mode": "v9"}}).status_code == 422


def test_run_id_traversal_is_rejected(client):
    for bad in ("..", "RS-0001/../../x", "%2e%2e", "RS-../x"):
        assert client.get(f"/api/ui/analyses/{bad}").status_code in (400, 404, 422)
    with pytest.raises(RunError):
        client.app.state.store._dir("../etc")


def test_runner_is_sequential_with_visible_queue_and_cancel(tmp_path, monkeypatch):
    gate = threading.Event()
    seen = []

    def slow(store, rid, har_doc, flow_mode, cancelled):
        seen.append(rid)
        store.set_stage(rid, "har_ingestion", "running")
        gate.wait(10)
        store.set_stage(rid, "har_ingestion", "completed")
    monkeypatch.setattr(runner_mod, "ingest_stages", slow)
    c = TestClient(create_app(tmp_path / "runs"))
    u = upload(c)
    ids = [c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"] for _ in range(3)]
    t0 = time.time()
    while not seen and time.time() - t0 < 5:
        time.sleep(0.05)
    st = c.get("/api/ui/runner").json()
    assert st["busy"] and st["current"] == ids[0] and st["queue"] == ids[1:]
    assert c.get(f"/api/ui/analyses/{ids[2]}").json()["queue_position"] == 2
    assert c.post(f"/api/ui/analyses/{ids[2]}/cancel").json()["overall_status"] == "cancelled"
    assert c.get("/api/ui/runner").json()["queue"] == [ids[1]]
    gate.set()
    assert wait(c, ids[0])["overall_status"] == "completed" and wait(c, ids[1])["overall_status"] == "completed"
    assert seen == ids[:2]                                     # never concurrent, cancelled run never executed


def test_failed_run_is_recorded_with_scrubbed_error(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError(f"cannot open {ROOT}/secret/place")
    monkeypatch.setattr(runner_mod, "ingest_stages", boom)
    c = TestClient(create_app(tmp_path / "runs"))
    u = upload(c)
    rid = c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"]
    run = wait(c, rid)
    assert run["overall_status"] == "failed" and str(ROOT) not in json.dumps(run) and "<repo>" in run["error"]["message"]
    evs = c.get(f"/api/ui/analyses/{rid}/events").json()["events"]
    assert evs[-1]["kind"] == "run_failed"


# ---- stored analyses, truth labels, secrets
def test_stored_analysis_has_no_ground_truth(client):
    r = client.post("/api/ui/analyses/stored/BUG-002")
    assert r.status_code == 200
    run = r.json()
    blob = json.dumps(run) + json.dumps(client.get("/api/ui/analyses/ST-BUG002/events").json())
    for forbidden in ("known_defect", "tie_aware", "defect_lines", "defect_distinguishable", "held", "fix_patch"):
        assert forbidden not in blob
    assert run["mode"] == "stored" and run["stages"]["replay"]["source"] == "stored" and run["stages"]["repair"]["status"] == "deferred"
    assert run["stages"]["necessity"]["summary"]["distribution"]["TRIGGER"] == 0
    assert all(a["sha256_short"] for s in run["stages"].values() for a in s["artifacts"] if isinstance(a, dict))
    assert client.post("/api/ui/analyses/stored/BUG-002").json()["created_at"] == run["created_at"]       # idempotent
    assert client.post("/api/ui/analyses/stored/BUG-999").status_code == 404


def test_research_status_is_read_from_the_claims_file(client):
    j = client.get("/api/ui/research-status").json()
    assert j["available"] and {c["id"] for c in j["claims"]} >= {"C3", "C6", "C13"}
    assert next(c for c in j["claims"] if c["id"] == "C6")["status"].startswith("NOT SUPPORTED")
    caveats = client.get("/api/ui/capabilities").json()["caveats"]
    assert caveats["necessity"][0]["claim"] == "C6"


def test_capabilities_state_the_browser_gap_and_deferred_repair(client):
    j = client.get("/api/ui/capabilities").json()
    assert j["browser_capture"]["available"] is False
    cap = {s["id"]: s["capability"] for s in j["stages"]}
    assert cap["repair"] == "deferred" and cap["github_pr"] == "dry_run"


def test_no_secret_or_env_leaks_in_any_response(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "FAKE-GEMINI-SECRET-0123456789")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_FAKE_SECRET_0123456789")
    c = TestClient(create_app(tmp_path / "runs"))
    u = upload(c)
    rid = c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"]
    wait(c, rid)
    c.post("/api/ui/analyses/stored/BUG-001")
    blob = ""
    for path in ("/api/ui/health", "/api/ui/settings", "/api/ui/capabilities", "/api/ui/research-status", "/api/ui/analyses", f"/api/ui/analyses/{rid}", f"/api/ui/analyses/{rid}/events", "/api/ui/analyses/ST-BUG001"):
        blob += c.get(path).text
    assert "FAKE-GEMINI-SECRET" not in blob and "ghp_FAKE_SECRET" not in blob
    s = c.get("/api/ui/settings").json()
    assert s["github_token_present"] is True and "gemini_key" in s and isinstance(s["gemini_key"], str)


def test_endpoints_are_loopback_get_post_only(client):
    from replaysmith.workspace_api import config
    assert config.HOST == "127.0.0.1" and all("127.0.0.1" in o or "localhost" in o for o in config.FRONTEND_ORIGINS)
    methods = {m for r in client.app.routes for m in (getattr(r, "methods", None) or set())}
    assert methods <= {"GET", "POST", "HEAD", "OPTIONS"}


def test_budget_panel_reads_frozen_plan_and_labels_mock_rehearsal(client):
    j = client.get("/api/ui/budget").json()
    assert j["available"] and j["freeze"]["version"] == "2026-12-18-v4" and j["model_calls_made"] == 0 and j["no_key_displayed"] is True
    rows = {r["study"]: r for r in j["plan_costs"]["rows"]}
    assert rows["primary"]["attempts"] == 45 and rows["primary"]["worst_case"] == "INR 130.63" and rows["secondary"]["worst_case"] == "INR 26.13"
    assert all(r["fits"] for r in rows.values())
    assert j["studies"]["primary"]["max_iterations"] == 1 and j["studies"]["secondary"]["requires_primary"] is True
    assert j["rehearsal"]["plumbing_only"] is True and "plumbing only" in j["rehearsal"]["label"]
    blob = json.dumps(j)
    for forbidden in ("heldout", "known_defect", "GEMINI_API_KEY="):
        assert forbidden not in blob


def test_api_never_imports_ground_truth_readers_or_model_clients():
    src = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "apps/backend/src/replaysmith/workspace_api").glob("*.py"))
    for forbidden in ("known_defect\"]", "GEMINI_API_KEY\"]", "os.environ[\"GEMINI", "google.genai", "openai", "heldout_file", "ground_truth import"):
        assert forbidden not in src, forbidden
    assert "getenv(\"GEMINI" not in src and "environ.get(\"GEMINI" not in src


# ---- Phase 3: request replay viewer data
def test_bearer_token_pseudonym_matches_between_header_and_body():
    r = har.Redactor("k")
    hdr = r.headers([{"name": "Authorization", "value": "Bearer abc.def.ghi"}])[0]["value"]
    body = json.loads(r.body('{"access_token":"abc.def.ghi","token_type":"bearer"}', "application/json"))
    assert hdr == "Bearer " + body["access_token"] and body["token_type"] == "bearer" and "abc.def" not in hdr


def test_replay_view_for_stored_run_uses_fixture_har_and_stored_fingerprint(client):
    client.post("/api/ui/analyses/stored/BUG-001")
    j = client.get("/api/ui/analyses/ST-BUG001/replay").json()
    assert j["browser_view"]["available"] is False and "browser capture" in j["browser_view"]["reason"]
    rec = j["recorded"]
    assert len(rec["entries"]) == 9 and rec["first_failure_index"] == 8 and rec["entries"][8]["status"] == 500
    assert rec["source"] == "stored" and "AlicePassword123!" not in json.dumps(j)
    assert j["replays"] == [] and j["stored_fingerprint"]["summary"]["assessment"] == "REPRODUCED"
    assert "browser console messages" in j["not_captured"]


def test_replay_view_unknown_run_is_404(client):
    assert client.get("/api/ui/analyses/RS-9999/replay").status_code == 404


def test_live_replay_runs_the_real_engine_against_the_local_app(tmp_path):
    from replaysmith.workspace_api import replay_job
    if not replay_job.port_free():
        pytest.skip("port 8001 is in use")
    c = TestClient(create_app(tmp_path / "runs"))
    u = upload(c)
    r = c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE})
    rid = r.json()["id"]
    assert r.json()["scope"] == "ingestion_and_replay"
    run = wait(c, rid, timeout=180)
    assert run["overall_status"] == "completed", run["error"]
    assert run["stages"]["replay"]["status"] == "completed" and run["stages"]["replay"]["source"] == "live"
    s = run["stages"]["replay"]["summary"]
    assert s["buggy_assessment"] == "REPRODUCED" and s["buggy_http_status"] == 500 and s["fixed_failed_steps"] == 0
    v = c.get(f"/api/ui/analyses/{rid}/replay").json()
    buggy = next(x for x in v["replays"] if x["mode"] == "buggy")
    fixed = next(x for x in v["replays"] if x["mode"] == "fixed")
    assert buggy["failure"]["failing_step"] == 8 and buggy["failure"]["failing_path"].endswith("/checkout") and "2400.00" in buggy["failure"]["error_pattern"]
    assert len(buggy["interactions"]) == 9 and buggy["interactions"][8]["actual_status_code"] == 500
    assert all(i["status"] == "SUCCESS" for i in fixed["interactions"])
    kinds = [e["kind"] for e in c.get(f"/api/ui/analyses/{rid}/events").json()["events"]]
    assert kinds.count("replay_step") == 18 and kinds.count("replay_started") == 2 and kinds[-1] == "run_completed"
    blob = json.dumps(v) + "".join(p.read_text(errors="ignore") for p in (Path(c.app.state.store.base) / rid).glob("*.json*"))
    assert "AlicePassword123!" not in blob
    assert replay_job.port_free()                                   # the target process was stopped


# ---- Phase 4: workflow graph
def _live_run(c):
    u = upload(c)
    rid = c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"]
    assert wait(c, rid)["overall_status"] == "completed"
    return rid


def test_workflow_view_live_run_has_nodes_sequence_and_engine_edges(tmp_path):
    c = TestClient(create_app(tmp_path / "runs"))
    w = c.get(f"/api/ui/analyses/{_live_run(c)}/workflow").json()
    assert w["available"] and w["source"] == "live" and w["flow_mode"] == "v1"
    assert [n["index"] for n in w["nodes"]] == list(range(9)) and w["nodes"][8]["path"].endswith("/checkout") and w["nodes"][8]["status"] == 500
    k = w["edge_counts"]
    assert k["sequence"] == 8 and k["credential"] == 9 and k["data"] == 1 and k["ambiguous"] == 2
    assert k["credential"] + k["data"] + k["ambiguous"] == w["statistics"]["total_dependencies"]
    data = next(e for e in w["edges"] if e["kind"] == "data")
    assert (data["from"], data["to"]) == (6, 7) and data["confirmed"] is False and data["value_preview"] == "FLAT200" and data["evidence"]
    cred = [e for e in w["edges"] if e["kind"] == "credential"]
    assert all(e["value_preview"].startswith("[hidden") for e in cred) and any(e["self_edge"] for e in cred)
    blob = json.dumps(w)
    assert "PSEUDO_TOKEN" not in blob and "AlicePassword" not in blob and "PSEUDO_PASSWORD" not in blob
    assert len(w["unresolved"]) > 0 and all(u["value_preview"] == "[hidden]" for u in w["unresolved"] if u["location"] == "REQUEST_HEADER")


def test_workflow_view_stored_analysis_is_computed_now_and_labelled(client):
    client.post("/api/ui/analyses/stored/BUG-001")
    w = client.get("/api/ui/analyses/ST-BUG001/workflow").json()
    assert w["available"] and w["source"] == "computed_now" and "stored benchmark artifacts do not include" in w["source_note"]
    assert len(w["nodes"]) == 9 and w["edge_counts"]["sequence"] == 8
    again = client.get("/api/ui/analyses/ST-BUG001/workflow").json()
    assert again["workflow_id"] == w["workflow_id"]                      # cached, not recomputed
    assert again["source"] == "computed_now" and again["source_note"] == w["source_note"]     # label survives the cache


def test_workflow_view_unknown_run_404_and_no_ground_truth(client):
    assert client.get("/api/ui/analyses/RS-9999/workflow").status_code == 404
    client.post("/api/ui/analyses/stored/BUG-002")
    blob = json.dumps(client.get("/api/ui/analyses/ST-BUG002/workflow").json()).lower()
    assert "known_defect" not in blob and "ground_truth" not in blob and "held_out" not in blob


# ---- Phases 5 to 8: lab, tests, localization, repair, delivery, report
def _open_all(c):
    for b in ("BUG-001", "BUG-002", "BUG-003"):
        c.post(f"/api/ui/analyses/stored/{b}")


def test_lab_index_reports_stored_comparison_with_honest_labels(client):
    j = client.get("/api/ui/lab/minimization").json()
    assert [a["id"] for a in j["algorithms"]] == ["replaydd", "ddmin", "probdd", "cdd_lite"]
    st = {a["id"]: a for a in j["algorithms"]}
    assert st["cdd_lite"]["status"] == "experimental" and "not the published CDD tool" in st["cdd_lite"]["note"] and "not adopted" in st["replaydd"]["note"]
    assert j["comparison"]["n_workflows"] == 21 and all(st[a]["stats"]["evaluations"]["n"] == 21 for a in st)
    assert any("v2 failed its pre-registered adoption rule" in n for n in j["comparison"]["notes"])
    assert not any("best" in a["note"].lower() for a in j["algorithms"])                  # no algorithm is declared best


def test_lab_traces_are_recorded_real_and_consistent_with_the_stored_comparison(client):
    for alg in ("replaydd", "ddmin", "probdd", "cdd_lite"):
        j = client.get(f"/api/ui/lab/trace/{alg}").json()
        assert j["recorded"] and j["source"]["sha256_short"]
        t = j["trace"]
        assert t["length"] == 9 and t["final_retained"] == [0, 3, 4, 7, 8] and t["is_1_minimal"] is True
        steps = t["steps"]
        assert [s["n"] for s in steps] == list(range(1, len(steps) + 1))
        assert sum(s["phase"] == "search" for s in steps) == t["evaluations"] and sum(s["phase"] == "verification" for s in steps) == t["verification_evaluations"]
        sizes = [s["size"] for s in steps if s["new_smallest_preserving"]]
        assert sizes == sorted(sizes, reverse=True) and min(sizes) == 5
        assert all(s["failure_preserved"] == (s["outcome"] == "TARGET_FAILURE_PRESERVED") for s in steps)
    assert client.get("/api/ui/lab/trace/nonsense").status_code == 404
    comp = {json.loads(l)["algorithm"]: json.loads(l) for l in (Path(__file__).resolve().parents[3] / "storage/research/minimization_comparison/results.jsonl").read_text().splitlines() if json.loads(l)["workflow"] == "canonical" and json.loads(l)["rep"] == 0}
    for alg in ("replaydd", "ddmin", "cdd_lite"):
        assert client.get(f"/api/ui/lab/trace/{alg}").json()["trace"]["evaluations"] == comp[alg]["evaluations"]


def test_algorithms_view_stored_bug001_and_unavailable_trace_elsewhere(client):
    _open_all(client)
    a = client.get("/api/ui/analyses/ST-BUG001/algorithms").json()
    assert a["minimization"]["available"] and a["minimization_summary"]["minimized"] == 5
    rows = a["necessity"]["rows"]
    assert {r["class"] for r in rows} <= {"Essential", "Noise", "Unclear"} and "TRIGGER" not in json.dumps(a["necessity"]).replace("TRIGGER is retired", "")
    assert [r["engine_label"] for r in rows][:3] == ["SETUP", "NOISE", "NOISE"] and a["necessity"]["experiments"] == 11
    b = client.get("/api/ui/analyses/ST-BUG002/algorithms").json()
    assert b["minimization"]["available"] is False and "trace not recorded" in b["minimization"]["reason"]
    assert client.get("/api/ui/analyses/RS-9999/algorithms").status_code == 404


def test_tests_view_discrimination_and_unavailable_source(client):
    _open_all(client)
    t = client.get("/api/ui/analyses/ST-BUG001/tests").json()
    assert t["available"] and t["tests"][0]["validated"] is True and t["tests"][0]["sha256"].startswith("f0a0cd6c") and "def test" in t["tests"][0]["source_code"]
    assert "unresolved {{value" in t["graph_note"] and t["execution"]["offered"] is False
    for bug in ("ST-BUG002", "ST-BUG003"):
        x = client.get(f"/api/ui/analyses/{bug}/tests").json()["tests"][0]
        assert x["source_code"] is None and "not kept" in x["source_note"]
        assert x["validated"] == (x["discriminating"] and x["verification"] == "SUCCESS")


def test_localization_view_full_for_bug001_hides_seeded_annotations_and_ground_truth(client):
    _open_all(client)
    j = client.get("/api/ui/analyses/ST-BUG001/localization").json()
    assert j["kind"] == "full" and j["rankings"][0]["rank"] == 1 and j["discrimination"]["top_tie_group_size"] == 15
    blob = json.dumps(j)
    for bad in ("BUGGY VARIANT", "erroneously", "BUG-001 TRIGGERED", "known_defect", "defect_lines", "tie_aware", "deterministic_display_rank"):
        assert bad not in blob, bad
    assert "[seeded-bug annotation hidden by the UI]" in blob and set(j["sources"]) >= {"demo_shop/services/checkout_service.py"}
    s2 = client.get("/api/ui/analyses/ST-BUG002/localization").json()
    assert s2["kind"] == "summary" and s2["rankings"] == [] and "defect" not in json.dumps(s2["summary"]).lower()
    assert "defect_lines" not in json.dumps(s2) and "tie_aware" not in json.dumps(s2)


def test_localization_source_reader_is_confined_to_the_reference_app_services():
    from replaysmith.workspace_api import lab_views
    assert lab_views._src_file("../../../etc/passwd") is None and lab_views._src_file("demo_shop/main.py") is None and lab_views._src_file("demo_shop/services/checkout_service.py") is not None


def test_live_run_has_no_fabricated_stored_views(tmp_path):
    c = TestClient(create_app(tmp_path / "runs"))
    rid = _live_run(c)
    assert c.get(f"/api/ui/analyses/{rid}/tests").json()["available"] is False
    assert c.get(f"/api/ui/analyses/{rid}/localization").json()["available"] is False
    a = c.get(f"/api/ui/analyses/{rid}/algorithms").json()
    assert a["necessity"]["available"] is False
    assert a["minimization"]["available"] is True and a["minimization"]["same_workflow"] == "same HAR hash as the canonical workflow"
    rep = c.get(f"/api/ui/analyses/{rid}/report").json()
    classes = {s["title"][:2]: s["class"] for s in rep["sections"]}
    assert classes["6."].startswith("Deferred") and classes["7."].startswith("Deferred") and classes["10"] == "Deferred"


def test_repair_and_delivery_are_deferred_and_never_show_secrets_or_patches(client):
    _open_all(client)
    r = client.get("/api/ui/analyses/ST-BUG001/repair").json()
    assert r["status"] == "deferred" and r["agent"]["provider"] == "none" and r["agent"]["attempts"] == [] and r["patch"]["available"] is False
    assert "Aider is not containerized" in r["sandbox"]["aider_runtime"]["details"] and "weaker" in r["sandbox"]["aider_runtime"]["details"].lower() and r["sandbox"]["monitoring"]["cpu"] == "not collected"
    assert r["budget"]["model_calls_made"] == 0 and r["budget"]["no_key_displayed"] is True
    rows = {x["study"]: x for x in r["budget"]["plan_costs"]["rows"]}
    assert rows["primary"]["worst_case"] == "INR 130.63" and rows["secondary"]["worst_case"] == "INR 26.13"
    d = client.get("/api/ui/analyses/ST-BUG001/delivery").json()
    assert d["real_pr"] is False and d["label"] == "DRY-RUN / MOCK" and d["pull_request"]["exists"] is False and d["approval"]["required"] is True and d["ci"]["runs"] == []
    assert "Test" in d["ci"]["steps"] and "Install" in d["ci"]["steps"]
    blob = json.dumps([r, d])
    assert "AIza" not in blob and "ghp_" not in blob and "GEMINI_API_KEY=" not in blob


def test_report_sections_classes_markdown_export_and_no_ground_truth(client):
    _open_all(client)
    j = client.get("/api/ui/analyses/ST-BUG001/report").json()
    assert len(j["sections"]) == 14 and j["sections"][-1]["title"].startswith("14.")
    assert j["sections"][9]["class"] == "Deferred" and "Experimental" in j["sections"][5]["class"]
    md = client.get("/api/ui/analyses/ST-BUG001/report?format=md")
    assert md.status_code == 200 and md.text.startswith("# ReplaySmith analysis ST-BUG001") and "attachment" in md.headers["content-disposition"]
    blob = (json.dumps(j) + md.text)
    for bad in ("known_defect", "defect_lines", "held_out", "heldout", "tie_aware", "BUGGY VARIANT"):
        assert bad not in blob
    assert any(e["path"].endswith("pipeline_results.json") or e["path"].endswith(".har") for e in j["evidence"])


def test_multi_line_seeded_annotation_is_hidden_as_a_block():
    from replaysmith.workspace_api import lab_views
    out = lab_views.hide_seeded_lines(["x = 1", "    # BUGGY VARIANT: first line", "    # rate (e.g., 200% instead of a flat 200", "    # This causes the discount to blow up", "    y = 2", "    # an ordinary comment"])
    assert out[0] == "x = 1" and out[4] == "    y = 2" and out[5] == "    # an ordinary comment"
    assert all("seeded-bug annotation hidden" in l for l in out[1:4]) and "200%" not in "\n".join(out)


def test_localization_view_hides_every_line_of_the_annotation_blocks(client):
    client.post("/api/ui/analyses/stored/BUG-001")
    j = client.get("/api/ui/analyses/ST-BUG001/localization").json()
    blob = json.dumps(j)
    for bad in ("instead of a flat", "blow up", "triggering an internal 500", "BUG-001 TRIGGERED"):
        assert bad not in blob, bad


def test_write_json_retries_when_windows_denies_the_rename_and_cleans_up(tmp_path, monkeypatch):
    import os as _os
    store = RunStore(tmp_path / "runs")
    target = tmp_path / "x.json"
    real, calls = _os.replace, {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 4:
            raise PermissionError("denied")
        return real(a, b)
    monkeypatch.setattr("replaysmith.workspace_api.runs.os.replace", flaky)
    store._write_json(target, {"a": 1})
    assert json.loads(target.read_text()) == {"a": 1} and calls["n"] == 4 and not list(tmp_path.glob("*.tmp"))
    monkeypatch.setattr("replaysmith.workspace_api.runs.os.replace", lambda a, b: (_ for _ in ()).throw(PermissionError("always")))
    with pytest.raises(PermissionError):
        store._write_json(target, {"a": 2})
    assert not list(tmp_path.glob("*.tmp"))
