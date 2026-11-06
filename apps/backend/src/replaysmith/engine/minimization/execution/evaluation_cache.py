"""Candidate evaluation cache indexed by deterministic candidate hashes."""

import copy
import logging
from typing import Dict, Optional

from replaysmith.engine.minimization.models.evaluation import CandidateEvaluation

logger = logging.getLogger("replaysmith.minimization.cache")


class EvaluationCache:
    """
    In-memory cache mapping candidate hash -> CandidateEvaluation.
    Eliminates redundant execution of identical candidate subsets across iterations.
    Supports context scoping (target failure hash, target environment) to prevent
    cache cross-contamination between different configurations.
    """

    def __init__(self, enabled: bool = True, context_key: Optional[str] = None) -> None:
        self.enabled = enabled
        self.context_key = context_key or ""
        self._cache: Dict[str, CandidateEvaluation] = {}
        self.hits: int = 0
        self.misses: int = 0

    def _make_key(self, candidate_hash: str) -> str:
        if self.context_key:
            return f"{self.context_key}:{candidate_hash}"
        return candidate_hash

    @property
    def size(self) -> int:
        return len(self._cache)

    def get(self, candidate_hash: str) -> Optional[CandidateEvaluation]:
        """Retrieve cached evaluation if available and cache is enabled."""
        if not self.enabled:
            return None

        key = self._make_key(candidate_hash)
        if key in self._cache:
            self.hits += 1
            eval_copy = copy.deepcopy(self._cache[key])
            eval_copy.cached = True
            return eval_copy

        self.misses += 1
        return None

    def put(self, candidate_hash: str, evaluation: CandidateEvaluation) -> None:
        """Store candidate evaluation in cache."""
        if not self.enabled:
            return
        key = self._make_key(candidate_hash)
        self._cache[key] = evaluation

    def clear(self) -> None:
        """Flush cache contents."""
        self._cache.clear()
        self.hits = 0
        self.misses = 0

