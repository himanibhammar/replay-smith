"""Shared counting harness: every algorithm is measured at the oracle, by the same rules.

Counting rules (pre-registered):
* evaluation  = one call that reaches ``CandidateExecutionOracle.evaluate_candidate`` (a real replay against the app).
                Cache hits and statically rejected candidates never reach the oracle and therefore do not count.
* invalid_by_outcome        = executed candidates whose outcome is DIFFERENT_FAILURE, UNRESOLVED_REFERENCE,
                              INVALID_WORKFLOW or EXECUTION_ERROR (not the target fingerprint and not a clean SUCCESS).
* dependency_violating      = executed candidates that retain a request while one of its generator-known explicit
                              producers (login token, item id from an earlier response) was removed (evaluator-side
                              ground truth; no algorithm sees it).
* search evaluations are counted up to the algorithm's own termination; an identical independent 1-minimality pass
  (remove each remaining element once) runs afterwards for EVERY algorithm and is counted separately.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

from replaysmith.engine.minimization.baselines.algorithms import Test
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import EvaluationOutcome
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.minimization.oracle.slippage_detector import SlippageDetector

INVALID_OUTCOMES = {EvaluationOutcome.DIFFERENT_FAILURE, EvaluationOutcome.UNRESOLVED_REFERENCE,
                    EvaluationOutcome.INVALID_WORKFLOW, EvaluationOutcome.EXECUTION_ERROR}


class BudgetExhausted(Exception):
    pass


class CountingOracle(CandidateExecutionOracle):
    """The real oracle plus a log of every execution (ids, outcome, duration)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.log: List[dict] = []

    async def evaluate_candidate(self, candidate):
        t0 = time.perf_counter()
        ev = await super().evaluate_candidate(candidate)
        self.log.append({"ids": tuple(candidate.retained_interaction_ids), "outcome": ev.outcome.value if hasattr(ev.outcome, "value") else str(ev.outcome),
                         "ms": round((time.perf_counter() - t0) * 1000.0, 1)})
        return ev


@dataclass
class Meter:
    """Cache + budget around the oracle for the baselines (ReplayDD manages its own cache/budget)."""
    config: MinimizationConfiguration
    oracle: CountingOracle
    builder: CandidateBuilder
    max_evaluations: int
    max_seconds: float
    started: float = field(default_factory=time.perf_counter)
    cache: Dict[FrozenSet[str], bool] = field(default_factory=dict)
    best: Optional[List[str]] = None
    slippage: Optional[SlippageDetector] = None

    def __post_init__(self):
        self.slippage = SlippageDetector(target_failure_hash=self.config.target_failure_hash, target_interaction_id=self.config.target_interaction_id)

    @property
    def executed(self) -> int:
        return len(self.oracle.log)

    async def test(self, retained: Sequence[str]) -> bool:
        key = frozenset(retained)
        if key in self.cache:
            return self.cache[key]
        if self.executed >= self.max_evaluations or (time.perf_counter() - self.started) > self.max_seconds:
            raise BudgetExhausted()
        cand = self.builder.build_candidate(retained_interaction_ids=list(retained))
        ev = await self.oracle.evaluate_candidate(cand)
        slip, _ = self.slippage.check_slippage(ev.failure_signature, ev.observed_failure_hash)
        ok = bool(ev.matches_target_failure) and not slip
        self.cache[key] = ok
        if ok and (self.best is None or len(retained) < len(self.best)):
            self.best = list(retained)
        return ok


def classify(log: Sequence[dict], position: Dict[str, int], needs: Dict[int, Set[int]]) -> Tuple[int, int]:
    """(invalid_by_outcome, dependency_violating) over executed candidates."""
    inv = dep = 0
    for e in log:
        if e["outcome"] in {o.value for o in INVALID_OUTCOMES}:
            inv += 1
        kept = {position[i] for i in e["ids"] if i in position}
        if any(needs.get(p, set()) - kept for p in kept):
            dep += 1
    return inv, dep



def shared_http_client():
    """One IPv4-bound keep-alive client shared by every evaluation of every algorithm.

    On Windows a fresh client resolving ``localhost`` first tries IPv6 and waits ~2.4 s before falling back to IPv4
    (measured); that dominated the cost of an evaluation. The replay semantics (same requests, same responses, the
    orchestrator's own state reset before every replay) are unchanged; only connection setup is cheaper.
    """
    import httpx
    return httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"), timeout=30.0)
