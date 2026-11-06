"""Sequential workflow replay executor coordinating interaction dispatches."""

import asyncio
from datetime import datetime, timezone
import logging
import time
from typing import List, Optional, Tuple
import httpx

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.replay.executor.execution_context import ReplayExecutionContext
from replaysmith.engine.replay.executor.request_executor import RequestExecutor
from replaysmith.engine.replay.models.configuration import ReplayConfiguration
from replaysmith.engine.replay.models.execution import ExecutionStatus, ReplayExecution
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult

logger = logging.getLogger("replaysmith.replay.workflow_executor")


class WorkflowExecutor:
    """Coordinates strict sequential replay of all interactions within a workflow."""

    def __init__(
        self,
        config: ReplayConfiguration,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.config = config
        self.request_executor = RequestExecutor(config=config, http_client=http_client)

    async def execute_workflow(
        self,
        workflow: WorkflowTemplate | NormalizedWorkflow,
        context: ReplayExecutionContext,
    ) -> Tuple[ReplayExecution, List[ReplayInteractionResult]]:
        """
        Execute all interactions in sequence, populating ReplayExecution metrics and interaction results.
        """
        start_dt = datetime.now(timezone.utc)
        start_perf = time.perf_counter()

        interactions = workflow.interactions
        total_interactions = len(interactions)

        interaction_results: List[ReplayInteractionResult] = []
        attempted = 0
        successful = 0
        failed = 0
        skipped = 0

        execution = ReplayExecution(
            replay_id=self.config.replay_id,
            workflow_id=self.config.workflow_id,
            status=ExecutionStatus.RUNNING,
            start_time=start_dt,
        )

        has_blocking_failure = False

        for idx, item in enumerate(interactions):
            if context.is_cancelled:
                execution.status = ExecutionStatus.CANCELLED
                skipped += total_interactions - idx
                break

            if has_blocking_failure:
                # Omit subsequent requests when a blocking failure occurred earlier
                skipped += 1
                interaction_results.append(
                    ReplayInteractionResult(
                        interaction_id=item.interaction_id,
                        sequence_index=item.sequence_index,
                        status=InteractionStatus.SKIPPED,
                        actual_method=item.request.method,
                        actual_url=getattr(item.request, "templated_url", item.request.original_url),
                        error_classification="SKIPPED_DUE_TO_EARLIER_FAILURE",
                        error_detail="Interaction was skipped because a prior step failed or was blocked.",
                    )
                )
                continue

            # Apply pacing delay between interactions if configured
            if self.config.inter_request_delay_ms > 0 and idx > 0:
                await asyncio.sleep(self.config.inter_request_delay_ms / 1000.0)

            attempted += 1
            req_spec = item.request
            expected_status = (
                item.baseline_response.status_code if item.baseline_response else None
            )

            result = await self.request_executor.execute_interaction(
                request_spec=req_spec,
                context=context,
                expected_status=expected_status,
                interaction_id=item.interaction_id,
            )
            interaction_results.append(result)

            if result.status == InteractionStatus.SUCCESS:
                successful += 1
            elif result.status == InteractionStatus.FAILED:
                failed += 1
                # If interaction failed with transport error, stop workflow
                if result.error_classification in (
                    "CONNECTION_FAILURE",
                    "REQUEST_TIMEOUT",
                    "SECURITY_VIOLATION",
                    "REDIRECT_SECURITY_VIOLATION",
                ):
                    has_blocking_failure = True
            elif result.status == InteractionStatus.BLOCKED:
                failed += 1
                has_blocking_failure = True

        end_dt = datetime.now(timezone.utc)
        duration_ms = (time.perf_counter() - start_perf) * 1000

        # Determine overall execution status
        overall_status = ExecutionStatus.COMPLETED
        if context.is_cancelled:
            overall_status = ExecutionStatus.CANCELLED
        elif failed > 0:
            overall_status = ExecutionStatus.FAILED
        elif attempted == 0:
            overall_status = ExecutionStatus.FAILED

        execution.status = overall_status
        execution.end_time = end_dt
        execution.duration_ms = round(duration_ms, 2)
        execution.interactions_attempted = attempted
        execution.interactions_successful = successful
        execution.interactions_failed = failed
        execution.interactions_skipped = skipped
        execution.diagnostics = list(context.diagnostics)

        return execution, interaction_results
