"""Aggregates atomic evidence records across counterfactual experiments per interaction."""

from typing import Dict, List
from pydantic import BaseModel, Field

from replaysmith.engine.necessity.models.evidence import (
    EvidencePolarity,
    EvidenceRecord,
)
from replaysmith.engine.necessity.models.necessity import InteractionRole


class AggregatedInteractionEvidence(BaseModel):
    """Aggregated empirical evidence profile for a single interaction."""

    interaction_id: str
    role_scores: Dict[InteractionRole, float] = Field(default_factory=dict)
    supporting_evidence_by_role: Dict[InteractionRole, List[str]] = Field(default_factory=dict)
    contradicting_evidence_by_role: Dict[InteractionRole, List[str]] = Field(default_factory=dict)
    all_evidence: List[EvidenceRecord] = Field(default_factory=list)
    has_conflict: bool = False
    conflict_details: List[str] = Field(default_factory=list)


class EvidenceAggregator:
    """Aggregates and tallies evidence records per interaction and role."""

    def aggregate(self, evidence_records: List[EvidenceRecord]) -> Dict[str, AggregatedInteractionEvidence]:
        """Aggregate evidence records by interaction_id.

        Args:
            evidence_records: Flat list of EvidenceRecord instances.

        Returns:
            Dictionary mapping interaction_id to AggregatedInteractionEvidence.
        """
        by_interaction: Dict[str, List[EvidenceRecord]] = {}
        for record in evidence_records:
            by_interaction.setdefault(record.interaction_id, []).append(record)

        result: Dict[str, AggregatedInteractionEvidence] = {}
        for interaction_id, records in by_interaction.items():
            result[interaction_id] = self._aggregate_single_interaction(interaction_id, records)

        return result

    def _aggregate_single_interaction(
        self,
        interaction_id: str,
        records: List[EvidenceRecord],
    ) -> AggregatedInteractionEvidence:
        role_scores: Dict[InteractionRole, float] = {role: 0.0 for role in InteractionRole}
        supporting_by_role: Dict[InteractionRole, List[str]] = {role: [] for role in InteractionRole}
        contradicting_by_role: Dict[InteractionRole, List[str]] = {role: [] for role in InteractionRole}

        for record in records:
            role = record.target_role
            if record.polarity == EvidencePolarity.SUPPORTS:
                role_scores[role] += record.weight
                if record.description not in supporting_by_role[role]:
                    supporting_by_role[role].append(record.description)
            elif record.polarity == EvidencePolarity.CONTRADICTS:
                role_scores[role] -= record.weight
                if record.description not in contradicting_by_role[role]:
                    contradicting_by_role[role].append(record.description)

        # Check for contradictions
        conflicts: List[str] = []
        # Case 1: Contradictory evidence within the same role (both positive and negative evidence with notable weight)
        for role in InteractionRole:
            pos_weight = sum(r.weight for r in records if r.target_role == role and r.polarity == EvidencePolarity.SUPPORTS)
            neg_weight = sum(r.weight for r in records if r.target_role == role and r.polarity == EvidencePolarity.CONTRADICTS)
            if pos_weight >= 0.7 and neg_weight >= 0.7:
                conflicts.append(f"Role {role.value} has high supporting ({pos_weight:.2f}) and contradicting ({neg_weight:.2f}) evidence.")

        # Case 2: Mutually exclusive top roles both scoring high (e.g. NOISE vs SETUP, or NOISE vs TRIGGER)
        if role_scores[InteractionRole.NOISE] > 0.6 and role_scores[InteractionRole.TRIGGER] > 0.6:
            conflicts.append("Contradiction: Evidence supports both NOISE and TRIGGER.")
        if role_scores[InteractionRole.NOISE] > 0.6 and role_scores[InteractionRole.SETUP] > 0.6:
            conflicts.append("Contradiction: Evidence supports both NOISE and SETUP.")

        return AggregatedInteractionEvidence(
            interaction_id=interaction_id,
            role_scores=role_scores,
            supporting_evidence_by_role=supporting_by_role,
            contradicting_evidence_by_role=contradicting_by_role,
            all_evidence=records,
            has_conflict=bool(conflicts),
            conflict_details=conflicts,
        )

