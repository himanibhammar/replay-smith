"""Quantitative research metric calculators for automated program repair experiments."""

from typing import Any, Dict, List, Optional
from replaysmith.engine.repair.models import PatchCandidate, PatchValidationResult


class RepairMetricsCalculator:
    """Calculates all 14 research metrics defined in the evaluation rubric."""

    @classmethod
    def calculate_metrics(
        cls,
        candidate: Optional[PatchCandidate],
        validation_result: Optional[PatchValidationResult],
        all_candidate_hashes: List[str],
        iterations_count: int,
        duration_seconds: float,
        prompt_tokens: int,
        completion_tokens: int,
        model_name: str = "gemini-2.5-flash",
        known_defect_location: str = "checkout_service.py:134",
    ) -> Dict[str, Any]:
        """Compute structured dictionary of quantitative evaluation metrics."""
        has_candidate = candidate is not None
        diff = candidate.unified_diff if has_candidate else ""

        # Validation flags
        reg_passed = False
        exist_passed = False
        inv_passed = False
        if validation_result:
            if getattr(validation_result, "regression_passed", None) is not None:
                reg_passed = bool(validation_result.regression_passed)
            elif validation_result.regression_test_result:
                reg_passed = bool(validation_result.regression_test_result.get("passed"))
            elif validation_result.validation_status == "VALIDATED":
                reg_passed = True

            if getattr(validation_result, "existing_suite_passed", None) is not None:
                exist_passed = bool(validation_result.existing_suite_passed)
            elif validation_result.existing_test_suite_result:
                exist_passed = bool(validation_result.existing_test_suite_result.get("passed"))
            elif validation_result.validation_status == "VALIDATED":
                exist_passed = True

            if getattr(validation_result, "financial_invariants_passed", None) is not None:
                inv_passed = bool(validation_result.financial_invariants_passed)
            elif validation_result.validation_status == "VALIDATED":
                inv_passed = True

        is_success = reg_passed and exist_passed and inv_passed

        # 1. Success rates
        repair_success_rate = 1.0 if is_success else 0.0
        first_attempt_success = is_success and iterations_count == 1
        iterative_repair_success = is_success and iterations_count > 1

        # 2. Root cause accuracy
        root_cause_accuracy = 0.0
        if has_candidate:
            loc_keyword = known_defect_location.split(":")[0].replace(".py", "")
            if loc_keyword in diff.lower() or "checkout" in diff.lower():
                root_cause_accuracy = 1.0

        # 3. Test preservation & pass rates
        regression_pass_rate = 1.0 if reg_passed else 0.0
        existing_test_preservation = 1.0 if exist_passed else 0.0

        # 4. Patch size
        lines_added = 0
        lines_deleted = 0
        for l in diff.splitlines():
            if l.startswith("+") and not l.startswith("+++"):
                lines_added += 1
            elif l.startswith("-") and not l.startswith("---"):
                lines_deleted += 1

        files_changed = len(candidate.files_changed) if has_candidate else 0
        patch_size = {
            "lines_added": lines_added,
            "lines_deleted": lines_deleted,
            "net_lines": lines_added - lines_deleted,
            "files_changed": files_changed,
        }

        # 5. Patch minimality score
        total_changed_lines = lines_added + lines_deleted
        if total_changed_lines == 0:
            patch_minimality = 0.0
        else:
            # Ideal is ~2-6 lines
            excess = max(0, total_changed_lines - 6)
            patch_minimality = max(0.1, round(1.0 - (excess * 0.05), 2))

        # 6. Candidate accounting
        raw_count = len(all_candidate_hashes)
        if raw_count == 0:
            repeated_patch_rate = 0.0
            patch_acceptance_rate = 0.0
        else:
            unique_candidates = len(set(all_candidate_hashes))
            repeated_patches = raw_count - unique_candidates
            repeated_patch_rate = round(repeated_patches / raw_count, 3)
            patch_acceptance_rate = round(1.0 / raw_count, 3) if is_success else 0.0

        # 7. Token and cost estimation
        total_tokens = prompt_tokens + completion_tokens
        # Gemini 2.5 Flash pricing baseline: $0.075 / 1M prompt, $0.30 / 1M completion
        est_cost = (prompt_tokens * 0.000000075) + (completion_tokens * 0.00000030)

        # 8. Regression introduction rate
        regression_intro_rate = 0.0
        if validation_result and not exist_passed:
            regression_intro_rate = 1.0

        return {
            "repair_success_rate": repair_success_rate,
            "first_attempt_success": first_attempt_success,
            "iterative_repair_success": iterative_repair_success,
            "root_cause_accuracy": root_cause_accuracy,
            "regression_pass_rate": regression_pass_rate,
            "existing_test_preservation": existing_test_preservation,
            "patch_acceptance_rate": patch_acceptance_rate,
            "patch_size": patch_size,
            "patch_minimality": patch_minimality,
            "repair_latency_seconds": round(duration_seconds, 3),
            "token_consumption": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "api_cost_estimated_usd": round(est_cost, 6),
            "repeated_patch_rate": repeated_patch_rate,
            "regression_introduction_rate": regression_intro_rate,
        }

