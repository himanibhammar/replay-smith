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
from replaysmith.engine.repair.diagnostic.frozen_context import (
    FrozenHistoricalContextArtifact,
    PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
    PROMPT20_EXPECTED_USER_PROMPT_SHA256,
    load_frozen_prompt20_context,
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
    "FrozenHistoricalContextArtifact",
    "GroundTruthEvaluation",
    "ObservedFactItem",
    "PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256",
    "PROMPT20_EXPECTED_CONTEXT_SHA256",
    "PROMPT20_EXPECTED_USER_PROMPT_SHA256",
    "PrimaryDiagnosisItem",
    "RUBRIC_VERSION",
    "RUBRIC_VERSION_V19",
    "compute_canonical_hashes",
    "compute_group_metrics",
    "extract_cleanroom_checkout_ast",
    "load_frozen_prompt20_context",
    "verify_a_plus_exclusions",
    "verify_no_ground_truth_leak",
]

