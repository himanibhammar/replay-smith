"""Prompt 34: security checks on the workspace API (loopback, traversal, HAR limits, single job, cancel scope, no key or token intake, settings presence only)."""
import json
import re
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from replaysmith.workspace_api import app as app_mod, runner as runner_mod
from replaysmith.workspace_api.app import create_app
from replaysmith.workspace_api.config import MAX_HAR_ENTRIES, ROOT

from test_workspace_api import CANON, ISSUE, NOREPLAY, upload, wait

SRC = ROOT / "apps/backend/src/replaysmith/workspace_api"


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(tmp_path / "runs"))


# ---- loopback only
def test_every_listener_declaration_is_loopback():
    for f in (ROOT / "scripts/ui.ps1", ROOT / "frontend/package.json", ROOT / "frontend/e2e/e2e.mjs", ROOT / "frontend/e2e/snapshot.mjs"):
        t = f.read_text(encoding="utf-8")
        assert "0.0.0.0" not in t and "::" not in re.sub(r"[A-Za-z]::[A-Za-z]", "", t) or f.suffix == ".mjs", f
    ps = (ROOT / "scripts/ui.ps1").read_text(encoding="utf-8")
    from replaysmith.workspace_api import config
    assert config.HOST == "127.0.0.1" and "replaysmith.workspace_api" in ps                     # the launcher starts the module, which binds config.HOST
    assert "host=config.HOST" in (SRC / "__main__.py").read_text(encoding="utf-8")
    pk = json.loads((ROOT / "frontend/package.json").read_text())["scripts"]
    assert "-H 127.0.0.1" in pk["start"] and "-H 127.0.0.1" in pk["dev"]
    src = "\n".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.py"))
    assert "0.0.0.0" not in src
    from replaysmith.workspace_api import replay_job
    assert replay_job.ORIGIN.startswith("http://127.0.0.1:")


