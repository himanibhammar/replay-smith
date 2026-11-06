"""Classic Zeller ddmin baseline comparator for empirical research evaluation."""

from datetime import datetime, timezone
import logging
from typing import List, Optional

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.minimization.algorithm.minimality_verifier import MinimalityVerifier
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.execution.budget_manager import BudgetManager
from replaysmith.engine.minimization.execution.evaluation_cache import EvaluationCache
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.minimization.models.report import MinimizationReport
from replaysmith.engine.minimization.models.step import MinimizationStep
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.minimization.oracle.slippage_detector import SlippageDetector
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.minimization.ddmin")


class DDMinEngine:
    """
    Standard Zeller Delta Debugging (ddmin) baseline comparator.
    Operates without dependency awareness, without probability-guided ordering,
    and without static pre-validation, for controlled empirical comparison.
    """

    def __init__(
        self,
        config: MinimizationConfiguration,
        base_workflow: WorkflowTemplate | NormalizedWorkflow,
        oracle: CandidateExecutionOracle,
    ) -> None:
        self.config = config
        self.base_workflow = base_workflow
        self.oracle = oracle

        self.candidate_builder = CandidateBuilder(base_workflow)
        self.budget_manager = BudgetManager(
            max_evaluations=config.max_evaluations,
            max_duration_seconds=config.max_duration_seconds,
        )
        self.cache = EvaluationCache(
            enabled=config.cache_evaluations,
            context_key=f"{config.target_failure_hash}:{config.authorized_target_origin}",
        )
        self.slippage_detector = SlippageDetector(
            target_failure_hash=config.target_failure_hash,
            target_interaction_id=config.target_interaction_id,
        )

        self.steps: List[MinimizationStep] = []
        self.evaluations: List[CandidateEvaluation] = []
        self.step_counter: int = 1
        self.target_failures_observed: int = 0
        self.different_failures_observed: int = 0
        self.successes_observed: int = 0

    async def _evaluate_candidate(self, candidate: CandidateWorkflow) -> CandidateEvaluation:
        # Check cache
        cached = self.cache.get(candidate.candidate_hash)
        if cached:
            return cached

        # Check budget
        if not self.budget_manager.has_budget():
            is_exhausted, reason = self.budget_manager.check_exhaustion()
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=len(candidate.retained_interaction_ids),
                outcome=EvaluationOutcome.TIMEOUT,
                rejection_reason=reason or "Budget exhausted",
                cached=False,
            )

        self.budget_manager.record_evaluation()
        eval_result = await self.oracle.evaluate_candidate(candidate)

        is_slippage, slippage_reason = self.slippage_detector.check_slippage(
            eval_result.failure_signature,
            eval_result.observed_failure_hash,
        )
        if is_slippage:
            eval_result.outcome = EvaluationOutcome.DIFFERENT_FAILURE
            eval_result.matches_target_failure = False
            eval_result.rejection_reason = slippage_reason

        if eval_result.outcome == EvaluationOutcome.TARGET_FAILURE_PRESERVED:
            self.target_failures_observed += 1
        elif eval_result.outcome == EvaluationOutcome.DIFFERENT_FAILURE:
            self.different_failures_observed += 1
        elif eval_result.outcome == EvaluationOutcome.SUCCESS:
            self.successes_observed += 1

        self.cache.put(candidate.candidate_hash, eval_result)
        return eval_result

    def _split_equal(self, interaction_ids: List[str], n: int) -> List[List[str]]:
        """Standard Zeller partitioning into n equal contiguous subsets."""
        k, m = divmod(len(interaction_ids), n)
        return [
            interaction_ids[i * k + min(i, m) : (i + 1) * k + min(i + 1, m)]
            for i in range(n)
            if (i * k + min(i, m)) < len(interaction_ids)
        ]

    async def minimize(self) -> MinimizationReport:
        """Execute baseline Zeller ddmin minimization."""
        all_ids = self.candidate_builder.all_interaction_ids
        logger.info(
            "Starting baseline ddmin minimization on workflow '%s' with %d initial interactions",
            self.config.workflow_id,
            len(all_ids),
        )
        self.budget_manager.reset()

        current_candidate = self.candidate_builder.build_candidate(
            retained_interaction_ids=all_ids,
            generation=0,
        )

        baseline_eval = await self._evaluate_candidate(current_candidate)
        self.evaluations.append(baseline_eval)

        step = MinimizationStep(
            step_number=self.step_counter,
            phase="baseline_verification",
            partitions=1,
            candidate_id=current_candidate.candidate_id,
            candidate_hash=current_candidate.candidate_hash,
            retained_count=len(all_ids),
            outcome=baseline_eval.outcome,
            accepted=baseline_eval.matches_target_failure,
            elapsed_time_seconds=self.budget_manager.elapsed_seconds,
            notes="Baseline verification for ddmin",
        )
        self.steps.append(step)
        self.step_counter += 1

        n = min(self.config.initial_partitions, len(all_ids))

        while len(current_candidate.retained_interaction_ids) > 1 and n <= len(
            current_candidate.retained_interaction_ids
        ):
            if not self.budget_manager.has_budget():
                logger.warning("ddmin budget exhausted during partition loop.")
                break

            active_ids = current_candidate.retained_interaction_ids
            partitions = [p for p in self._split_equal(active_ids, n) if p]

            reduction_found = False

            # 1. Test subsets
            for idx, part in enumerate(partitions):
                cand = self.candidate_builder.build_candidate(
                    retained_interaction_ids=part,
                    parent_candidate_id=current_candidate.candidate_id,
                    generation=current_candidate.generation + 1,
                    partition_index=idx,
                    partition_count=n,
                    is_complement=False,
                )
                eval_res = await self._evaluate_candidate(cand)
                self.evaluations.append(eval_res)

                accepted = eval_res.matches_target_failure
                step = MinimizationStep(
                    step_number=self.step_counter,
                    phase="partition_reduction",
                    partitions=n,
                    candidate_id=cand.candidate_id,
                    candidate_hash=cand.candidate_hash,
                    retained_count=len(cand.retained_interaction_ids),
                    outcome=eval_res.outcome,
                    accepted=accepted,
                    elapsed_time_seconds=self.budget_manager.elapsed_seconds,
                    notes=f"ddmin subset candidate {idx + 1}/{n}",
                )
                self.steps.append(step)
                self.step_counter += 1

                if accepted:
                    current_candidate = cand
                    n = 2
                    reduction_found = True
                    break

            if reduction_found:
                continue

            # 2. Test complements
            for idx, part in enumerate(partitions):
                complement_ids = [iid for iid in active_ids if iid not in set(part)]
                if not complement_ids:
                    continue

                cand = self.candidate_builder.build_candidate(
                    retained_interaction_ids=complement_ids,
                    parent_candidate_id=current_candidate.candidate_id,
                    generation=current_candidate.generation + 1,
                    partition_index=idx,
                    partition_count=n,
                    is_complement=True,
                )
                eval_res = await self._evaluate_candidate(cand)
                self.evaluations.append(eval_res)

                accepted = eval_res.matches_target_failure
                step = MinimizationStep(
                    step_number=self.step_counter,
                    phase="complement_reduction",
                    partitions=n,
                    candidate_id=cand.candidate_id,
                    candidate_hash=cand.candidate_hash,
                    retained_count=len(cand.retained_interaction_ids),
                    outcome=eval_res.outcome,
                    accepted=accepted,
                    elapsed_time_seconds=self.budget_manager.elapsed_seconds,
                    notes=f"ddmin complement candidate {idx + 1}/{n}",
                )
                self.steps.append(step)
                self.step_counter += 1

                if accepted:
                    current_candidate = cand
                    n = max(n - 1, 2)
                    reduction_found = True
                    break

            if reduction_found:
                continue

            # 3. Increase granularity
            if n >= len(active_ids):
                break

            n = min(n * 2, len(active_ids))
            step = MinimizationStep(
                step_number=self.step_counter,
                phase="granularity_increase",
                partitions=n,
                candidate_id=current_candidate.candidate_id,
                candidate_hash=current_candidate.candidate_hash,
                retained_count=len(active_ids),
                outcome=EvaluationOutcome.SUCCESS,
                accepted=False,
                elapsed_time_seconds=self.budget_manager.elapsed_seconds,
                notes=f"ddmin increased granularity to n={n}",
            )
            self.steps.append(step)
            self.step_counter += 1

        # 4. Final 1-minimality verification
        is_1_minimal = False
        if self.config.verify_1_minimality and self.budget_manager.has_budget():
            verifier = MinimalityVerifier(
                candidate_builder=self.candidate_builder,
                eval_fn=self._evaluate_candidate,
                validator=None,  # Standard ddmin has no pre-validator
                budget_manager=self.budget_manager,
            )
            (
                current_candidate,
                is_1_minimal,
                verify_steps,
                verify_evals,
            ) = await verifier.verify(
                candidate=current_candidate,
                start_step_number=self.step_counter,
            )
            self.steps.extend(verify_steps)
            self.evaluations.extend(verify_evals)
            self.step_counter += len(verify_steps)

        orig_count = len(all_ids)
        min_count = len(current_candidate.retained_interaction_ids)
        reduction_ratio = round((orig_count - min_count) / max(orig_count, 1), 4)

        report = MinimizationReport(
            schema_version="1.0",
            minimization_id=self.config.minimization_id,
            workflow_id=self.config.workflow_id,
            algorithm="ddmin",
            target_failure_hash=self.config.target_failure_hash,
            target_interaction_id=self.config.target_interaction_id,
            original_interaction_count=orig_count,
            original_interaction_ids=all_ids,
            minimized_interaction_count=min_count,
            minimized_interaction_ids=current_candidate.retained_interaction_ids,
            reduction_ratio=reduction_ratio,
            is_1_minimal=is_1_minimal,
            total_evaluations=len(self.evaluations),
            oracle_executions=len(self.evaluations) - self.cache.hits,
            cached_evaluations=self.cache.hits,
            invalid_candidates_avoided=0,  # Standard ddmin avoids none statically
            target_failures_observed=self.target_failures_observed,
            different_failures_observed=self.different_failures_observed,
            successes_observed=self.successes_observed,
            total_duration_seconds=round(self.budget_manager.elapsed_seconds, 2),
            steps=self.steps,
            evaluations=self.evaluations,
            final_candidate=current_candidate,
            created_at=datetime.now(timezone.utc),
        )

        logger.info(
            "ddmin completed: reduced %d -> %d interactions (ratio: %.1f%%, 1-minimal: %s, duration: %.2fs)",
            orig_count,
            min_count,
            reduction_ratio * 100.0,
            is_1_minimal,
            report.total_duration_seconds,
        )
        return report

