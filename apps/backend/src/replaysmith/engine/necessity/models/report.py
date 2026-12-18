"""Configuration and report models for necessity analysis."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.necessity.models.evidence import EvidenceRecord
from replaysmith.engine.necessity.models.experiment import CounterfactualExperiment
from replaysmith.engine.necessity.models.necessity import InteractionRole, NecessityClassification


class NecessityAnalysisConfiguration(BaseModel):
    """Configuration options controlling necessity analysis."""

    enable_deletion: bool = Field(
        default=True,
        description="Whether to execute single-interaction deletion experiments.",
    )
    enable_substitution: bool = Field(
        default=True,
        description="Whether to execute request substitution experiments where applicable.",
    )
    enable_state_injection: bool = Field(
        default=True,
        description="Whether to evaluate state injection for prerequisites.",
    )
    enable_trigger_isolation: bool = Field(
        default=True,
        description="Whether to evaluate input mutations to isolate triggers.",
    )
    enable_symptom_isolation: bool = Field(
        default=True,
        description="Whether to evaluate symptom vs defect occurrence.",
    )
    max_experiments_per_interaction: int = Field(
        default=10,
        ge=1,
        description="Maximum counterfactual interventions to evaluate per interaction.",
    )
    execution_timeout_seconds: float = Field(
        default=120.0,
        ge=5.0,
        description="Per-experiment timeout limit in seconds.",
    )
    secret_bindings: Dict[str, str] = Field(
        default_factory=dict,
        description="Secret credential bindings mapping placeholder names to concrete values.",
    )
    custom_state_injections: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Optional custom state injection mappings keyed by interaction ID.",
    )
    custom_input_mutations: Dict[str, List[Dict[str, Any]]] = Field(
        default_factory=dict,
        description="Optional custom input mutations keyed by interaction ID.",
    )
    http_class_aware: bool = Field(
        default=False,
        description=(
            "Opt-in (default off = original behaviour, bit for bit). For necessary interactions without custom mutations, generate +/-1 neighbour mutations of "
            "their integer body fields (at most 4 experiments per interaction) so trigger isolation can run without a caller-supplied mutation list; a mutated run "
            "that ends in a server error (>= 500) is treated as non-isolating. See docs/research/PREREG_http_class_improvement.md."
        ),
    )


class NecessityMapReport(BaseModel):
    """Complete report of counterfactual necessity classification for a workflow."""

    analysis_id: str = Field(
        default_factory=lambda: f"nec-{uuid.uuid4().hex[:12]}",
        description="Unique necessity analysis identifier.",
    )
    workflow_id: str = Field(..., description="Target workflow ID analyzed.")
    target_failure_hash: str = Field(..., description="Target failure fingerprint H* being reproduced.")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Analysis completion timestamp.",
    )
    total_interactions: int = Field(..., description="Total interactions evaluated.")
    total_experiments: int = Field(default=0, description="Total counterfactual experiments conducted.")
    classifications: List[NecessityClassification] = Field(
        default_factory=list,
        description="Classification results for each interaction.",
    )
    role_distribution: Dict[str, int] = Field(
        default_factory=dict,
        description="Count of interactions assigned to each primary role.",
    )
    experiments: List[CounterfactualExperiment] = Field(
        default_factory=list,
        description="Full log of all counterfactual experiments run during analysis.",
    )
    evidence_records: List[EvidenceRecord] = Field(
        default_factory=list,
        description="All atomic evidence records collected during analysis.",
    )
    configuration: NecessityAnalysisConfiguration = Field(
        default_factory=NecessityAnalysisConfiguration,
        description="Configuration used for this analysis run.",
    )
    execution_time_seconds: float = Field(
        default=0.0,
        description="Total duration of the necessity analysis in seconds.",
    )
    summary_narrative: str = Field(
        default="",
        description="Overall synthesis of findings and causal narrative.",
    )
