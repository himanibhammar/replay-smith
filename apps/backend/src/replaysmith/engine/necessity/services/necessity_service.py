"""Necessity coordination service integrating storage, analysis, and execution."""

import logging
from typing import Any, Dict, List, Optional
import httpx

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.necessity.analysis.necessity_analyzer import NecessityAnalyzer
from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.models.report import (
    NecessityAnalysisConfiguration,
    NecessityMapReport,
)
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment

logger = logging.getLogger("replaysmith.necessity.service")


class NecessityService:
    """Coordinates counterfactual interaction role analysis and persistence."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        orchestrator: Optional[ReplayOrchestrator] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.orchestrator = orchestrator or ReplayOrchestrator(artifact_store=self.artifact_store)

    async def run_analysis(
        self,
        workflow_id: str,
        target_failure_hash: str,
        config: Optional[NecessityAnalysisConfiguration] = None,
        candidate_interaction_ids: Optional[List[str]] = None,
        environment: Optional[TargetEnvironment] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        authorized_target_origin: str = "http://localhost:8000",
        persist_report: bool = True,
    ) -> NecessityMapReport:
        """Execute full counterfactual necessity analysis pipeline.

        Args:
            workflow_id: Target workflow ID.
            target_failure_hash: Target failure fingerprint H*.
            config: Optional necessity configuration.
            candidate_interaction_ids: Optional subset of interaction IDs to evaluate.
            environment: Optional target environment handle.
            http_client: Optional HTTP client.
            authorized_target_origin: Base URL of target application.
            persist_report: Whether to save report to artifact store.

        Returns:
            Completed NecessityMapReport.
        """
        logger.info(
            "NecessityService: starting analysis on workflow '%s' with failure hash '%s'",
            workflow_id,
            target_failure_hash,
        )

        # 1. Load workflow template (or synthesize from normalized workflow)
        workflow_template = self.artifact_store.load_template(workflow_id)
        if not workflow_template:
            normal_wf = self.artifact_store.load(workflow_id)
            if not normal_wf:
                raise FileNotFoundError(f"Workflow '{workflow_id}' not found in artifact store.")
            analyzer = WorkflowValueAnalyzer(artifact_store=self.artifact_store)
            _, synth_template = analyzer.analyze(normal_wf, persist=True)
            workflow_template = synth_template

        if not workflow_template:
            raise FileNotFoundError(f"Workflow template for '{workflow_id}' could not be loaded or synthesized.")

        # 2. Build execution oracle and counterfactual executor
        cfg = config or NecessityAnalysisConfiguration()
        min_config = MinimizationConfiguration(
            workflow_id=workflow_id,
            target_failure_hash=target_failure_hash,
            authorized_target_origin=authorized_target_origin,
            candidate_timeout_seconds=cfg.execution_timeout_seconds,
            secret_bindings=cfg.secret_bindings,
        )

        oracle = CandidateExecutionOracle(
            config=min_config,
            orchestrator=self.orchestrator,
            environment=environment,
            http_client=http_client,
        )

        executor = CounterfactualExecutor(
            oracle=oracle,
            config=min_config,
            orchestrator=self.orchestrator,
            environment=environment,
            http_client=http_client,
        )

        analyzer = NecessityAnalyzer(executor=executor)

        # 3. Execute analysis
        report = await analyzer.analyze(
            base_template=workflow_template,
            target_failure_hash=target_failure_hash,
            config=cfg,
            candidate_interaction_ids=candidate_interaction_ids,
            authorized_target_origin=authorized_target_origin,
        )

        # 4. Persist if requested
        if persist_report:
            self.artifact_store.save_necessity_report(report)

        return report

    def get_report(self, analysis_id: str) -> Optional[NecessityMapReport]:
        """Load stored necessity analysis report by ID."""
        return self.artifact_store.load_necessity_report(analysis_id)

    def list_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored necessity reports."""
        return self.artifact_store.list_necessity_reports(workflow_id)
