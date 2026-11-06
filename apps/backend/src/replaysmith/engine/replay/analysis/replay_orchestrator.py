"""Replay orchestration service coordinating environments, resets, execution, and reporting."""

import logging
from typing import Any, Dict, Optional
import httpx

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.replay.detection.failure_detector import FailureDetector
from replaysmith.engine.replay.environment.environment_manager import EnvironmentManager
from replaysmith.engine.replay.environment.target_environment import TargetEnvironment
from replaysmith.engine.replay.executor.execution_context import ReplayExecutionContext
from replaysmith.engine.replay.executor.secret_provider import SecretProvider
from replaysmith.engine.replay.executor.workflow_executor import WorkflowExecutor
from replaysmith.engine.replay.models.configuration import ReplayConfiguration
from replaysmith.engine.replay.models.report import ReplayReport
from replaysmith.engine.replay.security.target_policy import TargetRegistry
from replaysmith.engine.replay.state.state_manager import StateManager

logger = logging.getLogger("replaysmith.replay.orchestrator")


class ReplayOrchestrator:
    """Orchestrates end-to-end workflow replay, state reset, and report artifact synthesis."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        target_registry: Optional[TargetRegistry] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.target_registry = target_registry or TargetRegistry()

    async def execute_replay(
        self,
        workflow: WorkflowTemplate | NormalizedWorkflow,
        config: ReplayConfiguration,
        environment: Optional[TargetEnvironment] = None,
        secret_provider: Optional[SecretProvider] = None,
        persist_report: bool = True,
        bug_mode: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> ReplayReport:
        """
        Execute full baseline replay pipeline under controlled conditions.
        """
        logger.info(
            "Starting replay '%s' for workflow '%s' against target '%s' (bug_mode=%s)",
            config.replay_id,
            config.workflow_id,
            config.authorized_target_origin,
            bug_mode,
        )

        # 1. Authorize target origin
        self.target_registry.validate_origin(config.authorized_target_origin)

        # 2. Acquire and start target environment if not pre-supplied
        env = environment or EnvironmentManager.create_environment(config)
        env_managed_internally = environment is None

        active_client = http_client
        should_close_active_client = False

        try:
            if env_managed_internally:
                await env.prepare()
                await env.start(bug_mode=bug_mode)
                ready = await env.wait_ready(timeout_seconds=config.request_timeout_seconds)
                if not ready:
                    raise RuntimeError(f"Target environment at '{config.authorized_target_origin}' failed readiness.")
            elif hasattr(env, "get_transport") and env.get_transport() is None and hasattr(env, "start"):
                await env.start(bug_mode=bug_mode)

            # Check if environment adapter provides custom ASGI transport (e.g. InProcess)
            custom_transport = getattr(env, "get_transport", lambda: None)()
            if not active_client and custom_transport:
                active_client = httpx.AsyncClient(
                    transport=custom_transport,
                    base_url=config.authorized_target_origin,
                    timeout=config.request_timeout_seconds,
                )
                should_close_active_client = True

            # 3. Perform pre-replay application state reset
            state_mgr = StateManager(strategy_type=config.state_reset_strategy)
            reset_result = await state_mgr.prepare_clean_state(
                environment=env,
                seed_id=config.execution_seed,
            )

            # 4. Initialize Execution Context
            context = ReplayExecutionContext(
                replay_id=config.replay_id,
                workflow_id=config.workflow_id,
                authorized_target_origin=config.authorized_target_origin,
                secret_provider=secret_provider,
                secret_bindings=config.secret_bindings,
            )
            context.log_diagnostic(f"Environment reset completed in {reset_result.duration_ms}ms")

            # 5. Execute interactions in sequence
            executor = WorkflowExecutor(config=config, http_client=active_client)
            execution, interaction_results = await executor.execute_workflow(
                workflow=workflow,
                context=context,
            )

            # 6. Detect Failure & Compute Stable Fingerprint
            observed_failure = FailureDetector.detect_failure(interaction_results)
            reproduction_assessment = "NOT_REPRODUCED"

            if observed_failure:
                execution.failure_classification = observed_failure.failure_category.value
                reproduction_assessment = "REPRODUCED"

            # 7. Build Replay Report
            env_metadata = env.get_metadata()
            env_metadata["reset"] = reset_result.model_dump(mode="json")
            execution.environment_metadata = env_metadata

            report = ReplayReport(
                replay_id=config.replay_id,
                workflow_id=config.workflow_id,
                execution=execution,
                configuration_summary=config.model_dump(mode="json", exclude={"secret_bindings"}),
                interaction_results=interaction_results,
                observed_failure=observed_failure,
                reproduction_assessment=reproduction_assessment,
                environment_fingerprint=env_metadata,
                diagnostics=list(context.diagnostics),
            )

            # 8. Persist report artifact
            if persist_report:
                try:
                    self.artifact_store.save_replay_report(report)
                    logger.info("Persisted replay report artifact for replay %s", config.replay_id)
                except Exception as exc:
                    logger.error("Failed to persist replay report for %s: %s", config.replay_id, exc)

            return report

        finally:
            if should_close_active_client and active_client:
                await active_client.aclose()
            if env_managed_internally:
                await env.stop()
                await env.cleanup()

    async def replay_by_workflow_id(
        self,
        workflow_id: str,
        config: ReplayConfiguration,
        environment: Optional[TargetEnvironment] = None,
        secret_provider: Optional[SecretProvider] = None,
        bug_mode: bool = False,
    ) -> ReplayReport:
        """Load workflow template (or canonical workflow) from storage and replay."""
        # Check if derived template exists; otherwise analyze and synthesize
        template = self.artifact_store.load_template(workflow_id)
        if not template:
            analyzer = WorkflowValueAnalyzer(artifact_store=self.artifact_store)
            _, template = analyzer.analyze_by_id(workflow_id, persist=True)

        return await self.execute_replay(
            workflow=template,
            config=config,
            environment=environment,
            secret_provider=secret_provider,
            bug_mode=bug_mode,
        )
