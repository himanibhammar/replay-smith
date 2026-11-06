"""Executor for counterfactual workflow experiments with mutations and state injections."""

import copy
import json
import logging
import time
from typing import Any, Dict, List, Optional
import httpx

from replaysmith.engine.ingestion.models.request import HeaderItem, RequestBody
from replaysmith.engine.minimization.construction.candidate_builder import (
    CandidateBuilder,
    compute_candidate_hash,
)
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.evaluation import EvaluationOutcome
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentResultSummary,
    ExperimentValidity,
)
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    WorkflowTemplate,
)
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.executor.secret_provider import SecretProvider

logger = logging.getLogger("replaysmith.necessity.executor")


class CounterfactualExecutor:
    """Executes counterfactual candidate workflows against target application."""

    def __init__(
        self,
        oracle: Optional[CandidateExecutionOracle] = None,
        config: Optional[MinimizationConfiguration] = None,
        orchestrator: Optional[ReplayOrchestrator] = None,
        environment: Optional[TargetEnvironment] = None,
        secret_provider: Optional[SecretProvider] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.oracle = oracle
        self.config = config
        self.orchestrator = orchestrator or ReplayOrchestrator()
        self.environment = environment
        self.secret_provider = secret_provider
        self.http_client = http_client

    async def execute_experiment(
        self,
        experiment: CounterfactualExperiment,
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        timeout_seconds: float = 60.0,
        authorized_target_origin: str = "http://localhost:8000",
    ) -> ExperimentResultSummary:
        """Execute a single counterfactual experiment and return a result summary.

        Args:
            experiment: Proposed counterfactual experiment.
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            timeout_seconds: Max execution timeout.
            authorized_target_origin: Base URL of target application.

        Returns:
            ExperimentResultSummary instance.
        """
        start_time = time.perf_counter()

        # Build candidate with retained interactions
        retained_ids = experiment.retained_interaction_ids or [
            i.interaction_id for i in base_template.interactions
        ]
        builder = CandidateBuilder(base_template)
        candidate = builder.build_candidate(retained_interaction_ids=retained_ids)

        if not candidate.templated_workflow:
            return ExperimentResultSummary(
                experiment_id=experiment.experiment_id,
                experiment_type=experiment.experiment_type,
                target_interaction_id=experiment.target_interaction_id,
                target_interaction_index=experiment.target_interaction_index,
                target_failure_reproduced=False,
                validity=ExperimentValidity.INVALID_PRECONDITION,
                description="Unable to build templated candidate workflow.",
                execution_time_ms=(time.perf_counter() - start_time) * 1000.0,
            )

        # Apply mutations if specified
        mutated_template = self._apply_mutations(
            candidate.templated_workflow,
            experiment.mutations,
        )

        # Apply state injections if specified
        mutated_template = self._apply_state_injection(
            mutated_template,
            experiment.injected_state,
        )

        candidate.templated_workflow = mutated_template

        # Configure or instantiate oracle if not provided
        oracle = self.oracle
        if not oracle:
            min_config = self.config or MinimizationConfiguration(
                workflow_id=base_template.workflow_id,
                target_failure_hash=target_failure_hash,
                authorized_target_origin=authorized_target_origin,
                candidate_timeout_seconds=timeout_seconds,
            )
            oracle = CandidateExecutionOracle(
                config=min_config,
                orchestrator=self.orchestrator,
                environment=self.environment,
                secret_provider=self.secret_provider,
                http_client=self.http_client,
            )

        try:
            evaluation = await oracle.evaluate_candidate(candidate)
            sig = evaluation.failure_signature
            logger.debug(
                "Experiment %s: outcome=%s, matches=%s, observed_hash=%s",
                experiment.experiment_id,
                evaluation.outcome,
                evaluation.matches_target_failure,
                evaluation.observed_failure_hash,
            )
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            validity = ExperimentValidity.VALID
            if evaluation.outcome == EvaluationOutcome.TIMEOUT:
                validity = ExperimentValidity.TIMEOUT
            elif evaluation.outcome in (
                EvaluationOutcome.EXECUTION_ERROR,
                EvaluationOutcome.UNRESOLVED_REFERENCE,
                EvaluationOutcome.INVALID_WORKFLOW,
            ):
                validity = ExperimentValidity.EXECUTION_ERROR

            status_code = None
            error_msg = None
            if evaluation.failure_signature:
                status_code = evaluation.failure_signature.http_status
                error_msg = evaluation.failure_signature.sanitized_error_message

            return ExperimentResultSummary(
                experiment_id=experiment.experiment_id,
                experiment_type=experiment.experiment_type,
                target_interaction_id=experiment.target_interaction_id,
                target_interaction_index=experiment.target_interaction_index,
                target_failure_reproduced=evaluation.matches_target_failure,
                observed_failure_fingerprint=evaluation.observed_failure_hash,
                status_code_observed=status_code,
                error_message_observed=error_msg,
                validity=validity,
                description=f"Outcome: {evaluation.outcome.value}. Matches H*: {evaluation.matches_target_failure}",
                execution_time_ms=duration_ms,
                metadata={
                    "outcome": evaluation.outcome.value,
                    "retained_count": len(retained_ids),
                },
            )

        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            logger.exception("Error executing experiment %s", experiment.experiment_id)
            return ExperimentResultSummary(
                experiment_id=experiment.experiment_id,
                experiment_type=experiment.experiment_type,
                target_interaction_id=experiment.target_interaction_id,
                target_interaction_index=experiment.target_interaction_index,
                target_failure_reproduced=False,
                validity=ExperimentValidity.EXECUTION_ERROR,
                description=f"Execution error: {str(exc)}",
                execution_time_ms=duration_ms,
            )

    def _apply_mutations(
        self,
        template: WorkflowTemplate,
        mutations: List[Dict[str, Any]],
    ) -> WorkflowTemplate:
        """Apply counterfactual input mutations to workflow template."""
        if not mutations:
            return template

        cloned = copy.deepcopy(template)
        for mut in mutations:
            target_id = mut.get("target_interaction_id")
            for inter in cloned.interactions:
                if target_id and inter.interaction_id != target_id:
                    continue

                # Mutate body json payload
                if "body_json" in mut and inter.request.body:
                    body = inter.request.body
                    if isinstance(body.json_payload, dict):
                        body.json_payload.update(mut["body_json"])
                        body.raw_text = json.dumps(body.json_payload)

                # Mutate specific key in json body
                if "param" in mut and "new_value" in mut and inter.request.body:
                    body = inter.request.body
                    if isinstance(body.json_payload, dict):
                        body.json_payload[mut["param"]] = mut["new_value"]
                        body.raw_text = json.dumps(body.json_payload)

                # Mutate headers
                if "headers" in mut:
                    for h_name, h_val in mut["headers"].items():
                        # Replace or add header
                        found = False
                        for h in inter.request.headers:
                            if h.name.lower() == h_name.lower():
                                h.value = h_val
                                found = True
                                break
                        if not found:
                            inter.request.headers.append(HeaderItem(name=h_name, value=h_val))

        return cloned

    def _apply_state_injection(
        self,
        template: WorkflowTemplate,
        injected_state: Optional[Dict[str, Any]],
    ) -> WorkflowTemplate:
        """Inject state attributes (such as auth tokens or headers) into template requests."""
        if not injected_state:
            return template

        cloned = copy.deepcopy(template)

        # If headers are injected (e.g. Authorization token), inject into all retained requests
        headers_to_inject = injected_state.get("headers", {})
        if "auth_token" in injected_state and "Authorization" not in headers_to_inject:
            headers_to_inject["Authorization"] = f"Bearer {injected_state['auth_token']}"

        for h_name, h_val in headers_to_inject.items():
            for inter in cloned.interactions:
                found = False
                for h in inter.request.headers:
                    if h.name.lower() == h_name.lower():
                        h.value = h_val
                        found = True
                        break
                if not found:
                    inter.request.headers.append(HeaderItem(name=h_name, value=h_val))

        return cloned

