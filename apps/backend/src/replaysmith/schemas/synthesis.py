"""Schemas for regression test synthesis API endpoints."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class WorkflowSynthesizeRequest(BaseModel):
    """Payload requesting regression test synthesis for a workflow."""

    target_failure_hash: str = Field(..., description="Target structural failure fingerprint H*.")
    minimization_id: Optional[str] = Field(default=None, description="Optional ID of ReplayDD minimization artifact.")
    necessity_id: Optional[str] = Field(default=None, description="Optional ID of Necessity Map artifact.")
    candidate_interaction_ids: Optional[List[str]] = Field(
        default=None,
        description="Explicit subset of interaction IDs to synthesize (if minimization_id omitted).",
    )
    test_framework: str = Field(default="pytest", description="Target test framework ('pytest').")
    output_async: bool = Field(default=True, description="Whether generated tests use async/await.")
    enable_verification: bool = Field(default=False, description="Whether to execute dual buggy/fixed verification.")
    verification_repetitions: int = Field(default=3, ge=1, le=20, description="Repetition count for determinism check.")
    authorized_target_origin: str = Field(default="http://localhost:8001", description="Base URL of target application.")
    explicit_user_assertions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Optional user-supplied invariant rules.",
    )
