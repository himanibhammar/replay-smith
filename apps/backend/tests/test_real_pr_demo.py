"""scripts/real_pr_demo.ps1 against a LOCAL bare remote and a MOCKED GitHub API on loopback. Never contacts github.com."""
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "real_pr_demo.ps1"
FAKE_TOKEN = "FAKE-TOKEN-0123456789-ZZZ"
pytestmark = pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell required")

CHECKOUT = "line1\nbuggy = True\nline3\n"
PATCH = ("--- a/src/demo_shop/services/checkout_service.py\n+++ b/src/demo_shop/services/checkout_service.py\n"
         "@@ -1,3 +1,3 @@\n line1\n-buggy = True\n+buggy = False\n line3\n")


def git(cwd, *a):
    r = subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class Mock:
    def __init__(self, ci_states):
        self.calls, self.ci_states, self.polls = [], ci_states, 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def _send(self, obj, code=200):
                b = json.dumps(obj).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def _rec(self, body=None):
                outer.calls.append({"method": self.command, "path": self.path, "auth": self.headers.get("Authorization"), "body": body})

            def do_GET(self):
                self._rec()
                if self.path == "/repos/me/sandbox":
                    return self._send({"default_branch": "main", "archived": False})
                if "/check-runs" in self.path:
                    st = outer.ci_states[min(outer.polls, len(outer.ci_states) - 1)]; outer.polls += 1
                    return self._send({"check_runs": st})
                self._send({"message": "nope"}, 404)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0)); body = json.loads(self.rfile.read(n) or b"{}")
                self._rec(body)
                if self.path == "/repos/me/sandbox/pulls":
                    return self._send({"number": 7, "html_url": "http://localhost/pr/7", "state": "open", "head": {"sha": "x"}}, 201)
                self._send({"message": "nope"}, 404)

            do_PUT = do_DELETE = do_PATCH = lambda self: (self._rec(), self._send({"message": "unexpected"}, 405))

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self): self.srv.shutdown()


