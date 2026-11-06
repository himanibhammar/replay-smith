"""Validator for empirical necessity evidence stability and soundness."""

from enum import Enum
from typing import List
from pydantic import BaseModel, Field

from replaysmith.engine.necessity.evidence.evidence_aggregator import AggregatedInteractionEvidence
from replaysmith.engine.necessity.models.experiment import (
    CounterfactualExperiment,
    ExperimentType,
    ExperimentValidity,
)


class EvidenceValidationStatus(str, Enum):
    """Validation soundness status of evidence for an interaction."""

    SOUND = "SOUND"
    INSUFFICIENT = "INSUFFICIENT"
    CONTRADICTORY = "CONTRADICTORY"
    BASELINE_FAILED = "BASELINE_FAILED"


class ValidationResult(BaseModel):
    """Result of evidence soundness validation."""

    status: EvidenceValidationStatus
    is_valid: bool
    issues: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)


class EvidenceValidator:
    """Validates the stability, soundness, and consistency of gathered evidence."""

    def validate_baseline(self, baseline_experiment: CounterfactualExperiment) -> ValidationResult:
        """Verify that baseline workflow reproduction succeeded before analyzing counterfactuals."""
        if not baseline_experiment.result:
            return ValidationResult(
                status=EvidenceValidationStatus.BASELINE_FAILED,
                is_valid=False,
                issues=["Baseline experiment has no result."],
                recommendations=["Run baseline replay before counterfactual experiments."],
            )

        if baseline_experiment.result.validity != ExperimentValidity.VALID:
            return ValidationResult(
                status=EvidenceValidationStatus.BASELINE_FAILED,
                is_valid=False,
                issues=[f"Baseline experiment invalid: {baseline_experiment.result.validity}"],
                recommendations=["Resolve environment setup or network issues."],
            )

        if not baseline_experiment.result.target_failure_reproduced:
            return ValidationResult(
                status=EvidenceValidationStatus.BASELINE_FAILED,
                is_valid=False,
                issues=["Baseline unmodified replay failed to reproduce target failure H*."],
                recommendations=["Check initial database seeds, cookies, and tokens."],
            )

        return ValidationResult(
            status=EvidenceValidationStatus.SOUND,
            is_valid=True,
            issues=[],
            recommendations=[],
        )

    def validate_interaction_evidence(
        self,
        aggregated: AggregatedInteractionEvidence,
    ) -> ValidationResult:
        """Validate whether aggregated evidence for an interaction is sufficient and consistent."""
        issues: List[str] = []
        recommendations: List[str] = []

        if not aggregated.all_evidence:
            return ValidationResult(
                status=EvidenceValidationStatus.INSUFFICIENT,
                is_valid=False,
                issues=["No valid empirical evidence records gathered for this interaction."],
                recommendations=["Perform at least one counterfactual deletion or mutation."],
            )

        if aggregated.has_conflict:
            issues.extend(aggregated.conflict_details)
            recommendations.append("Execute additional discriminator experiments to resolve ambiguity.")
            return ValidationResult(
                status=EvidenceValidationStatus.CONTRADICTORY,
                is_valid=False,
                issues=issues,
                recommendations=recommendations,
            )

        return ValidationResult(
            status=EvidenceValidationStatus.SOUND,
            is_valid=True,
            issues=[],
            recommendations=[],
        )

