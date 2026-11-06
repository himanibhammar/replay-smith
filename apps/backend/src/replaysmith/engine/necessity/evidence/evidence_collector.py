"""Collector translating counterfactual experiments into atomic evidence records."""

import logging
from typing import List
from replaysmith.engine.necessity.models.evidence import (
    EvidencePolarity,
    EvidenceRecord,
    EvidenceType,
)
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
    ExperimentValidity,
)
from replaysmith.engine.necessity.models.necessity import InteractionRole

logger = logging.getLogger(__name__)


class EvidenceCollector:
    """Translates counterfactual experiment outcomes into typed evidence records."""

    def collect(self, experiment: CounterfactualExperiment) -> List[EvidenceRecord]:
        """Convert a single completed counterfactual experiment into evidence records.

        Args:
            experiment: Completed counterfactual experiment with result summary.

        Returns:
            List of EvidenceRecord instances.
        """
        if not experiment.result:
            logger.debug(f"Experiment {experiment.experiment_id} has no result; no evidence collected.")
            return []

        if experiment.result.validity != ExperimentValidity.VALID:
            logger.debug(
                f"Experiment {experiment.experiment_id} invalid ({experiment.result.validity}); skipping evidence."
            )
            return []

        exp_type = experiment.experiment_type
        target_id = experiment.target_interaction_id
        exp_id = experiment.experiment_id
        reproduced = experiment.result.target_failure_reproduced
        records: List[EvidenceRecord] = []

        if exp_type == ExperimentType.SINGLE_DELETION:
            records.extend(self._collect_deletion_evidence(target_id, exp_id, reproduced, experiment))
        elif exp_type == ExperimentType.STATE_INJECTION:
            records.extend(self._collect_state_injection_evidence(target_id, exp_id, reproduced, experiment))
        elif exp_type == ExperimentType.TRIGGER_ISOLATION:
            records.extend(self._collect_trigger_isolation_evidence(target_id, exp_id, reproduced, experiment))
        elif exp_type == ExperimentType.SYMPTOM_IDENTIFICATION:
            records.extend(self._collect_symptom_evidence(target_id, exp_id, reproduced, experiment))
        elif exp_type == ExperimentType.SUBSTITUTION:
            records.extend(self._collect_substitution_evidence(target_id, exp_id, reproduced, experiment))

        return records

    def _collect_deletion_evidence(
        self,
        target_id: str,
        exp_id: str,
        reproduced: bool,
        experiment: CounterfactualExperiment,
    ) -> List[EvidenceRecord]:
        records: List[EvidenceRecord] = []
        if reproduced:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
                    target_role=InteractionRole.NOISE,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.90,
                    description=f"Interaction {target_id} was deleted and target failure H* still reproduced.",
                    observed_details={"reproduced": True},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.90,
                    description=f"Deleting interaction {target_id} did not prevent target failure.",
                    observed_details={"reproduced": True},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
                    target_role=InteractionRole.SETUP,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.90,
                    description=f"Interaction {target_id} is not a necessary setup step (workflow fails without it).",
                    observed_details={"reproduced": True},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
                    target_role=InteractionRole.SYMPTOM,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.90,
                    description=f"Target failure reproduced even when {target_id} was omitted.",
                    observed_details={"reproduced": True},
                )
            )
        else:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_LOST,
                    target_role=InteractionRole.NOISE,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.95,
                    description=f"Deleting interaction {target_id} prevented target failure reproduction; not noise.",
                    observed_details={"reproduced": False},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_LOST,
                    target_role=InteractionRole.SETUP,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.50,
                    description=f"Interaction {target_id} is required on the failure path.",
                    observed_details={"reproduced": False},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_LOST,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.50,
                    description=f"Interaction {target_id} is required on the failure path.",
                    observed_details={"reproduced": False},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.DELETION_FAILURE_LOST,
                    target_role=InteractionRole.SYMPTOM,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.50,
                    description=f"Interaction {target_id} is required on the failure path.",
                    observed_details={"reproduced": False},
                )
            )
        return records

    def _collect_state_injection_evidence(
        self,
        target_id: str,
        exp_id: str,
        reproduced: bool,
        experiment: CounterfactualExperiment,
    ) -> List[EvidenceRecord]:
        records: List[EvidenceRecord] = []
        if reproduced:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.STATE_INJECTION_RESTORES_FAILURE,
                    target_role=InteractionRole.SETUP,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.95,
                    description=(
                        f"Direct injection of equivalent state restored target failure H* "
                        f"without executing {target_id}."
                    ),
                    observed_details={"injected_state": experiment.injected_state},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.STATE_INJECTION_RESTORES_FAILURE,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.90,
                    description=(
                        f"Executing {target_id} is not the defect trigger because equivalent "
                        f"state injection reproduces the defect without the HTTP request."
                    ),
                    observed_details={"injected_state": experiment.injected_state},
                )
            )
        else:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.STATE_INJECTION_FAILS,
                    target_role=InteractionRole.SETUP,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.60,
                    description=(
                        f"State injection failed to restore target failure H* when {target_id} "
                        f"was omitted; request itself or additional unmodeled state was required."
                    ),
                    observed_details={"injected_state": experiment.injected_state},
                )
            )
        return records

    def _collect_trigger_isolation_evidence(
        self,
        target_id: str,
        exp_id: str,
        reproduced: bool,
        experiment: CounterfactualExperiment,
    ) -> List[EvidenceRecord]:
        records: List[EvidenceRecord] = []
        if not reproduced:
            status_code = experiment.result.status_code_observed if experiment.result else None
            # If the candidate workflow failed with a client error (e.g. 400 Bad Request on invalid coupon),
            # this does not isolate the trigger parameter because the request itself was rejected.
            if status_code and 400 <= status_code < 500:
                records.append(
                    EvidenceRecord(
                        interaction_id=target_id,
                        experiment_id=exp_id,
                        evidence_type=EvidenceType.INPUT_MUTATION_PRESERVES_FAILURE,
                        target_role=InteractionRole.TRIGGER,
                        polarity=EvidencePolarity.CONTRADICTS,
                        weight=0.75,
                        description=(
                            f"Alternative input mutation on {target_id} caused client error ({status_code}); "
                            f"invalid alternative input does not establish trigger isolation."
                        ),
                        observed_details={"status_code": status_code, "mutations": experiment.mutations},
                    )
                )
                return records

            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.95,
                    description=(
                        f"Mutating input parameters of {target_id} while preserving setup state "
                        f"prevented target failure H*."
                    ),
                    observed_details={"mutations": experiment.mutations},
                )
            )
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE,
                    target_role=InteractionRole.NOISE,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.95,
                    description=f"Input variation of {target_id} controls defect manifestation; not noise.",
                    observed_details={"mutations": experiment.mutations},
                )
            )
        else:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.INPUT_MUTATION_PRESERVES_FAILURE,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.80,
                    description=(
                        f"Mutating input parameters of {target_id} did not prevent target failure; "
                        f"input value may not be the specific defect trigger."
                    ),
                    observed_details={"mutations": experiment.mutations},
                )
            )
        return records

    def _collect_symptom_evidence(
        self,
        target_id: str,
        exp_id: str,
        reproduced: bool,
        experiment: CounterfactualExperiment,
    ) -> List[EvidenceRecord]:
        records: List[EvidenceRecord] = []
        is_pure_query = bool(experiment.metadata.get("is_pure_query", False)) if experiment.metadata else False
        http_method = experiment.metadata.get("http_method") if experiment.metadata else None

        # In symptom experiments, we test if the defect is observed or if server fault state pre-exists.
        if reproduced:
            if is_pure_query:
                records.append(
                    EvidenceRecord(
                        interaction_id=target_id,
                        experiment_id=exp_id,
                        evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED,
                        target_role=InteractionRole.SYMPTOM,
                        polarity=EvidencePolarity.SUPPORTS,
                        weight=0.90,
                        description=(
                            f"Target interaction {target_id} ({http_method or 'GET'}) is a pure observation query "
                            f"surfacing the pre-existing server failure."
                        ),
                        observed_details={"mutations": experiment.mutations, "is_pure_query": True},
                    )
                )
            else:
                # Transactional / mutating interaction: defect execution site coupled with observation
                records.append(
                    EvidenceRecord(
                        interaction_id=target_id,
                        experiment_id=exp_id,
                        evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED,
                        target_role=InteractionRole.SYMPTOM,
                        polarity=EvidencePolarity.SUPPORTS,
                        weight=0.50,
                        description=(
                            f"Target interaction {target_id} ({http_method or 'POST'}) manifests failure H*, but performs "
                            f"internal calculations (defect execution site), exhibiting execution-observation coupling."
                        ),
                        observed_details={"mutations": experiment.mutations, "is_pure_query": False},
                    )
                )

            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED,
                    target_role=InteractionRole.TRIGGER,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.70,
                    description=(
                        f"Interaction {target_id} appears to be the observation/symptom manifestation site "
                        f"rather than the root causal activation."
                    ),
                    observed_details={"mutations": experiment.mutations},
                )
            )
        else:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.SYMPTOM_ISOLATION_FAILURE_ABSENT,
                    target_role=InteractionRole.SYMPTOM,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.70,
                    description=(
                        f"Symptom isolation test did not reveal pre-existing server fault prior to {target_id}."
                    ),
                    observed_details={"mutations": experiment.mutations},
                )
            )
        return records

    def _collect_substitution_evidence(
        self,
        target_id: str,
        exp_id: str,
        reproduced: bool,
        experiment: CounterfactualExperiment,
    ) -> List[EvidenceRecord]:
        records: List[EvidenceRecord] = []
        if reproduced:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.SUBSTITUTION_FAILURE_PRESERVED,
                    target_role=InteractionRole.NOISE,
                    polarity=EvidencePolarity.SUPPORTS,
                    weight=0.85,
                    description=f"Substituting interaction {target_id} preserved target failure H*.",
                    observed_details={"reproduced": True},
                )
            )
        else:
            records.append(
                EvidenceRecord(
                    interaction_id=target_id,
                    experiment_id=exp_id,
                    evidence_type=EvidenceType.SUBSTITUTION_FAILURE_LOST,
                    target_role=InteractionRole.NOISE,
                    polarity=EvidencePolarity.CONTRADICTS,
                    weight=0.85,
                    description=f"Substituting interaction {target_id} prevented target failure H*.",
                    observed_details={"reproduced": False},
                )
            )
        return records
