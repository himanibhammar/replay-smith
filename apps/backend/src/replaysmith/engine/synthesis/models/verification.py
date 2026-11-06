"""Models for dual buggy/fixed regression verification and determinism tracking."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class VerificationOutcome(str, Enum):
    """Outcome of dual buggy/fixed verification."""

    SUCCESS = "SUCCESS"  # Buggy failed on business assertion; fixed passed cleanly
    FALSE_PASS = "FALSE_PASS"  # Test passed on buggy version (did not catch bug)
    FALSE_FAILURE = "FALSE_FAILURE"  # Test failed on fixed version (broken test)
    ENVIRONMENT_ERROR = "ENVIRONMENT_ERROR"  # Failed due to setup/network/dependency error
    FLAKY = "FLAKY"  # Inconsistent results across repeated executions
    INCONCLUSIVE = "INCONCLUSIVE"


class SingleRunResult(BaseModel):
    """Result of a single test execution against an application variant."""

    run_id: str = Field(..., description="Unique run identifier.")
    variant: str = Field(..., description="Target application variant ('buggy' or 'fixed').")
    iteration: int = Field(default=0, description="0-based repeat iteration index.")
    passed: bool = Field(..., description="Whether the test passed.")
    exit_code: int = Field(..., description="Process exit code.")
    duration_seconds: float = Field(default=0.0, description="Execution duration in seconds.")
    stdout: str = Field(default="", description="Captured standard output.")
    stderr: str = Field(default="", description="Captured standard error.")
    failed_assertion: Optional[str] = Field(
        default=None,
        description="Name or expression of failed assertion if failed.",
    )
    failure_reason: Optional[str] = Field(
        default=None,
        description="Summary of failure reason.",
    )
    environment_info: Dict[str, Any] = Field(
        default_factory=dict,
        description="Metadata on environment used (docker container, ASGI, etc.).",
    )


class BuggyFixedVerificationResult(BaseModel):
    """Aggregate result of executing synthesized test against buggy and fixed versions."""

    verification_id: str = Field(..., description="Unique verification identifier.")
    test_id: str = Field(..., description="ID of evaluated test case.")
    outcome: VerificationOutcome = Field(..., description="Overall verification outcome.")
    buggy_runs: List[SingleRunResult] = Field(
        default_factory=list,
        description="Test executions against buggy application variant.",
    )
    fixed_runs: List[SingleRunResult] = Field(
        default_factory=list,
        description="Test executions against fixed application variant.",
    )
    is_discriminating: bool = Field(
        default=False,
        description="True iff test cleanly discriminates buggy (fails invariant) from fixed (passes).",
    )
    flakiness_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Variance ratio across runs (0.0 = completely deterministic).",
    )
    execution_summary: str = Field(default="", description="Summary of verification findings.")
