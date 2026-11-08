"""Automated Program Repair (APR) Engine for ReplaySmith."""

from replaysmith.engine.repair.agent.agent_state import (
    AgentDecision,
    AgentIterationRecord,
    AgentLifecycleState,
    AgentState,
)
from replaysmith.engine.repair.agent.repair_agent import AutonomousRepairAgent
from replaysmith.engine.repair.experiments.metrics import RepairMetricsCalculator
from replaysmith.engine.repair.experiments.models import (
    ExperimentManifest,
    ExperimentOutcome,
    ExperimentType,
)
from replaysmith.engine.repair.experiments.runner import ExperimentRunner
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
from replaysmith.engine.repair.provider.gemini_client import GeminiClient
from replaysmith.engine.repair.provider.models import (
    HealthCheckResult,
    HealthStatus,
    ProviderType,
)
from replaysmith.engine.repair.provider.ollama_client import OllamaQwenClient
from replaysmith.engine.repair.reasoning.models import (
    EvidenceCategory,
    EvidenceReference,
    RepairHypothesis,
    RepairPlan,
)
from replaysmith.engine.repair.repository_intelligence.ast_analyzer import PythonASTAnalyzer
from replaysmith.engine.repair.repository_intelligence.context_retriever import ContextRetriever
from replaysmith.engine.repair.repository_intelligence.models import (
    RetrievedContext,
    RetrievedContextItem,
    SymbolDefinition,
    SymbolRelationship,
)
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer
from replaysmith.engine.repair.reviewer.candidate_selector import CandidateSelector
from replaysmith.engine.repair.reviewer.models import (
    CandidateScore,
    PatchReviewResult,
    ReviewDecision,
)
from replaysmith.engine.repair.reviewer.patch_reviewer import PatchReviewer
from replaysmith.engine.repair.sandbox.docker_sandbox import (
    DockerExecutionSandbox,
    DockerSandboxConfig,
    DockerSandboxResult,
)

__all__ = [
    # Core Models
    "CandidateValidationStatus",
    "PatchCandidate",
    "PatchValidationResult",
    "RepairConfiguration",
    "RepairContext",
    "RepairOutcome",
    "RepairReport",
    "RepairRequest",
    # Agent
    "AutonomousRepairAgent",
    "AgentState",
    "AgentLifecycleState",
    "AgentDecision",
    "AgentIterationRecord",
    # Providers
    "LLMClient",
    "MockLLMClient",
    "GeminiClient",
    "OllamaQwenClient",
    "OpenAICompatibleClient",
    "UnconfiguredLLMClient",
    "ProviderFactory",
    "ProviderNotConfiguredError",
    "HealthCheckResult",
    "HealthStatus",
    "ProviderType",
    # Sandbox
    "DockerExecutionSandbox",
    "DockerSandboxConfig",
    "DockerSandboxResult",
    # Repository Intelligence
    "PythonASTAnalyzer",
    "RepositoryIndexer",
    "ContextRetriever",
    "RetrievedContext",
    "RetrievedContextItem",
    "SymbolDefinition",
    "SymbolRelationship",
    # Reasoning & Planning
    "EvidenceCategory",
    "EvidenceReference",
    "RepairHypothesis",
    "RepairPlan",
    # Review & Selection
    "PatchReviewer",
    "CandidateSelector",
    "PatchReviewResult",
    "ReviewDecision",
    "CandidateScore",
    # Experiments & Metrics
    "ExperimentRunner",
    "ExperimentManifest",
    "ExperimentType",
    "ExperimentOutcome",
    "RepairMetricsCalculator",
]
