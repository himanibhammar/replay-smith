"""GitHubPRAdapter: turn an inspected patch into a branch + pull-request request.

Safety model (Prompt 27C): dry-run is the default; the only push target allowed is a *local* path or file:// remote; the
GitHub API is an injected object (tests use MockGitHubAPI); this module never reads application settings, environment
tokens or any credential, and has no network client of its own.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol

from replaysmith.engine.validation.patch_inspector import PatchInspector, PatchPolicy

_LOCAL_REMOTE = re.compile(r"^(file://|[A-Za-z]:[\\/]|/|\.{1,2}[\\/])")
_BRANCH_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")


class DeliveryRefused(RuntimeError):
    """Raised when a delivery step would violate the local-only / inspected-only policy."""


class GitHubAPI(Protocol):
    def create_pull_request(self, *, owner: str, repo: str, title: str, head: str, base: str, body: str) -> dict: ...


class MockGitHubAPI:
    """Records calls; returns a deterministic fake PR. Performs no I/O."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def create_pull_request(self, *, owner, repo, title, head, base, body) -> dict:
        call = {"owner": owner, "repo": repo, "title": title, "head": head, "base": base, "body": body}
        self.calls.append(call)
        return {"number": len(self.calls), "state": "open", "mock": True, "head": head, "base": base}


@dataclass
class PRPlan:
    branch: str
    base: str
    title: str
    body: str
    files: list[str]
    inspector_verdict: str
    applies_cleanly: bool
    dry_run: bool
    pushed: bool = False
    commit: Optional[str] = None
    pr: Optional[dict] = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _git(repo: Path, *args: str, input_text: Optional[str] = None) -> subprocess.CompletedProcess:
    # bytes in/out: text-mode stdin would rewrite line endings on Windows and corrupt the patch
    r = subprocess.run(["git", "-C", str(repo), *args], input=input_text.encode("utf-8") if input_text is not None else None,
                       capture_output=True, timeout=60)
    return subprocess.CompletedProcess(r.args, r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))


class GitHubPRAdapter:
    def __init__(self, repo_dir: Path, *, remote: str = "origin", api: Optional[GitHubAPI] = None, dry_run: bool = True,
                 owner: str = "local-owner", repo_name: str = "local-repo", policy: Optional[PatchPolicy] = None) -> None:
        self.repo_dir, self.remote, self.api, self.dry_run = Path(repo_dir), remote, api, dry_run
        self.owner, self.repo_name = owner, repo_name
        self.inspector = PatchInspector(policy)

    # -- guards -----------------------------------------------------------------------------------------------
    def remote_url(self) -> str:
        r = _git(self.repo_dir, "remote", "get-url", self.remote)
        if r.returncode != 0:
            raise DeliveryRefused(f"remote {self.remote!r} is not configured")
        return r.stdout.strip()

    def _assert_local_remote(self) -> str:
        url = self.remote_url()
        if not _LOCAL_REMOTE.match(url):
            raise DeliveryRefused(f"refusing to push to non-local remote {url!r}")
        return url

    # -- main entry -------------------------------------------------------------------------------------------
    def deliver(self, patch_text: str, *, branch: str, title: str, body: str = "", base: str = "main") -> PRPlan:
        if not _BRANCH_OK.match(branch) or ".." in branch:
            raise DeliveryRefused(f"unsafe branch name {branch!r}")
        report = self.inspector.inspect(patch_text, self.repo_dir)
        files = sorted({ln[6:].strip() for ln in patch_text.splitlines() if ln.startswith("+++ b/")})
        plan = PRPlan(branch=branch, base=base, title=title, body=body, files=files, inspector_verdict=report.verdict,
                      applies_cleanly=report.check("applies_cleanly").verdict == "PASS", dry_run=self.dry_run)
        if report.verdict == "FAIL":
            plan.notes.append("refused: PatchInspector verdict FAIL; nothing was changed")
            return plan
        self._assert_local_remote()          # validated even in dry-run so a bad config is caught early
        if self.dry_run:
            plan.notes.append("dry-run: no branch, commit, push or API call was made")
            return plan

        if _git(self.repo_dir, "checkout", "-b", branch).returncode != 0:
            raise DeliveryRefused(f"cannot create branch {branch!r}")
        ap = _git(self.repo_dir, "apply", "--index", "-", input_text=patch_text)
        if ap.returncode != 0:
            raise DeliveryRefused(f"patch did not apply: {ap.stderr.strip()[:200]}")
        cm = _git(self.repo_dir, "-c", "user.name=ReplaySmith", "-c", "user.email=replaysmith@localhost",
                  "commit", "-m", title)
        if cm.returncode != 0:
            raise DeliveryRefused(f"commit failed: {cm.stderr.strip()[:200]}")
        plan.commit = _git(self.repo_dir, "rev-parse", "HEAD").stdout.strip()
        self._assert_local_remote()
        pu = _git(self.repo_dir, "push", self.remote, branch)
        if pu.returncode != 0:
            raise DeliveryRefused(f"push to local remote failed: {pu.stderr.strip()[:200]}")
        plan.pushed = True
        if self.api is None:
            plan.notes.append("pushed to local remote; no API configured so no pull request was opened")
        else:
            plan.pr = self.api.create_pull_request(owner=self.owner, repo=self.repo_name, title=title, head=branch,
                                                   base=base, body=body)
        return plan
