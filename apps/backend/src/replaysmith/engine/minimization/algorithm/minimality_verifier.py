"""1-minimality verification engine certifying minimal workflow subsets."""

import logging
from typing import Callable, Coroutine, List, Optional, Tuple

from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.execution.budget_manager import BudgetManager
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.minimization.models.step import MinimizationStep
from replaysmith.engine.minimization.validation.candidate_validator import CandidateValidator

logger = logging.getLogger("replaysmith.minimization.verifier")


class MinimalityVerifier:
    """
    Formally verifies 1-minimality of a candidate workflow.
    Iteratively tests the deletion of every single retained interaction one at a time.
    If any single-interaction deletion still reproduces the target failure,
    the smaller candidate is adopted and the verification pass restarts.
    Certifies 1-minimality only when every single-interaction deletion loses the target failure.
    """

    def __init__(
        self,
        candidate_builder: CandidateBuilder,
        eval_fn: Callable[[CandidateWorkflow], Coroutine[None, None, CandidateEvaluation]],
        validator: Optional[CandidateValidator] = None,
        budget_manager: Optional[BudgetManager] = None,
    ) -> None:
        self.candidate_builder = candidate_builder
        self.eval_fn = eval_fn
        self.validator = validator
        self.budget_manager = budget_manager
        self.invalid_candidates_avoided: int = 0

    async def verify(
        self,
        candidate: CandidateWorkflow,
        start_step_number: int = 1,
    ) -> Tuple[CandidateWorkflow, bool, List[MinimizationStep], List[CandidateEvaluation]]:
        """
        Execute full 1-minimality verification pass.
        Returns (final_candidate, is_1_minimal, audit_steps, evaluations).
        """
        current_candidate = candidate
        steps: List[MinimizationStep] = []
        evaluations: List[CandidateEvaluation] = []
        step_number = start_step_number

        logger.info(
            "Starting 1-minimality verification pass on candidate %s with %d interactions",
            current_candidate.candidate_id,
            len(current_candidate.retained_interaction_ids),
        )

        verification_complete = False

        while not verification_complete:
            retained_ids = list(current_candidate.retained_interaction_ids)
            if len(retained_ids) <= 1:
                # 1 interaction cannot be reduced further while retaining a defect
                verification_complete = True
                break

            found_smaller = False

            for idx, target_id_to_remove in enumerate(retained_ids):
                if self.budget_manager and not self.budget_manager.has_budget():
                    logger.warning("Minimization budget exhausted during 1-minimality verification.")
                    return current_candidate, False, steps, evaluations

                # Create 1-deleted candidate
                test_retained = [iid for iid in retained_ids if iid != target_id_to_remove]
                test_candidate = self.candidate_builder.build_candidate(
                    retained_interaction_ids=test_retained,
                    parent_candidate_id=current_candidate.candidate_id,
                    generation=current_candidate.generation + 1,
                    is_complement=False,
                )

                # Pre-validation check
                if self.validator:
                    is_valid, reason = self.validator.validate_candidate(test_candidate)
                    if not is_valid:
                        self.invalid_candidates_avoided += 1
                        # Cannot reproduce target failure if statically invalid -> interaction is necessary
                        step = MinimizationStep(
                            step_number=step_number,
                            phase="minimality_verification",
                            partitions=len(retained_ids),
                            candidate_id=test_candidate.candidate_id,
                            candidate_hash=test_candidate.candidate_hash,
                            retained_count=len(test_retained),
                            outcome=EvaluationOutcome.INVALID_WORKFLOW,
                            accepted=False,
                            elapsed_time_seconds=(
                                self.budget_manager.elapsed_seconds if self.budget_manager else 0.0
                            ),
                            notes=f"Pruned invalid 1-deletion (removed '{target_id_to_remove}'): {reason}",
                        )
                        steps.append(step)
                        step_number += 1
                        continue

                # Oracle evaluation via provided eval_fn (which checks and records budget)
                eval_result = await self.eval_fn(test_candidate)
                evaluations.append(eval_result)

                accepted = eval_result.matches_target_failure
                step = MinimizationStep(
                    step_number=step_number,
                    phase="minimality_verification",
                    partitions=len(retained_ids),
                    candidate_id=test_candidate.candidate_id,
                    candidate_hash=test_candidate.candidate_hash,
                    retained_count=len(test_retained),
                    outcome=eval_result.outcome,
                    accepted=accepted,
                    elapsed_time_seconds=(
                        self.budget_manager.elapsed_seconds if self.budget_manager else 0.0
                    ),
                    notes=(
                        f"1-deletion of '{target_id_to_remove}' "
                        f"{'preserved target defect (reducing)' if accepted else 'lost target defect (necessary)'}"
                    ),
                )
                steps.append(step)
                step_number += 1

                if accepted:
                    logger.info(
                        "1-minimality pass reduced candidate from %d to %d interactions by removing '%s'",
                        len(retained_ids),
                        len(test_retained),
                        target_id_to_remove,
                    )
                    current_candidate = test_candidate
                    found_smaller = True
                    # Restart outer loop on smaller candidate
                    break

            if not found_smaller:
                # Every single-interaction removal lost the failure! Certified 1-minimal!
                verification_complete = True

        logger.info(
            "1-minimality verification finished. Certified 1-minimal: %s (final size: %d interactions)",
            verification_complete,
            len(current_candidate.retained_interaction_ids),
        )
        return current_candidate, verification_complete, steps, evaluations

