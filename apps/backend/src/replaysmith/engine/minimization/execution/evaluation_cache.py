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
    """

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._cache: Dict[str, CandidateEvaluation] = {}
        self.hits: int = 0
        self.misses: int = 0

    @property
    def size(self) -> int:
        return len(self._cache)

    def get(self, candidate_hash: str) -> Optional[CandidateEvaluation]:
        """Retrieve cached evaluation if available and cache is enabled."""
        if not self.enabled:
            return None

        if candidate_hash in self._cache:
            self.hits += 1
            eval_copy = copy.deepcopy(self._cache[candidate_hash])
            eval_copy.cached = True
            return eval_copy

        self.misses += 1
        return None

    def put(self, candidate_hash: str, evaluation: CandidateEvaluation) -> None:
        """Store candidate evaluation in cache."""
        if not self.enabled:
            return
        self._cache[candidate_hash] = evaluation

    def clear(self) -> None:
        """Flush cache contents."""
        self._cache.clear()
        self.hits = 0
        self.misses = 0