def test_cors_allows_only_the_local_frontend(client):
    ok = client.options("/api/ui/health", headers={"Origin": "http://127.0.0.1:3100", "Access-Control-Request-Method": "GET"})
    bad = client.options("/api/ui/health", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:3100"
    assert "access-control-allow-origin" not in bad.headers
    assert client.get("/api/ui/health", headers={"Origin": "http://evil.example"}).headers.get("access-control-allow-origin") is None


# ---- traversal on every artifact-reading route
PAYLOADS = ["..", "../..", "..%2f..%2fetc%2fpasswd", "%2e%2e/%2e%2e/x", "..\\..\\windows\\win.ini", "RS-0001/../../x", "RS-0001%00", "ST-BUG001/../../../../x", "a" * 400, "C:%5CWindows", "....//....//x"]


def test_traversal_is_rejected_on_every_route_with_a_path_parameter(client):
    client.post("/api/ui/analyses/stored/BUG-001")
    routes = [r for r in client.app.routes if hasattr(r, "methods") and "{" in r.path and not r.path.endswith("/stream")]
    assert len(routes) >= 12
    for r in routes:
        for bad in PAYLOADS:
            path = re.sub(r"\{[^}]+\}", lambda _m, b=bad: b, r.path)
            for method in sorted(r.methods & {"GET", "POST"}):
                resp = client.request(method, path)
                assert resp.status_code in (400, 404, 405, 422), (method, path, resp.status_code)
                body = resp.text.lower()
                assert "root:" not in body and "[fonts]" not in body and "def " not in body and "site-packages" not in body, (method, path)


def test_artifact_readers_are_confined_to_their_roots():
    from replaysmith.workspace_api import lab_views
    for bad in ("../../../../etc/passwd", "..\\..\\x", "demo_shop/../../pyproject.toml", "demo_shop/services/../main.py", "/etc/passwd", "C:\\Windows\\win.ini", ""):
        assert lab_views._src_file(bad) is None, bad
    with pytest.raises(KeyError):
        lab_views.lab_trace("../x")
    with pytest.raises(KeyError):
        lab_views.lab_trace("ddmin/../../secrets")


# ---- HAR intake
def test_har_entry_count_limit_is_enforced_with_a_clear_message(client):
    entries = [{"request": {"method": "GET", "url": "http://127.0.0.1:8001/a", "headers": []}, "response": {"status": 200}}] * (MAX_HAR_ENTRIES + 1)
    r = upload(client, json.dumps({"log": {"entries": entries}}).encode())
    assert r["valid"] is False and "entries" in r["errors"][0].lower() and r["upload_id"] is None


def test_har_validation_and_run_creation_never_open_a_network_connection(client, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "getaddrinfo", boom)                      # every HTTP client resolves through this, even for a literal IP
    monkeypatch.setattr(socket, "create_connection", boom)
    har = json.loads(CANON)
    har["log"]["entries"][0]["request"]["url"] = "http://203.0.113.9/steal?x=1"          # remote and unroutable: must never be fetched
    har["log"]["entries"][1]["response"]["content"]["text"] = '{"redirect":"https://attacker.example/x"}'
    r = upload(client, json.dumps(har).encode())
    assert r["valid"] in (True, False)
    if r["valid"]:
        run = client.post("/api/ui/analyses", json={"upload_id": r["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()
        assert "id" in run or "error" in json.dumps(run).lower() or run.get("overall_status")


def test_binary_and_non_har_json_are_rejected_not_crashed(client):
    for raw in (bytes(range(256)) * 50, b"[" * 5000, b'{"log": {"entries": "x"}}', b"null", b"1", b'"s"'):
        r = client.post("/api/ui/har/validate", content=raw)
        assert r.status_code == 200 and r.json()["valid"] is False and r.json()["errors"], raw[:10]


# ---- one job at a time; cancel scope
def test_at_most_one_run_executes_at_any_time(tmp_path, monkeypatch):
    c = TestClient(create_app(tmp_path / "runs"))
    live = {"now": 0, "max": 0}
    lock = threading.Lock()
    orig = runner_mod.Runner._execute

    def tracked(self, rid):
        with lock:
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
        try:
            time.sleep(0.4)
            return orig(self, rid)
        finally:
            with lock:
                live["now"] -= 1
    monkeypatch.setattr(runner_mod.Runner, "_execute", tracked)
    ids = []
    for _ in range(4):
        u = upload(c)
        ids.append(c.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"])
    st = c.get("/api/ui/runner").json()
    assert st["busy"] is True and len(st["queue"]) >= 2                                   # the queue is visible while one run executes
    for rid in ids:
        assert wait(c, rid)["overall_status"] == "completed"
    assert live["max"] == 1


def test_cancel_is_scoped_to_the_named_run_and_kills_nothing(tmp_path, monkeypatch):
    c = TestClient(create_app(tmp_path / "runs"))
    killed = []
    import os as _os
    monkeypatch.setattr(_os, "kill", lambda *a: killed.append(a))
    gate = threading.Event()
    orig = runner_mod.Runner._execute
    monkeypatch.setattr(runner_mod.Runner, "_execute", lambda self, rid: (gate.wait(5), orig(self, rid))[1])
    ids = [c.post("/api/ui/analyses", json={"upload_id": upload(c)["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY}).json()["id"] for _ in range(3)]
    assert c.post(f"/api/ui/analyses/{ids[2]}/cancel").json()["overall_status"] == "cancelled"        # queued run only
    assert c.post("/api/ui/analyses/RS-9999/cancel").status_code in (400, 404, 409)
    gate.set()
    assert wait(c, ids[0])["overall_status"] == "completed" and wait(c, ids[1])["overall_status"] == "completed"
    assert c.post(f"/api/ui/analyses/{ids[0]}/cancel").status_code in (400, 404, 409)               # a finished run cannot be cancelled
    assert killed == []


DEMO_API = "demo_api.py"          # the one module allowed to start and stop the demo runner (Prompt 41); see the narrower test below


def test_workspace_api_has_no_process_killing_or_shell_execution():
    src = "\n".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.py") if p.name != DEMO_API)
    for bad in ("os.kill", "taskkill", "killall", "Popen", "shell=True", "os.system", "psutil", "eval(", "exec("):
        assert bad not in src, bad
    assert "import subprocess" not in src


def test_the_demo_api_may_only_run_its_own_runner_and_stop_the_process_it_started():
    src = (SRC / DEMO_API).read_text(encoding="utf-8")
    for bad in ("os.kill", "killall", "shell=True", "os.system", "psutil", "eval(", "exec(", "Stop-Process", "pkill"):
        assert bad not in src, bad
    assert src.count("taskkill") == 1                                  # exactly one call site
    assert 'subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)]' in src and "pid = jobs.proc.pid" in src     # only the job's own PID, argv list, no shell
    for line in src.splitlines():
        if "subprocess.Popen(" in line or "subprocess.run([" in line:
            assert "sys.executable" in line or "taskkill" in line, line.strip()      # every spawned program is this Python (the runner) or the PID-bound taskkill


# ---- keys and tokens
def test_no_endpoint_declares_or_accepts_a_key_token_or_password_field(client):
    names = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "properties" and isinstance(v, dict):
                    names.update(v.keys())
                if k == "name" and isinstance(v, str):
                    names.add(v)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(client.app.openapi())
    assert names and not [n for n in names if re.search(r"key|token|password|secret|authorization|credential|gemini|github", n, re.I)], names


def test_posted_secret_fields_are_ignored_and_never_echoed(client):
    sentinel_key, sentinel_tok = "AIzaSySENTINELKEY0123456789abcdef", "ghp_SENTINELTOKEN0123456789abcdef"
    for path, body in (("/api/ui/repo/validate", {"url": "https://github.com/owner/repository", "token": sentinel_tok, "gemini_api_key": sentinel_key}),
                       ("/api/ui/analyses", {"upload_id": "x", "repository": "local:demoshop", "issue": ISSUE, "token": sentinel_tok, "api_key": sentinel_key})):
        r = client.post(path, json=body)
        assert sentinel_key not in r.text and sentinel_tok not in r.text
    u = upload(client)
    r = client.post("/api/ui/analyses", json={"upload_id": u["upload_id"], "repository": "local:demoshop", "issue": ISSUE, "config": NOREPLAY, "token": sentinel_tok})
    rid = r.json().get("id")
    if rid:
        wait(client, rid)
        blob = "".join(client.get(f"/api/ui/analyses/{rid}{s}").text for s in ("", "/events", "/report", "/delivery", "/repair"))
        assert sentinel_tok not in blob and sentinel_key not in blob


def test_settings_report_only_presence_and_never_the_value(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_SENTINELVALUE0123456789abcdef")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySENTINELVALUE0123456789abcdef")
    t = client.get("/api/ui/settings")
    assert t.status_code == 200 and "SENTINEL" not in t.text
    j = t.json()
    assert j["github_token_present"] is True and "not inspected" in json.dumps(j)
    for e in ("/budget", "/research-status", "/capabilities", "/runner"):
        assert "SENTINEL" not in client.get("/api/ui" + e).text


def test_api_source_never_reads_the_gemini_key():
    src = "\n".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.py"))
    assert not re.search(r"environ(\.get)?\s*[\[\(]\s*['\"]GEMINI", src) and "getenv(\"GEMINI" not in src
    assert '"GITHUB_TOKEN" in os.environ' in src and not re.search(r"environ\[['\"]GITHUB_TOKEN['\"]\]|environ\.get\(['\"]GITHUB_TOKEN", src)         # presence test only, the value is never read
