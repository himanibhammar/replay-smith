"""CIStatusMonitor: bounded polling of check runs for a ref through an injected client (mocked in tests; no network here)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

SUCCESS, FAILURE, PENDING, NO_CHECKS, TIMEOUT = "success", "failure", "pending", "no_checks", "timeout"
_BAD = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
_OK = {"success", "neutral", "skipped"}


class CIClient(Protocol):
    def list_check_runs(self, *, owner: str, repo: str, ref: str) -> list[dict]: ...


class MockCIClient:
    """Plays back a scripted sequence of check-run lists, one per call; repeats the last when exhausted."""

    def __init__(self, script: list[list[dict]]) -> None:
        self.script, self.calls = script, 0

    def list_check_runs(self, *, owner, repo, ref) -> list[dict]:
        out = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        return out


@dataclass
class CIStatus:
    state: str
    polls: int
    runs: list[dict] = field(default_factory=list)
    failing: list[str] = field(default_factory=list)


def classify(runs: list[dict]) -> str:
    if not runs:
        return NO_CHECKS
    if any(r.get("status") != "completed" for r in runs):
        # a completed failure is already decisive even while other runs are still going
        return FAILURE if any(r.get("status") == "completed" and r.get("conclusion") in _BAD for r in runs) else PENDING
    if any(r.get("conclusion") in _BAD for r in runs):
        return FAILURE
    return SUCCESS if all(r.get("conclusion") in _OK for r in runs) else FAILURE


class CIStatusMonitor:
    def __init__(self, client: CIClient, *, owner: str = "local-owner", repo: str = "local-repo",
                 max_polls: int = 10, interval_s: float = 30.0, sleep: Callable[[float], None] = time.sleep) -> None:
        if max_polls < 1:
            raise ValueError("max_polls must be >= 1")
        self.client, self.owner, self.repo = client, owner, repo
        self.max_polls, self.interval_s, self.sleep = max_polls, interval_s, sleep

    def wait(self, ref: str) -> CIStatus:
        runs: list[dict] = []
        for i in range(1, self.max_polls + 1):
            runs = self.client.list_check_runs(owner=self.owner, repo=self.repo, ref=ref)
            state = classify(runs)
            if state in (SUCCESS, FAILURE, NO_CHECKS):
                failing = [r.get("name", "?") for r in runs if r.get("conclusion") in _BAD]
                return CIStatus(state, i, runs, failing)
            if i < self.max_polls:
                self.sleep(self.interval_s)
        return CIStatus(TIMEOUT, self.max_polls, runs, [])
