"""Planner orchestrating baseline control and counterfactual experiment campaign."""

import logging
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.experiments.deletion_experiment import DeletionExperimentRunner
from replaysmith.engine.necessity.experiments.state_injection_experiment import StateInjectionExperimentRunner
from replaysmith.engine.necessity.experiments.substitution_experiment import SubstitutionExperimentRunner
from replaysmith.engine.necessity.experiments.symptom_experiment import SymptomExperimentRunner
from replaysmith.engine.necessity.experiments.trigger_isolation_experiment import TriggerIsolationExperimentRunner
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
    ExperimentValidity,
)
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.necessity.planner")


class ExperimentPlanner:
    """Orchestrates comprehensive counterfactual experimentation across a workflow."""

    def __init__(
        self,
        executor: CounterfactualExecutor,
        config: Optional[NecessityAnalysisConfiguration] = None,
    ) -> None:
        self.executor = executor
        self.config = config or NecessityAnalysisConfiguration()
        self.deletion_runner = DeletionExperimentRunner(executor)
        self.state_injection_runner = StateInjectionExperimentRunner(executor)
        self.trigger_runner = TriggerIsolationExperimentRunner(executor)
        self.symptom_runner = SymptomExperimentRunner(executor)
        self.substitution_runner = SubstitutionExperimentRunner(executor)

    @staticmethod
    def _neighbour_mutations(interaction: Any, max_experiments: int = 4) -> List[Dict[str, Any]]:
        """Deterministic +/-1 mutations of the integer top-level JSON body fields of an interaction (v-1 only when it stays >= 1)."""
        body = getattr(getattr(interaction, "request", None), "body", None)
        payload = getattr(body, "json_payload", None)
        if not isinstance(payload, dict):
            return []
        mutations: List[Dict[str, Any]] = []
        for key, value in payload.items():
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            mutations.append({"param": key, "new_value": value + 1})
            if value - 1 >= 1:
                mutations.append({"param": key, "new_value": value - 1})
        return mutations[:max_experiments]

    async def plan_and_execute(
        self,
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        candidate_interaction_ids: Optional[List[str]] = None,
        authorized_target_origin: str = "http://localhost:8000",
    ) -> List[CounterfactualExperiment]:
        """Execute complete counterfactual experimentation campaign.

        Args:
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            candidate_interaction_ids: Optional subset of interaction IDs to evaluate.
            authorized_target_origin: Target application base URL.

        Returns:
            List of completed CounterfactualExperiment records.
        """
        all_experiments: List[CounterfactualExperiment] = []

        active_ids = candidate_interaction_ids or [
            i.interaction_id for i in base_template.interactions
        ]
        interactions_by_id = {i.interaction_id: i for i in base_template.interactions}

        # Phase 1: Baseline control reproduction
        baseline_exp = CounterfactualExperiment(
            experiment_id=f"exp-base-{uuid.uuid4().hex[:8]}",
            experiment_type=ExperimentType.BASELINE_REPRODUCTION,
            target_interaction_id="baseline-workflow",
            target_interaction_index=None,
            description="Baseline unmodified reproduction check",
            retained_interaction_ids=list(active_ids),
        )
        baseline_result = await self.executor.execute_experiment(
            experiment=baseline_exp,
            base_template=base_template,
            target_failure_hash=target_failure_hash,
            timeout_seconds=self.config.execution_timeout_seconds,
            authorized_target_origin=authorized_target_origin,
        )
        baseline_exp.result = baseline_result
        all_experiments.append(baseline_exp)

        if not baseline_result.target_failure_reproduced:
            logger.warning("Baseline control failed to reproduce target failure H*. Aborting further experiments.")
            return all_experiments

        # Phase 2: Single-deletion sweep
        candidate_noise_ids: List[str] = []
        candidate_necessary_ids: List[str] = []

        if self.config.enable_deletion:
            for idx, iid in enumerate(active_ids):
                del_exp = await self.deletion_runner.run_deletion(
                    target_interaction_id=iid,
                    target_interaction_index=idx,
                    active_interaction_ids=active_ids,
                    base_template=base_template,
                    target_failure_hash=target_failure_hash,
                    timeout_seconds=self.config.execution_timeout_seconds,
                    authorized_target_origin=authorized_target_origin,
                )
                all_experiments.append(del_exp)

                if del_exp.result and del_exp.result.target_failure_reproduced:
                    candidate_noise_ids.append(iid)
                else:
                    candidate_necessary_ids.append(iid)

        # Phase 3: Substitution for candidate noise
        if self.config.enable_substitution:
            for iid in candidate_noise_ids:
                sub_exp = await self.substitution_runner.run_substitution(
                    target_interaction_id=iid,
                    target_interaction_index=active_ids.index(iid) if iid in active_ids else None,
                    active_interaction_ids=active_ids,
                    base_template=base_template,
                    target_failure_hash=target_failure_hash,
                    timeout_seconds=self.config.execution_timeout_seconds,
                    authorized_target_origin=authorized_target_origin,
                )
                all_experiments.append(sub_exp)

        # Phase 4: State injection for necessary interactions
        if self.config.enable_state_injection:
            for iid in candidate_necessary_ids:
                injection_spec = self.config.custom_state_injections.get(iid)
                if injection_spec:
                    inj_exp = await self.state_injection_runner.run_state_injection(
                        target_interaction_id=iid,
                        target_interaction_index=active_ids.index(iid) if iid in active_ids else None,
                        active_interaction_ids=active_ids,
                        injected_state=injection_spec,
                        base_template=base_template,
                        target_failure_hash=target_failure_hash,
                        timeout_seconds=self.config.execution_timeout_seconds,
                        authorized_target_origin=authorized_target_origin,
                    )
                    all_experiments.append(inj_exp)

        # Phase 5: Trigger isolation / input mutations for necessary interactions
        if self.config.enable_trigger_isolation:
            for iid in candidate_necessary_ids:
                mutations = self.config.custom_input_mutations.get(iid)
                if mutations:
                    trig_exp = await self.trigger_runner.run_trigger_isolation(
                        target_interaction_id=iid,
                        target_interaction_index=active_ids.index(iid) if iid in active_ids else None,
                        active_interaction_ids=active_ids,
                        mutations=mutations,
                        base_template=base_template,
                        target_failure_hash=target_failure_hash,
                        timeout_seconds=self.config.execution_timeout_seconds,
                        authorized_target_origin=authorized_target_origin,
                    )
                    all_experiments.append(trig_exp)
                elif self.config.http_class_aware:
                    for mutation in self._neighbour_mutations(interactions_by_id.get(iid)):
                        trig_exp = await self.trigger_runner.run_trigger_isolation(
                            target_interaction_id=iid,
                            target_interaction_index=active_ids.index(iid) if iid in active_ids else None,
                            active_interaction_ids=active_ids,
                            mutations=[mutation],
                            base_template=base_template,
                            target_failure_hash=target_failure_hash,
                            timeout_seconds=self.config.execution_timeout_seconds,
                            authorized_target_origin=authorized_target_origin,
                        )
                        res = trig_exp.result
                        if res and not res.target_failure_reproduced and res.status_code_observed is not None and res.status_code_observed >= 500:
                            # The mutated workflow broke differently (server error): that does not show the mutated input prevents the failure.
                            res.validity = ExperimentValidity.EXECUTION_ERROR
                        all_experiments.append(trig_exp)

        # Phase 6: Symptom evaluation on terminal observation site
        if self.config.enable_symptom_isolation and candidate_necessary_ids:
            # The terminal interaction in the necessary sequence is the prime symptom candidate
            terminal_id = candidate_necessary_ids[-1]
            terminal_meta = interactions_by_id.get(terminal_id)
            terminal_method = terminal_meta.request.method if terminal_meta else None
            sym_exp = await self.symptom_runner.run_symptom_isolation(
                target_interaction_id=terminal_id,
                target_interaction_index=active_ids.index(terminal_id) if terminal_id in active_ids else None,
                active_interaction_ids=active_ids,
                base_template=base_template,
                target_failure_hash=target_failure_hash,
                timeout_seconds=self.config.execution_timeout_seconds,
                authorized_target_origin=authorized_target_origin,
                http_method=terminal_method,
            )
            all_experiments.append(sym_exp)

        return all_experiments

