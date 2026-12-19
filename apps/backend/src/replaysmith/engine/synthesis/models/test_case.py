"""Model representing a complete synthesized test case."""

from datetime import datetime, timezone
from typing import Any, Dict, List
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.synthesis.models.test_assertion import SynthesizedAssertion
from replaysmith.engine.synthesis.models.test_step import SynthesizedTestStep


class SynthesizedTestCase(BaseModel):
    """Complete specification of a synthesized regression test case."""

    __test__ = False

    test_id: str = Field(
        default_factory=lambda: f"test-{uuid.uuid4().hex[:10]}",
        description="Unique test case identifier.",
    )
    name: str = Field(..., description="Name of the test function or class.")
    null_safe: bool = Field(default=False, description="Generated under the opt-in null-safe mode (Prompt 32).")
    description: str = Field(default="", description="Detailed narrative description of the regression scenario.")
    workflow_id: str = Field(..., description="ID of source workflow.")
    target_failure_hash: str = Field(..., description="Target structural failure fingerprint.")
    framework: str = Field(default="pytest", description="Target test framework ('pytest', etc.).")
    steps: List[SynthesizedTestStep] = Field(
        default_factory=list,
        description="Ordered sequence of test interaction steps.",
    )
    assertions: List[SynthesizedAssertion] = Field(
        default_factory=list,
        description="Assertions evaluated across test steps.",
    )
    required_fixtures: List[str] = Field(
        default_factory=list,
        description="Required pytest fixture names (e.g., 'client', 'db_reset').",
    )
    environment_variables: Dict[str, str] = Field(
        default_factory=dict,
        description="Environment variable configuration for test execution.",
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Provenance and execution metadata.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of test case creation.",
    )
