"""Trigger isolation counterfactual experiment runner."""

import logging
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
)
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.necessity.trigger_isolation")


class TriggerIsolationExperimentRunner:
    """Runs input mutation experiments testing causal trigger activation."""

    def __init__(self, executor: CounterfactualExecutor) -> None:
        self.executor = executor

    async def run_trigger_isolation(
        self,
        target_interaction_id: str,
        target_interaction_index: Optional[int],
        active_interaction_ids: List[str],
        mutations: List[Dict[str, Any]],
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        timeout_seconds: float = 60.0,
        authorized_target_origin: str = "http://localhost:8000",
    ) -> CounterfactualExperiment:
        """Execute trigger isolation experiment with input mutations while keeping setup intact.

        Args:
            target_interaction_id: Suspected trigger interaction ID being mutated.
            target_interaction_index: 0-based sequence index.
            active_interaction_ids: Current sequence of retained interaction IDs.
            mutations: Mutations applied to target request inputs.
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            timeout_seconds: Per-run timeout limit.
            authorized_target_origin: Base URL of target application.

        Returns:
            Completed CounterfactualExperiment with result summary.
        """
        exp_id = f"exp-mut-{uuid.uuid4().hex[:8]}"

        # Ensure each mutation targets this interaction if not explicitly set
        for m in mutations:
            if "target_interaction_id" not in m:
                m["target_interaction_id"] = target_interaction_id

        experiment = CounterfactualExperiment(
            experiment_id=exp_id,
            experiment_type=ExperimentType.TRIGGER_ISOLATION,
            target_interaction_id=target_interaction_id,
            target_interaction_index=target_interaction_index,
            description=f"Trigger isolation mutating inputs on interaction {target_interaction_id}",
            retained_interaction_ids=list(active_interaction_ids),
            mutations=mutations,
        )

        result = await self.executor.execute_experiment(
            experiment=experiment,
            base_template=base_template,
            target_failure_hash=target_failure_hash,
            timeout_seconds=timeout_seconds,
            authorized_target_origin=authorized_target_origin,
        )

        experiment.result = result
        return experiment

