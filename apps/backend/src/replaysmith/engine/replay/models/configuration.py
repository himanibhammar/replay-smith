"""Replay configuration models and execution policies."""

from enum import Enum
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
import uuid
from pydantic import BaseModel, Field, field_validator


class ExecutionMode(str, Enum):
    """Execution environment mode for replaying workflows."""

    DOCKER = "DOCKER"
    LOCAL_PROCESS = "LOCAL_PROCESS"
    IN_PROCESS = "IN_PROCESS"
    REMOTE_AUTHORIZED = "REMOTE_AUTHORIZED"


class RedirectPolicy(str, Enum):
    """Policy governing HTTP redirect traversal during replay."""

    FOLLOW_SAME_ORIGIN = "FOLLOW_SAME_ORIGIN"
    MANUAL = "MANUAL"
    DISALLOW = "DISALLOW"


class StateResetStrategyType(str, Enum):
    """Strategy for returning target application to a clean baseline state."""

    ADMIN_ENDPOINT = "ADMIN_ENDPOINT"
    DATABASE_SEED = "DATABASE_SEED"
    CONTAINER_RESTART = "CONTAINER_RESTART"
    NONE = "NONE"


class RetryPolicy(BaseModel):
    """Retry policy for transient transport failures."""

    max_retries: int = Field(default=0, ge=0, le=5, description="Maximum retry attempts per interaction.")
    retryable_status_codes: List[int] = Field(
        default_factory=lambda: [502, 503, 504],
        description="HTTP status codes eligible for retry.",
    )
    retry_mutations: bool = Field(
        default=False,
        description="Whether to retry non-idempotent HTTP methods (POST, PUT, DELETE). Default False.",
    )


class ReplayConfiguration(BaseModel):
    """Validated configuration controlling a single workflow replay attempt."""

    replay_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Unique identifier for this replay execution.",
    )
    workflow_id: str = Field(..., description="ID of the canonical workflow to replay.")
    authorized_target_origin: str = Field(
        ...,
        description="Explicitly authorized destination origin (e.g. 'http://localhost:8001').",
    )
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.DOCKER,
        description="Target environment provider.",
    )
    request_timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        description="Per-request execution timeout in seconds.",
    )
    max_response_size_bytes: int = Field(
        default=5 * 1024 * 1024,
        ge=1024,
        le=50 * 1024 * 1024,
        description="Maximum response payload captured in memory (default 5MB).",
    )
    redirect_policy: RedirectPolicy = Field(
        default=RedirectPolicy.FOLLOW_SAME_ORIGIN,
        description="Policy for handling 3xx HTTP redirects.",
    )
    max_redirects: int = Field(default=5, ge=0, le=20, description="Maximum redirect hops allowed.")
    retry_policy: RetryPolicy = Field(
        default_factory=RetryPolicy,
        description="Policy governing automatic retry of transient failures.",
    )
    inter_request_delay_ms: float = Field(
        default=0.0,
        ge=0.0,
        le=60000.0,
        description="Pacing delay injected between sequential requests in milliseconds.",
    )
    state_reset_strategy: StateResetStrategyType = Field(
        default=StateResetStrategyType.ADMIN_ENDPOINT,
        description="Target database/state reset procedure executed before replay.",
    )
    secret_bindings: Dict[str, str] = Field(
        default_factory=dict,
        description="Map of placeholder names to secret provider keys (e.g. {'auth_token': 'DEMO_ADMIN_KEY'}).",
    )
    execution_seed: Optional[str] = Field(
        default=None,
        description="Seed or dataset identifier for deterministic target initialization.",
    )
    environment_options: Dict[str, Any] = Field(
        default_factory=dict,
        description="Provider-specific environment options (e.g. docker container names, ports, env flags).",
    )

    @field_validator("authorized_target_origin")
    @classmethod
    def validate_target_origin(cls, v: str) -> str:
        clean = v.strip().rstrip("/")
        parsed = urlparse(clean)
        if parsed.scheme not in ("http", "https"):
            raise ValueError(f"Target origin scheme must be 'http' or 'https', got '{parsed.scheme}'.")
        if not parsed.netloc:
            raise ValueError(f"Invalid target origin '{v}'. Must include host and optional port.")
        if parsed.path or parsed.query or parsed.fragment:
            # Origin must be pure scheme://host[:port] without path or parameters
            return f"{parsed.scheme}://{parsed.netloc}"
        return clean
