"""Orchestrator for controlled Automated Program Repair experiments (E1-E4)."""

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diff_validator import DiffValidator
from replaysmith.engine.repair.experiments.metrics import RepairMetricsCalculator
from replaysmith.engine.repair.experiments.models import (
    ExperimentManifest,
    ExperimentOutcome,
    ExperimentType,
)
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairConfiguration,
    RepairContext,
    RepairRequest,
)
from replaysmith.engine.repair.provider.client import LLMClient, ProviderFactory
from replaysmith.engine.repair.provider.models import HealthStatus, LLMMessage, LLMRole
from replaysmith.engine.repair.reasoning.models import RepairHypothesis, RepairPlan
from replaysmith.engine.repair.repository_intelligence.context_retriever import ContextRetriever
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer
from replaysmith.engine.repair.reviewer.candidate_selector import CandidateSelector
from replaysmith.engine.repair.reviewer.patch_reviewer import PatchReviewer
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
from replaysmith.engine.repair.validator import PatchValidator
from replaysmith.engine.repair.workspace import IsolatedWorkspace

logger = logging.getLogger("replaysmith.repair.experiments")


class ExperimentRunner:
    """Executes controlled repair experiments (E1-E4) with complete lineage tracking."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        base_source_dir: Optional[Path] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.base_source_dir = Path(base_source_dir or "demo-shop").resolve()

    async def run_experiment(
        self,
        experiment_type: ExperimentType,
        request: RepairRequest,
        context: RepairContext,
        provider_name: str = "gemini",
        llm_client: Optional[LLMClient] = None,
        max_iterations: int = 5,
        token_budget: int = 4000,
        prompt_version: str = "v1.3.0",
    ) -> ExperimentManifest:
        """Execute a controlled repair experiment according to specified configuration."""
        exp_id = f"exp_{experiment_type.value.lower()}_{uuid.uuid4().hex[:8]}"
        start_time = time.perf_counter()

        client = llm_client or ProviderFactory.create_client(provider_name=provider_name)
        model_info = client.get_model_info()
        model_id = model_info.get("model_name", "unknown")

        logger.info("Starting experiment %s (%s) with model %s...", exp_id, experiment_type.value, model_id)

        # 1. Probe provider readiness
        health = await client.health_check()
        if health.status != HealthStatus.READY:
            duration = round(time.perf_counter() - start_time, 3)
            outcome = ExperimentOutcome.BLOCKED if health.status == HealthStatus.BLOCKED else ExperimentOutcome.PROVIDER_UNAVAILABLE
            manifest = ExperimentManifest(
                experiment_id=exp_id,
                repair_id=request.repair_id,
                experiment_type=experiment_type,
                provider_name=provider_name,
                model_identifier=model_id,
                prompt_version=prompt_version,
                base_source_revision=request.base_source_revision,
                regression_artifact_hash=getattr(context, "synthesized_test_hash", "") or getattr(context, "regression_test_hash", ""),
                replaydd_artifact_ref=request.minimized_workflow_id,
                necessity_artifact_ref=request.necessity_report_id,
                localization_artifact_ref=request.localization_id,
                duration_seconds=duration,
                final_outcome=outcome,
                notes=[f"Experiment {outcome.value}: Provider {provider_name} returned status {health.status.value}: {health.message}"],
            )
            self._save_manifest(manifest)
            return manifest

        # 2. Check Docker sandbox readiness
        if not DockerExecutionSandbox.is_docker_available():
            duration = round(time.perf_counter() - start_time, 3)
            manifest = ExperimentManifest(
                experiment_id=exp_id,
                repair_id=request.repair_id,
                experiment_type=experiment_type,
                provider_name=provider_name,
                model_identifier=model_id,
                prompt_version=prompt_version,
                base_source_revision=request.base_source_revision,
                regression_artifact_hash=getattr(context, "synthesized_test_hash", "") or getattr(context, "regression_test_hash", ""),
                replaydd_artifact_ref=request.minimized_workflow_id,
                necessity_artifact_ref=request.necessity_report_id,
                localization_artifact_ref=request.localization_id,
                duration_seconds=duration,
                final_outcome=ExperimentOutcome.SANDBOX_UNAVAILABLE,
                notes=["Experiment SANDBOX_UNAVAILABLE: Docker execution sandbox is not available. Non-root container isolation required."],
            )
            self._save_manifest(manifest)
            return manifest

        # 3. Setup isolated workspace
        workspace = IsolatedWorkspace(
            base_source_dir=self.base_source_dir,
            base_revision=request.base_source_revision,
        )
        ws_path = workspace.setup()

        # 3. Initialize components
        indexer = RepositoryIndexer(ws_path)
        retriever = ContextRetriever(indexer, token_budget=token_budget)
        validator = PatchValidator(base_source_dir=self.base_source_dir)
        sandbox = DockerExecutionSandbox()

        all_candidate_hashes: List[str] = []
        prompt_tokens_accum = 0
        completion_tokens_accum = 0

        target_loc = "demo_shop/services/checkout_service.py:134"
        if context.suspicious_locations:
            top_loc = context.suspicious_locations[0]
            target_loc = f"{top_loc.get('file_path')}:{top_loc.get('line_number', 134)}"

        accepted_candidate: Optional[PatchCandidate] = None
        final_val_result: Optional[PatchValidationResult] = None
        final_outcome = ExperimentOutcome.ERROR
        outcome_notes: List[str] = []

        try:
            # -------------------------------------------------------------
            # E1: One-shot LLM repair (Baseline)
            # -------------------------------------------------------------
            if experiment_type == ExperimentType.E1_ONE_SHOT:
                prompt = (
                    f"Fix this defect in Python e-commerce checkout:\n"
                    f"Target file: {target_loc}\n"
                    f"Failure: {context.failure_fingerprint}\n"
                    f"Return ONLY a valid unified diff (```diff ... ```)."
                )
                messages = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are an automated code repair generator."),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ]
                resp = await client.generate(messages=messages, temperature=0.1)
                prompt_tokens_accum += resp.usage.prompt_tokens
                completion_tokens_accum += resp.usage.completion_tokens

                diff = self._extract_diff(resp.content or "")
                if not diff:
                    final_outcome = ExperimentOutcome.ERROR
                    outcome_notes.append("No unified diff returned by model.")
                else:
                    cand_hash = hashlib.sha256(diff.encode("utf-8")).hexdigest()
                    all_candidate_hashes.append(cand_hash)
                    candidate = PatchCandidate(
                        candidate_id=f"cand_e1_{exp_id}",
                        repair_id=request.repair_id,
                        unified_diff=diff,
                        files_changed=["demo-shop/src/demo_shop/services/checkout_service.py"],
                        hypothesis="E1 one-shot repair attempt",
                    )
                    # Validate
                    val_res = await validator.validate_candidate(
                        candidate=candidate,
                        context=context,
                    )
                    final_val_result = val_res
                    if val_res.validation_status == CandidateValidationStatus.VALIDATED:
                        accepted_candidate = candidate
                        final_outcome = ExperimentOutcome.SUCCESS
                    else:
                        final_outcome = ExperimentOutcome.REGRESSION_FAILED
                        outcome_notes.append("E1 candidate failed regression or existing tests.")

            # -------------------------------------------------------------
            # E2: Repository-aware LLM repair
            # -------------------------------------------------------------
            elif experiment_type == ExperimentType.E2_REPOSITORY_AWARE:
                retrieved = retriever.retrieve_context(target_loc, context=context)
                context_blocks = "\n\n".join([f"### {item.item_type.value} ({item.file_path}):\n{item.content}" for item in retrieved.items])
                prompt = (
                    f"Repository Context and Upstream Evidence:\n{context_blocks}\n\n"
                    f"Invariants: {context.synthesized_invariants}\n"
                    f"Generate a minimal patch resolving the root cause. Return ONLY a unified diff."
                )
                messages = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are a repository-aware automated repair engineer."),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ]
                resp = await client.generate(messages=messages, temperature=0.1)
                prompt_tokens_accum += resp.usage.prompt_tokens
                completion_tokens_accum += resp.usage.completion_tokens

                diff = self._extract_diff(resp.content or "")
                if not diff:
                    final_outcome = ExperimentOutcome.ERROR
                    outcome_notes.append("E2: No unified diff returned.")
                else:
                    cand_hash = hashlib.sha256(diff.encode("utf-8")).hexdigest()
                    all_candidate_hashes.append(cand_hash)
                    candidate = PatchCandidate(
                        candidate_id=f"cand_e2_{exp_id}",
                        repair_id=request.repair_id,
                        unified_diff=diff,
                        files_changed=["demo-shop/src/demo_shop/services/checkout_service.py"],
                        hypothesis="E2 repository-aware repair attempt",
                    )
                    val_res = await validator.validate_candidate(
                        candidate=candidate,
                        context=context,
                    )
                    final_val_result = val_res
                    if val_res.validation_status == CandidateValidationStatus.VALIDATED:
                        accepted_candidate = candidate
                        final_outcome = ExperimentOutcome.SUCCESS
                    else:
                        final_outcome = ExperimentOutcome.REGRESSION_FAILED
                        outcome_notes.append("E2 candidate failed regression or existing tests.")

            # -------------------------------------------------------------
            # E3: Iterative evidence-grounded repair
            # -------------------------------------------------------------
            elif experiment_type == ExperimentType.E3_ITERATIVE_EVIDENCE:
                retrieved = retriever.retrieve_context(target_loc, context=context)
                context_blocks = "\n\n".join([f"### {item.item_type.value}:\n{item.content}" for item in retrieved.items])
                conversation: List[LLMMessage] = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are an iterative program repair engineer."),
                    LLMMessage(role=LLMRole.USER, content=f"Evidence and Code:\n{context_blocks}\nPropose minimal diff."),
                ]
                iteration = 1
                while iteration <= max_iterations:
                    resp = await client.generate(messages=conversation, temperature=0.2)
                    prompt_tokens_accum += resp.usage.prompt_tokens
                    completion_tokens_accum += resp.usage.completion_tokens

                    diff = self._extract_diff(resp.content or "")
                    if not diff:
                        iteration += 1
                        continue

                    cand_hash = hashlib.sha256(diff.encode("utf-8")).hexdigest()
                    if cand_hash in all_candidate_hashes:
                        conversation.append(LLMMessage(role=LLMRole.USER, content="REJECTED: Duplicate patch proposed. Try an alternative fix."))
                        iteration += 1
                        continue

                    all_candidate_hashes.append(cand_hash)
                    candidate = PatchCandidate(
                        candidate_id=f"cand_e3_{iteration}_{exp_id}",
                        repair_id=request.repair_id,
                        unified_diff=diff,
                        files_changed=["demo-shop/src/demo_shop/services/checkout_service.py"],
                        hypothesis=f"E3 Iteration {iteration} repair",
                    )

                    val_res = await validator.validate_candidate(candidate=candidate, context=context)
                    final_val_result = val_res

                    if val_res.validation_status == CandidateValidationStatus.VALIDATED:
                        accepted_candidate = candidate
                        final_outcome = ExperimentOutcome.SUCCESS
                        break
                    else:
                        feedback = f"Test failure feedback:\nErrors: {val_res.syntax_validation_result.get('error') or 'Tests failed'}\nRefine the patch."
                        conversation.append(LLMMessage(role=LLMRole.ASSISTANT, content=f"```diff\n{diff}\n```"))
                        conversation.append(LLMMessage(role=LLMRole.USER, content=feedback))
                        iteration += 1

                if not accepted_candidate:
                    final_outcome = ExperimentOutcome.BUDGET_EXHAUSTED
                    outcome_notes.append("E3 exhausted iteration budget.")

            # -------------------------------------------------------------
            # E4: Full ReplaySmith repair methodology
            # -------------------------------------------------------------
            elif experiment_type == ExperimentType.E4_FULL_METHODOLOGY:
                # 1. Retrieve context
                retrieved = retriever.retrieve_context(target_loc, context=context)
                context_blocks = "\n\n".join([f"### {item.item_type.value} ({item.inclusion_reason}):\n{item.content}" for item in retrieved.items])

                # 2. Require model to formulate structured Root-Cause Hypothesis
                hyp_prompt = (
                    "You are an expert software repair engineer. Analyze this reproducible software defect.\n\n"
                    f"{context_blocks}\n\n"
                    "Formulate a structured root-cause hypothesis. Return ONLY valid JSON with keys:\n"
                    '- "observed_facts": list of verified empirical facts from the evidence\n'
                    '- "inferred_hypotheses": list of model inferences about root cause\n'
                    '- "suspected_defect_location": file and line (e.g. checkout_service.py:134)\n'
                    '- "relevant_function": function name\n'
                    '- "explanation_of_failure_mechanism": detailed explanation of failure\n'
                    '- "expected_behavioral_correction": description of expected fix\n'
                    '- "potential_side_effects": list of potential side effects\n'
                    '- "confidence": float between 0.0 and 1.0\n'
                    '- "uncertainty": description of uncertainty\n'
                )
                hyp_messages = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are a principal software defect diagnosis engineer. Output ONLY valid JSON."),
                    LLMMessage(role=LLMRole.USER, content=hyp_prompt),
                ]
                hyp_resp = await client.generate(
                    messages=hyp_messages,
                    response_format={"type": "json_object"},
                    max_tokens=1024,
                )
                prompt_tokens_accum += hyp_resp.usage.prompt_tokens
                completion_tokens_accum += hyp_resp.usage.completion_tokens

                hyp_data = hyp_resp.structured_data or {}
                if not hyp_data and hyp_resp.content:
                    try:
                        hyp_data = json.loads(hyp_resp.content)
                    except Exception:
                        hyp_data = {"raw": hyp_resp.content}

                obs_facts = self._to_str_list(hyp_data.get("observed_facts", []))
                actual_observed = "; ".join(obs_facts[:3]) if obs_facts else "Defect triggered"

                hypothesis = RepairHypothesis(
                    hypothesis_id=f"hyp_{exp_id}",
                    root_cause_description=str(hyp_data.get("explanation_of_failure_mechanism") or "Model root cause hypothesis"),
                    suspected_source_locations=[{"file_path": target_loc, "ochiai": 1.0}],
                    expected_business_behavior=str(hyp_data.get("expected_behavioral_correction") or "Correct business calculation"),
                    actual_observed_behavior=actual_observed,
                    confidence_rationale=f"Model confidence: {hyp_data.get('confidence', 0.8)}. Uncertainty: {hyp_data.get('uncertainty', 'None')}",
                    proposed_correction=str(hyp_data.get("expected_behavioral_correction") or "Adjust discount calculation"),
                    evidence_references={
                        "regression_hash": getattr(context, "synthesized_test_hash", "") or getattr(context, "regression_test_hash", ""),
                        "localization_id": request.localization_id,
                    },
                )

                # 3. Require model to formulate structured Repair Plan
                conversation = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are a principal software repair engineer. Maintain context across the conversation."),
                    LLMMessage(role=LLMRole.USER, content=hyp_prompt),
                    LLMMessage(role=LLMRole.ASSISTANT, content=hyp_resp.content or "{}"),
                ]
                plan_prompt = (
                    "Based on your root-cause hypothesis, formulate a structured repair plan. "
                    "Return valid JSON with keys:\n"
                    '- "files_expected_to_change": list of files to modify\n'
                    '- "functions_expected_to_change": list of functions to modify\n'
                    '- "intended_behavior": expected behavior\n'
                    '- "relevant_contracts_and_invariants": list of contracts to preserve\n'
                    '- "regression_risks": list of risks to existing functionality\n'
                    '- "validation_strategy": how to validate the repair\n'
                )
                conversation.append(LLMMessage(role=LLMRole.USER, content=plan_prompt))
                plan_resp = await client.generate(
                    messages=conversation,
                    response_format={"type": "json_object"},
                    max_tokens=1024,
                )
                prompt_tokens_accum += plan_resp.usage.prompt_tokens
                completion_tokens_accum += plan_resp.usage.completion_tokens

                plan_data = plan_resp.structured_data or {}
                if not plan_data and plan_resp.content:
                    try:
                        plan_data = json.loads(plan_resp.content)
                    except Exception:
                        plan_data = {"raw": plan_resp.content}

                plan_files = self._to_str_list(plan_data.get("files_expected_to_change")) or ["demo-shop/src/demo_shop/services/checkout_service.py"]
                plan_funcs = self._to_str_list(plan_data.get("functions_expected_to_change")) or ["process_checkout"]
                plan = RepairPlan(
                    plan_id=f"plan_{exp_id}",
                    hypothesis_id=hypothesis.hypothesis_id,
                    hypothesis=hypothesis,
                    exact_intended_behavior=str(plan_data.get("intended_behavior") or "Correct discount computation"),
                    proposed_modification=str(plan_funcs),
                    files_expected_to_change=plan_files,
                    tests_required_to_validate=[getattr(context, "synthesized_test_path", "") or "regression_test.py"],
                )
                conversation.append(LLMMessage(role=LLMRole.ASSISTANT, content=plan_resp.content or "{}"))

                # 4. Candidate Generation and Iterative Refinement (up to max_iterations)
                reviewer = PatchReviewer(llm_client=client, provider_name=provider_name, model_name=model_id)
                candidate_evaluations: List[Tuple[PatchCandidate, Optional[PatchValidationResult], Any]] = []

                iteration = 1
                curr_patch_prompt = (
                    "Now, generate a minimal unified diff for `demo-shop/src/demo_shop/services/checkout_service.py` "
                    "to fix the defect according to your hypothesis and plan. "
                    "Ensure the coupon calculation correctly satisfies all financial invariants.\n"
                    "Return ONLY the unified diff block ```diff ... ```."
                )

                base_history_len = len(conversation)
                last_diff = ""
                last_diag = ""

                while iteration <= max_iterations:
                    if iteration > 1 and last_diff and last_diag:
                        conversation = conversation[:base_history_len] + [
                            LLMMessage(role=LLMRole.ASSISTANT, content=f"```diff\n{last_diff}\n```"),
                            LLMMessage(role=LLMRole.USER, content=curr_patch_prompt),
                        ]
                    else:
                        conversation = conversation[:base_history_len] + [
                            LLMMessage(role=LLMRole.USER, content=curr_patch_prompt),
                        ]

                    try:
                        patch_resp = await client.generate(messages=conversation, max_tokens=1024)
                    except Exception as gen_err:
                        logger.warning("Model generation error in iteration %d: %s", iteration, gen_err)
                        outcome_notes.append(f"Iteration {iteration} generation error: {gen_err}")
                        iteration += 1
                        continue

                    prompt_tokens_accum += patch_resp.usage.prompt_tokens
                    completion_tokens_accum += patch_resp.usage.completion_tokens

                    diff = self._extract_diff(patch_resp.content or "")
                    if not diff:
                        curr_patch_prompt = "No unified diff was found in your output. Please provide a valid ```diff block."
                        iteration += 1
                        continue

                    cand_hash = hashlib.sha256(diff.encode("utf-8")).hexdigest()
                    if cand_hash in all_candidate_hashes:
                        curr_patch_prompt = (
                            f"REJECTED: Duplicate patch proposed (hash {cand_hash[:8]}). "
                            "Please diagnose why this previously failed and propose an alternative fix."
                        )
                        iteration += 1
                        continue

                    all_candidate_hashes.append(cand_hash)
                    candidate = PatchCandidate(
                        candidate_id=f"cand_e4_{iteration}_{exp_id}",
                        repair_id=request.repair_id,
                        unified_diff=diff,
                        files_changed=["demo-shop/src/demo_shop/services/checkout_service.py"],
                        hypothesis=hypothesis.root_cause_description,
                    )

                    # Independent review (9 criteria)
                    review_res = await reviewer.review_patch(
                        candidate=candidate,
                        hypothesis=hypothesis,
                        original_code_context=context_blocks[:2000],
                        expected_invariants=str(getattr(context, "test_assertions", [])),
                    )

                    # Docker Sandbox Validation
                    val_res = await validator.validate_candidate(
                        candidate=candidate,
                        context=context,
                        config=RepairConfiguration(use_docker_sandbox=True, run_existing_tests=True),
                    )
                    candidate_evaluations.append((candidate, val_res, review_res))

                    if val_res.validation_status == CandidateValidationStatus.VALIDATED:
                        accepted_candidate = candidate
                        final_val_result = val_res
                        final_outcome = ExperimentOutcome.LIVE_REPAIR_SUCCESS
                        outcome_notes.append(f"Iteration {iteration}: Candidate {candidate.candidate_id} passed all Docker sandbox validation gates!")
                        break
                    else:
                        # Extract failure details for next iteration
                        diag = ""
                        patch_app = getattr(val_res, "patch_application_result", {}) or {}
                        syn_res = getattr(val_res, "syntax_validation_result", {}) or {}
                        reg_res = getattr(val_res, "regression_test_result", {}) or {}
                        exist_res = getattr(val_res, "existing_test_suite_result", {}) or {}

                        if not patch_app.get("passed"):
                            diag = f"Stage 1 Patch Apply failed: {patch_app.get('error', 'Diff apply failed')}"
                        elif not syn_res.get("passed"):
                            diag = f"Stage 2 Syntax Check failed: {syn_res.get('errors', 'Syntax error')}"
                        elif not reg_res.get("passed"):
                            err_out = reg_res.get("error") or reg_res.get("stderr") or reg_res.get("stdout") or ""
                            diag = f"Stage 3 Regression Test failed in Docker sandbox:\n{err_out[-1200:]}"
                        elif not exist_res.get("passed"):
                            diag = f"Stage 4 Existing Suite regressions:\n{exist_res.get('stdout_summary', '')[-800:]}"

                        outcome_notes.append(f"Iteration {iteration}: {diag[:150]}")
                        last_diff = diff
                        last_diag = diag
                        curr_patch_prompt = (
                            f"VALIDATION FAILED in Docker sandbox for proposed patch:\n{diag}\n\n"
                            "Please diagnose the failure, inspect the code logic, and provide an updated unified diff "
                            "that correctly resolves the failure and satisfies all invariants.\n"
                            "Return ONLY the unified diff block ```diff ... ```."
                        )
                        iteration += 1

                if not accepted_candidate:
                    final_outcome = ExperimentOutcome.LIVE_REPAIR_FAILED
                    outcome_notes.append(f"E4 exhausted {max_iterations} iterations without producing a validated patch.")

        finally:
            workspace.cleanup()

        duration = round(time.perf_counter() - start_time, 3)

        # Calculate metrics
        metrics = RepairMetricsCalculator.calculate_metrics(
            candidate=accepted_candidate,
            validation_result=final_val_result,
            all_candidate_hashes=all_candidate_hashes,
            iterations_count=max(1, len(all_candidate_hashes)),
            duration_seconds=duration,
            prompt_tokens=prompt_tokens_accum,
            completion_tokens=completion_tokens_accum,
            model_name=model_id,
        )

        manifest = ExperimentManifest(
            experiment_id=exp_id,
            repair_id=request.repair_id,
            experiment_type=experiment_type,
            provider_name=provider_name,
            model_identifier=model_id,
            prompt_version=prompt_version,
            base_source_revision=request.base_source_revision,
            regression_artifact_hash=getattr(context, "synthesized_test_hash", "") or getattr(context, "regression_test_hash", ""),
            replaydd_artifact_ref=request.minimized_workflow_id,
            necessity_artifact_ref=request.necessity_report_id,
            localization_artifact_ref=request.localization_id,
            temperature=0.2,
            iteration_budget=max_iterations,
            token_budget=token_budget,
            candidate_patch_hashes=all_candidate_hashes,
            reviewer_identity=f"{provider_name}:{model_id}",
            validation_results={
                "regression_passed": bool(
                    final_val_result
                    and (
                        final_val_result.validation_status == CandidateValidationStatus.VALIDATED
                        or final_val_result.regression_test_result.get("passed")
                    )
                ),
                "existing_suite_passed": bool(
                    final_val_result
                    and (
                        final_val_result.validation_status == CandidateValidationStatus.VALIDATED
                        or final_val_result.existing_test_suite_result.get("passed")
                    )
                ),
                "financial_invariants_passed": bool(
                    final_val_result
                    and final_val_result.validation_status == CandidateValidationStatus.VALIDATED
                ),
            },
            docker_image_digest="replaysmith/demo-shop:latest",
            duration_seconds=duration,
            tokens_consumed=prompt_tokens_accum + completion_tokens_accum,
            api_cost_estimated=metrics.get("api_cost_estimated_usd", 0.0),
            final_outcome=final_outcome,
            metrics=metrics,
            notes=outcome_notes,
        )

        self._save_manifest(manifest)
        logger.info("Experiment %s concluded with outcome %s in %.2fs.", exp_id, final_outcome.value, duration)
        return manifest

    @staticmethod
    def _to_str_list(val: Any) -> List[str]:
        """Convert arbitrary JSON value or list of objects to list of strings."""
        if not val:
            return []
        if isinstance(val, list):
            res = []
            for x in val:
                if isinstance(x, str):
                    res.append(x)
                elif isinstance(x, dict):
                    res.append(json.dumps(x))
                else:
                    res.append(str(x))
            return res
        return [str(val)]

    def _extract_diff(self, text: str) -> str:
        """Extract unified diff from model markdown text."""
        if not text:
            return ""
        if "```diff" in text:
            parts = text.split("```diff")
            if len(parts) > 1:
                return parts[1].split("```")[0].strip()
        if "```patch" in text:
            parts = text.split("```patch")
            if len(parts) > 1:
                return parts[1].split("```")[0].strip()
        if "```" in text:
            for block in text.split("```"):
                if "--- " in block and "+++ " in block and "@@" in block:
                    lines = [l for l in block.splitlines() if not l.strip().startswith("```")]
                    return "\n".join(lines).strip()
        if "--- " in text and "+++ " in text:
            start = text.find("--- ")
            return text[start:].strip()
        return ""

    def _save_manifest(self, manifest: ExperimentManifest) -> Path:
        """Atomically persist experiment manifest to artifact storage."""
        return self.artifact_store.save_repair_experiment_manifest(manifest)

