"""Controlled code-understanding and root-cause diagnostic evaluation subsystem."""

from replaysmith.engine.repair.diagnostic.context_builder import (
    CleanroomExtractionResult,
    DiagnosticContextBuilder,
    extract_cleanroom_checkout_ast,
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)
from replaysmith.engine.repair.diagnostic.evaluator import (
    DiagnosticGroundTruthEvaluator,
    RUBRIC_VERSION,
    RUBRIC_VERSION_V19,
)
from replaysmith.engine.repair.diagnostic.models import (
    BusinessContractAnalysis,
    CandidateRootCauseItem,
    DataFlowStep,
    DiagnosticDecision,
    DiagnosticExperimentManifest,
    DiagnosticResponse,
    DiagnosticRunOutcome,
    DiagnosticSuiteSummary,
    DimensionEvaluation,
    EvidenceCondition,
    EvidencePackage,
    EvidenceReferenceAudit,
    GroundTruthEvaluation,
    ObservedFactItem,
    PrimaryDiagnosisItem,
)
from replaysmith.engine.repair.diagnostic.parser import (
    DiagnosticParseResult,
    DiagnosticResponseParser,
    EvidenceReferenceValidator,
)
from replaysmith.engine.repair.diagnostic.runner import (
    DiagnosticRunner,
    compute_canonical_hashes,
    compute_group_metrics,
)

__all__ = [
    "BusinessContractAnalysis",
    "CandidateRootCauseItem",
    "CleanroomExtractionResult",
    "DataFlowStep",
    "DiagnosticContextBuilder",
    "DiagnosticDecision",
    "DiagnosticExperimentManifest",
    "DiagnosticGroundTruthEvaluator",
    "DiagnosticParseResult",
    "DiagnosticResponse",
    "DiagnosticResponseParser",
    "DiagnosticRunOutcome",
    "DiagnosticRunner",
    "DiagnosticSuiteSummary",
    "DimensionEvaluation",
    "EvidenceCondition",
    "EvidencePackage",
    "EvidenceReferenceAudit",
    "EvidenceReferenceValidator",
    "GroundTruthEvaluation",
    "ObservedFactItem",
    "PrimaryDiagnosisItem",
    "RUBRIC_VERSION",
    "RUBRIC_VERSION_V19",
    "compute_canonical_hashes",
    "compute_group_metrics",
    "extract_cleanroom_checkout_ast",
    "verify_a_plus_exclusions",
    "verify_no_ground_truth_leak",
]

