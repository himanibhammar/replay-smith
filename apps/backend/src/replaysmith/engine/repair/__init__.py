"""Automated Program Repair (APR) Engine for ReplaySmith."""

from replaysmith.engine.repair.agent.agent_state import (
    AgentDecision,
    AgentIterationRecord,
    AgentLifecycleState,
    AgentState,
)
from replaysmith.engine.repair.agent.repair_agent import AutonomousRepairAgent
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairConfiguration,
    RepairContext,
    RepairOutcome,
    RepairReport,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import (
    LLMClient,
    MockLLMClient,
    OpenAICompatibleClient,
    ProviderFactory,
    ProviderNotConfiguredError,
    UnconfiguredLLMClient,
)
from replaysmith.engine.repair.sandbox.docker_sandbox import (
    DockerExecutionSandbox,
    DockerSandboxConfig,
    DockerSandboxResult,
)

__all__ = [
    "CandidateValidationStatus",
    "PatchCandidate",
    "PatchValidationResult",
    "RepairConfiguration",
    "RepairContext",
    "RepairOutcome",
    "RepairReport",
    "RepairRequest",
    "AutonomousRepairAgent",
    "AgentState",
    "AgentLifecycleState",
    "AgentDecision",
    "AgentIterationRecord",
    "LLMClient",
    "MockLLMClient",
    "OpenAICompatibleClient",
    "UnconfiguredLLMClient",
    "ProviderFactory",
    "ProviderNotConfiguredError",
    "DockerExecutionSandbox",
    "DockerSandboxConfig",
    "DockerSandboxResult",
]
