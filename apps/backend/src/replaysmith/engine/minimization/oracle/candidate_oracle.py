"""Candidate execution oracle wrapping ReplayOrchestrator with state resets and fingerprint comparison."""

import asyncio
from datetime import datetime, timezone
import logging
import time
from typing import Optional
import uuid
import httpx

from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import (
    CandidateEvaluation,
    EvaluationOutcome,
)
from replaysmith.engine.rebinding.rebinding.reference_resolver import UnresolvedReferenceError
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.executor.secret_provider import (
    InMemorySecretProvider,
    SecretProvider,
)
from replaysmith.engine.replay.models.configuration import (
    ExecutionMode,
    ReplayConfiguration,
    StateResetStrategyType,
)

logger = logging.getLogger("replaysmith.minimization.oracle")


class CandidateExecutionOracle:
    """
    Executes a CandidateWorkflow against the target environment under clean state reset
    and strictly validates whether the candidate reproduces the target failure fingerprint.
    """

    def __init__(
        self,
        config: MinimizationConfiguration,
        orchestrator: Optional[ReplayOrchestrator] = None,
        environment: Optional[TargetEnvironment] = None,
        secret_provider: Optional[SecretProvider] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.config = config
        self.orchestrator = orchestrator or ReplayOrchestrator()
        self.environment = environment
        self.secret_provider = secret_provider or (
            InMemorySecretProvider(config.secret_bindings) if config.secret_bindings else None
        )
        self.http_client = http_client

    async def evaluate_candidate(
        self,
        candidate: CandidateWorkflow,
    ) -> CandidateEvaluation:
        """
        Execute candidate replay with fresh environment state reset.
        Compare observed failure structural hash with config.target_failure_hash.
        """
        start_time = time.perf_counter()
        retained_count = len(candidate.retained_interaction_ids)

        if not candidate.templated_workflow:
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=retained_count,
                outcome=EvaluationOutcome.INVALID_WORKFLOW,
                rejection_reason="Candidate has no runnable workflow template.",
                duration_ms=(time.perf_counter() - start_time) * 1000.0,
            )

        replay_id = f"eval-{uuid.uuid4().hex[:10]}"
        strat = StateResetStrategyType.ADMIN_ENDPOINT
        strat_key = str(self.config.state_reset_strategy).upper()
        if strat_key in StateResetStrategyType.__members__:
            strat = StateResetStrategyType[strat_key]

        replay_config = ReplayConfiguration(
            replay_id=replay_id,
            workflow_id=candidate.candidate_id,
            authorized_target_origin=self.config.authorized_target_origin,
            execution_mode=ExecutionMode.DOCKER,
            state_reset_strategy=strat,
            execution_seed=self.config.execution_seed,
            request_timeout_seconds=self.config.candidate_timeout_seconds,
            secret_bindings=self.config.secret_bindings,
            target_failure_hash=self.config.target_failure_hash,
        )

        try:
            report = await asyncio.wait_for(
                self.orchestrator.execute_replay(
                    workflow=candidate.templated_workflow,
                    config=replay_config,
                    environment=self.environment,
                    secret_provider=self.secret_provider,
                    persist_report=False,
                    bug_mode=True,
                    http_client=self.http_client,
                ),
                timeout=self.config.candidate_timeout_seconds + 5.0,
            )

            duration_ms = (time.perf_counter() - start_time) * 1000.0
            attempted = report.execution.interactions_attempted
            successful = report.execution.interactions_successful
            failed = report.execution.interactions_failed

            observed_hash: Optional[str] = None
            if report.observed_failure and report.observed_failure.fingerprint:
                observed_hash = report.observed_failure.fingerprint.structural_hash

            if observed_hash and observed_hash == self.config.target_failure_hash:
                outcome = EvaluationOutcome.TARGET_FAILURE_PRESERVED
                matches = True
            elif observed_hash or report.observed_failure:
                # Failure observed, but structural hash or properties do not match target -> slippage
                outcome = EvaluationOutcome.DIFFERENT_FAILURE
                matches = False
            else:
                # Replay completed successfully without failure -> bug not reproduced
                outcome = EvaluationOutcome.SUCCESS
                matches = False

            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=retained_count,
                outcome=outcome,
                failure_signature=report.observed_failure,
                observed_failure_hash=observed_hash,
                matches_target_failure=matches,
                duration_ms=duration_ms,
                interactions_attempted=attempted,
                interactions_successful=successful,
                interactions_failed=failed,
                cached=False,
            )

        except asyncio.TimeoutError:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=retained_count,
                outcome=EvaluationOutcome.TIMEOUT,
                matches_target_failure=False,
                duration_ms=duration_ms,
                rejection_reason=f"Candidate evaluation timed out after {self.config.candidate_timeout_seconds}s",
            )
        except UnresolvedReferenceError as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=retained_count,
                outcome=EvaluationOutcome.UNRESOLVED_REFERENCE,
                matches_target_failure=False,
                duration_ms=duration_ms,
                rejection_reason=f"Unresolved reference during replay: {str(exc)}",
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            logger.warning("Error evaluating candidate %s: %s", candidate.candidate_id, exc)
            return CandidateEvaluation(
                candidate_id=candidate.candidate_id,
                candidate_hash=candidate.candidate_hash,
                retained_interaction_count=retained_count,
                outcome=EvaluationOutcome.EXECUTION_ERROR,
                matches_target_failure=False,
                duration_ms=duration_ms,
                rejection_reason=f"Candidate execution error: {str(exc)}",
            )
