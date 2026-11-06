"""Evidence collection, aggregation, and validation."""

from replaysmith.engine.necessity.evidence.evidence_aggregator import (
    AggregatedInteractionEvidence,
    EvidenceAggregator,
)
from replaysmith.engine.necessity.evidence.evidence_collector import EvidenceCollector
from replaysmith.engine.necessity.evidence.evidence_validator import (
    EvidenceValidationStatus,
    EvidenceValidator,
    ValidationResult,
)

__all__ = [
    "AggregatedInteractionEvidence",
    "EvidenceAggregator",
    "EvidenceCollector",
    "EvidenceValidationStatus",
    "EvidenceValidator",
    "ValidationResult",
]

