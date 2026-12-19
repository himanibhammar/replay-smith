"""Seeded TaskBoard workload generator: 10 workflows per bug, recorded from a live BUGGY TaskBoard (genuine responses).

Each bug has a fixed essential sequence (the trigger and its prerequisites) at randomized positions among irrelevant requests:
  TB-001  create tasks, archive one (trigger), GET project summary  -> 500 integrity failure (symptom)
  TB-002  create task, assign, comment, delete the only comment, reassign (trigger), GET task -> 500 (symptom)
  TB-003  4 task creations succeed, the 5th (valid) creation -> 429 (symptom; HTTP-class)
Path ids come from earlier responses (dynamic references), so the HARs contain real value flows. `needs` is evaluator-side ground truth.
Recording hits a TaskBoard started on --port (default 8011); the HAR URLs carry localhost:8001 (the only replay-authorized origin).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import taskboard_validate as tv                        # noqa: E402  (workspace builder with the bug injected)

API = "/api/v1"
RECORDED_HOST = "http://localhost:8001"
PW = "AlicePass123!"
BUG_FILES = {"TB-001": "TB_001_inject.patch", "TB-002": "TB_002_inject.patch", "TB-003": "TB_003_inject.patch"}


def S(key, method, path, body=None, role="noise", needs=("login",), auth=True):
    return {"key": key, "method": method, "path": path, "body": body, "role": role, "needs": list(needs), "auth": auth}


def reads(rng, n, tag):
    pool = [f"{API}/auth/me", f"{API}/projects", f"{API}/users", f"{API}/projects/1", f"{API}/projects/1/tasks"]
    return [S(f"read_{tag}{i}", "GET", rng.choice(pool)) for i in range(n)]


def build(bug: str, seed: int):
    rng = random.Random(seed)
    login = S("login", "POST", f"{API}/auth/login", {"email": "alice@example.com", "password": PW}, role="login", needs=(), auth=False)
    ess: list = []
    units: list = []                                           # each unit is an ordered block of irrelevant requests
    if bug == "TB-001":
        k = rng.randint(3, 5)
        tasks = [S(f"task{i}", "POST", f"{API}/projects/1/tasks", {"title": f"task {i}"}, role="essential") for i in range(k)]
        j = rng.randrange(k)
        ess = tasks + [S("archive", "POST", f"{API}/tasks/{{ref:task{j}}}/archive", role="trigger", needs=("login", f"task{j}")), S("summary", "GET", f"{API}/projects/1/summary", role="symptom")]
        for i in range(rng.randint(0, 2)):
            t = rng.randrange(k)
            units.append([S(f"patch{i}", "PATCH", f"{API}/tasks/{{ref:task{t}}}", {"title": f"renamed {i}"}, needs=("login", f"task{t}"))])
        for i in range(rng.randint(0, 2)):
            t = rng.randrange(k)
            units.append([S(f"comment{i}", "POST", f"{API}/tasks/{{ref:task{t}}}/comments", {"text": f"note {i}"}, needs=("login", f"task{t}"))])
    elif bug == "TB-002":
        ess = [S("taskA", "POST", f"{API}/projects/1/tasks", {"title": "target task"}, role="essential"),
               S("assign1", "PUT", f"{API}/tasks/{{ref:taskA}}/assignee", {"user_id": 3}, role="essential", needs=("login", "taskA")),
               S("commentA", "POST", f"{API}/tasks/{{ref:taskA}}/comments", {"text": "working on it"}, role="essential", needs=("login", "taskA")),
               S("delcomment", "DELETE", f"{API}/comments/{{ref:commentA}}", role="essential", needs=("login", "commentA")),
               S("reassign", "PUT", f"{API}/tasks/{{ref:taskA}}/assignee", {"user_id": rng.choice([2, 3])}, role="trigger", needs=("login", "taskA")),
               S("getA", "GET", f"{API}/tasks/{{ref:taskA}}", role="symptom", needs=("login", "taskA"))]
        for i in range(rng.randint(1, 3)):                    # other tasks with their own (kept) comments and assignments
            u = [S(f"other{i}", "POST", f"{API}/projects/1/tasks", {"title": f"other {i}"})]
            if rng.random() < .7:
                u.append(S(f"ocomment{i}", "POST", f"{API}/tasks/{{ref:other{i}}}/comments", {"text": "fyi"}, needs=("login", f"other{i}")))
            if rng.random() < .5:
                u.append(S(f"oassign{i}", "PUT", f"{API}/tasks/{{ref:other{i}}}/assignee", {"user_id": 3}, needs=("login", f"other{i}")))
            units.append(u)
    else:  # TB-003: alice's tasks in project 1 are exactly the five essential creations; everything else is in another project or read-only
        ess = [S(f"task{i}", "POST", f"{API}/projects/1/tasks", {"title": f"task {i}"}, role="essential" if i < 4 else "symptom") for i in range(5)]
        if rng.random() < .8:
            u = [S("proj2", "POST", f"{API}/projects", {"name": f"Side project {rng.randint(1, 99)}"})]
            u += [S(f"p2task{i}", "POST", f"{API}/projects/{{ref:proj2}}/tasks", {"title": f"side {i}"}, needs=("login", "proj2")) for i in range(rng.randint(1, 3))]
            units.append(u)
        for i in range(rng.randint(0, 2)):
            t = rng.randrange(4)
            units.append([S(f"patch{i}", "PATCH", f"{API}/tasks/{{ref:task{t}}}", {"title": f"renamed {i}"}, needs=("login", f"task{t}"))])
    units += [[r] for r in reads(rng, rng.randint(2, 9), "r")]
    rng.shuffle(units)
    result = list(ess)
    for u in units:
        keys = [x["key"] for x in result]
        lo = max([keys.index(n) for n in u[0]["needs"] if n in keys] + [-1]) + 1
        hi = len(result) - 1                                  # strictly before the symptom, which stays last
        pos = rng.randint(lo, max(lo, hi))
        result[pos:pos] = u
    return [login] + result


def record(steps, base_url: str, out: Path):
    token, ids, entries, statuses = None, {}, [], []
    with httpx.Client(base_url=base_url, timeout=30.0) as c:
        for st in steps:
            path = st["path"]
            while "{ref:" in path:
                a = path.index("{ref:"); b = path.index("}", a)
                path = path[:a] + str(ids[path[a + 5:b]]) + path[b + 1:]
            hdrs = {"Content-Type": "application/json"} if st["body"] is not None else {}
            if st["auth"] and token:
                hdrs["Authorization"] = f"Bearer {token}"
            body = json.dumps(st["body"]) if st["body"] is not None else None
            t0 = time.monotonic(); started = dt.datetime.now(dt.timezone.utc).isoformat()
            r = c.request(st["method"], path, headers=hdrs, content=body)
            ms = int((time.monotonic() - t0) * 1000)
            try:
                d = r.json().get("data")
                if isinstance(d, dict) and d.get("access_token"):
                    token = d["access_token"]
                if st["method"] == "POST" and isinstance(d, dict) and "id" in d:
                    ids[st["key"]] = d["id"]
            except Exception:
                pass
            statuses.append(r.status_code)
            entries.append({"startedDateTime": started, "time": ms,
                            "request": {"method": st["method"], "url": RECORDED_HOST + path, "httpVersion": "HTTP/1.1",
                                        "headers": [{"name": k, "value": v} for k, v in hdrs.items()], "queryString": [], "cookies": [], "headersSize": -1,
                                        "bodySize": len(body or ""), **({"postData": {"mimeType": "application/json", "text": body}} if body else {})},
                            "response": {"status": r.status_code, "statusText": r.reason_phrase, "httpVersion": "HTTP/1.1", "headers": [{"name": "Content-Type", "value": "application/json"}],
                                         "cookies": [], "content": {"size": len(r.text), "mimeType": "application/json", "text": r.text}, "redirectURL": "", "headersSize": -1, "bodySize": len(r.text)},
                            "cache": {}, "timings": {"send": 0, "wait": ms, "receive": 0}})
    out.write_text(json.dumps({"log": {"version": "1.2", "creator": {"name": "replaysmith-taskboard-workload", "version": "1.0"}, "entries": entries}}, indent=1), encoding="utf-8")
    return statuses


def serve(ws: Path, port: int, regime: str = "sequential"):
    env = {**os.environ, "PYTHONPATH": str(ws / "src"), "TASKBOARD_DB": ":memory:", "ENVIRONMENT": "testing"}
    target = "task_board.main:app"
    if regime == "opaque":                                  # optional recording-time wrapper (no app edit); see scripts/opaque_asgi.py
        env["PYTHONPATH"] = str(ws / "src") + os.pathsep + str(ROOT / "scripts"); env["RS_APP"] = "taskboard"; target = "opaque_asgi:app"
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", target, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], env=env, cwd=ws)
    for _ in range(80):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200:
                return p
        except Exception:
            time.sleep(0.25)
    p.terminate()
    raise RuntimeError("TaskBoard did not start")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="storage/research/taskboard/workloads")
    ap.add_argument("--per-bug", type=int, default=10)
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--seed-base", type=int, default=52000)
    ap.add_argument("--id-regime", choices=["sequential", "opaque"], default="sequential",
                    help="sequential = the app's small autoincrement ids (default, unchanged); opaque = large non-colliding ids (recording only)")
    a = ap.parse_args()
    out = ROOT / a.out; out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for bi, bug in enumerate(tv.BUGS):
        for i in range(a.per_bug):
            seed = a.seed_base + bi * 100 + i
            steps = build(bug, seed)
            ws = tv.workspace(); tv.apply(ws, tv.APP / "benchmarks" / "injected" / BUG_FILES[bug])
            proc = serve(ws, a.port, a.id_regime)
            try:
                har = out / f"{bug}_w{i:02d}_seed{seed}.har"
                st = record(steps, f"http://127.0.0.1:{a.port}", har)
            finally:
                proc.terminate(); proc.wait(10)
                import shutil; shutil.rmtree(ws, ignore_errors=True)
            fail_idx = [k for k, s in enumerate(st) if s >= 400]
            ok = fail_idx == [len(steps) - 1] and steps[-1]["role"] == "symptom"
            manifest.append({"bug": bug, "seed": seed, "id_regime": a.id_regime, "har": har.name, "length": len(steps), "statuses_ok": ok, "failing_step": fail_idx,
                             "failing_status": st[fail_idx[0]] if fail_idx else None, "har_sha256": hashlib.sha256(har.read_bytes()).hexdigest(),
                             "steps": [{"i": k, "key": s["key"], "method": s["method"], "role": s["role"], "needs": s["needs"]} for k, s in enumerate(steps)]})
            print(f"{bug} seed {seed} len {len(steps):>2} statuses fail at {fail_idx} ({st[fail_idx[0]] if fail_idx else '-'}) {'OK' if ok else 'BAD'}", flush=True)
    (out / "workloads.json").write_text(json.dumps({"workloads": manifest}, indent=1))


if __name__ == "__main__":
    main()
