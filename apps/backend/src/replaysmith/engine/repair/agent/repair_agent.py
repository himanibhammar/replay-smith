"""Autonomous LLM-powered code repair agent orchestrating evidence-driven iterative repair."""

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.agent.agent_prompts import (
    AGENT_SYSTEM_PROMPT,
    build_feedback_prompt,
    build_investigation_prompt,
)
from replaysmith.engine.repair.agent.agent_state import (
    AgentDecision,
    AgentIterationRecord,
    AgentLifecycleState,
    AgentState,
    ToolExecutionRecord,
)
from replaysmith.engine.repair.agent.agent_tools import AgentToolRegistry
from replaysmith.engine.repair.diff_validator import DiffValidator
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
    ProviderFactory,
    ProviderNotConfiguredError,
)
from replaysmith.engine.repair.provider.models import LLMMessage, LLMRole, ToolCall
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
from replaysmith.engine.repair.workspace import IsolatedWorkspace

logger = logging.getLogger("replaysmith.repair.agent")


class AutonomousRepairAgent:
    """Autonomous agent driving evidence collection, hypothesis formation, patching, and testing."""

    def __init__(
        self,
        request: RepairRequest,
        context: RepairContext,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        llm_client: Optional[LLMClient] = None,
        sandbox: Optional[DockerExecutionSandbox] = None,
        base_source_dir: Optional[Path] = None,
    ) -> None:
        self.request = request
        self.context = context
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.config = request.repair_config
        self.llm_client = llm_client or ProviderFactory.create_client()
        self.sandbox = sandbox or DockerExecutionSandbox()
        self.base_source_dir = Path(base_source_dir or Path(request.repository_path or "demo-shop")).resolve()

        max_iters = int(os.environ.get("REPAIR_AGENT_MAX_ITERATIONS", "5"))
        self.state = AgentState(
            repair_id=request.repair_id,
            workflow_id=request.workflow_id,
            base_source_revision=request.base_source_revision,
            max_iterations=max_iters,
        )
        self._stop_requested = False

    def request_stop(self) -> None:
        """Signal the agent to stop execution cleanly at the next checkpoint."""
        self._stop_requested = True
        self.state.lifecycle_state = AgentLifecycleState.STOPPED

    async def run(self) -> AgentState:
        """Execute the autonomous repair reasoning and validation loop."""
        start_time = time.perf_counter()

        # 1. Check provider availability
        if not self.llm_client.is_configured():
            logger.warning("Agent aborted: LLM provider not configured.")
            self.state.lifecycle_state = AgentLifecycleState.PROVIDER_NOT_CONFIGURED
            self.state.failure_reasons.append("PROVIDER_NOT_CONFIGURED: Missing LLM credentials.")
            self._save_state()
            return self.state

        # 2. Check Docker sandbox availability
        if not DockerExecutionSandbox.is_docker_available():
            logger.warning("Agent aborted: Docker sandbox unavailable.")
            self.state.lifecycle_state = AgentLifecycleState.SANDBOX_UNAVAILABLE
            self.state.failure_reasons.append("SANDBOX_UNAVAILABLE: Docker daemon is not accessible.")
            self._save_state()
            return self.state

        # 3. Create isolated candidate workspace
        workspace = IsolatedWorkspace(
            base_source_dir=self.base_source_dir,
            base_revision=self.request.base_source_revision,
            workspace_mode=self.config.isolated_workspace_mode,
        )
        ws_path = workspace.setup()

        # 4. Initialize tool registry
        tool_registry = AgentToolRegistry(
            workspace_path=ws_path,
            context=self.context,
            isolated_workspace=workspace,
            sandbox=self.sandbox,
            config=self.config,
        )

        conversation_history: List[LLMMessage] = [
            LLMMessage(role=LLMRole.SYSTEM, content=AGENT_SYSTEM_PROMPT),
        ]

        # Initial prompt
        suspicious_files = [str(l.get("file_path")) for l in self.context.suspicious_locations[:3]]
        initial_user_prompt = build_investigation_prompt(
            repair_id=self.context.repair_id,
            failure_fingerprint=self.context.failure_fingerprint,
            failure_category=self.context.failure_category,
            trigger_interactions=self.context.trigger_interactions,
            symptom_interactions=self.context.symptom_interactions,
            top_suspicious_files=suspicious_files,
            tie_group_size=self.context.highest_tie_group_size,
            discrimination_grade=self.context.discrimination_grade,
        )
        conversation_history.append(LLMMessage(role=LLMRole.USER, content=initial_user_prompt))

        previous_failed_output = ""
        previous_hypothesis = ""
        previous_diff = ""

        # 5. Iterative Reasoning Loop
        try:
            for iteration_idx in range(1, self.state.max_iterations + 1):
                if self._stop_requested:
                    break

                iter_start_t = time.perf_counter()
                self.state.current_iteration = iteration_idx
                self.state.lifecycle_state = (
                    AgentLifecycleState.INVESTIGATING if iteration_idx == 1 else AgentLifecycleState.REVISING
                )

                if iteration_idx > 1:
                    feedback_prompt = build_feedback_prompt(
                        iteration=iteration_idx - 1,
                        previous_hypothesis=previous_hypothesis,
                        failed_test_output=previous_failed_output,
                        previous_diff=previous_diff,
                    )
                    conversation_history.append(LLMMessage(role=LLMRole.USER, content=feedback_prompt))

                iteration_tools_executed: List[ToolExecutionRecord] = []
                iteration_tokens = 0
                proposed_candidate: Optional[PatchCandidate] = None
                iteration_decision = AgentDecision.CONTINUE_INVESTIGATION

                # Inner conversation turn with tools (up to 8 turns per iteration)
                for _ in range(8):
                    if self._stop_requested:
                        break

                    resp = await self.llm_client.generate(
                        messages=conversation_history,
                        tools=tool_registry.get_tool_definitions(),
                    )
                    iteration_tokens += resp.usage.total_tokens

                    # Record assistant message
                    conversation_history.append(
                        LLMMessage(
                            role=LLMRole.ASSISTANT,
                            content=resp.content,
                            tool_calls=resp.tool_calls,
                        )
                    )

                    if not resp.tool_calls:
                        # Assistant finished turn without tool calls
                        break

                    # Execute tool calls
                    for tc in resp.tool_calls:
                        t_start = time.perf_counter()
                        tool_fn = getattr(tool_registry, tc.tool_name, None)
                        tool_err = None
                        tool_output_str = ""

                        if not tool_fn:
                            tool_err = f"Unknown tool: {tc.tool_name}"
                            tool_output_str = f"ERROR: Tool '{tc.tool_name}' does not exist."
                        else:
                            try:
                                if asyncio.iscoroutinefunction(tool_fn):
                                    raw_out = await tool_fn(**tc.arguments)
                                else:
                                    raw_out = tool_fn(**tc.arguments)

                                if isinstance(raw_out, (dict, list)):
                                    tool_output_str = json.dumps(raw_out, default=str)
                                else:
                                    tool_output_str = str(raw_out)
                            except Exception as exc:
                                tool_err = str(exc)
                                tool_output_str = f"ERROR executing {tc.tool_name}: {exc}"

                        t_dur = round(time.perf_counter() - t_start, 3)
                        iteration_tools_executed.append(
                            ToolExecutionRecord(
                                call_id=tc.call_id,
                                tool_name=tc.tool_name,
                                arguments=tc.arguments,
                                output_summary=tool_output_str[:300],
                                error=tool_err,
                                duration_seconds=t_dur,
                            )
                        )

                        # Provide tool response back to model
                        conversation_history.append(
                            LLMMessage(
                                role=LLMRole.TOOL,
                                name=tc.tool_name,
                                tool_call_id=tc.call_id,
                                content=tool_output_str,
                            )
                        )

                        if tc.tool_name in ("propose_patch", "propose_structured_edits") and tool_registry.last_candidate:
                            proposed_candidate = tool_registry.last_candidate

                    # If patch was proposed, break out of tool turn to validate
                    if proposed_candidate:
                        break

                # 6. Evaluate Proposed Patch
                if proposed_candidate:
                    self.state.lifecycle_state = AgentLifecycleState.VALIDATING
                    cand_diff = proposed_candidate.unified_diff
                    cand_hash = hashlib.sha256(cand_diff.encode("utf-8")).hexdigest()
                    previous_diff = cand_diff
                    previous_hypothesis = proposed_candidate.hypothesis
                    self.state.hypotheses.append(proposed_candidate.hypothesis)

                    # Check for repeated patch
                    if cand_hash in self.state.previous_patch_hashes:
                        logger.warning("Repeated patch detected in iteration %d: %s", iteration_idx, cand_hash)
                        previous_failed_output = "REJECTED: Identical unified diff was already evaluated and failed."
                        iteration_decision = AgentDecision.REVISE_PATCH
                    else:
                        self.state.previous_patch_hashes.append(cand_hash)

                        # Apply patch
                        apply_res = tool_registry.apply_patch()
                        if not apply_res.get("applied"):
                            previous_failed_output = f"PATCH APPLICATION FAILED: {apply_res.get('error')}"
                            iteration_decision = AgentDecision.REVISE_PATCH
                        else:
                            # Run Regression Test in Docker Sandbox
                            test_res = await tool_registry.run_regression_test()
                            if not test_res.get("passed"):
                                previous_failed_output = (
                                    f"REGRESSION TEST FAILED:\n"
                                    f"Exit code: {test_res.get('exit_code')}\n"
                                    f"Output: {test_res.get('stdout', '')}\n"
                                    f"Errors: {test_res.get('stderr', '')}"
                                )
                                iteration_decision = AgentDecision.REVISE_PATCH
                            else:
                                # Regression test PASSED! Run existing test suite
                                existing_res = await tool_registry.run_existing_tests()
                                if not existing_res.get("passed"):
                                    previous_failed_output = (
                                        f"EXISTING TEST SUITE REGRESSION DETECTED:\n"
                                        f"{existing_res.get('summary')}"
                                    )
                                    iteration_decision = AgentDecision.REVISE_PATCH
                                else:
                                    # SUCCESS! Validated repair achieved!
                                    iteration_decision = AgentDecision.ACCEPT_CANDIDATE
                                    proposed_candidate.validation_status = CandidateValidationStatus.VALIDATED
                                    self.state.accepted_candidate = proposed_candidate
                                    self.state.lifecycle_state = AgentLifecycleState.COMPLETED
                                    self.state.final_decision = AgentDecision.ACCEPT_CANDIDATE

                iter_dur = round(time.perf_counter() - iter_start_t, 3)
                iter_record = AgentIterationRecord(
                    iteration_index=iteration_idx,
                    hypothesis=previous_hypothesis,
                    planned_repair=proposed_candidate.candidate_description if proposed_candidate else "Investigation",
                    tool_calls=iteration_tools_executed,
                    candidate_id=proposed_candidate.candidate_id if proposed_candidate else None,
                    candidate_patch_hash=cand_hash if proposed_candidate else None,
                    unified_diff_preview=proposed_candidate.unified_diff[:300] if proposed_candidate else None,
                    validation_status=proposed_candidate.validation_status.value if proposed_candidate else None,
                    test_failure_summary=previous_failed_output[:500] if previous_failed_output else None,
                    decision=iteration_decision,
                    tokens_used=iteration_tokens,
                    duration_seconds=iter_dur,
                )
                self.state.iterations.append(iter_record)
                self.state.total_tokens_used += iteration_tokens

                if iteration_decision == AgentDecision.ACCEPT_CANDIDATE:
                    logger.info("Agent successfully validated candidate in iteration %d!", iteration_idx)
                    break

            if self.state.lifecycle_state != AgentLifecycleState.COMPLETED:
                self.state.lifecycle_state = AgentLifecycleState.FAILED
                self.state.final_decision = AgentDecision.STOP_BUDGET_EXHAUSTED
                self.state.failure_reasons.append("Iteration budget exhausted without validating a patch.")

        finally:
            workspace.cleanup()

        self.state.total_duration_seconds = round(time.perf_counter() - start_time, 3)
        self._calculate_research_metrics()
        self._save_state()
        return self.state

    def _calculate_research_metrics(self) -> None:
        """Calculate quantitative research metrics across iterations."""
        total_iters = len(self.state.iterations)
        has_success = self.state.accepted_candidate is not None
        first_attempt = has_success and total_iters == 1
        iteration_success = has_success and total_iters > 1

        total_candidates = len([it for it in self.state.iterations if it.candidate_id])
        unique_patches = len(set(self.state.previous_patch_hashes))
        repeated_count = max(0, total_candidates - unique_patches)

        self.state.research_metrics = {
            "autonomous_repair_success_rate": 1.0 if has_success else 0.0,
            "first_attempt_success": first_attempt,
            "iteration_success_rate": 1.0 if iteration_success else (1.0 if has_success else 0.0),
            "average_repair_iterations": float(total_iters),
            "patch_acceptance_rate": 1.0 / max(1, total_candidates) if has_success else 0.0,
            "regression_pass_rate": 1.0 if has_success else 0.0,
            "existing_test_preservation": 1.0 if has_success else 0.0,
            "repair_latency_seconds": self.state.total_duration_seconds,
            "token_cost": self.state.total_tokens_used,
            "repeated_patch_rate": repeated_count / max(1, total_candidates),
        }

    def _save_state(self) -> None:
        """Persist state and trace in artifact store."""
        try:
            self.artifact_store.save_repair_agent_state(self.state)
        except Exception as exc:
            logger.error("Failed persisting agent state: %s", exc)

