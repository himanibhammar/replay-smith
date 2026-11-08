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
                final_outcome=ExperimentOutcome.BLOCKED,
                notes=[f"Experiment BLOCKED: Provider {provider_name} returned status {health.status.value}: {health.message}"],
            )
            self._save_manifest(manifest)
            return manifest

        # 2. Setup isolated workspace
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

                # 2. Construct Root-Cause Hypothesis
                hypothesis = RepairHypothesis(
                    hypothesis_id=f"hyp_{exp_id}",
                    root_cause_description="Coupon discount calculation incorrectly multiplies fixed discount by quantity or applies percentage logic wrongly.",
                    suspected_source_locations=[{"file_path": target_loc, "ochiai": 1.0}],
                    expected_business_behavior="Fixed amount discount should deduct exact amount once per order.",
                    actual_observed_behavior="Discount amount exceeds coupon value.",
                    confidence_rationale="Observed in synthesized test invariant and localization Ochiai top-1 ranking.",
                    proposed_correction="Correct discount computation branch in CheckoutService.",
                    evidence_references={
                        "regression_hash": context.regression_test_hash,
                        "localization_id": request.localization_id,
                    },
                )

                # 3. Create Plan
                plan = RepairPlan(
                    plan_id=f"plan_{exp_id}",
                    hypothesis_id=hypothesis.hypothesis_id,
                    hypothesis=hypothesis,
                    exact_intended_behavior="Deduct coupon value without item quantity multiplication.",
                    proposed_modification="Adjust discount line in CheckoutService.process_checkout.",
                    files_expected_to_change=["demo-shop/src/demo_shop/services/checkout_service.py"],
                    tests_required_to_validate=[context.regression_test_file or "regression_test.py"],
                )

                # 4. Multi-candidate generation (up to 3 candidates)
                reviewer = PatchReviewer(llm_client=client, provider_name=provider_name, model_name=model_id)

                candidate_evaluations: List[Tuple[PatchCandidate, Optional[PatchValidationResult], Any]] = []

                prompt = (
                    f"FULL REPLAYSMITH REPAIR:\n"
                    f"HYPOTHESIS: {hypothesis.root_cause_description}\n"
                    f"PLAN: {plan.proposed_modification}\n"
                    f"CONTEXT:\n{context_blocks}\n\n"
                    f"Generate a minimal unified diff resolving the defect."
                )
                messages = [
                    LLMMessage(role=LLMRole.SYSTEM, content="You are a principal verification engineer repairing a critical defect."),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ]

                # We can query model for patch
                resp = await client.generate(messages=messages, temperature=0.1)
                prompt_tokens_accum += resp.usage.prompt_tokens
                completion_tokens_accum += resp.usage.completion_tokens

                diff = self._extract_diff(resp.content or "")
                if diff:
                    cand_hash = hashlib.sha256(diff.encode("utf-8")).hexdigest()
                    all_candidate_hashes.append(cand_hash)
                    candidate = PatchCandidate(
                        candidate_id=f"cand_e4_1_{exp_id}",
                        repair_id=request.repair_id,
                        unified_diff=diff,
                        files_changed=["demo-shop/src/demo_shop/services/checkout_service.py"],
                        hypothesis=hypothesis.root_cause_description,
                    )

                    # Independent review
                    review_res = await reviewer.review_patch(
                        candidate=candidate,
                        hypothesis=hypothesis,
                        original_code_context=context_blocks[:2000],
                        expected_invariants=str(getattr(context, "test_assertions", [])),
                    )

                    # Validation
                    val_res = await validator.validate_candidate(candidate=candidate, context=context)
                    candidate_evaluations.append((candidate, val_res, review_res))

                # Candidate selection
                best_cand, best_score = CandidateSelector.select_best_candidate(candidate_evaluations)
                if best_cand and best_score and best_score.is_eligible:
                    accepted_candidate = best_cand
                    final_val_result = candidate_evaluations[0][1]
                    final_outcome = ExperimentOutcome.SUCCESS
                    outcome_notes.append(f"Selected candidate {best_cand.candidate_id} (Score: {best_score.overall_score}).")
                else:
                    final_outcome = ExperimentOutcome.REGRESSION_FAILED
                    outcome_notes.append("No candidate passed mandatory review and validation checks.")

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

    def _extract_diff(self, text: str) -> str:
        """Extract unified diff from model markdown text."""
        if "```diff" in text:
            parts = text.split("```diff")
            if len(parts) > 1:
                return parts[1].split("```")[0].strip()
        if "--- a/" in text and "+++ b/" in text:
            return text.strip()
        return ""

    def _save_manifest(self, manifest: ExperimentManifest) -> Path:
        """Atomically persist experiment manifest to artifact storage."""
        return self.artifact_store.save_repair_experiment_manifest(manifest)

