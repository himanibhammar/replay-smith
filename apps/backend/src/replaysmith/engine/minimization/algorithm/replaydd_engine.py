"""ReplayDD: Dependency-aware, state-aware workflow minimization engine."""

from datetime import datetime, timezone
import logging
from typing import Callable, Coroutine, Dict, List, Optional, Set, Tuple

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.minimization.algorithm.minimality_verifier import MinimalityVerifier
from replaysmith.engine.minimization.construction.candidate_builder import CandidateBuilder
from replaysmith.engine.minimization.dependency.dependency_grouper import DependencyGrouper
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
from replaysmith.engine.minimization.oracle.slippage_detector import (
    InvalidCandidateMemory,
    SlippageDetector,
)
from replaysmith.engine.minimization.ranking.candidate_ranker import CandidateRanker
from replaysmith.engine.minimization.validation.candidate_validator import CandidateValidator
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph

logger = logging.getLogger("replaysmith.minimization.replaydd")


class ReplayDDEngine:
    """
    Core ReplayDD algorithm: dependency-aware, state-aware workflow minimization
    preserving target failure invariants with 1-minimality certification.
    """

    def __init__(
        self,
        config: MinimizationConfiguration,
        base_workflow: WorkflowTemplate | NormalizedWorkflow,
        oracle: CandidateExecutionOracle,
        value_graph: Optional[WorkflowValueGraph] = None,
        interaction_methods: Optional[Dict[str, str]] = None,
    ) -> None:
        self.config = config
        self.base_workflow = base_workflow
        self.oracle = oracle
        self.value_graph = value_graph
        self.interaction_methods = interaction_methods or {}

        # Subsystems
        self.candidate_builder = CandidateBuilder(base_workflow)
        self.dependency_grouper = (
            DependencyGrouper(value_graph) if config.dependency_grouping_enabled else None
        )
        self.validator = CandidateValidator(config, self.dependency_grouper)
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
        self.invalid_memory = InvalidCandidateMemory()
        self.ranker = (
            CandidateRanker(
                all_interaction_ids=self.candidate_builder.all_interaction_ids,
                dependency_grouper=self.dependency_grouper,
                target_interaction_id=config.target_interaction_id,
                interaction_methods=self.interaction_methods,
            )
            if config.probability_ranking_enabled
            else None
        )

        # Audit and metrics
        self.steps: List[MinimizationStep] = []
        self.evaluations: List[CandidateEvaluation] = []
        self.step_counter: int = 1
        self.invalid_candidates_avoided: int = 0
        self.target_failures_observed: int = 0
        self.different_failures_observed: int = 0
        self.successes_observed: int = 0

    async def _evaluate_candidate_safe(
        self,
        candidate: CandidateWorkflow,
    ) -> CandidateEvaluation:
        """Evaluate candidate with caching, slippage detection, and memory tracking."""
        # 1. Check cache
        cached = self.cache.get(candidate.candidate_hash)
        if cached:
            return cached

        # 2. Check memory of doomed removals
        is_doomed, doomed_reason = self.invalid_memory.is_known_doomed(
            set(candidate.removed_interaction_ids)
        )
        if is_doomed:
            self.invalid_candidates_avoided += 1
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=len(candidate.retained_interaction_ids),
                outcome=EvaluationOutcome.INVALID_WORKFLOW,
                rejection_reason=doomed_reason,
                cached=False,
            )

        # 3. Check budget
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

        # 4. Execute via oracle
        self.budget_manager.record_evaluation()
        eval_result = await self.oracle.evaluate_candidate(candidate)

        # 5. Check slippage
        is_slippage, slippage_reason = self.slippage_detector.check_slippage(
            eval_result.failure_signature,
            eval_result.observed_failure_hash,
        )
        if is_slippage:
            eval_result.outcome = EvaluationOutcome.DIFFERENT_FAILURE
            eval_result.matches_target_failure = False
            eval_result.rejection_reason = slippage_reason

        # 6. Update counts and learn doomed patterns
        if eval_result.outcome == EvaluationOutcome.TARGET_FAILURE_PRESERVED:
            self.target_failures_observed += 1
        elif eval_result.outcome == EvaluationOutcome.DIFFERENT_FAILURE:
            self.different_failures_observed += 1
            self.invalid_memory.record_doomed_removal(
                set(candidate.removed_interaction_ids),
                eval_result.rejection_reason or "Failure slippage",
            )
        elif eval_result.outcome == EvaluationOutcome.SUCCESS:
            self.successes_observed += 1

        # 7. Cache result
        self.cache.put(candidate.candidate_hash, eval_result)
        return eval_result

    def _split_into_partitions(
        self,
        interaction_ids: List[str],
        n: int,
    ) -> List[List[str]]:
        """Split retained interactions into n partitions, respecting dependency clustering if available."""
        if self.dependency_grouper:
            return self.dependency_grouper.partition_into_dependency_groups(
                available_ids=interaction_ids,
                max_groups=n,
            )
        # Fallback standard equal partitioning
        k, m = divmod(len(interaction_ids), n)
        return [
            interaction_ids[i * k + min(i, m) : (i + 1) * k + min(i + 1, m)]
            for i in range(n)
            if (i * k + min(i, m)) < len(interaction_ids)
        ]

    async def minimize(self) -> MinimizationReport:
        """
        Execute full ReplayDD minimization workflow.
        Returns final canonical MinimizationReport.
        """
        all_ids = self.candidate_builder.all_interaction_ids
        logger.info(
            "Starting ReplayDD minimization on workflow '%s' with %d initial interactions",
            self.config.workflow_id,
            len(all_ids),
        )
        self.budget_manager.reset()

        # Build baseline candidate
        current_candidate = self.candidate_builder.build_candidate(
            retained_interaction_ids=all_ids,
            generation=0,
        )

        # Baseline evaluation check
        baseline_eval = await self._evaluate_candidate_safe(current_candidate)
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
            notes=(
                "Target failure verified on baseline workflow"
                if baseline_eval.matches_target_failure
                else f"Baseline failed to reproduce target failure: {baseline_eval.outcome}"
            ),
        )
        self.steps.append(step)
        self.step_counter += 1

        if not baseline_eval.matches_target_failure:
            logger.warning(
                "Baseline workflow did not reproduce target failure hash '%s' (outcome=%s)",
                self.config.target_failure_hash,
                baseline_eval.outcome,
            )

        n = min(self.config.initial_partitions, len(all_ids))

        # Main Delta Debugging reduction loop
        while len(current_candidate.retained_interaction_ids) > 1 and n <= len(
            current_candidate.retained_interaction_ids
        ):
            if not self.budget_manager.has_budget():
                logger.warning("Minimization budget exhausted during partition loop.")
                break

            active_ids = current_candidate.retained_interaction_ids
            partitions = self._split_into_partitions(active_ids, n)
            partitions = [p for p in partitions if p]

            reduction_found = False

            # Phase 1: Subset testing
            candidates_to_test: List[CandidateWorkflow] = []
            for idx, part in enumerate(partitions):
                cand = self.candidate_builder.build_candidate(
                    retained_interaction_ids=part,
                    parent_candidate_id=current_candidate.candidate_id,
                    generation=current_candidate.generation + 1,
                    partition_index=idx,
                    partition_count=n,
                    is_complement=False,
                )
                # Static validation check
                is_valid, reason = self.validator.validate_candidate(cand)
                if not is_valid:
                    self.invalid_candidates_avoided += 1
                    step = MinimizationStep(
                        step_number=self.step_counter,
                        phase="partition_reduction",
                        partitions=n,
                        candidate_id=cand.candidate_id,
                        candidate_hash=cand.candidate_hash,
                        retained_count=len(part),
                        outcome=EvaluationOutcome.INVALID_WORKFLOW,
                        accepted=False,
                        elapsed_time_seconds=self.budget_manager.elapsed_seconds,
                        notes=f"Static rejection of partition {idx + 1}/{n}: {reason}",
                    )
                    self.steps.append(step)
                    self.step_counter += 1
                    continue
                candidates_to_test.append(cand)

            if self.ranker and candidates_to_test:
                candidates_to_test = self.ranker.rank_candidates(candidates_to_test)

            for cand in candidates_to_test:
                eval_res = await self._evaluate_candidate_safe(cand)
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
                    notes=f"Subset candidate {cand.candidate_id} ({len(cand.retained_interaction_ids)} items)",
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

            # Phase 2: Complement testing
            complements_to_test: List[CandidateWorkflow] = []
            for idx, part in enumerate(partitions):
                part_set = set(part)
                # If dependency grouping is on, expand removal set to include all downstream consumers
                if self.dependency_grouper:
                    expanded_removed = self.dependency_grouper.close_removal_set(part_set)
                else:
                    expanded_removed = part_set

                complement_ids = [iid for iid in active_ids if iid not in expanded_removed]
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

                # Static validation check
                is_valid, reason = self.validator.validate_candidate(cand)
                if not is_valid:
                    self.invalid_candidates_avoided += 1
                    step = MinimizationStep(
                        step_number=self.step_counter,
                        phase="complement_reduction",
                        partitions=n,
                        candidate_id=cand.candidate_id,
                        candidate_hash=cand.candidate_hash,
                        retained_count=len(complement_ids),
                        outcome=EvaluationOutcome.INVALID_WORKFLOW,
                        accepted=False,
                        elapsed_time_seconds=self.budget_manager.elapsed_seconds,
                        notes=f"Static rejection of complement {idx + 1}/{n}: {reason}",
                    )
                    self.steps.append(step)
                    self.step_counter += 1
                    continue
                complements_to_test.append(cand)

            if self.ranker and complements_to_test:
                complements_to_test = self.ranker.rank_candidates(complements_to_test)

            for cand in complements_to_test:
                eval_res = await self._evaluate_candidate_safe(cand)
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
                    notes=f"Complement candidate {cand.candidate_id} ({len(cand.retained_interaction_ids)} items)",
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

            # Phase 3: Increase granularity
            if n >= len(active_ids):
                # Cannot partition into more pieces than elements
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
                notes=f"Increased partition granularity to n={n}",
            )
            self.steps.append(step)
            self.step_counter += 1

        # Phase 4: Final 1-minimality verification
        is_1_minimal = False
        if self.config.verify_1_minimality and self.budget_manager.has_budget():
            verifier = MinimalityVerifier(
                candidate_builder=self.candidate_builder,
                eval_fn=self._evaluate_candidate_safe,
                validator=self.validator,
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
            self.invalid_candidates_avoided += verifier.invalid_candidates_avoided
            self.step_counter += len(verify_steps)

        # Synthesize final MinimizationReport
        orig_count = len(all_ids)
        min_count = len(current_candidate.retained_interaction_ids)
        reduction_ratio = round((orig_count - min_count) / max(orig_count, 1), 4)

        report = MinimizationReport(
            schema_version="1.0",
            minimization_id=self.config.minimization_id,
            workflow_id=self.config.workflow_id,
            algorithm=self.config.algorithm,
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
            invalid_candidates_avoided=self.invalid_candidates_avoided,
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
            "Minimization completed: reduced %d -> %d interactions (ratio: %.1f%%, 1-minimal: %s, duration: %.2fs)",
            orig_count,
            min_count,
            reduction_ratio * 100.0,
            is_1_minimal,
            report.total_duration_seconds,
        )
        return report

