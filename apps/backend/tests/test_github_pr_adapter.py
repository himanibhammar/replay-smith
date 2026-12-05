"""GitHubPRAdapter: dry-run default, local bare remote only, mocked API. No network, no tokens."""
import subprocess
from pathlib import Path

import pytest

from replaysmith.engine.delivery.github_pr import DeliveryRefused, GitHubPRAdapter, MockGitHubAPI


def git(cwd, *a):
    r = subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def rig(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    work = tmp_path / "work"
    (work / "src" / "demo_shop").mkdir(parents=True)
    (work / "src" / "demo_shop" / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    git(work, "config", "user.name", "t"); git(work, "config", "user.email", "t@localhost"); git(work, "config", "core.autocrlf", "false")
    git(work, "add", "-A"); git(work, "commit", "-q", "-m", "init")
    git(work, "remote", "add", "origin", str(bare))
    git(work, "push", "-q", "origin", "main")
    return work, bare


GOOD = ("diff --git a/src/demo_shop/calc.py b/src/demo_shop/calc.py\n--- a/src/demo_shop/calc.py\n+++ b/src/demo_shop/calc.py\n"
        "@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n")
OUT_OF_SCOPE = GOOD.replace("src/demo_shop/calc.py", ".github/workflows/x.yml")


def test_dry_run_is_default_and_changes_nothing(rig):
    work, bare = rig
    api = MockGitHubAPI()
    ad = GitHubPRAdapter(work, api=api)
    assert ad.dry_run is True
    plan = ad.deliver(GOOD, branch="fix/add", title="Fix add")
    assert plan.dry_run and not plan.pushed and plan.commit is None and plan.pr is None
    assert plan.inspector_verdict != "FAIL" and plan.applies_cleanly and api.calls == []
    assert git(work, "branch", "--show-current") == "main"
    assert git(work, "status", "--porcelain") == ""
    assert "fix/add" not in git(bare, "branch", "-a")


def test_real_mode_pushes_to_local_bare_and_calls_mock_api(rig):
    work, bare = rig
    api = MockGitHubAPI()
    plan = GitHubPRAdapter(work, api=api, dry_run=False).deliver(GOOD, branch="fix/add", title="Fix add", body="b")
    assert plan.pushed and plan.commit and plan.pr["mock"] is True
    assert git(bare, "rev-parse", "fix/add") == plan.commit
    assert len(api.calls) == 1 and api.calls[0]["head"] == "fix/add" and api.calls[0]["base"] == "main"
    assert "return a + b" in git(bare, "show", "fix/add:src/demo_shop/calc.py")


def test_no_api_means_push_only(rig):
    work, _ = rig
    plan = GitHubPRAdapter(work, dry_run=False).deliver(GOOD, branch="fix/add", title="t")
    assert plan.pushed and plan.pr is None and any("no pull request" in n for n in plan.notes)


@pytest.mark.parametrize("url", ["https://github.com/o/r.git", "git@github.com:o/r.git", "ssh://git@github.com/o/r"])
def test_non_local_remote_refused_even_in_dry_run(rig, url):
    work, _ = rig
    git(work, "remote", "set-url", "origin", url)
    with pytest.raises(DeliveryRefused):
        GitHubPRAdapter(work).deliver(GOOD, branch="fix/add", title="t")
    with pytest.raises(DeliveryRefused):
        GitHubPRAdapter(work, dry_run=False, api=MockGitHubAPI()).deliver(GOOD, branch="fix/add", title="t")


def test_inspector_fail_blocks_everything(rig):
    work, bare = rig
    api = MockGitHubAPI()
    plan = GitHubPRAdapter(work, api=api, dry_run=False).deliver(OUT_OF_SCOPE, branch="fix/add", title="t")
    assert plan.inspector_verdict == "FAIL" and not plan.pushed and api.calls == []
    assert git(work, "branch", "--show-current") == "main"


def test_unsafe_branch_names_rejected(rig):
    work, _ = rig
    for b in ("../x", "-rf", "a b", "x..y", ""):
        with pytest.raises(DeliveryRefused):
            GitHubPRAdapter(work).deliver(GOOD, branch=b, title="t")


def test_module_never_reads_credentials_or_settings():
    src = Path(__import__("replaysmith.engine.delivery.github_pr", fromlist=["x"]).__file__).read_text(encoding="utf-8")
    for needle in ("GITHUB_APP", "GITHUB_TOKEN", "os.environ", "getenv", "requests", "urllib", "httpx", "core.config"):
        assert needle not in src
