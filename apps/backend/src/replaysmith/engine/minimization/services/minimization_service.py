"""Minimization coordination service integrating storage, analysis, and execution."""

import logging
from typing import Any, Dict, List, Optional
import httpx

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.minimization.algorithm.ddmin_engine import DDMinEngine
from replaysmith.engine.minimization.algorithm.replaydd_engine import ReplayDDEngine
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.report import MinimizationReport
from replaysmith.engine.minimization.oracle.candidate_oracle import CandidateExecutionOracle
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment

logger = logging.getLogger("replaysmith.minimization.service")


class MinimizationService:
    """Orchestrates workflow minimization execution, storage, and retrieval."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        orchestrator: Optional[ReplayOrchestrator] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.orchestrator = orchestrator or ReplayOrchestrator(artifact_store=self.artifact_store)

    async def run_minimization(
        self,
        config: MinimizationConfiguration,
        environment: Optional[TargetEnvironment] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        persist_report: bool = True,
    ) -> MinimizationReport:
        """
        Execute full workflow minimization pipeline under specified configuration.
        """
        logger.info(
            "MinimizationService: starting '%s' on workflow '%s' with algorithm '%s'",
            config.minimization_id,
            config.workflow_id,
            config.algorithm,
        )

        # 1. Load workflow (prefer WorkflowTemplate for dynamic rebinding; fall back to NormalizedWorkflow)
        workflow = self.artifact_store.load_workflow_template(config.workflow_id)
        if not workflow:
            workflow = self.artifact_store.load(config.workflow_id)
        if not workflow:
            raise FileNotFoundError(f"Workflow '{config.workflow_id}' not found in artifact store.")

        # 2. Load or synthesize value graph
        value_graph = self.artifact_store.load_value_graph(config.workflow_id)
        if not value_graph and hasattr(workflow, "interactions"):
            try:
                # If we only have template or normalized workflow, synthesize value graph
                normal_wf = self.artifact_store.load(config.workflow_id)
                if normal_wf:
                    analyzer = WorkflowValueAnalyzer()
                    value_graph = analyzer.analyze(normal_wf)
                    self.artifact_store.save_value_graph(value_graph)
            except Exception as exc:
                logger.warning("Could not synthesize value graph for %s: %s", config.workflow_id, exc)

        # 3. Extract interaction methods
        methods: Dict[str, str] = {
            inter.interaction_id: getattr(inter.request, "method", "POST")
            for inter in workflow.interactions
        }

        # 4. Construct execution oracle
        oracle = CandidateExecutionOracle(
            config=config,
            orchestrator=self.orchestrator,
            environment=environment,
            http_client=http_client,
        )

        # 5. Dispatch algorithm
        algo_name = config.algorithm.lower().strip()
        if algo_name == "ddmin":
            engine = DDMinEngine(
                config=config,
                base_workflow=workflow,
                oracle=oracle,
            )
        else:
            engine = ReplayDDEngine(
                config=config,
                base_workflow=workflow,
                oracle=oracle,
                value_graph=value_graph,
                interaction_methods=methods,
            )

        report = await engine.minimize()

        # 6. Persist reports and derived minimal workflow if requested
        if persist_report:
            self.artifact_store.save_minimization_report(report)
            if report.final_candidate and report.final_candidate.templated_workflow:
                try:
                    self.artifact_store.save_workflow_template(
                        report.final_candidate.templated_workflow
                    )
                except Exception as exc:
                    logger.warning("Failed saving minimized workflow template: %s", exc)

        return report

    def get_minimization_report(self, minimization_id: str) -> Optional[MinimizationReport]:
        """Load stored MinimizationReport by ID."""
        return self.artifact_store.load_minimization_report(minimization_id)

    def list_minimizations(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored minimization reports."""
        return self.artifact_store.list_minimization_reports(workflow_id=workflow_id)

    def get_minimized_workflow(self, minimization_id: str) -> Optional[WorkflowTemplate]:
        """Load the minimized workflow template produced by a minimization job."""
        report = self.get_minimization_report(minimization_id)
        if not report or not report.final_candidate:
            return None
        return report.final_candidate.templated_workflow
