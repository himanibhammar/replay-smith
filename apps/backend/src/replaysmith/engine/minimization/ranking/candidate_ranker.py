"""Probability-guided candidate ordering based on noise heuristics, centrality, and proximity."""

import logging
from typing import Dict, List, Optional, Set

from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow

logger = logging.getLogger("replaysmith.minimization.ranking")


class CandidateRanker:
    """
    Ranks candidate workflows by priority of evaluation.
    Heuristics prioritize removing high-probability noise (zero-consumer requests,
    idempotent GET queries, and requests distant from the failing trigger).
    """

    def __init__(
        self,
        all_interaction_ids: List[str],
        dependency_grouper: Optional[DependencyGrouper] = None,
        target_interaction_id: Optional[str] = None,
        interaction_methods: Optional[Dict[str, str]] = None,
    ) -> None:
        self.all_interaction_ids = all_interaction_ids
        self.dependency_grouper = dependency_grouper
        self.target_interaction_id = target_interaction_id
        self.interaction_methods = interaction_methods or {}
        self.interaction_scores: Dict[str, float] = {}
        self._compute_interaction_scores()

    def _compute_interaction_scores(self) -> None:
        total_interactions = len(self.all_interaction_ids)
        target_idx = (
            self.all_interaction_ids.index(self.target_interaction_id)
            if self.target_interaction_id in self.all_interaction_ids
            else total_interactions - 1
        )

        for idx, iid in enumerate(self.all_interaction_ids):
            score = 1.0

            # 1. Zero-consumer bonus vs dependency centrality penalty
            if self.dependency_grouper:
                consumers = self.dependency_grouper.get_consumers(iid)
                if not consumers:
                    # Leaf node / zero consumers -> high probability noise
                    score += 3.0
                else:
                    # High centrality -> essential producer, penalize removal priority
                    score -= len(consumers) * 1.5

            # 2. Target defect protection
            if iid == self.target_interaction_id:
                score -= 100.0  # Never prioritize removing target trigger

            # 3. Distance from failing request
            distance = abs(idx - target_idx)
            score += (distance / max(total_interactions, 1)) * 2.0

            # 4. Safe idempotent read bonus
            method = self.interaction_methods.get(iid, "").upper()
            if method in {"GET", "HEAD", "OPTIONS"}:
                score += 1.5

            self.interaction_scores[iid] = score

    def score_candidate_removal(self, candidate: CandidateWorkflow) -> float:
        """
        Score a candidate workflow based on the interactions it proposes to remove.
        Higher score indicates higher priority for evaluation.
        """
        removed_ids = candidate.removed_interaction_ids
        if not removed_ids:
            return 0.0

        total_score = sum(self.interaction_scores.get(iid, 0.0) for iid in removed_ids)
        # Normalize by removed count
        avg_score = total_score / len(removed_ids)
        return round(avg_score, 4)

    def rank_candidates(
        self,
        candidates: List[CandidateWorkflow],
    ) -> List[CandidateWorkflow]:
        """
        Sort candidate workflows in descending order of noise removal probability.
        """
        for cand in candidates:
            cand.estimated_noise_score = self.score_candidate_removal(cand)

        return sorted(candidates, key=lambda c: c.estimated_noise_score, reverse=True)

