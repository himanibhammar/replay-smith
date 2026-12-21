"""Local rehearsal of the PR flow. NO network: the "remote" is a bare git repository in the temp directory and the "GitHub API" is a mock on 127.0.0.1.

    python -m replaysmith.demo.pr_rehearsal --run-dir storage/demo/rehearsal/pr-hb002

It builds the buggy demo-shop-l workspace, publishes it as the unprotected base branch ``demo-base-<scenario>`` of a local bare repository, then drives
``scripts/real_pr_demo.ps1 -Package`` in dry-run, stage Test (commit 1: the regression test, CI expected RED) and stage Fix (commit 2: the model patch, CI expected GREEN).
"Sandbox-equivalent tests" are run locally: the synthesized regression test against the tree that would be pushed, started before the script (to set the mock CI state)
and again against the tree that was actually pushed (to confirm). Nothing is pushed anywhere else; no model is called; the key is never read."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

FAKE_TOKEN = "LOCAL-REHEARSAL-NOT-A-REAL-TOKEN"
CI_YML = """name: ci
on: [pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - run: pip install -e ".[dev]"
      - name: start the app and run the regression tests
        env:
          # public seed test credentials of the demo application itself (demo_shop/seed.py); not real accounts
          DEMOSHOP_PASSWORD: AlicePassword123!
          DEMOSHOP_ADMIN_PASSWORD: AdminPassword123!
          DATABASE_URL: sqlite+aiosqlite:///./ci.db
          TARGET_BASE_URL: http://127.0.0.1:8031
        run: |
          python -m uvicorn demo_shop.main:app --host 127.0.0.1 --port 8031 --log-level warning &
          for i in $(seq 1 40); do curl -sf http://127.0.0.1:8031/api/v1/products >/dev/null && break; sleep 1; done
          python -m pytest tests/regression -q
"""
BUG_IDS = {"hb002": "HB-002", "hb004": "HB-004"}


def build_seed(root: Path, scenario: str, ws: Path, seed: Path) -> None:
    """The base tree: demo-shop-l with the scenario's defect injected, plus the CI workflow. No git metadata."""
    from replaysmith.engine.validation.v5_registry import V5_BUGS
    from replaysmith.engine.validation.v5_workspace import build_v5_workspace
    spec = V5_BUGS[BUG_IDS[scenario]]
    build_v5_workspace(ws, root, bug_patch=root / spec.inject_patch, bug_id=BUG_IDS[scenario])
    shutil.copytree(ws, seed, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache"))
    (seed / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (seed / ".github" / "workflows" / "ci.yml").write_text(CI_YML, encoding="utf-8", newline="\n")


def git(cwd: Path, *a: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(f"git {a[0]} failed: {r.stderr.strip()}")
    return r.stdout.strip()


class MockApi:
    def __init__(self) -> None:
        self.calls: list = []
        self.ci: list = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _send(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                outer.calls.append((self.command, self.path))
                if self.path == "/repos/local/sandbox":
                    return self._send({"default_branch": "main", "archived": False})
                if "/check-runs" in self.path:
                    return self._send({"check_runs": outer.ci})
                self._send({"message": "nope"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0)); body = json.loads(self.rfile.read(n) or b"{}")
                outer.calls.append((self.command, self.path, body.get("base"), body.get("head")))
                if self.path == "/repos/local/sandbox/pulls":
                    return self._send({"number": 1, "html_url": "http://localhost/local/sandbox/pull/1", "state": "open"}, 201)
                self._send({"message": "nope"}, 404)

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()


def regression_result(tree: Path, test_rel: str) -> dict:
    """Start the app from ``tree/src`` and run the committed regression test against it (the sandbox CI step, locally)."""
    from replaysmith.engine.validation.runners import run_target, run_test_file
    with run_target(tree, False) as base:
        o = run_test_file(tree / test_rel, base, tree, False)
    return {"passed": o.passed, "failed": o.failed, "errors": o.errors, "verdict": "GREEN" if o.failed == 0 and o.errors == 0 and o.passed > 0 else "RED"}


def run_script(root: Path, args: list, token: bool = True) -> tuple:
    env = {k: v for k, v in os.environ.items() if k != "REPLAYSMITH_GITHUB_TOKEN"}
    if token:
        env["REPLAYSMITH_GITHUB_TOKEN"] = FAKE_TOKEN
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "scripts" / "real_pr_demo.ps1"), *args], capture_output=True, text=True,
                       env=env, timeout=300, stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", help="a demo run directory that contains pr/plan.json")
    ap.add_argument("--emit-base", help="only write the base tree (defect injected + CI workflow) to this NEW directory, with no git metadata and no network")
    ap.add_argument("--scenario", choices=sorted(BUG_IDS), default="hb002")
    a = ap.parse_args(argv)
    from replaysmith.demo.e2e import repo_root
    root = repo_root()
    if a.emit_base:
        dest = Path(a.emit_base)
        if dest.exists():
            print(f"refused: {dest} already exists", file=sys.stderr)
            return 2
        scratch = Path(tempfile.mkdtemp(prefix="rs_emit_base_"))
        build_seed(root, a.scenario, scratch / "ws", dest)
        shutil.rmtree(scratch, ignore_errors=True)
        print(f"base tree for {a.scenario} written to {dest} ({sum(1 for _ in dest.rglob('*') if _.is_file())} files). Nothing was pushed.")
        return 0
    if not a.run_dir:
        ap.error("--run-dir is required unless --emit-base is given")
    pkg = Path(a.run_dir).resolve() / "pr"
    plan = json.loads((pkg / "plan.json").read_text(encoding="utf-8"))
    scenario = plan["scenario"]
    tmp = Path(tempfile.mkdtemp(prefix="rs_pr_rehearsal_"))
    base_branch = f"demo-base-{scenario}"
    test_rel = plan["commits"][0]["add"][0]["dest"]
    out: dict = {"remote": "local bare repository (temp directory)", "api": "mock on 127.0.0.1", "branch": plan["branch"], "base_branch": base_branch}

    print(f"== build the buggy workspace and publish it as '{base_branch}' of a local bare repository")
    ws, seed = tmp / "ws", tmp / "seed"
    build_seed(root, scenario, ws, seed)
    bare = tmp / "sandbox.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", base_branch, str(seed)], check=True)
    for k, v in (("user.name", "rehearsal"), ("user.email", "noreply@localhost"), ("core.autocrlf", "false")):
        git(seed, "config", k, v)
    git(seed, "add", "-A"); git(seed, "commit", "-q", "-m", f"base: demo-shop-l with the {scenario} defect injected, plus a CI template")
    git(seed, "remote", "add", "origin", str(bare)); git(seed, "push", "-q", "origin", base_branch)
    git(seed, "push", "-q", "origin", f"{base_branch}:main")
    base_sha = git(bare, "rev-parse", base_branch)
    print(f"   base {base_branch} = {base_sha[:10]} ({len(git(seed, 'ls-files').splitlines())} files); main = same commit")

    allow = tmp / "allow.txt"
    allow.write_text("local/sandbox\n", encoding="utf-8")
    mock = MockApi()
    common = ["-Repo", "local/sandbox", "-AllowListFile", str(allow), "-Package", str(pkg), "-BaseBranch", base_branch]
    real = ["-Mode", "Real", "-LocalTest", "-RemoteUrl", str(bare), "-ApiBaseUrl", f"http://127.0.0.1:{mock.port}", "-ConfirmRepoForTest", "local/sandbox",
            "-ConfirmPhraseForTest", "PUSH TO SANDBOX", "-PollSeconds", "0", "-MaxCiPolls", "2"]
    try:
        print("\n== 1. dry run (default mode, no token, no network)")
        code, txt = run_script(root, common, token=False)
        print(txt); out["dry_run_exit"] = code
        assert code == 0 and not mock.calls

        print("\n== 2. what CI would say, computed locally on the trees that will be pushed")
        t_only = tmp / "tree_test"
        shutil.copytree(ws, t_only, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        (t_only / test_rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(pkg / "regression_test.py", t_only / test_rel)
        pre_test = regression_result(t_only, test_rel)
        t_fix = tmp / "tree_fix"
        shutil.copytree(t_only, t_fix)
        subprocess.run(["git", "apply", str(pkg / "patch.diff")], cwd=t_fix, check=True, capture_output=True)
        pre_fix = regression_result(t_fix, test_rel)
        print(f"   commit 1 tree (base + regression test): {pre_test}")
        print(f"   commit 2 tree (+ model patch)         : {pre_fix}")
        out["local_ci_before_push"] = {"after_commit_1": pre_test, "after_commit_2": pre_fix}

        print("\n== 3. real-push mode, stage Test (commit 1 only) against the local bare remote")
        mock.ci = [{"status": "completed", "conclusion": "failure" if pre_test["verdict"] == "RED" else "success"}]
        code, txt = run_script(root, common + real + ["-Stage", "Test"])
        print(txt); out["stage_test_exit"] = code

        print("\n== 4. real-push mode, stage Fix (commit 2) onto the same branch")
        mock.ci = [{"status": "completed", "conclusion": "success" if pre_fix["verdict"] == "GREEN" else "failure"}]
        code2, txt2 = run_script(root, common + real + ["-Stage", "Fix", "-BranchName", plan["branch"]])
        print(txt2); out["stage_fix_exit"] = code2

        print("\n== 5. what the remote holds")
        log = git(bare, "log", "--format=%h %s", f"{base_branch}..{plan['branch']}")
        print(log)
        out["commits"] = log.splitlines()
        out["commit_1_files"] = git(bare, "show", "--name-only", "--format=", f"{plan['branch']}~1").split()
        out["commit_2_files"] = git(bare, "show", "--name-only", "--format=", f"{plan['branch']}").split()
        print("   commit 1 files:", out["commit_1_files"], "| commit 2 files:", out["commit_2_files"])
        out["base_untouched"] = git(bare, "rev-parse", base_branch) == base_sha and git(bare, "rev-parse", "main") == base_sha
        print("   base branch and main unchanged:", out["base_untouched"])
        out["api_calls"] = [list(c) for c in mock.calls]
        print("   API calls:", out["api_calls"])

        print("\n== 6. confirm on the PUSHED trees (clone each commit, run the regression test)")
        chk = tmp / "chk"
        subprocess.run(["git", "clone", "-q", str(bare), str(chk)], check=True)
        git(chk, "checkout", "-q", f"origin/{plan['branch']}~1")
        out["pushed_commit_1"] = regression_result(chk, test_rel)
        git(chk, "checkout", "-q", f"origin/{plan['branch']}")
        out["pushed_commit_2"] = regression_result(chk, test_rel)
        print(f"   pushed commit 1: {out['pushed_commit_1']}\n   pushed commit 2: {out['pushed_commit_2']}")
    finally:
        mock.close()
    ok = (out.get("stage_test_exit") == 0 and out.get("stage_fix_exit") == 0 and out["pushed_commit_1"]["verdict"] == "RED" and out["pushed_commit_2"]["verdict"] == "GREEN"
          and out["base_untouched"] and len(out["commits"]) == 2)
    out["rehearsal"] = "PASS" if ok else "FAIL"
    (Path(a.run_dir) / "pr_rehearsal.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("\nRESULT:", out["rehearsal"], "(local bare remote and mock API only; nothing left this machine)")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
