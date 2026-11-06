"""Symptom identification counterfactual experiment runner."""

import logging
from typing import List, Optional
import uuid

from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
)
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.necessity.symptom")


class SymptomExperimentRunner:
    """Runs symptom identification counterfactual experiments."""

    def __init__(self, executor: CounterfactualExecutor) -> None:
        self.executor = executor

    async def run_symptom_isolation(
        self,
        target_interaction_id: str,
        target_interaction_index: Optional[int],
        active_interaction_ids: List[str],
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        timeout_seconds: float = 60.0,
        authorized_target_origin: str = "http://localhost:8000",
        http_method: Optional[str] = None,
    ) -> CounterfactualExperiment:
        """Execute symptom identification experiment evaluating observation role.

        Args:
            target_interaction_id: Observation interaction ID.
            target_interaction_index: 0-based sequence index.
            active_interaction_ids: Current sequence of retained interaction IDs.
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            timeout_seconds: Per-run timeout limit.
            authorized_target_origin: Base URL of target application.
            http_method: Optional HTTP method (GET, POST, etc.) of target interaction.

        Returns:
            Completed CounterfactualExperiment with result summary.
        """
        exp_id = f"exp-sym-{uuid.uuid4().hex[:8]}"

        is_pure_query = (http_method or "GET").upper() in ("GET", "HEAD")
        desc = (
            f"Symptom identification for pure observation query {target_interaction_id}"
            if is_pure_query
            else f"Defect execution & symptom manifestation analysis for transactional {target_interaction_id} ({http_method or 'POST'})"
        )

        experiment = CounterfactualExperiment(
            experiment_id=exp_id,
            experiment_type=ExperimentType.SYMPTOM_IDENTIFICATION,
            target_interaction_id=target_interaction_id,
            target_interaction_index=target_interaction_index,
            description=desc,
            retained_interaction_ids=list(active_interaction_ids),
            metadata={"http_method": http_method, "is_pure_query": is_pure_query},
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

