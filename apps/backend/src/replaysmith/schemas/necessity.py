"""Pydantic request and response schemas for necessity analysis endpoints."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class WorkflowNecessityAnalyzeRequest(BaseModel):
    """Request payload to initiate counterfactual necessity analysis on a workflow."""

    target_failure_hash: str = Field(
        ...,
        description="Target reproducible failure structural fingerprint hash H*.",
    )
    candidate_interaction_ids: Optional[List[str]] = Field(
        default=None,
        description="Optional subset of interaction IDs to analyze (e.g. from minimized workflow).",
    )
    authorized_target_origin: str = Field(
        default="http://localhost:8000",
        description="Base URL of authorized target application.",
    )
    enable_deletion: bool = Field(
        default=True,
        description="Whether to perform single-interaction deletion experiments.",
    )
    enable_substitution: bool = Field(
        default=True,
        description="Whether to perform request substitution experiments.",
    )
    enable_state_injection: bool = Field(
        default=True,
        description="Whether to evaluate direct state injection for prerequisites.",
    )
    enable_trigger_isolation: bool = Field(
        default=True,
        description="Whether to evaluate input mutations to isolate triggers.",
    )
    enable_symptom_isolation: bool = Field(
        default=True,
        description="Whether to evaluate symptom manifestation vs server defect origin.",
    )
    max_experiments_per_interaction: int = Field(
        default=10,
        ge=1,
        description="Maximum counterfactual experiments per interaction.",
    )
    execution_timeout_seconds: float = Field(
        default=60.0,
        ge=5.0,
        description="Per-experiment execution timeout in seconds.",
    )
    secret_bindings: Dict[str, str] = Field(
        default_factory=dict,
        description="Secret credential bindings (e.g. passwords).",
    )
    custom_state_injections: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Custom state injection mappings keyed by interaction ID.",
    )
    custom_input_mutations: Dict[str, List[Dict[str, Any]]] = Field(
        default_factory=dict,
        description="Custom input mutations keyed by interaction ID.",
    )
