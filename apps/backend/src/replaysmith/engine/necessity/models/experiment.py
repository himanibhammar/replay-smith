"""Counterfactual experiment data models for necessity classification."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field


class ExperimentType(str, Enum):
    """Type of counterfactual experiment performed."""

    BASELINE_REPRODUCTION = "BASELINE_REPRODUCTION"
    SINGLE_DELETION = "SINGLE_DELETION"
    SUBSTITUTION = "SUBSTITUTION"
    STATE_INJECTION = "STATE_INJECTION"
    TRIGGER_ISOLATION = "TRIGGER_ISOLATION"
    SYMPTOM_IDENTIFICATION = "SYMPTOM_IDENTIFICATION"


class ExperimentValidity(str, Enum):
    """Execution validity status of an experiment."""

    VALID = "VALID"
    INVALID_PRECONDITION = "INVALID_PRECONDITION"
    INVALID_DEPENDENCY_BROKEN = "INVALID_DEPENDENCY_BROKEN"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    TIMEOUT = "TIMEOUT"


class ExperimentResultSummary(BaseModel):
    """Structured summary of the outcome of a counterfactual experiment."""

    experiment_id: str = Field(..., description="Unique ID of the experiment.")
    experiment_type: ExperimentType = Field(..., description="Type of experiment performed.")
    target_interaction_id: str = Field(..., description="ID of the interaction investigated.")
    target_interaction_index: Optional[int] = Field(default=None, description="0-based index of interaction.")
    target_failure_reproduced: bool = Field(
        ...,
        description="Whether the exact target failure H* was reproduced.",
    )
    observed_failure_fingerprint: Optional[str] = Field(
        default=None,
        description="Fingerprint of observed failure, if failure occurred.",
    )
    status_code_observed: Optional[int] = Field(
        default=None,
        description="HTTP status code observed on terminal or target interaction.",
    )
    error_message_observed: Optional[str] = Field(
        default=None,
        description="Error message or body excerpt observed.",
    )
    validity: ExperimentValidity = Field(
        default=ExperimentValidity.VALID,
        description="Validity status of this experiment run.",
    )
    description: str = Field(
        default="",
        description="Human-readable summary of the experiment result.",
    )
    execution_time_ms: float = Field(
        default=0.0,
        description="Execution duration in milliseconds.",
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional technical metrics or environmental details.",
    )


class CounterfactualExperiment(BaseModel):
    """Detailed record of a counterfactual experiment proposal and execution."""

    experiment_id: str = Field(
        default_factory=lambda: f"exp-{uuid.uuid4().hex[:10]}",
        description="Unique experiment identifier.",
    )
    experiment_type: ExperimentType = Field(..., description="Type of counterfactual intervention.")
    target_interaction_id: str = Field(..., description="ID of the interaction targeted.")
    target_interaction_index: Optional[int] = Field(default=None, description="0-based index of target interaction.")
    description: str = Field(default="", description="Description of the experiment hypothesis.")
    retained_interaction_ids: List[str] = Field(
        default_factory=list,
        description="Interactions retained in the modified workflow candidate.",
    )
    mutations: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Intervention mutations applied (e.g., input values, headers).",
    )
    injected_state: Optional[Dict[str, Any]] = Field(
        default=None,
        description="State injected into the environment prior to candidate replay.",
    )
    result: Optional[ExperimentResultSummary] = Field(
        default=None,
        description="Observed outcome of the experiment.",
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Technical context, flags, or configuration details.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of experiment creation.",
    )

