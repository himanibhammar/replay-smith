"""Substitution counterfactual experiment runner."""

import logging
from typing import List, Optional
import uuid

from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
)
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.necessity.substitution")


class SubstitutionExperimentRunner:
    """Runs substitution counterfactual experiments replacing interactions with no-ops."""

    def __init__(self, executor: CounterfactualExecutor) -> None:
        self.executor = executor

    async def run_substitution(
        self,
        target_interaction_id: str,
        target_interaction_index: Optional[int],
        active_interaction_ids: List[str],
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        timeout_seconds: float = 60.0,
        authorized_target_origin: str = "http://localhost:8000",
    ) -> CounterfactualExperiment:
        """Execute substitution experiment.

        Args:
            target_interaction_id: Interaction ID being substituted.
            target_interaction_index: 0-based sequence index.
            active_interaction_ids: Current sequence of retained interaction IDs.
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            timeout_seconds: Per-run timeout limit.
            authorized_target_origin: Base URL of target application.

        Returns:
            Completed CounterfactualExperiment with result summary.
        """
        retained = [iid for iid in active_interaction_ids if iid != target_interaction_id]
        exp_id = f"exp-sub-{uuid.uuid4().hex[:8]}"

        experiment = CounterfactualExperiment(
            experiment_id=exp_id,
            experiment_type=ExperimentType.SUBSTITUTION,
            target_interaction_id=target_interaction_id,
            target_interaction_index=target_interaction_index,
            description=f"Substitution of interaction {target_interaction_id}",
            retained_interaction_ids=retained,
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

