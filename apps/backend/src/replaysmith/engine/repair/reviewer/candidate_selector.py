"""Deterministic candidate selection based on execution evidence and review scores."""

import logging
from typing import Dict, List, Optional, Tuple

from replaysmith.engine.repair.models import CandidateValidationStatus, PatchCandidate, PatchValidationResult
from replaysmith.engine.repair.reviewer.models import CandidateScore, PatchReviewResult, ReviewDecision

logger = logging.getLogger("replaysmith.repair.reviewer.selector")


class CandidateSelector:
    """Selects the optimal candidate patch using multi-criterion evidence scoring."""

    @classmethod
    def score_candidate(
        cls,
        candidate: PatchCandidate,
        validation_result: Optional[PatchValidationResult] = None,
        review_result: Optional[PatchReviewResult] = None,
    ) -> CandidateScore:
        """Calculate evidence-grounded score using documented research rubric."""
        cand_id = candidate.candidate_id
        diff = candidate.unified_diff

        # 1. Mandatory gates
        regression_passed = False
        if validation_result:
            if getattr(validation_result, "regression_passed", None) is not None:
                regression_passed = bool(validation_result.regression_passed)
            elif validation_result.regression_test_result:
                regression_passed = bool(validation_result.regression_test_result.get("passed"))
            elif validation_result.validation_status == CandidateValidationStatus.VALIDATED:
                regression_passed = True

        existing_passed = False
        if validation_result:
            if getattr(validation_result, "existing_suite_passed", None) is not None:
                existing_passed = bool(validation_result.existing_suite_passed)
            elif validation_result.existing_test_suite_result:
                existing_passed = bool(validation_result.existing_test_suite_result.get("passed"))
            elif validation_result.validation_status == CandidateValidationStatus.VALIDATED:
                existing_passed = True

        invariants_passed = False
        if validation_result:
            if getattr(validation_result, "financial_invariants_passed", None) is not None:
                invariants_passed = bool(validation_result.financial_invariants_passed)
            elif validation_result.validation_status == CandidateValidationStatus.VALIDATED:
                invariants_passed = True

        # 2. Review evaluation
        review_score = 0.0
        if review_result:
            if review_result.decision == ReviewDecision.APPROVE:
                review_score = 30.0
            elif review_result.decision == ReviewDecision.REQUEST_REVISION:
                review_score = 10.0
            elif review_result.decision == ReviewDecision.REJECT:
                review_score = -50.0

        # 3. Execution gates scores
        reg_score = 40.0 if regression_passed else 0.0
        exist_score = 20.0 if existing_passed else 0.0
        inv_score = 20.0 if invariants_passed else 0.0

        # 4. Minimality points
        lines_changed = len([
            l for l in diff.splitlines()
            if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))
        ])
        min_ratio = max(0.0, min(1.0, 1.0 - max(0, lines_changed - 4) * 0.05))
        minimality_points = round(min_ratio * 10.0, 2)

        # 5. Penalties
        penalties = 0.0
        num_files = len(candidate.files_changed) or 1
        if num_files > 1:
            penalties += (num_files - 1) * 10.0
        if lines_changed > 25:
            penalties += ((lines_changed - 25) // 10) * 5.0

        # Eligibility check: mandatory gates must pass
        is_eligible = regression_passed and existing_passed and invariants_passed

        overall = 0.0
        if is_eligible:
            overall = round(reg_score + exist_score + inv_score + review_score + minimality_points - penalties, 2)
        else:
            overall = round(review_score + minimality_points - penalties - 100.0, 2)

        reasons: List[str] = []
        if not regression_passed:
            reasons.append("Failed synthesized regression test.")
        if not existing_passed:
            reasons.append("Caused regression in existing application test suite.")
        if not invariants_passed:
            reasons.append("Failed business-invariant financial assertions.")
        if is_eligible:
            reasons.append(
                f"PASSED all validation gates. Review score: {review_score}, "
                f"Minimality: {minimality_points}, Penalties: -{penalties}."
            )

        return CandidateScore(
            candidate_id=cand_id,
            overall_score=overall,
            review_score=review_score,
            regression_test_score=reg_score,
            existing_test_score=exist_score,
            invariant_score=inv_score,
            minimality_score=minimality_points,
            penalties=penalties,
            is_eligible=is_eligible,
            selection_justification="; ".join(reasons),
        )

    @classmethod
    def select_best_candidate(
        cls,
        evaluations: List[Tuple[PatchCandidate, Optional[PatchValidationResult], Optional[PatchReviewResult]]],
    ) -> Tuple[Optional[PatchCandidate], Optional[CandidateScore]]:
        """Rank candidates and select the highest-scoring eligible patch."""
        if not evaluations:
            return None, None

        scored: List[Tuple[PatchCandidate, CandidateScore]] = []
        for cand, val_res, rev_res in evaluations:
            score = cls.score_candidate(cand, val_res, rev_res)
            scored.append((cand, score))

        # Filter eligible candidates
        eligible = [item for item in scored if item[1].is_eligible]
        if not eligible:
            logger.warning("No candidate met all mandatory execution validation gates.")
            # Return top overall candidate with explanation
            best_ineligible = max(scored, key=lambda x: x[1].overall_score)
            return None, best_ineligible[1]

        # Rank by overall score descending
        best_candidate, best_score = max(eligible, key=lambda x: x[1].overall_score)
        logger.info(
            "Selected candidate %s with score %.2f (%s)",
            best_candidate.candidate_id,
            best_score.overall_score,
            best_score.selection_justification,
        )
        return best_candidate, best_score