@pytest.fixture
def rig(tmp_path):
    bare = tmp_path / "sandbox.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    f = seed / "demo-shop" / "src" / "demo_shop" / "services" / "checkout_service.py"
    f.parent.mkdir(parents=True); f.write_text(CHECKOUT, encoding="utf-8", newline="\n")
    (seed / ".github" / "workflows").mkdir(parents=True); (seed / ".github" / "workflows" / "ci.yml").write_text("name: ci\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    git(seed, "config", "user.name", "t"); git(seed, "config", "user.email", "t@localhost"); git(seed, "config", "core.autocrlf", "false")
    git(seed, "add", "-A"); git(seed, "commit", "-q", "-m", "init"); git(seed, "remote", "add", "origin", str(bare)); git(seed, "push", "-q", "origin", "main")
    patch = tmp_path / "fix.patch"; patch.write_text(PATCH, encoding="utf-8", newline="\n")
    allow = tmp_path / "allow.txt"; allow.write_text("# sandbox\nme/sandbox\n", encoding="utf-8")
    return bare, patch, allow


def run(args, env_extra=None, token=True):
    env = {k: v for k, v in os.environ.items() if k not in ("REPLAYSMITH_GITHUB_TOKEN",)}
    if token:
        env["REPLAYSMITH_GITHUB_TOKEN"] = FAKE_TOKEN
    env.update(env_extra or {})
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=240, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def local_args(rig, mock, repo="me/sandbox", extra=()):
    bare, patch, allow = rig
    return ["-Repo", repo, "-Mode", "Real", "-LocalTest", "-RemoteUrl", str(bare), "-ApiBaseUrl", f"http://127.0.0.1:{mock.port}", "-AllowListFile", str(allow),
            "-FixPatch", str(patch), "-ConfirmRepoForTest", repo, "-PollSeconds", "0", "-MaxCiPolls", "4", *extra]


CI_PENDING = [{"status": "in_progress", "conclusion": None}]
CI_OK = [{"status": "completed", "conclusion": "success"}]
CI_BAD = [{"status": "completed", "conclusion": "failure"}]


def test_full_flow_against_local_remote_and_mock_api_opens_a_labelled_pr_and_never_merges(rig):
    mock = Mock([[], CI_PENDING, CI_OK])
    try:
        code, out = run(local_args(rig, mock))
    finally:
        mock.close()
    assert code == 0, out
    bare = rig[0]
    branches = git(bare, "branch", "--list", "replaysmith/demo-fix-*").split()
    assert len(branches) == 1
    assert "buggy = False" in git(bare, "show", f"{branches[0]}:demo-shop/src/demo_shop/services/checkout_service.py")
    assert "buggy = True" in git(bare, "show", "main:demo-shop/src/demo_shop/services/checkout_service.py")          # default branch untouched
    posts = [c for c in mock.calls if c["method"] == "POST"]
    assert len(posts) == 1 and posts[0]["path"] == "/repos/me/sandbox/pulls"
    b = posts[0]["body"]
    assert b["base"] == "main" and b["head"].startswith("replaysmith/demo-fix-") and b["head"] != "main"
    assert "human-authored control" in b["body"] and "NOT a model repair" in b["body"]
    assert {c["method"] for c in mock.calls} <= {"GET", "POST"}                                                      # never PUT/PATCH/DELETE (merge)
    assert not any("merge" in c["path"] for c in mock.calls)
    assert "CI poll 3/4 : success" in out and "never merges" in out
    assert FAKE_TOKEN not in out and all(c["auth"] == f"Bearer {FAKE_TOKEN}" for c in mock.calls)


def test_ci_failure_and_timeout_have_distinct_exit_codes(rig):
    for states, want in (([CI_BAD], 3), ([CI_PENDING], 4)):
        bare = rig[0]
        mock = Mock(states)
        try:
            code, out = run(local_args(rig, mock))
        finally:
            mock.close()
        assert code == want, out
        subprocess.run(["git", "-C", str(bare), "branch", "-q", "-D", *git(bare, "branch", "--list", "replaysmith/demo-fix-*").split()], check=False)


def test_dry_run_sends_nothing_and_needs_no_token(rig):
    code, out = run(["-Repo", "me/sandbox", "-AllowListFile", str(rig[2])], token=False)
    assert code == 0 and "DRY RUN" in out and "Nothing was sent anywhere" in out and "NOT set" in out


@pytest.mark.parametrize("mutate,needle", [
    ("no_token", "is not set"),
    ("not_allowlisted", "not in the allow-list"),
    ("wrong_confirm", "confirmation text did not match"),
    ("missing_patch", "fix patch not found"),
    ("bad_repo_format", "owner/name"),
])
def test_real_mode_refusals_touch_nothing(rig, mutate, needle):
    mock = Mock([CI_OK])
    try:
        args = local_args(rig, mock)
        token = True
        if mutate == "no_token": token = False
        if mutate == "not_allowlisted": rig[2].write_text("# nobody\n", encoding="utf-8")
        if mutate == "wrong_confirm": args[args.index("-ConfirmRepoForTest") + 1] = "me/other"
        if mutate == "missing_patch": args[args.index("-FixPatch") + 1] = str(rig[1].with_name("absent.patch"))
        if mutate == "bad_repo_format": args[1] = "not-a-repo"
        code, out = run(args, token=token)
    finally:
        mock.close()
    assert code == 2 and needle in out, out
    assert not [c for c in mock.calls if c["method"] == "POST"]
    assert git(rig[0], "branch", "--list", "replaysmith/demo-fix-*") == ""


def test_test_hooks_are_refused_without_localtest_and_non_loopback_is_refused(rig):
    mock = Mock([CI_OK])
    try:
        code, out = run(["-Repo", "me/sandbox", "-Mode", "Real", "-AllowListFile", str(rig[2]), "-RemoteUrl", str(rig[0])])
        assert code == 2 and "require -LocalTest" in out
        code, out = run(["-Repo", "me/sandbox", "-Mode", "Real", "-LocalTest", "-RemoteUrl", "https://github.com/me/sandbox.git", "-ApiBaseUrl", f"http://127.0.0.1:{mock.port}"])
        assert code == 2 and "must be a local path" in out
        code, out = run(["-Repo", "me/sandbox", "-Mode", "Real", "-LocalTest", "-RemoteUrl", str(rig[0]), "-ApiBaseUrl", "https://api.github.com"])
        assert code == 2 and "must be loopback" in out
    finally:
        mock.close()
    assert mock.calls == []


def test_script_source_never_calls_a_merge_endpoint_and_never_prints_the_token():
    src = SCRIPT.read_bytes().decode("utf-8-sig")        # a leading BOM written by an editor is harmless; everything after it must still be ASCII
    assert "/merge" not in src and "'PUT'" not in src and "'DELETE'" not in src and "auto_merge" not in src.lower().replace("never merges", "")
    assert "Write-Host $tokenValue" not in src and "Info $tokenValue" not in src
    assert src.isascii()


def test_default_allowlist_ships_empty():
    """The SHIPPED (committed) allow-list is empty. The owner's own working-copy edits are theirs and are never read by this test."""
    shipped = subprocess.run(["git", "-C", str(ROOT), "show", "HEAD:scripts/real_pr_allowlist.txt"], capture_output=True, text=True, encoding="utf-8")
    if shipped.returncode != 0:
        pytest.skip("not a git checkout with a committed allow-list")
    lines = [l.strip() for l in shipped.stdout.splitlines() if l.strip() and not l.startswith("#")]
    assert lines == []


@pytest.mark.skipif(not (ROOT / "storage/benchmarks/ground_truth/BUG-001/patches/correct_fix.patch").exists(), reason="evaluator-only ground truth not present")
def test_real_bug001_fix_applies_under_the_demo_shop_directory(tmp_path):
    work = tmp_path / "repo"; dest = work / "demo-shop" / "src" / "demo_shop" / "services"; dest.mkdir(parents=True)
    shutil.copy2(ROOT / "demo-shop/src/demo_shop/services/checkout_service.py", dest / "checkout_service.py")
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    r = subprocess.run(["git", "-C", str(work), "apply", "--check", "--directory=demo-shop", str(ROOT / "storage/benchmarks/ground_truth/BUG-001/patches/correct_fix.patch")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
