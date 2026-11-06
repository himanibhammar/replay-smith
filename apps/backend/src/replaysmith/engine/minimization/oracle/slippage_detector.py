"""Failure slippage detection and invalid candidate learning memory."""

import logging
from typing import Dict, List, Optional, Set, Tuple

from replaysmith.engine.replay.models.failure_signature import FailureSignature

logger = logging.getLogger("replaysmith.minimization.slippage")


class SlippageDetector:
    """
    Detects whether an observed failure during candidate replay represents failure slippage:
    an unintended failure occurring at an earlier step, with a different HTTP status,
    different error pattern, or differing structural hash.
    """

    def __init__(
        self,
        target_failure_hash: str,
        target_interaction_id: Optional[str] = None,
    ) -> None:
        self.target_failure_hash = target_failure_hash
        self.target_interaction_id = target_interaction_id

    def check_slippage(
        self,
        observed_signature: Optional[FailureSignature],
        observed_hash: Optional[str],
    ) -> Tuple[bool, Optional[str]]:
        """
        Evaluate if observed failure is failure slippage.
        Returns (is_slippage, reason_description).
        """
        if not observed_signature and not observed_hash:
            return False, None

        # 1. Structural hash mismatch
        if observed_hash and observed_hash != self.target_failure_hash:
            status = observed_signature.http_status if observed_signature else "unknown"
            return (
                True,
                f"Failure slippage: observed structural hash '{observed_hash[:12]}...' != target '{self.target_failure_hash[:12]}...' (HTTP {status})",
            )

        # 2. Failing interaction mismatch (if known target interaction ID)
        if (
            self.target_interaction_id
            and observed_signature
            and observed_signature.failing_interaction_id
        ):
            if observed_signature.failing_interaction_id != self.target_interaction_id:
                return (
                    True,
                    f"Failure slippage: defect occurred at interaction '{observed_signature.failing_interaction_id}' instead of target '{self.target_interaction_id}'",
                )

        return False, None


class InvalidCandidateMemory:
    """
    Learns patterns of invalid or doomed removals to fast-prune similar future candidates.
    For instance, if removing interaction set {X} causes an immediate auth crash or missing reference,
    any candidate removing a superset containing {X} without required fixes can be avoided.
    """

    def __init__(self) -> None:
        self._doomed_removals: List[Tuple[frozenset[str], str]] = []
        self._avoided_count: int = 0

    @property
    def avoided_count(self) -> int:
        return self._avoided_count

    def record_doomed_removal(self, removed_ids: Set[str], reason: str) -> None:
        """Record a set of removed IDs that caused an unresolvable failure or slippage."""
        if removed_ids:
            self._doomed_removals.append((frozenset(removed_ids), reason))

    def is_known_doomed(self, removed_ids: Set[str]) -> Tuple[bool, Optional[str]]:
        """
        Check if candidate's removed IDs contain a known minimal doomed removal set.
        Returns (is_doomed, reason).
        """
        rem_set = frozenset(removed_ids)
        for doomed_set, reason in self._doomed_removals:
            if doomed_set == rem_set:
                self._avoided_count += 1
                return True, f"Matches known doomed removal: {reason}"
        return False, None

