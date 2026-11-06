"""Static state-aware and dependency-aware candidate validation before execution."""

import logging
from typing import Optional, Set, Tuple

from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration

logger = logging.getLogger("replaysmith.minimization.validation")


class CandidateValidator:
    """
    Performs static pre-execution checks on candidate workflows.
    Rejects invalid candidates (orphan consumers, unreachable target defects, empty sets)
    without incurring expensive replay execution time.
    """

    def __init__(
        self,
        config: MinimizationConfiguration,
        dependency_grouper: Optional[DependencyGrouper] = None,
    ) -> None:
        self.config = config
        self.dependency_grouper = dependency_grouper

    def validate_candidate(self, candidate: CandidateWorkflow) -> Tuple[bool, Optional[str]]:
        """
        Validate candidate workflow prior to execution.
        Returns (is_valid, rejection_reason).
        """
        retained_ids = candidate.retained_interaction_ids
        retained_set: Set[str] = set(retained_ids)

        # 1. Non-empty check
        if not retained_ids:
            return False, "Candidate is empty (0 retained interactions)."

        # 2. Failure reachability check: target interaction must be present
        if self.config.target_interaction_id:
            if self.config.target_interaction_id not in retained_set:
                return (
                    False,
                    f"Target defect interaction '{self.config.target_interaction_id}' is missing from candidate.",
                )

        # 3. Dependency closure check (orphan consumers)
        if self.dependency_grouper:
            is_closed, violations = self.dependency_grouper.validate_dependency_closure(retained_set)
            if not is_closed:
                return False, f"Broken producer-consumer dependencies: {'; '.join(violations[:3])}"

        # 4. Template validation check
        if candidate.templated_workflow:
            if len(candidate.templated_workflow.interactions) != len(retained_ids):
                return (
                    False,
                    f"Interaction count mismatch: template has {len(candidate.templated_workflow.interactions)}, expected {len(retained_ids)}.",
                )

        return True, None

