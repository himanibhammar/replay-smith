"""Evidence-derived confidence scoring for necessity classifications."""

from typing import Dict, List, Set
from replaysmith.engine.necessity.evidence.evidence_aggregator import AggregatedInteractionEvidence
from replaysmith.engine.necessity.models.evidence import EvidenceType
from replaysmith.engine.necessity.models.necessity import ConfidenceLevel, InteractionRole


class ConfidenceScorer:
    """Computes evidence-derived confidence score and level.

    Note: This is a weighted heuristic evidence score reflecting the completeness,
    directness, and consistency of counterfactual experiments. It is not an uncalibrated
    statistical probability.
    """

    @classmethod
    def score_to_level(cls, score: float) -> ConfidenceLevel:
        """Map numerical score [0.0, 1.0] to categorical ConfidenceLevel."""
        if score >= 0.85:
            return ConfidenceLevel.HIGH
        elif score >= 0.60:
            return ConfidenceLevel.MEDIUM
        elif score >= 0.35:
            return ConfidenceLevel.LOW
        return ConfidenceLevel.VERY_LOW

    def calculate_confidence(
        self,
        primary_role: InteractionRole,
        aggregated: AggregatedInteractionEvidence,
    ) -> float:
        """Calculate evidence-derived confidence score for an interaction's classified role.

        Args:
            primary_role: Classified primary role.
            aggregated: Aggregated empirical evidence for this interaction.

        Returns:
            Float score between 0.0 and 1.0.
        """
        if primary_role == InteractionRole.UNCLEAR or not aggregated.all_evidence:
            evidence_types: Set[EvidenceType] = {r.evidence_type for r in aggregated.all_evidence}
            if EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED in evidence_types:
                return 0.40  # Epistemic ambiguity between defect execution site and observation point
            return 0.10

        # Collect distinct evidence types present
        evidence_types: Set[EvidenceType] = {r.evidence_type for r in aggregated.all_evidence}

        base_score = 0.50

        # Check positive role score from aggregator
        net_role_score = aggregated.role_scores.get(primary_role, 0.0)
        if net_role_score > 0:
            base_score += min(0.35, net_role_score * 0.20)
        else:
            base_score -= min(0.30, abs(net_role_score) * 0.20)

        # Multi-experiment diversity bonus
        distinct_exp_ids = {r.experiment_id for r in aggregated.all_evidence if r.experiment_id}
        if len(distinct_exp_ids) >= 2:
            base_score += 0.05
        if len(distinct_exp_ids) >= 3:
            base_score += 0.05

        # Conflict penalty
        if aggregated.has_conflict:
            base_score -= 0.30

        # Ceiling checks based on directness of counterfactual proof
        if primary_role == InteractionRole.SETUP:
            # High confidence requires direct state injection proof
            has_state_injection = EvidenceType.STATE_INJECTION_RESTORES_FAILURE in evidence_types
            if not has_state_injection:
                # Without state injection, we only know it's necessary, not that it's setup
                base_score = min(base_score, 0.65)
            else:
                base_score += 0.10

        elif primary_role == InteractionRole.TRIGGER:
            # High confidence requires input mutation proof
            has_trigger_mutation = EvidenceType.INPUT_MUTATION_PREVENTS_FAILURE in evidence_types
            if not has_trigger_mutation:
                base_score = min(base_score, 0.65)
            else:
                base_score += 0.10

        elif primary_role == InteractionRole.SYMPTOM:
            # High confidence requires symptom isolation proof
            has_symptom_proof = EvidenceType.SYMPTOM_ISOLATION_FAILURE_OBSERVED in evidence_types
            if not has_symptom_proof:
                base_score = min(base_score, 0.65)
            else:
                base_score += 0.10

        elif primary_role == InteractionRole.NOISE:
            # Deletion preserving failure is the gold standard for noise
            if EvidenceType.DELETION_FAILURE_PRESERVED in evidence_types:
                base_score += 0.20

        # Clamp to [0.0, 1.0]
        return round(max(0.0, min(1.0, base_score)), 3)
