"""Domain models for the Fault Localization Engine in ReplaySmith."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class TestExecutionOutcome(str, Enum):
    """Execution status outcome of an individual test or workflow replay."""
    __test__ = False
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class CoverageCollectionStatus(str, Enum):
    """Status indicator for line-level runtime coverage extraction."""
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"


class SpectrumAdequacyGrade(str, Enum):
    """Scientific audit grade measuring whether collected spectra are suitable for analysis (Dimension A)."""
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INSUFFICIENT = "INSUFFICIENT"


# Backward-compatible alias for SpectrumAdequacyGrade
EvidenceQualityGrade = SpectrumAdequacyGrade


class LocalizationDiscriminationGrade(str, Enum):
    """Scientific audit grade measuring the resolution and tie characteristics of localization rankings (Dimension B)."""
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LIMITED = "LIMITED"
    LOW = "LOW"
    INSUFFICIENT = "INSUFFICIENT"


class FileCoverageData(BaseModel):
    """Line-level source coverage for a single source file in an execution."""
    file_path: str = Field(..., description="Normalized relative path of the source file.")
    executed_lines: List[int] = Field(default_factory=list, description="Sorted list of executed line numbers.")
    missing_lines: List[int] = Field(default_factory=list, description="Sorted list of unexecuted line numbers.")
    total_statements: int = Field(default=0, description="Total executable statements in this file.")
    coverage_ratio: float = Field(default=0.0, description="Statement coverage ratio (0.0 to 1.0).")


class TestExecutionCoverage(BaseModel):
    """Discrete execution record capturing test outcome and exact line coverage."""
    __test__ = False
    execution_id: str = Field(..., description="Unique ID for this test execution run.")
    test_name: str = Field(..., description="Qualified name of the test or replay sequence.")
    test_type: str = Field(default="test", description="Category: synthesized_regression, unit, integration, e2e.")
    outcome: TestExecutionOutcome = Field(..., description="Pass/fail outcome of the test run.")
    exit_code: int = Field(default=0, description="Process exit code.")
    source_revision: str = Field(default="unknown", description="Git commit hash or repository revision tag.")
    application_version: str = Field(default="0.1.0", description="Target application release version.")
    application_variant: str = Field(default="buggy", description="Target variant: buggy, fixed, or standard.")
    environment_id: str = Field(default="default", description="Execution runtime: docker-port, subprocess, etc.")
    files_coverage: Dict[str, FileCoverageData] = Field(
        default_factory=dict,
        description="Map of normalized file path to line-level coverage data.",
    )
    workflow_id: Optional[str] = Field(default=None, description="Associated ReplaySmith workflow ID.")
    replay_id: Optional[str] = Field(default=None, description="Associated replay execution ID.")
    target_failure_hash: Optional[str] = Field(default=None, description="Target defect structural hash H*.")
    duration_seconds: float = Field(default=0.0, description="Test execution duration in seconds.")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of test execution.",
    )
    collection_status: CoverageCollectionStatus = Field(
        default=CoverageCollectionStatus.SUCCESS,
        description="Status of coverage extraction.",
    )
    total_executed_lines: int = Field(
        default=0,
        description="Total executed lines across all files.",
    )
    collection_limitations: List[str] = Field(
        default_factory=list,
        description="Documented coverage collection limitations or warnings.",
    )


class SpectrumLocation(BaseModel):
    """Aggregate execution spectrum metrics for an individual source line."""
    file_path: str = Field(..., description="Normalized source file path.")
    line_number: int = Field(..., description="1-based source code line number.")
    ef: int = Field(default=0, description="Failing executions covering this line.")
    ep: int = Field(default=0, description="Passing executions covering this line.")
    nf: int = Field(default=0, description="Failing executions NOT covering this line.")
    np: int = Field(default=0, description="Passing executions NOT covering this line.")
    ochiai_score: float = Field(default=0.0, description="Calculated Ochiai suspiciousness coefficient.")
    failing_execution_ids: List[str] = Field(default_factory=list, description="IDs of failing tests executing line.")
    passing_execution_ids: List[str] = Field(default_factory=list, description="IDs of passing tests executing line.")


class SourceContextLine(BaseModel):
    """Single line of source code surrounding a ranked suspicious statement."""
    line_number: int = Field(..., description="1-based source line number.")
    content: str = Field(..., description="Clean text content of the source line.")
    is_target: bool = Field(default=False, description="True if this is the ranked statement line.")


class SuspiciousLocation(BaseModel):
    """Final ranked suspicious source location with score and evidence explanation."""
    rank: int = Field(..., description="1-based ordinal rank (1 = highest suspiciousness).")
    file_path: str = Field(..., description="Normalized path of the source file.")
    line_number: int = Field(..., description="1-based source code line number.")
    ochiai_score: float = Field(..., description="Ochiai suspiciousness score (0.0 to 1.0).")
    ef: int = Field(..., description="Count of failing test executions covering this line.")
    ep: int = Field(..., description="Count of passing test executions covering this line.")
    nf: int = Field(..., description="Count of failing test executions missing this line.")
    np: int = Field(..., description="Count of passing test executions missing this line.")
    total_contributing_executions: int = Field(..., description="Total executions evaluating this line (ef + ep).")
    failing_execution_ids: List[str] = Field(default_factory=list, description="IDs of failing tests covering line.")
    passing_execution_ids: List[str] = Field(default_factory=list, description="IDs of passing tests covering line.")
    source_revision: str = Field(default="unknown", description="Application source revision for this location.")
    evidence_quality: EvidenceQualityGrade = Field(default=EvidenceQualityGrade.HIGH, description="Evidence quality.")
    explanation: str = Field(..., description="Explanation of why this line received its suspiciousness score.")
    source_context: List[SourceContextLine] = Field(
        default_factory=list,
        description="Window of source lines around the suspicious statement.",
    )


class LocalizationEvidenceSummary(BaseModel):
    """Scientific audit metrics regarding execution diversity and revision compatibility (Dimension A: Spectrum Adequacy)."""
    spectrum_adequacy: SpectrumAdequacyGrade = Field(
        default=SpectrumAdequacyGrade.HIGH,
        description="Suitability of collected spectra for analysis (Dimension A).",
    )
    quality_grade: EvidenceQualityGrade = Field(
        default=EvidenceQualityGrade.HIGH,
        description="Backward-compatible alias for spectrum_adequacy.",
    )
    total_executions: int = Field(..., description="Total execution records provided.")
    passing_executions_count: int = Field(..., description="Number of passing test executions.")
    failing_executions_count: int = Field(..., description="Number of failing test executions.")
    compatible_executions_count: int = Field(..., description="Executions passing compatibility checks.")
    excluded_executions_count: int = Field(..., description="Executions rejected due to incompatibility.")
    exclusion_reasons: Dict[str, str] = Field(default_factory=dict, description="Reasons for exclusion by ID.")
    source_revisions_detected: List[str] = Field(default_factory=list, description="All revisions observed.")
    is_single_revision: bool = Field(..., description="True if all executions share the identical revision.")
    quality_reasons: List[str] = Field(default_factory=list, description="Diagnostic audit findings.")
    diversity_score: float = Field(default=0.0, description="Test diversity score (0.0 to 1.0).")
    distinct_test_names_count: int = Field(default=0, description="Count of unique test case names.")
    distinct_failing_scenarios_count: int = Field(default=0, description="Count of distinct failing test scenarios.")
    distinct_passing_scenarios_count: int = Field(default=0, description="Count of distinct passing test scenarios.")
    distinct_test_types_count: int = Field(default=0, description="Count of distinct test categories.")


class LocalizationDiscriminationSummary(BaseModel):
    """Scientific audit metrics evaluating localization discrimination power and tie characteristics (Dimension B)."""
    grade: LocalizationDiscriminationGrade = Field(
        ...,
        description="Discrimination grade (HIGH, MEDIUM, LIMITED, LOW, INSUFFICIENT).",
    )
    unique_suspiciousness_scores_count: int = Field(
        default=0,
        description="Number of unique Ochiai suspiciousness scores across all ranked statements.",
    )
    highest_scoring_tie_group_size: int = Field(
        default=0,
        description="Size of the equivalence class sharing the highest suspiciousness score.",
    )
    highest_suspiciousness_score: float = Field(
        default=0.0,
        description="Highest suspiciousness score observed.",
    )
    is_defect_distinguishable: bool = Field(
        default=False,
        description="True if the ground-truth defect is uniquely distinguished (tie group size == 1).",
    )
    expected_rank: Optional[float] = Field(
        default=None,
        description="Tie-aware expected rank of the defect.",
    )
    expected_mrr: Optional[float] = Field(
        default=None,
        description="Tie-aware expected Mean Reciprocal Rank.",
    )
    expected_top_1_prob: Optional[float] = Field(
        default=None,
        description="Expected probability that the defect ranks <= 1 under uniform inspection (0.0 to 1.0).",
    )
    expected_top_3_prob: Optional[float] = Field(
        default=None,
        description="Expected probability that the defect ranks <= 3 under uniform inspection (0.0 to 1.0).",
    )
    expected_top_5_prob: Optional[float] = Field(
        default=None,
        description="Expected probability that the defect ranks <= 5 under uniform inspection (0.0 to 1.0).",
    )
    reasons: List[str] = Field(
        default_factory=list,
        description="Diagnostic explanations and rubric justifications for discrimination grade.",
    )


class RevisionDiffSummary(BaseModel):
    """Comparative analysis across distinct application revisions when requested."""
    base_revision: str = Field(..., description="Base (e.g. buggy) revision hash.")
    comparison_revision: str = Field(..., description="Comparison (e.g. fixed) revision hash.")
    changed_files: List[str] = Field(default_factory=list, description="Modified source files.")
    changed_line_ranges: Dict[str, List[Dict[str, int]]] = Field(
        default_factory=dict,
        description="Changed line ranges per file between revisions.",
    )
    mapping_method: str = Field(default="git_diff", description="Method used to correlate lines.")
    uncertainty_warning: Optional[str] = Field(
        default=None,
        description="Caution notice if lines may have shifted between revisions.",
    )


class LocalizationConfiguration(BaseModel):
    """Configuration options controlling fault localization analysis."""
    include_source_context: bool = Field(default=True, description="Retrieve source context lines.")
    context_window_size: int = Field(default=5, description="Number of lines to include before and after target.")
    max_rankings: int = Field(default=50, description="Maximum ranked locations to return in report.")
    min_ochiai_threshold: float = Field(default=0.0, description="Minimum score to include in rankings.")
    source_root_filter: Optional[str] = Field(
        default=None,
        description="Optional path prefix to restrict localization (e.g. 'demo_shop/').",
    )
    strict_single_revision: bool = Field(
        default=True,
        description="Enforce strict single-revision comparability for Ochiai scoring.",
    )
    control_dependence_propagation: bool = Field(
        default=False,
        description="Opt-in: predicate (if/elif/while) lines inherit the best score of the statements they directly guard. Off = original behaviour, bit for bit.",
    )


class FaultLocalizationReport(BaseModel):
    """Persisted root artifact for ReplaySmith Fault Localization."""
    schema_version: str = Field(default="1.0", description="Schema version of this report.")
    localization_id: str = Field(..., description="Unique ID for this localization run (e.g. 'loc-xxx').")
    workflow_id: Optional[str] = Field(default=None, description="Target workflow ID.")
    target_failure_hash: Optional[str] = Field(default=None, description="Structural failure fingerprint H*.")
    synthesis_id: Optional[str] = Field(default=None, description="Synthesized regression test ID.")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Report creation timestamp.",
    )
    configuration: LocalizationConfiguration = Field(..., description="Configuration used for analysis.")
    evidence_summary: LocalizationEvidenceSummary = Field(..., description="Evidence audit summary.")
    rankings: List[SuspiciousLocation] = Field(default_factory=list, description="Ranked list of suspicious locations.")
    top_1_location: Optional[SuspiciousLocation] = Field(default=None, description="Highest ranked suspicious location.")
    known_defect_evaluation: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Empirical benchmark comparison against known ground truth (if available).",
    )
    tie_aware_evaluation: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Tie-aware benchmark evaluation distinguishing display rank from true discrimination.",
    )
    discrimination_summary: Optional[LocalizationDiscriminationSummary] = Field(
        default=None,
        description="Localization discrimination evaluation (Dimension B).",
    )
    revision_diff: Optional[RevisionDiffSummary] = Field(
        default=None,
        description="Comparative analysis across revisions if comparative mode was enabled.",
    )
    total_locations_analyzed: int = Field(default=0, description="Total executable statements in spectrum.")
    duration_seconds: float = Field(default=0.0, description="Time taken to compute localization.")
