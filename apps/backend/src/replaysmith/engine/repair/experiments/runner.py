"""Orchestrator for controlled Automated Program Repair experiments (E1-E4)."""

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diff_validator import DiffValidator
from replaysmith.engine.repair.edits import (
    AnchoredFileSnapshot,
    PatchMaterializer,
    StructuredRepairResponse,
    StructuredResponseParser,
)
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
        prompt_version: str = "v1.5.0-prompt15",
        max_distinct_candidates: int = 3,
        max_correction_attempts: int = 2,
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

        # 2. Check Docker sandbox readiness and security audit
        sandbox = DockerExecutionSandbox()
        docker_audit: Dict[str, Any] = {}
        if experiment_type == ExperimentType.E4_FULL_METHODOLOGY:
            docker_audit = await sandbox.verify_security_audit()
            sandbox_ok = (
                docker_audit.get("docker_available")
                and docker_audit.get("base_image_present")
                and docker_audit.get("runner_image_present")
                and bool(docker_audit.get("network_audit", {}).get("internal"))
            )
        else:
            sandbox_ok = DockerExecutionSandbox.is_docker_available()

        if not sandbox_ok:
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
                docker_configuration=docker_audit,
                duration_seconds=duration,
                final_outcome=ExperimentOutcome.SANDBOX_UNAVAILABLE,
                notes=["Experiment SANDBOX_UNAVAILABLE: Docker daemon, sandbox images, or --internal network isolation unavailable."],
            )
            self._save_manifest(manifest)
            return manifest

        # Record pre-run canonical file hashes so immutability can be proved after execution
        canonical_paths: List[Path] = []
        synth_p = Path(context.synthesized_test_path) if getattr(context, "synthesized_test_path", "") else None
        if synth_p and synth_p.exists():
            canonical_paths.append(synth_p.resolve())
        target_loc = "demo_shop/services/checkout_service.py:134"
        if context.suspicious_locations:
            top_loc = context.suspicious_locations[0]
            target_loc = f"{top_loc.get('file_path')}:{top_loc.get('line_number', 134)}"
        target_rel_file = target_loc.split(":")[0].replace("\\", "/").lstrip("/")
        if self.base_source_dir.exists():
            for p in self.base_source_dir.rglob("*.py"):
                if p.as_posix().endswith(target_rel_file):
                    canonical_paths.append(p.resolve())
                    break
        pre_canonical_hashes = {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in canonical_paths
        }

        # 3. Setup isolated workspace
        workspace = IsolatedWorkspace(
            base_source_dir=self.base_source_dir,
            base_revision=request.base_source_revision,
        )
        ws_path = workspace.setup()

        # 4. Initialize components
        indexer = RepositoryIndexer(ws_path)
        retriever = ContextRetriever(indexer, token_budget=token_budget)
        validator = PatchValidator(base_source_dir=self.base_source_dir)

        all_candidate_hashes: List[str] = []
        materialized_diff_hashes: List[str] = []
        structured_edit_responses: List[Dict[str, Any]] = []
        source_anchors: List[Dict[str, Any]] = []
        docker_inspection_evidence: List[Dict[str, Any]] = []
        failure_diagnostics: List[str] = []
        model_hypothesis_dict: Dict[str, Any] = {}
        model_repair_plan_dict: Dict[str, Any] = {}
        context_tokens_used = 0
        distinct_candidates_count = 0
        iterations_attempted = 0
        review_category_str: Optional[str] = None
        reviewer_identity_str: Optional[str] = None
        prompt_tokens_accum = 0
        completion_tokens_accum = 0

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
                    f"Invariants: {getattr(context, 'test_assertions', []) or getattr(context, 'synthesized_invariants', [])}\n"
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
            # E4: Full ReplaySmith repair methodology (Structured Source-Edit Protocol)
            # -------------------------------------------------------------
            elif experiment_type == ExperimentType.E4_FULL_METHODOLOGY:
                # 1. Retrieve budgeted, deduplicated repository context and baseline snapshots
                retrieved = retriever.retrieve_context(
                    target_loc,
                    context=context,
                    source_revision=request.base_source_revision,
                )
                context_tokens_used = retrieved.total_estimated_tokens
                source_anchors = list(retrieved.anchored_contexts)
                baseline_snapshots_objs: Dict[str, AnchoredFileSnapshot] = {
                    k: AnchoredFileSnapshot.model_validate(v)
                    for k, v in (retrieved.baseline_snapshots or {}).items()
                }

                context_sections: List[str] = []
                for item in retrieved.items:
                    line_info = f":{item.start_line}-{item.end_line}" if item.start_line and item.end_line else ""
                    context_sections.append(
                        f"### {item.item_type.value} | file={item.file_path}{line_info} | reason={item.inclusion_reason}\n"
                        f"{item.content}"
                    )
                context_blocks = "\n\n".join(context_sections)

                anchor_blocks: List[str] = []
                for anc in source_anchors:
                    anchor_blocks.append(
                        f"TARGET ANCHOR CONTEXT:\n"
                        f"- file_path: {anc.get('file_path')}\n"
                        f"- target_symbol: {anc.get('symbol_name')}\n"
                        f"- lines: {anc.get('start_line')}-{anc.get('end_line')}\n"
                        f"- source_revision: {anc.get('source_revision')}\n"
                        f"- file_sha256: {anc.get('file_sha256')}\n"
                        f"- snippet_sha256: {anc.get('snippet_sha256')}\n"
                        f"- numbered_reference:\n{anc.get('numbered_source_lines')}\n"
                        f"- exact_verbatim_source (copy verbatim from this unnumbered block for expected_source_snippet / anchor_source_snippet):\n"
                        f"```python\n{anc.get('exact_source_snippet')}\n```"
                    )
                anchored_text = "\n\n".join(anchor_blocks)

                system_prompt = (
                    "You are a principal software repair engineer. Analyze the failure evidence and anchored source context. "
                    "Do NOT generate unified diff headers (`---`, `+++`, `@@`). "
                    "Instead output ONLY a single valid JSON object adhering strictly to the schema:\n"
                    "{\n"
                    '  "hypothesis": {"summary": "...", "observed_facts": ["..."], "inferences": ["..."], "confidence": 0.9},\n'
                    '  "repair_plan": {"target_symbols": ["..."], "intended_behavior": "...", "regression_risks": ["..."]},\n'
                    '  "edits": [\n'
                    '    {\n'
                    '      "operation": "replace_exact",\n'
                    '      "file_path": "<exact relative file_path>",\n'
                    '      "target_symbol": "<exact enclosing symbol>",\n'
                    '      "expected_source_snippet": "<verbatim unnumbered code lines to replace>",\n'
                    '      "replacement_source": "<replacement code preserving exact indentation>",\n'
                    '      "reason": "...",\n'
                    '      "evidence_references": ["..."]\n'
                    '    }\n'
                    '  ]\n'
                    "}\n"
                    "Supported edit operations: `replace_exact`, `insert_after_exact` (uses anchor_source_snippet & inserted_source), `delete_exact` (uses expected_source_snippet).\n"
                    "Copy `expected_source_snippet` verbatim with identical indentation. Never modify test or config files."
                )

                base_user_prompt = (
                    f"REPOSITORY CONTEXT & UPSTREAM EVIDENCE (token_usage={context_tokens_used}/{token_budget}):\n"
                    f"{context_blocks}\n\n"
                    f"{anchored_text}\n\n"
                    "Diagnose the root cause, plan a minimal repair preserving all invariants, and propose exact structured edit operations in valid JSON."
                )

                reviewer = PatchReviewer(
                    llm_client=client,
                    provider_name=provider_name,
                    model_name=model_id,
                    generator_provider=provider_name,
                    generator_model=model_id,
                )

                seen_edit_hashes: Set[str] = set()
                seen_diff_hashes: Set[str] = set()
                corrections_for_current = 0
                consecutive_invalid = 0
                max_turns = max(1, min(max_iterations, max_distinct_candidates + max_correction_attempts))
                feedback_msg: Optional[str] = None
                last_response_json_str: Optional[str] = None

                for turn in range(1, max_turns + 1):
                    if distinct_candidates_count >= max_distinct_candidates:
                        outcome_notes.append(f"Reached distinct candidate cap ({max_distinct_candidates}). Stopping.")
                        break

                    iterations_attempted = turn
                    curr_messages: List[LLMMessage] = [
                        LLMMessage(role=LLMRole.SYSTEM, content=system_prompt),
                        LLMMessage(role=LLMRole.USER, content=base_user_prompt),
                    ]
                    if feedback_msg and last_response_json_str:
                        curr_messages.append(LLMMessage(role=LLMRole.ASSISTANT, content=last_response_json_str))
                        curr_messages.append(LLMMessage(role=LLMRole.USER, content=feedback_msg))
                    elif feedback_msg:
                        curr_messages.append(LLMMessage(role=LLMRole.USER, content=feedback_msg))

                    try:
                        resp = await client.generate_structured(
                            messages=curr_messages,
                            schema=StructuredRepairResponse,
                            temperature=0.2,
                            max_tokens=2048,
                        )
                    except Exception as gen_err:
                        diag = f"Turn {turn}: Provider generation failed: {gen_err}"
                        logger.warning(diag)
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag[:160])
                        structured_edit_responses.append({"turn": turn, "status": "GENERATION_ERROR", "error": str(gen_err)})
                        consecutive_invalid += 1
                        corrections_for_current += 1
                        if corrections_for_current >= max_correction_attempts:
                            outcome_notes.append("Stopping early after repeated provider generation failures.")
                            break
                        feedback_msg = f"Previous call errored ({gen_err}). Return concise valid JSON matching the exact schema."
                        continue

                    prompt_tokens_accum += resp.usage.prompt_tokens
                    completion_tokens_accum += resp.usage.completion_tokens
                    last_response_json_str = (resp.content or "")[:3000]

                    parse_res = StructuredResponseParser.parse(
                        raw_content=resp.content,
                        structured_data=resp.structured_data,
                    )
                    if not parse_res.success or not parse_res.parsed:
                        diag = f"Turn {turn}: {parse_res.error_code} - {parse_res.error_message}"
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag[:160])
                        structured_edit_responses.append({
                            "turn": turn,
                            "status": parse_res.error_code or "PARSE_FAILED",
                            "error": parse_res.error_message,
                            "raw_excerpt": (resp.content or "")[:500],
                        })
                        consecutive_invalid += 1
                        corrections_for_current += 1
                        if corrections_for_current >= max_correction_attempts:
                            outcome_notes.append(
                                f"Stopping early: failed structured JSON validation across {corrections_for_current} attempt(s)."
                            )
                            break
                        feedback_msg = (
                            f"STRUCTURED SCHEMA REJECTED ({parse_res.error_code}): {parse_res.error_message}\n"
                            "Return ONLY valid JSON with keys `hypothesis`, `repair_plan`, and non-empty `edits` using `replace_exact`, `insert_after_exact`, or `delete_exact`."
                        )
                        continue

                    structured_obj = parse_res.parsed
                    model_hypothesis_dict = structured_obj.hypothesis.model_dump(mode="json")
                    model_repair_plan_dict = structured_obj.repair_plan.model_dump(mode="json")

                    edit_payload_str = json.dumps([e.model_dump(mode="json") for e in structured_obj.edits], sort_keys=True)
                    edit_hash = hashlib.sha256(edit_payload_str.encode("utf-8")).hexdigest()

                    if edit_hash in seen_edit_hashes:
                        diag = f"Turn {turn}: DUPLICATE_EDIT - Model repeated structured edit hash {edit_hash[:12]}."
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag)
                        structured_edit_responses.append({
                            "turn": turn,
                            "status": "DUPLICATE_EDIT",
                            "structured_edits_sha256": edit_hash,
                        })
                        outcome_notes.append("Stopping early because model proposed a repeated structured edit.")
                        break

                    seen_edit_hashes.add(edit_hash)

                    # Deterministic source-anchor validation + difflib materialization + round-trip check
                    mat_res = PatchMaterializer.materialize(
                        edits=structured_obj.edits,
                        workspace_root=ws_path,
                        baseline_snapshots=baseline_snapshots_objs,
                        synthesized_test_path=context.synthesized_test_path,
                    )

                    if not mat_res.success:
                        diag = f"Turn {turn}: ANCHOR_OR_MATERIALIZATION_FAILED ({mat_res.error_code}): {mat_res.error_message}"
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag[:160])
                        structured_edit_responses.append({
                            "turn": turn,
                            "status": mat_res.error_code or "MATERIALIZATION_FAILED",
                            "error": mat_res.error_message,
                            "structured_edits": [e.model_dump(mode="json") for e in structured_obj.edits],
                            "structured_edits_sha256": edit_hash,
                        })
                        consecutive_invalid += 1
                        corrections_for_current += 1
                        if corrections_for_current >= max_correction_attempts:
                            outcome_notes.append(
                                f"Stopping early: {corrections_for_current} correction attempt(s) failed anchor validation."
                            )
                            break
                        feedback_msg = (
                            f"SOURCE ANCHOR / MATERIALIZATION REJECTED ({mat_res.error_code}): {mat_res.error_message}\n"
                            "Fix your edit by copying `expected_source_snippet` VERBATIM from the exact unnumbered snippet provided earlier (preserving exact spaces and indentation)."
                        )
                        continue

                    if mat_res.diff_sha256 in seen_diff_hashes:
                        diag = f"Turn {turn}: DUPLICATE_PATCH - Materialized diff hash {mat_res.diff_sha256[:12]} already tested."
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag)
                        structured_edit_responses.append({
                            "turn": turn,
                            "status": "DUPLICATE_MATERIALIZED_DIFF",
                            "diff_sha256": mat_res.diff_sha256,
                            "structured_edits_sha256": edit_hash,
                        })
                        outcome_notes.append("Stopping early because materialized unified diff repeated a tested candidate.")
                        break

                    # Valid distinct candidate materialized!
                    consecutive_invalid = 0
                    corrections_for_current = 0
                    seen_diff_hashes.add(mat_res.diff_sha256)
                    distinct_candidates_count += 1
                    all_candidate_hashes.append(mat_res.diff_sha256)
                    materialized_diff_hashes.append(mat_res.diff_sha256)

                    candidate = PatchCandidate(
                        candidate_id=f"cand_e4_{turn}_{exp_id}",
                        repair_id=request.repair_id,
                        candidate_description=structured_obj.repair_plan.intended_behavior or "Structured E4 repair candidate",
                        hypothesis=structured_obj.hypothesis.summary,
                        unified_diff=mat_res.unified_diff,
                        files_changed=mat_res.files_changed,
                        lines_added=mat_res.lines_added,
                        lines_removed=mat_res.lines_removed,
                        structured_edits=[e.model_dump(mode="json") for e in structured_obj.edits],
                        structured_edits_sha256=mat_res.structured_edits_sha256,
                        edit_audit_records=[r.model_dump(mode="json") for r in mat_res.audit_records],
                        generation_provider=provider_name,
                        source_revision=request.base_source_revision,
                    )

                    hypothesis_obj = RepairHypothesis(
                        hypothesis_id=f"hyp_{turn}_{exp_id}",
                        root_cause_description=structured_obj.hypothesis.summary,
                        suspected_source_locations=[{"file_path": target_loc, "ochiai": 1.0}],
                        expected_business_behavior=structured_obj.repair_plan.intended_behavior or "Preserve invariants",
                        actual_observed_behavior="; ".join(structured_obj.hypothesis.observed_facts[:3]) or context.failure_fingerprint,
                        confidence_level=structured_obj.hypothesis.confidence,
                        confidence_rationale=f"Confidence {structured_obj.hypothesis.confidence}",
                        proposed_correction=structured_obj.edits[0].reason,
                    )

                    # Deterministic validation + explicitly labeled SAME_MODEL_REVIEW (no hallucinated independence)
                    review_res = await reviewer.review_patch(
                        candidate=candidate,
                        hypothesis=hypothesis_obj,
                        original_code_context=context_blocks[:2000],
                        expected_invariants=str(getattr(context, "test_assertions", [])),
                        synthesized_test_path=context.synthesized_test_path,
                        anchor_validated=True,
                    )
                    review_category_str = review_res.review_category.value
                    if review_res.review_category.value == "SAME_MODEL_REVIEW":
                        reviewer_identity_str = f"SAME_MODEL_REVIEW:{provider_name}:{model_id}"
                    elif review_res.review_category.value == "INDEPENDENT_MODEL_REVIEW":
                        reviewer_identity_str = f"INDEPENDENT:{review_res.reviewer_provider}:{review_res.reviewer_model}"
                    else:
                        reviewer_identity_str = "DETERMINISTIC_VALIDATION"

                    if review_res.decision == "REJECT" or review_res.bypasses_tests or review_res.security_issues_detected:
                        diag = f"Turn {turn}: Rejected by deterministic/security review: {review_res.explanation}"
                        failure_diagnostics.append(diag)
                        outcome_notes.append(diag[:160])
                        structured_edit_responses.append({
                            "turn": turn,
                            "status": "SECURITY_OR_REVIEW_REJECTED",
                            "diff_sha256": mat_res.diff_sha256,
                            "structured_edits_sha256": edit_hash,
                            "audit_records": [r.model_dump(mode="json") for r in mat_res.audit_records],
                            "round_trip_verified": mat_res.round_trip_verified,
                            "error": review_res.explanation,
                        })
                        corrections_for_current += 1
                        feedback_msg = f"SECURITY/TAMPER REJECTED: {review_res.explanation}\nPropose a clean non-tampering fix."
                        if corrections_for_current >= max_correction_attempts:
                            break
                        continue

                    # Restricted Docker Sandbox Validation (Stages 1-4, ZERO host fallback)
                    val_res = await validator.validate_candidate(
                        candidate=candidate,
                        context=context,
                        config=RepairConfiguration(use_docker_sandbox=True, run_existing_tests=True),
                    )
                    final_val_result = val_res

                    # Record Docker inspection audits
                    reg_res = getattr(val_res, "regression_test_result", {}) or {}
                    exist_res = getattr(val_res, "existing_test_suite_result", {}) or {}
                    if reg_res.get("server_security_audit") or reg_res.get("runner_security_audit") or exist_res.get("security_audit"):
                        docker_inspection_evidence.append({
                            "turn": turn,
                            "candidate_id": candidate.candidate_id,
                            "regression_server_audit": reg_res.get("server_security_audit"),
                            "regression_runner_audit": reg_res.get("runner_security_audit"),
                            "existing_suite_audit": exist_res.get("security_audit"),
                        })

                    cand_score = CandidateSelector.score_candidate(candidate, val_res, review_res)

                    structured_edit_responses.append({
                        "turn": turn,
                        "candidate_id": candidate.candidate_id,
                        "status": val_res.validation_status.value,
                        "eligible": cand_score.is_eligible,
                        "score": cand_score.overall_score,
                        "review_category": review_category_str,
                        "review_decision": review_res.decision.value,
                        "diff_sha256": mat_res.diff_sha256,
                        "structured_edits_sha256": edit_hash,
                        "round_trip_verified": mat_res.round_trip_verified,
                        "syntax_verified": mat_res.syntax_verified,
                        "structured_edits": [e.model_dump(mode="json") for e in structured_obj.edits],
                        "audit_records": [r.model_dump(mode="json") for r in mat_res.audit_records],
                        "regression_passed": bool(reg_res.get("passed")),
                        "existing_suite_passed": bool(exist_res.get("passed")),
                        "existing_passed_count": exist_res.get("passed_count"),
                        "existing_failed_count": exist_res.get("failed_count"),
                        "existing_failed_tests": exist_res.get("failed_tests", []),
                    })

                    if val_res.validation_status == CandidateValidationStatus.VALIDATED and cand_score.is_eligible:
                        accepted_candidate = candidate
                        final_outcome = ExperimentOutcome.LIVE_REPAIR_SUCCESS
                        outcome_notes.append(
                            f"Turn {turn}: Candidate {candidate.candidate_id} PASSED all Docker validation gates and hard selection criteria!"
                        )
                        break

                    # Extract concrete validation failure diagnostics for next correction attempt
                    patch_app = getattr(val_res, "patch_application_result", {}) or {}
                    syn_res = getattr(val_res, "syntax_validation_result", {}) or {}
                    if not patch_app.get("passed"):
                        diag = f"Stage 1 Patch Apply failed: {patch_app.get('error', 'Diff apply failed')}"
                    elif not syn_res.get("passed"):
                        diag = f"Stage 2 Syntax/Static Check failed: {syn_res.get('errors', 'Syntax error')}"
                    elif not reg_res.get("passed"):
                        err_out = reg_res.get("error") or reg_res.get("stderr") or reg_res.get("stdout") or ""
                        diag = f"Stage 3 Regression Test FAILED in Docker sandbox:\n{err_out[-1200:]}"
                    elif not exist_res.get("passed"):
                        failed_list = exist_res.get("failed_tests", [])
                        suite_out = exist_res.get("stdout_summary", "") or exist_res.get("error", "")
                        diag = (
                            f"Stage 4 Existing Test Suite FAILED in air-gapped Docker "
                            f"({exist_res.get('passed_count', 0)}/{exist_res.get('total_count', 0)} passed, failed={failed_list}):\n"
                            f"{suite_out[-1000:]}"
                        )
                    else:
                        diag = f"Validation ended with status {val_res.validation_status.value}"

                    failure_diagnostics.append(f"Turn {turn}: {diag}")
                    outcome_notes.append(f"Turn {turn}: {diag[:180]}")

                    if distinct_candidates_count >= max_distinct_candidates:
                        outcome_notes.append(f"Reached distinct candidate cap ({max_distinct_candidates}).")
                        break

                    corrections_for_current += 1
                    if corrections_for_current >= max_correction_attempts:
                        outcome_notes.append("Stopping after exhausting correction budget on rejected candidate.")
                        break

                    feedback_msg = (
                        f"DOCKER VALIDATION FAILED FOR CANDIDATE {candidate.candidate_id}:\n{diag}\n\n"
                        "Diagnose the test failure and return revised valid JSON (`hypothesis`, `repair_plan`, `edits`) resolving the issue."
                    )

                if not accepted_candidate:
                    final_outcome = ExperimentOutcome.LIVE_REPAIR_FAILED
                    outcome_notes.append(
                        f"E4 concluded without a fully validated patch ({distinct_candidates_count} distinct candidate(s) evaluated across {iterations_attempted} turn(s))."
                    )

        finally:
            workspace.cleanup()

        # Verify post-run canonical artifact integrity
        canonical_integrity_verified = True
        for p_str, pre_sha in pre_canonical_hashes.items():
            p_obj = Path(p_str)
            if not p_obj.exists() or hashlib.sha256(p_obj.read_bytes()).hexdigest() != pre_sha:
                canonical_integrity_verified = False
                outcome_notes.append(f"CRITICAL: Canonical artifact hash changed for {p_str}!")

        duration = round(time.perf_counter() - start_time, 3)

        metrics = RepairMetricsCalculator.calculate_metrics(
            candidate=accepted_candidate,
            validation_result=final_val_result,
            all_candidate_hashes=all_candidate_hashes,
            iterations_count=max(1, iterations_attempted or len(all_candidate_hashes)),
            duration_seconds=duration,
            prompt_tokens=prompt_tokens_accum,
            completion_tokens=completion_tokens_accum,
            model_name=model_id,
        )

        final_reg_res = getattr(final_val_result, "regression_test_result", {}) or {}
        final_exist_res = getattr(final_val_result, "existing_test_suite_result", {}) or {}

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
            iteration_budget=max_distinct_candidates,
            token_budget=token_budget,
            context_tokens_used=context_tokens_used,
            distinct_candidates_count=distinct_candidates_count,
            iterations_attempted=iterations_attempted,
            candidate_patch_hashes=all_candidate_hashes,
            materialized_diff_hashes=materialized_diff_hashes,
            structured_edit_responses=structured_edit_responses,
            source_anchors=source_anchors,
            model_hypothesis=model_hypothesis_dict,
            model_repair_plan=model_repair_plan_dict,
            reviewer_identity=reviewer_identity_str or f"DETERMINISTIC_VALIDATION:{provider_name}:{model_id}",
            review_category=review_category_str,
            docker_configuration=docker_audit,
            docker_inspection_evidence=docker_inspection_evidence,
            canonical_integrity_verified=canonical_integrity_verified,
            validation_results={
                "regression_passed": bool(final_reg_res.get("passed")),
                "regression_exit_code": final_reg_res.get("exit_code"),
                "regression_stdout": (final_reg_res.get("stdout") or "")[-1000:],
                "existing_suite_passed": bool(final_exist_res.get("passed")),
                "existing_passed_count": final_exist_res.get("passed_count"),
                "existing_failed_count": final_exist_res.get("failed_count"),
                "existing_failed_tests": final_exist_res.get("failed_tests", []),
                "existing_stdout_summary": (final_exist_res.get("stdout_summary") or "")[-1000:],
                "financial_invariants_passed": bool(
                    final_val_result
                    and (
                        final_val_result.validation_status == CandidateValidationStatus.VALIDATED
                        or final_reg_res.get("passed")
                    )
                ),
            },
            docker_image_digest="replaysmith/demo-shop:latest",
            duration_seconds=duration,
            tokens_consumed=prompt_tokens_accum + completion_tokens_accum,
            api_cost_estimated=metrics.get("api_cost_estimated_usd", 0.0),
            final_outcome=final_outcome,
            metrics=metrics,
            notes=outcome_notes,
            failure_diagnostics=failure_diagnostics,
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

