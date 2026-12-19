"""Artifact models for synthesis configuration, quality metrics, and canonical report."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.synthesis.models.test_case import SynthesizedTestCase
from replaysmith.engine.synthesis.models.verification import BuggyFixedVerificationResult


class SynthesisConfiguration(BaseModel):
    """Configuration options for regression test synthesis."""

    test_framework: str = Field(default="pytest", description="Output test framework ('pytest').")
    output_async: bool = Field(default=True, description="Whether generated tests use async/await.")
    include_type_hints: bool = Field(default=True, description="Whether generated tests include type hints.")
    include_traceability_comments: bool = Field(
        default=True,
        description="Whether to include original interaction IDs in comments.",
    )
    enable_verification: bool = Field(
        default=True,
        description="Whether to execute dual buggy/fixed verification.",
    )
    verification_repetitions: int = Field(
        default=3,
        ge=1,
        le=20,
        description="Number of repeated runs per variant to assess determinism.",
    )
    explicit_user_assertions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Optional user-provided invariant rules (e.g. {'step': 4, 'expr': 'discount <= subtotal'}).",
    )
    null_safe: bool = Field(
        default=False,
        description="Opt-in (Prompt 32): never require presence of a response field whose recorded value was null, and do not let the "
                    "generator rewrite quoted field names that happen to equal the variable name 'data'. Default False keeps output byte-identical.",
    )
    secret_bindings: Dict[str, str] = Field(
        default_factory=dict,
        description="Bindings for redaction placeholders (not written to test file).",
    )


class SynthesisQualityMetrics(BaseModel):
    """Quantitative quality assessment of synthesized regression test."""

    invariant_coverage_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Coverage of identified business invariants.",
    )
    interaction_coverage_ratio: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Ratio of retained interactions covered by test steps.",
    )
    dynamic_rebinding_coverage: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Fraction of dynamic producer-consumer bindings safely rebound.",
    )
    discriminating_power: bool = Field(
        default=False,
        description="True if test detects defect on buggy and succeeds on fixed.",
    )
    flakiness_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Flakiness score across runs (0.0 = completely deterministic).",
    )
    overall_quality: str = Field(
        default="HIGH",
        description="Overall grade: 'HIGH', 'MEDIUM', 'LOW', or 'REJECTED'.",
    )
    quality_reasons: List[str] = Field(
        default_factory=list,
        description="Justifications for the assigned quality grade.",
    )


class SynthesisReport(BaseModel):
    """Canonical artifact representing the complete test synthesis output."""

    schema_version: str = Field(default="1.0", description="Report schema version.")
    synthesis_id: str = Field(
        default_factory=lambda: f"synth-{uuid.uuid4().hex[:10]}",
        description="Unique synthesis run identifier.",
    )
    workflow_id: str = Field(..., description="Source workflow ID.")
    target_failure_hash: str = Field(..., description="Target structural failure fingerprint.")
    minimization_id: Optional[str] = Field(default=None, description="ReplayDD minimization run ID used.")
    necessity_id: Optional[str] = Field(default=None, description="Necessity Map analysis ID used.")
    test_case: SynthesizedTestCase = Field(..., description="Synthesized test case structure.")
    generated_code: str = Field(..., description="Complete executable Python test file contents.")
    generated_file_path: Optional[str] = Field(default=None, description="Path where test was saved.")
    verification: Optional[BuggyFixedVerificationResult] = Field(
        default=None,
        description="Buggy vs. fixed execution verification results.",
    )
    quality_metrics: SynthesisQualityMetrics = Field(
        default_factory=SynthesisQualityMetrics,
        description="Evaluated test quality metrics.",
    )
    configuration: SynthesisConfiguration = Field(
        default_factory=SynthesisConfiguration,
        description="Synthesis configuration applied.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of synthesis completion.",
    )
    summary_narrative: str = Field(
        default="",
        description="Human-readable synthesis report narrative.",
    )
