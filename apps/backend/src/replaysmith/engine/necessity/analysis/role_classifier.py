"""Classifier assigning primary and secondary interaction roles from aggregated evidence."""

from typing import List, Optional
from replaysmith.engine.necessity.analysis.confidence import ConfidenceScorer
from replaysmith.engine.necessity.evidence.evidence_aggregator import AggregatedInteractionEvidence
from replaysmith.engine.necessity.evidence.evidence_validator import EvidenceValidationStatus, ValidationResult
from replaysmith.engine.necessity.models.evidence import EvidenceType
from replaysmith.engine.necessity.models.necessity import (
    ClassificationStatus,
    ConfidenceLevel,
    InteractionRole,
    NecessityClassification,
)


class RoleClassifier:
    """Classifies interaction causal/functional roles using aggregated counterfactual evidence."""

    def __init__(self, confidence_scorer: Optional[ConfidenceScorer] = None) -> None:
        self.confidence_scorer = confidence_scorer or ConfidenceScorer()

    def classify(
        self,
        interaction_id: str,
        interaction_index: Optional[int],
        http_method: Optional[str],
        endpoint: Optional[str],
        aggregated: AggregatedInteractionEvidence,
        validation: ValidationResult,
    ) -> NecessityClassification:
        """Classify the role of an individual interaction.

        Args:
            interaction_id: Target interaction ID.
            interaction_index: Sequence index in workflow.
            http_method: HTTP verb (GET, POST, etc.).
            endpoint: HTTP path or target URI.
            aggregated: Aggregated empirical evidence.
            validation: Soundness validation result.

        Returns:
            NecessityClassification instance.
        """
        experiment_ids = sorted(
            list({r.experiment_id for r in aggregated.all_evidence if r.experiment_id})
        )

        # Handle invalid, empty, or contradictory evidence
        if not validation.is_valid or validation.status == EvidenceValidationStatus.CONTRADICTORY:
            unresolved = list(validation.issues)
            unresolved.extend(validation.recommendations)
            return NecessityClassification(
                interaction_id=interaction_id,
                interaction_index=interaction_index,
                http_method=http_method,
                endpoint=endpoint,
                primary_role=InteractionRole.UNCLEAR,
                secondary_roles=[],
                confidence_score=0.10,
                confidence_level=ConfidenceLevel.VERY_LOW,
                classification_status=ClassificationStatus.INCONCLUSIVE,
                supporting_evidence=[],
                contradicting_evidence=[str(issue) for issue in validation.issues],
                experiment_ids=experiment_ids,
                explanation="Evidence is contradictory, insufficient, or baseline reproduction failed.",
                unresolved_questions=unresolved,
            )

        # Collect distinct evidence types
        evidence_types = {r.evidence_type for r in aggregated.all_evidence}

        # Determine primary role
        primary_role, secondary_roles = self._determine_roles(
            aggregated=aggregated,
            evidence_types=evidence_types,
            http_method=http_method,
        )

        # Calculate confidence
        confidence_score = self.confidence_scorer.calculate_confidence(primary_role, aggregated)
        confidence_level = self.confidence_scorer.score_to_level(confidence_score)

        # Determine status
        if confidence_level == ConfidenceLevel.HIGH and primary_role != InteractionRole.UNCLEAR:
            status = ClassificationStatus.CONFIRMED
        elif confidence_level == ConfidenceLevel.MEDIUM and primary_role != InteractionRole.UNCLEAR:
            status = ClassificationStatus.PROVISIONAL
        else:
            status = ClassificationStatus.INCONCLUSIVE

        supporting = aggregated.supporting_evidence_by_role.get(primary_role, [])
        contradicting = aggregated.contradicting_evidence_by_role.get(primary_role, [])

        explanation = self._build_explanation(
            primary_role=primary_role,
            interaction_id=interaction_id,
            http_method=http_method,
            endpoint=endpoint,
            supporting=supporting,
            evidence_types=evidence_types,
        )

        unresolved_questions = self._build_unresolved_questions(
            primary_role=primary_role,
            evidence_types=evidence_types,
            status=status,
            http_method=http_method,
        )

        return NecessityClassification(
            interaction_id=interaction_id,
            interaction_index=interaction_index,
            http_method=http_method,
            endpoint=endpoint,
            primary_role=primary_role,
            secondary_roles=secondary_roles,
            confidence_score=confidence_score,
            confidence_level=confidence_level,
            classification_status=status,
            supporting_evidence=supporting,
            contradicting_evidence=contradicting,
            experiment_ids=experiment_ids,
            explanation=explanation,
            unresolved_questions=unresolved_questions,
        )

    def _determine_roles(
        self,
        aggregated: AggregatedInteractionEvidence,
        evidence_types: set,
        http_method: Optional[str] = None,
    ) -> tuple[InteractionRole, List[InteractionRole]]:
        """Determine primary role and secondary roles based on evidence hierarchy."""
        # 1. Gold standard for NOISE: deletion preserves target failure H*
        if EvidenceType.DELETION_FAILURE_PRESERVED in evidence_types:
            return InteractionRole.NOISE, []

        # 2. Gold standard for SETUP: state injection restores H* without executing request
        if EvidenceType.STATE_INJECTION_RESTORES_FAILURE in evidence_types:
            secondary = []
            if aggregated.role_scores.get(InteractionRole.TRIGGER, 0) > 0.3:
                secondary.append(InteractionRole.TRIGGER)
            return InteractionRole.SETUP, secondary

        # 3. Gold standard for TRIGGER: input mutation prevents H* while retaining setup
        if EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE in evidence_types:
            return InteractionRole.TRIGGER, []

        # 4. Evaluation for SYMPTOM: failure observed at endpoint
        if EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED in evidence_types:
            # If the interaction is a mutating/transactional HTTP request (POST, PUT, PATCH, DELETE),
            # it executes internal business transactions/calculations (defect execution site) rather
            # than serving purely as a passive observation point. This produces epistemic ambiguity.
            if http_method and http_method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
                return InteractionRole.UNCLEAR, [InteractionRole.SYMPTOM]
            return InteractionRole.SYMPTOM, []

        # 5. Fallback based on net scores
        candidate_roles = [
            InteractionRole.SETUP,
            InteractionRole.TRIGGER,
            InteractionRole.SYMPTOM,
            InteractionRole.NOISE,
        ]
        sorted_roles = sorted(
            candidate_roles,
            key=lambda r: aggregated.role_scores.get(r, 0.0),
            reverse=True,
        )

        top_role = sorted_roles[0]
        top_score = aggregated.role_scores.get(top_role, 0.0)

        if top_score <= 0.0:
            return InteractionRole.UNCLEAR, []

        secondaries = [
            r for r in sorted_roles[1:]
            if aggregated.role_scores.get(r, 0.0) > 0.2 and r != InteractionRole.NOISE
        ]

        return top_role, secondaries

    def _build_explanation(
        self,
        primary_role: InteractionRole,
        interaction_id: str,
        http_method: Optional[str],
        endpoint: Optional[str],
        supporting: List[str],
        evidence_types: set,
    ) -> str:
        req_desc = f"{http_method or 'HTTP'} {endpoint or interaction_id}"
        if primary_role == InteractionRole.NOISE:
            return (
                f"Interaction {req_desc} is classified as NOISE. Single-interaction deletion "
                f"counterfactual experiments verified that the exact target failure H* reproduces "
                f"without executing this request."
            )
        elif primary_role == InteractionRole.SETUP:
            if EvidenceType.STATE_INJECTION_RESTORES_FAILURE in evidence_types:
                return (
                    f"Interaction {req_desc} is classified as SETUP. While deleting this request breaks "
                    f"the failure path, injecting its resulting state directly into the environment "
                    f"restores the target failure H* without executing this HTTP interaction."
                )
            return (
                f"Interaction {req_desc} is provisionally classified as SETUP because removing it "
                f"prevents reaching or reproducing the target failure, indicating prerequisite state."
            )
        elif primary_role == InteractionRole.TRIGGER:
            if EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE in evidence_types:
                return (
                    f"Interaction {req_desc} is classified as TRIGGER. Counterfactual input mutation "
                    f"confirmed that modifying its parameters prevented the target failure while "
                    f"all prerequisite setup state was retained."
                )
            return (
                f"Interaction {req_desc} is provisionally classified as TRIGGER based on failure-path "
                f"necessity and mutation sensitivity."
            )
        elif primary_role == InteractionRole.SYMPTOM:
            return (
                f"Interaction {req_desc} is classified as SYMPTOM. It serves as the terminal observation "
                f"site where the unhandled exception or status code 500 is surfaced to the client."
            )
        elif primary_role == InteractionRole.UNCLEAR:
            if EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED in evidence_types:
                return (
                    f"Interaction {req_desc} is the terminal interaction where failure manifests. "
                    f"However, because it is an active transactional request ({http_method or 'POST'}) executing internal "
                    f"business logic and calculations (defect execution site), it cannot be confirmed purely as a SYMPTOM. "
                    f"Its causal role exhibits epistemic ambiguity between defect execution and symptom manifestation."
                )
            return f"Interaction {req_desc} could not be conclusively classified from available experiments."
        return f"Interaction {req_desc} could not be conclusively classified from available experiments."

    def _build_unresolved_questions(
        self,
        primary_role: InteractionRole,
        evidence_types: set,
        status: ClassificationStatus,
        http_method: Optional[str] = None,
    ) -> List[str]:
        questions: List[str] = []
        if primary_role == InteractionRole.SETUP and EvidenceType.STATE_INJECTION_RESTORES_FAILURE not in evidence_types:
            questions.append("Direct state injection has not yet been verified for this interaction.")
        if primary_role == InteractionRole.TRIGGER and EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE not in evidence_types:
            questions.append("Input mutation space has not been fully explored to isolate specific trigger parameters.")
        if EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED in evidence_types and http_method and http_method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            questions.append(
                "Interaction performs internal business calculations (defect execution site) rather than merely "
                "observing pre-existing corrupt state; cannot be decoupled at the HTTP interface."
            )
        if status != ClassificationStatus.CONFIRMED:
            questions.append("Additional counterfactual discriminator experiments recommended to achieve CONFIRMED status.")
        return questions

