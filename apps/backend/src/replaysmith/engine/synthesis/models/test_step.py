"""Model representing an individual executable step in a synthesized test case."""

from typing import Any, Dict, Optional
from pydantic import BaseModel, Field
from replaysmith.engine.necessity.models.necessity import InteractionRole


class SynthesizedTestStep(BaseModel):
    """An executable step in a synthesized test, derived from a workflow interaction."""

    step_index: int = Field(..., description="0-based sequence position in synthesized test.")
    interaction_id: str = Field(..., description="Original interaction ID for provenance and traceability.")
    interaction_role: Optional[InteractionRole] = Field(
        default=None,
        description="Classified role from Necessity Map (SETUP, TRIGGER, SYMPTOM, etc.).",
    )
    http_method: str = Field(..., description="HTTP method (GET, POST, PUT, DELETE, etc.).")
    endpoint: str = Field(..., description="Target URL path or route.")
    description: str = Field(default="", description="Human-readable description of this step.")
    headers: Dict[str, str] = Field(default_factory=dict, description="Headers sent with this request.")
    query_params: Dict[str, str] = Field(default_factory=dict, description="URL query parameters.")
    body: Optional[Any] = Field(default=None, description="Request body payload.")
    extracted_variables: Dict[str, str] = Field(
        default_factory=dict,
        description="Variables extracted from response for downstream rebinding, e.g. {'auth_token': 'access_token'}.",
    )
    rebound_parameters: Dict[str, str] = Field(
        default_factory=dict,
        description="Parameters substituted dynamically from earlier steps, e.g. {'headers.Authorization': 'Bearer {auth_token}'}.",
    )
