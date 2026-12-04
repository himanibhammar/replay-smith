"""Controlled CODE_UNDERSTANDING_DIAGNOSTIC runner and metrics aggregator."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import statistics
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import uuid

from replaysmith.core.logging import mask_sensitive_data
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic.context_builder import DiagnosticContextBuilder
from replaysmith.engine.repair.diagnostic.evaluator import (
    DiagnosticGroundTruthEvaluator,
    RUBRIC_VERSION,
    RUBRIC_VERSION_V19,
)
from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticDecision,
    DiagnosticExperimentManifest,
    DiagnosticRunOutcome,
    DiagnosticSuiteSummary,
    EvidenceCondition,
    EvidencePackage,
)
from replaysmith.engine.repair.diagnostic.parser import DiagnosticResponseParser
from replaysmith.engine.repair.provider.client import LLMClient, ProviderError, ProviderTimeoutError
from replaysmith.engine.repair.provider.models import (
    HealthStatus,
    LLMMessage,
    LLMRole,
    ProviderConfig,
)
from replaysmith.engine.repair.provider.ollama_client import OllamaClient

DEFAULT_CANONICAL_FILES: Tuple[str, ...] = (
    "demo-shop/src/demo_shop/services/checkout_service.py",
    "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
)

EXPECTED_BENCHMARK_HASHES: Dict[str, str] = {
    "demo-shop/src/demo_shop/services/checkout_service.py": (
        "8c32eda938ae1f2c1588d351a2b4e2042267c6f93ee09e06726031e7b04c76ee"
    ),
    "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py": (
        "f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67"
    ),
}


def compute_canonical_hashes(repo_root: Path, rel_paths: Sequence[str] = DEFAULT_CANONICAL_FILES) -> Dict[str, str]:
    """Compute exact SHA-256 byte digests for protected benchmark files."""
    out: Dict[str, str] = {}
    root = Path(repo_root).resolve()
    for rel in rel_paths:
        target = root / rel
        if not target.exists():
            raise FileNotFoundError(f"Canonical artifact missing: {target}")
        out[rel] = hashlib.sha256(target.read_bytes()).hexdigest()
    return out


def _build_default_ollama_client(model_identifier: str, params: Dict[str, Any]) -> LLMClient:
    return OllamaClient(
        ProviderConfig(
            provider_name="ollama",
            base_url=str(params.get("base_url", "http://localhost:11434")),
            model_name=model_identifier,
            temperature=float(params.get("temperature", 0.2)),
            context_length=int(params.get("context_length", 16384)),
            max_output_tokens=int(params.get("max_output_tokens", 2048)),
            timeout_seconds=float(params.get("timeout_seconds", 600.0)),
            seed=(int(params["seed"]) if params.get("seed") is not None else None),
        )
    )


def compute_group_metrics(runs: Sequence[DiagnosticExperimentManifest]) -> Dict[str, Any]:
    """Compute exploratory diagnostic research metrics across a group of runs."""
    total = len(runs)
    infra_runs = [r for r in runs if r.outcome == DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE]
    non_infra = [r for r in runs if r.outcome != DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE]
    valid_runs = [r for r in non_infra if r.outcome == DiagnosticRunOutcome.DIAGNOSIS_VALID and r.ground_truth_evaluation is not None]
    invalid_runs = [r for r in non_infra if r.outcome == DiagnosticRunOutcome.INVALID_OUTPUT]

    n_valid = len(valid_runs)
    n_non_infra = len(non_infra)

    def _mean(vals: Sequence[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    evals = [r.ground_truth_evaluation for r in valid_runs if r.ground_truth_evaluation is not None]
    uncertain_count = sum(
        1 for r in valid_runs
        if r.parsed_diagnosis is not None and r.parsed_diagnosis.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN
    )
    repeated_count = sum(1 for r in valid_runs if r.repeated_output_of_run_id is not None)
    exact_count = sum(1 for e in evals if e.exact_root_cause_localized)
    method_count = sum(1 for e in evals if e.method_level_localized)
    chain_exact_count = sum(1 for e in evals if e.complete_causal_chain_correct)
    contra_nonempty_count = sum(1 for e in evals if e.reference_audit.contradicting_evidence_count > 0)
    contra_meaningful_count = sum(1 for e in evals if e.contradiction_handling_meaningful)
    correct_unc_count = sum(
        1 for e in evals if e.calibration.subchecks.get("uncertainty_when_evidence_insufficient")
    )
    non_infra_lats = [r.latency_seconds for r in non_infra]
    med_latency = round(float(statistics.median(non_infra_lats)), 3) if non_infra_lats else 0.0

    return {
        "total_runs": total,
        "non_infrastructure_runs": n_non_infra,
        "valid_output_runs": n_valid,
        "valid_output_count": n_valid,
        "invalid_output_runs": len(invalid_runs),
        "invalid_output_count": len(invalid_runs),
        "infrastructure_failure_runs": len(infra_runs),
        "output_validity_rate": round(n_valid / n_non_infra, 4) if n_non_infra else 0.0,
        "valid_output_ratio": f"{n_valid}/{n_non_infra}",
        "exact_root_cause_count": exact_count,
        "exact_root_cause_localization_accuracy": _mean([1.0 if e.exact_root_cause_localized else 0.0 for e in evals]),
        "exact_root_cause_ratio_valid": f"{exact_count}/{n_valid}",
        "exact_root_cause_over_attempted_accuracy": round(exact_count / n_non_infra, 4) if n_non_infra else 0.0,
        "exact_root_cause_ratio_attempted": f"{exact_count}/{n_non_infra}",
        "method_level_count": method_count,
        "method_level_localization_accuracy": _mean([1.0 if e.method_level_localized else 0.0 for e in evals]),
        "method_level_over_attempted_accuracy": round(method_count / n_non_infra, 4) if n_non_infra else 0.0,
        "mean_localization_score": _mean([e.root_cause_localization.score for e in evals]),
        "causal_explanation_accuracy": _mean([e.causal_explanation.score for e in evals]),
        "causal_explanation_exact_rate": _mean([1.0 if e.causal_explanation_correct else 0.0 for e in evals]),
        "complete_causal_chain_count": chain_exact_count,
        "complete_causal_chain_accuracy": _mean([e.complete_causal_chain_score for e in evals]),
        "complete_causal_chain_exact_rate": round(chain_exact_count / n_valid, 4) if n_valid else 0.0,
        "complete_causal_chain_over_attempted_rate": round(chain_exact_count / n_non_infra, 4) if n_non_infra else 0.0,
        "complete_causal_chain_ratio_valid": f"{chain_exact_count}/{n_valid}",
        "complete_causal_chain_ratio_attempted": f"{chain_exact_count}/{n_non_infra}",
        "business_contract_understanding_accuracy": _mean([e.business_contract_understanding.score for e in evals]),
        "business_contract_understood_rate": _mean([1.0 if e.business_contract_understood else 0.0 for e in evals]),
        "evidence_grounding_score": _mean([e.evidence_grounding.score for e in evals]),
        "unsupported_claim_rate": _mean([e.unsupported_claim_rate for e in evals]),
        "contradiction_detection_coverage": _mean([e.contradiction_detection_score for e in evals]),
        "non_empty_contradiction_count": contra_nonempty_count,
        "non_empty_contradiction_rate": round(contra_nonempty_count / n_valid, 4) if n_valid else 0.0,
        "meaningful_rejection_count": contra_meaningful_count,
        "meaningful_rejection_rate": round(contra_meaningful_count / n_valid, 4) if n_valid else 0.0,
        "correct_uncertainty_count": correct_unc_count,
        "correct_uncertainty_rate": round(correct_unc_count / n_valid, 4) if n_valid else 0.0,
        "correct_uncertainty_ratio_valid": f"{correct_unc_count}/{n_valid}",
        "confidence_calibration_score": _mean([e.calibration.score for e in evals]),
        "calibrated_run_rate": _mean([1.0 if e.is_calibrated else 0.0 for e in evals]),
        "mean_confidence_calibration_error": _mean([e.confidence_calibration_error for e in evals]),
        "diagnosis_uncertainty_rate": round(uncertain_count / n_valid, 4) if n_valid else 0.0,
        "repeated_output_rate": round(repeated_count / n_valid, 4) if n_valid else 0.0,
        "parroting_failure_only_rate": _mean([1.0 if e.parroting_failure_only else 0.0 for e in evals]),
        "mean_overall_score": _mean([e.overall_score for e in evals]),
        "average_latency_seconds": round(_mean(non_infra_lats), 3),
        "median_latency_seconds": med_latency,
        "total_prompt_tokens": sum(r.prompt_tokens for r in non_infra),
        "total_completion_tokens": sum(r.completion_tokens for r in non_infra),
        "total_tokens": sum(r.total_tokens for r in non_infra),
        "average_prompt_tokens": round(_mean([float(r.prompt_tokens) for r in non_infra]), 1),
        "average_completion_tokens": round(_mean([float(r.completion_tokens) for r in non_infra]), 1),
        "average_total_tokens": round(_mean([float(r.total_tokens) for r in non_infra]), 1),
    }


class DiagnosticRunner:
    """Orchestrates controlled read-only code-understanding experiments across models and conditions."""

    def __init__(
        self,
        artifact_store: WorkflowArtifactStore,
        repo_root: Path,
        expected_canonical_hashes: Optional[Dict[str, str]] = None,
        client_factory: Optional[Callable[[str, Dict[str, Any]], LLMClient]] = None,
    ) -> None:
        self.artifact_store = artifact_store
        self.repo_root = Path(repo_root).resolve()
        self.expected_hashes = (
            dict(expected_canonical_hashes)
            if expected_canonical_hashes is not None
            else dict(EXPECTED_BENCHMARK_HASHES)
        )
        self.client_factory = client_factory or _build_default_ollama_client

    def verify_canonical_integrity(self) -> Tuple[bool, Dict[str, str], Optional[str]]:
        """Check canonical repository files match expected immutable SHA-256 digests."""
        try:
            current = compute_canonical_hashes(self.repo_root, tuple(self.expected_hashes.keys()))
        except FileNotFoundError as exc:
            return False, {}, str(exc)
        for path_key, expected_sha in self.expected_hashes.items():
            if expected_sha and current.get(path_key) != expected_sha:
                return (
                    False,
                    current,
                    f"Canonical hash mismatch for {path_key}: expected {expected_sha}, got {current.get(path_key)}",
                )
        return True, current, None

    @staticmethod
    def build_randomized_schedule(
        models: Sequence[str],
        conditions: Sequence[EvidenceCondition],
        attempts_per_cell: int = 3,
        random_seed: int = 20261110,
    ) -> List[Dict[str, Any]]:
        """Create a balanced, deterministically shuffled execution schedule across models and conditions."""
        cells: List[Tuple[str, EvidenceCondition]] = []
        for model in models:
            for cond in conditions:
                for _ in range(attempts_per_cell):
                    cells.append((model, cond))

        rng = random.Random(random_seed)
        rng.shuffle(cells)

        attempt_counters: Dict[Tuple[str, EvidenceCondition], int] = {}
        schedule: List[Dict[str, Any]] = []
        for order_idx, (model, cond) in enumerate(cells, start=1):
            key = (model, cond)
            attempt_counters[key] = attempt_counters.get(key, 0) + 1
            schedule.append({
                "execution_order": order_idx,
                "model_identifier": model,
                "condition": cond.value,
                "attempt_number": attempt_counters[key],
            })
        return schedule

    async def run_single_diagnostic(
        self,
        *,
        suite_id: str,
        execution_order: int,
        attempt_number: int,
        random_seed: int,
        model_identifier: str,
        evidence_package: EvidencePackage,
        generation_params: Dict[str, Any],
        prior_outputs_in_cell: Optional[List[Tuple[str, str, Optional[str]]]] = None,
        client: Optional[LLMClient] = None,
        source_revision: str = "main",
        rubric_version: str = RUBRIC_VERSION,
    ) -> DiagnosticExperimentManifest:
        """Execute a single stateless read-only diagnostic attempt."""
        exp_id = (
            f"diag_{evidence_package.condition.value.lower()}_"
            f"{execution_order:02d}_{uuid.uuid4().hex[:8]}"
        )

        ok_pre, pre_hashes, err_pre = self.verify_canonical_integrity()
        if not ok_pre:
            manifest = DiagnosticExperimentManifest(
                experiment_id=exp_id,
                suite_id=suite_id,
                condition=evidence_package.condition,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                provider_name="ollama",
                model_identifier=model_identifier,
                generation_params=dict(generation_params),
                source_revision=source_revision,
                prompt_sha256=evidence_package.user_prompt_sha256,
                context_sha256=evidence_package.context_sha256,
                combined_prompt_sha256=evidence_package.combined_prompt_sha256,
                estimated_context_tokens=evidence_package.estimated_tokens,
                system_prompt_text=evidence_package.system_prompt,
                user_prompt_text=evidence_package.user_prompt,
                outcome=DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED,
                canonical_hashes_before=pre_hashes,
                canonical_hashes_after=pre_hashes,
                canonical_integrity_verified=False,
                error_message=err_pre,
            )
            self.artifact_store.save_diagnostic_experiment_manifest(manifest)
            return manifest

        llm = client or self.client_factory(model_identifier, generation_params)
        health = await llm.health_check()
        model_version_digest = (health.details or {}).get("digest")

        if health.status != HealthStatus.READY:
            manifest = DiagnosticExperimentManifest(
                experiment_id=exp_id,
                suite_id=suite_id,
                condition=evidence_package.condition,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                provider_name="ollama",
                model_identifier=model_identifier,
                model_version=model_version_digest,
                generation_params=dict(generation_params),
                source_revision=source_revision,
                prompt_sha256=evidence_package.user_prompt_sha256,
                context_sha256=evidence_package.context_sha256,
                combined_prompt_sha256=evidence_package.combined_prompt_sha256,
                estimated_context_tokens=evidence_package.estimated_tokens,
                system_prompt_text=evidence_package.system_prompt,
                user_prompt_text=evidence_package.user_prompt,
                outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                canonical_hashes_before=pre_hashes,
                canonical_hashes_after=pre_hashes,
                canonical_integrity_verified=True,
                error_message=f"Provider health check returned {health.status.value}: {health.message}",
            )
            self.artifact_store.save_diagnostic_experiment_manifest(manifest)
            return manifest

        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=evidence_package.system_prompt),
            LLMMessage(role=LLMRole.USER, content=evidence_package.user_prompt),
        ]

        try:
            resp = await llm.generate_structured(
                messages=messages,
                temperature=float(generation_params.get("temperature", 0.2)),
                max_tokens=int(generation_params.get("max_output_tokens", 2048)),
            )
        except (ProviderTimeoutError, ProviderError, Exception) as exc:
            _, post_hashes, _ = self.verify_canonical_integrity()
            manifest = DiagnosticExperimentManifest(
                experiment_id=exp_id,
                suite_id=suite_id,
                condition=evidence_package.condition,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                provider_name="ollama",
                model_identifier=model_identifier,
                model_version=model_version_digest,
                generation_params=dict(generation_params),
                source_revision=source_revision,
                prompt_sha256=evidence_package.user_prompt_sha256,
                context_sha256=evidence_package.context_sha256,
                combined_prompt_sha256=evidence_package.combined_prompt_sha256,
                estimated_context_tokens=evidence_package.estimated_tokens,
                system_prompt_text=evidence_package.system_prompt,
                user_prompt_text=evidence_package.user_prompt,
                outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                canonical_hashes_before=pre_hashes,
                canonical_hashes_after=post_hashes,
                canonical_integrity_verified=(pre_hashes == post_hashes),
                error_message=mask_sensitive_data(f"Provider request failed: {exc}"),
            )
            self.artifact_store.save_diagnostic_experiment_manifest(manifest)
            return manifest

        raw_text = mask_sensitive_data(resp.content or "")
        out_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        returned_model = resp.model or model_identifier
        identity_matched = (
            returned_model == model_identifier
            or (":" not in model_identifier and returned_model == f"{model_identifier}:latest")
        )

        # Verify model identity explicitly before trusting response
        if not identity_matched:
            _, post_hashes, _ = self.verify_canonical_integrity()
            manifest = DiagnosticExperimentManifest(
                experiment_id=exp_id,
                suite_id=suite_id,
                condition=evidence_package.condition,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                provider_name="ollama",
                model_identifier=model_identifier,
                model_version=model_version_digest,
                returned_model=returned_model,
                model_identity_matched=False,
                generation_params=dict(generation_params),
                source_revision=source_revision,
                prompt_sha256=evidence_package.user_prompt_sha256,
                context_sha256=evidence_package.context_sha256,
                combined_prompt_sha256=evidence_package.combined_prompt_sha256,
                estimated_context_tokens=evidence_package.estimated_tokens,
                system_prompt_text=evidence_package.system_prompt,
                user_prompt_text=evidence_package.user_prompt,
                raw_response_text=raw_text,
                output_sha256=out_sha,
                outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                latency_seconds=resp.latency_seconds,
                prompt_tokens=resp.usage.prompt_tokens,
                completion_tokens=resp.usage.completion_tokens,
                total_tokens=resp.usage.total_tokens,
                canonical_hashes_before=pre_hashes,
                canonical_hashes_after=post_hashes,
                canonical_integrity_verified=(pre_hashes == post_hashes),
                error_message=f"Model identity mismatch: requested '{model_identifier}', returned '{returned_model}'.",
            )
            self.artifact_store.save_diagnostic_experiment_manifest(manifest)
            return manifest

        # Parse structured output strictly (do NOT coerce invalid JSON or permit edits)
        parse_res = DiagnosticResponseParser.parse(
            raw_content=raw_text,
            structured_data=resp.structured_data,
        )

        norm_diag_sha: Optional[str] = None
        gt_eval = None
        if parse_res.success and parse_res.parsed is not None:
            norm_str = json.dumps(parse_res.parsed.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
            norm_diag_sha = hashlib.sha256(norm_str.encode("utf-8")).hexdigest()
            gt_eval = DiagnosticGroundTruthEvaluator.evaluate(
                parse_res.parsed,
                evidence_package,
                rubric_version=rubric_version,
            )
            outcome = DiagnosticRunOutcome.DIAGNOSIS_VALID
        else:
            outcome = DiagnosticRunOutcome.INVALID_OUTPUT

        # Check repeated raw / semantic outputs within the same (model, condition) cell
        repeated_raw_id: Optional[str] = None
        repeated_sem_id: Optional[str] = None
        for prev_id, prev_out_sha, prev_norm_sha in (prior_outputs_in_cell or []):
            if repeated_raw_id is None and prev_out_sha == out_sha:
                repeated_raw_id = prev_id
            if repeated_sem_id is None and norm_diag_sha is not None and prev_norm_sha == norm_diag_sha:
                repeated_sem_id = prev_id

        ok_post, post_hashes, err_post = self.verify_canonical_integrity()
        src_modified = (not ok_post) or (pre_hashes != post_hashes)
        if src_modified:
            outcome = DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED

        manifest = DiagnosticExperimentManifest(
            experiment_id=exp_id,
            suite_id=suite_id,
            condition=evidence_package.condition,
            attempt_number=attempt_number,
            execution_order=execution_order,
            random_seed=random_seed,
            provider_name="ollama",
            model_identifier=model_identifier,
            model_version=model_version_digest,
            returned_model=returned_model,
            model_identity_matched=identity_matched,
            generation_params=dict(generation_params),
            source_revision=source_revision,
            prompt_sha256=evidence_package.user_prompt_sha256,
            context_sha256=evidence_package.context_sha256,
            combined_prompt_sha256=evidence_package.combined_prompt_sha256,
            estimated_context_tokens=evidence_package.estimated_tokens,
            system_prompt_text=evidence_package.system_prompt,
            user_prompt_text=evidence_package.user_prompt,
            raw_response_text=raw_text,
            output_sha256=out_sha,
            normalized_diagnosis_sha256=norm_diag_sha,
            repeated_output_of_run_id=repeated_raw_id,
            repeated_semantics_of_run_id=repeated_sem_id,
            parse_success=parse_res.success,
            parse_error_code=parse_res.error_code,
            parse_error_message=parse_res.error_message,
            parsed_diagnosis=parse_res.parsed,
            outcome=outcome,
            ground_truth_evaluation=gt_eval,
            latency_seconds=resp.latency_seconds,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            source_modification_detected=src_modified,
            patch_generated=False,
            canonical_hashes_before=pre_hashes,
            canonical_hashes_after=post_hashes,
            canonical_integrity_verified=ok_post and not src_modified,
            error_message=err_post,
        )
        self.artifact_store.save_diagnostic_experiment_manifest(manifest)
        return manifest

    async def run_suite(
        self,
        *,
        models: Sequence[str] = ("deepseek-coder:6.7b-instruct", "qwen2.5-coder:7b-instruct"),
        conditions: Sequence[EvidenceCondition] = (
            EvidenceCondition.CONDITION_A,
            EvidenceCondition.CONDITION_B,
            EvidenceCondition.CONDITION_C,
        ),
        attempts_per_cell: int = 3,
        random_seed: int = 20261110,
        generation_params: Optional[Dict[str, Any]] = None,
        source_revision: str = "main",
        clients_by_model: Optional[Dict[str, LLMClient]] = None,
        rubric_version: str = RUBRIC_VERSION,
    ) -> Tuple[DiagnosticSuiteSummary, List[DiagnosticExperimentManifest]]:
        """Run the complete randomized multi-model multi-condition diagnostic suite."""
        params = dict(generation_params or {
            "base_url": "http://localhost:11434",
            "temperature": 0.2,
            "context_length": 16384,
            "max_output_tokens": 2048,
            "timeout_seconds": 600.0,
        })
        suite_id = f"diag_suite_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"

        packages: Dict[EvidenceCondition, EvidencePackage] = {
            cond: DiagnosticContextBuilder.build(cond, self.repo_root, source_revision=source_revision)
            for cond in conditions
        }
        schedule = self.build_randomized_schedule(
            models=models,
            conditions=conditions,
            attempts_per_cell=attempts_per_cell,
            random_seed=random_seed,
        )

        cell_history: Dict[Tuple[str, EvidenceCondition], List[Tuple[str, str, Optional[str]]]] = {}
        manifests: List[DiagnosticExperimentManifest] = []

        for item in schedule:
            model_id = str(item["model_identifier"])
            cond = EvidenceCondition(item["condition"])
            att = int(item["attempt_number"])
            order = int(item["execution_order"])
            cell_key = (model_id, cond)
            prior = cell_history.get(cell_key, [])

            manifest = await self.run_single_diagnostic(
                suite_id=suite_id,
                execution_order=order,
                attempt_number=att,
                random_seed=random_seed,
                model_identifier=model_id,
                evidence_package=packages[cond],
                generation_params=params,
                prior_outputs_in_cell=prior,
                client=(clients_by_model or {}).get(model_id),
                source_revision=source_revision,
                rubric_version=rubric_version,
            )
            manifests.append(manifest)
            if manifest.output_sha256:
                cell_history.setdefault(cell_key, []).append(
                    (manifest.experiment_id, manifest.output_sha256, manifest.normalized_diagnosis_sha256)
                )

        # Compute aggregate & stratified exploratory metrics
        agg = compute_group_metrics(manifests)
        by_model = {
            m: compute_group_metrics([r for r in manifests if r.model_identifier == m])
            for m in models
        }
        by_cond = {
            c.value: compute_group_metrics([r for r in manifests if r.condition == c])
            for c in conditions
        }
        # Condition progression deltas
        if all(c.value in by_cond for c in (EvidenceCondition.CONDITION_A, EvidenceCondition.CONDITION_B, EvidenceCondition.CONDITION_C)):
            by_cond["condition_deltas"] = {
                "B_minus_A_exact_localization": round(
                    by_cond["CONDITION_B"]["exact_root_cause_localization_accuracy"]
                    - by_cond["CONDITION_A"]["exact_root_cause_localization_accuracy"],
                    4,
                ),
                "C_minus_B_exact_localization": round(
                    by_cond["CONDITION_C"]["exact_root_cause_localization_accuracy"]
                    - by_cond["CONDITION_B"]["exact_root_cause_localization_accuracy"],
                    4,
                ),
                "B_minus_A_causal_score": round(
                    by_cond["CONDITION_B"]["causal_explanation_accuracy"]
                    - by_cond["CONDITION_A"]["causal_explanation_accuracy"],
                    4,
                ),
                "C_minus_B_causal_score": round(
                    by_cond["CONDITION_C"]["causal_explanation_accuracy"]
                    - by_cond["CONDITION_B"]["causal_explanation_accuracy"],
                    4,
                ),
            }

        by_mc = {}
        for m in models:
            for c in conditions:
                key = f"{m}__{c.value}"
                by_mc[key] = compute_group_metrics(
                    [r for r in manifests if r.model_identifier == m and r.condition == c]
                )

        # Structured Condition A vs A+ comparisons & Section 13 E4 decision gate when applicable
        comparisons: Dict[str, Any] = {}
        decision_gate: Dict[str, Any] = {}
        if (
            EvidenceCondition.CONDITION_A in conditions
            and EvidenceCondition.CONDITION_A_PLUS in conditions
        ):
            for m in models:
                ma = by_mc.get(f"{m}__CONDITION_A", {})
                maplus = by_mc.get(f"{m}__CONDITION_A_PLUS", {})
                comparisons[f"{m}__A_plus_minus_A"] = {
                    "exact_localization_attempted_delta": round(
                        maplus.get("exact_root_cause_over_attempted_accuracy", 0.0)
                        - ma.get("exact_root_cause_over_attempted_accuracy", 0.0),
                        4,
                    ),
                    "exact_localization_valid_delta": round(
                        maplus.get("exact_root_cause_localization_accuracy", 0.0)
                        - ma.get("exact_root_cause_localization_accuracy", 0.0),
                        4,
                    ),
                    "complete_causal_chain_exact_delta": round(
                        maplus.get("complete_causal_chain_over_attempted_rate", 0.0)
                        - ma.get("complete_causal_chain_over_attempted_rate", 0.0),
                        4,
                    ),
                    "evidence_grounding_delta": round(
                        maplus.get("evidence_grounding_score", 0.0)
                        - ma.get("evidence_grounding_score", 0.0),
                        4,
                    ),
                    "calibration_error_delta": round(
                        maplus.get("mean_confidence_calibration_error", 0.0)
                        - ma.get("mean_confidence_calibration_error", 0.0),
                        4,
                    ),
                }
            if len(models) >= 2:
                m_ds, m_qw = models[0], models[1]
                for c in (EvidenceCondition.CONDITION_A, EvidenceCondition.CONDITION_A_PLUS):
                    c_ds = by_mc.get(f"{m_ds}__{c.value}", {})
                    c_qw = by_mc.get(f"{m_qw}__{c.value}", {})
                    comparisons[f"{m_qw}_minus_{m_ds}__{c.value}"] = {
                        "valid_output_rate_delta": round(
                            c_qw.get("output_validity_rate", 0.0) - c_ds.get("output_validity_rate", 0.0),
                            4,
                        ),
                        "exact_localization_attempted_delta": round(
                            c_qw.get("exact_root_cause_over_attempted_accuracy", 0.0)
                            - c_ds.get("exact_root_cause_over_attempted_accuracy", 0.0),
                            4,
                        ),
                        "evidence_grounding_delta": round(
                            c_qw.get("evidence_grounding_score", 0.0) - c_ds.get("evidence_grounding_score", 0.0),
                            4,
                        ),
                    }
            # Decision gate check (Prompt 19 Section 13)
            gate_models: Dict[str, Any] = {}
            any_passed = False
            for m in models:
                ma = by_mc.get(f"{m}__CONDITION_A", {})
                maplus = by_mc.get(f"{m}__CONDITION_A_PLUS", {})
                exact_ok = maplus.get("exact_root_cause_count", 0) >= 4
                chain_ok = maplus.get("complete_causal_chain_count", 0) >= 4
                grounding_ok = maplus.get("evidence_grounding_score", 0.0) >= (ma.get("evidence_grounding_score", 0.0) - 0.05)
                contra_ok = maplus.get("meaningful_rejection_count", 0) >= 3
                cleanroom_ok = packages[EvidenceCondition.CONDITION_A_PLUS].cleanroom_verified
                m_passed = bool(exact_ok and chain_ok and grounding_ok and contra_ok and cleanroom_ok)
                if m_passed:
                    any_passed = True
                gate_models[m] = {
                    "exact_at_least_4_of_5": exact_ok,
                    "complete_chain_at_least_4_of_5": chain_ok,
                    "grounding_maintained": grounding_ok,
                    "meaningful_contradiction_checked": contra_ok,
                    "cleanroom_verified": cleanroom_ok,
                    "gate_passed": m_passed,
                }
            decision_gate = {
                "recommend_e4_retry": any_passed,
                "by_model": gate_models,
            }
        elif EvidenceCondition.CONDITION_A_PLUS_V2 in conditions:
            if len(models) >= 2:
                m_ds, m_qw = models[0], models[1]
                c_ds = by_mc.get(f"{m_ds}__CONDITION_A_PLUS_V2", {})
                c_qw = by_mc.get(f"{m_qw}__CONDITION_A_PLUS_V2", {})
                comparisons[f"{m_qw}_minus_{m_ds}__CONDITION_A_PLUS_V2"] = {
                    "valid_output_rate_delta": round(
                        c_qw.get("output_validity_rate", 0.0) - c_ds.get("output_validity_rate", 0.0),
                        4,
                    ),
                    "exact_localization_attempted_delta": round(
                        c_qw.get("exact_root_cause_over_attempted_accuracy", 0.0)
                        - c_ds.get("exact_root_cause_over_attempted_accuracy", 0.0),
                        4,
                    ),
                    "complete_causal_chain_score_delta": round(
                        c_qw.get("complete_causal_chain_accuracy", 0.0)
                        - c_ds.get("complete_causal_chain_accuracy", 0.0),
                        4,
                    ),
                    "evidence_grounding_delta": round(
                        c_qw.get("evidence_grounding_score", 0.0) - c_ds.get("evidence_grounding_score", 0.0),
                        4,
                    ),
                }
            gate_models_v2: Dict[str, Any] = {}
            any_passed_v2 = False
            v2_pkg = packages[EvidenceCondition.CONDITION_A_PLUS_V2]
            for m in models:
                mv2 = by_mc.get(f"{m}__CONDITION_A_PLUS_V2", {})
                exact_ok = mv2.get("exact_root_cause_count", 0) >= 4
                chain_ok = mv2.get("complete_causal_chain_count", 0) >= 4
                grounding_ok = mv2.get("evidence_grounding_score", 0.0) >= 0.50 and mv2.get("unsupported_claim_rate", 1.0) <= 0.20
                contra_ok = mv2.get("meaningful_rejection_count", 0) >= 3
                calib_ok = mv2.get("mean_confidence_calibration_error", 1.0) <= 0.30
                cleanroom_ok = bool(v2_pkg.cleanroom_verified)
                m_passed = bool(exact_ok and chain_ok and grounding_ok and contra_ok and calib_ok and cleanroom_ok)
                if m_passed:
                    any_passed_v2 = True
                gate_models_v2[m] = {
                    "exact_at_least_4_of_5": exact_ok,
                    "complete_chain_at_least_4_of_5": chain_ok,
                    "grounded_evidence": grounding_ok,
                    "meaningful_contradiction_checked": contra_ok,
                    "confidence_not_misleading": calib_ok,
                    "cleanroom_verified": cleanroom_ok,
                    "gate_passed": m_passed,
                }
            decision_gate = {
                "recommend_e4_retry": any_passed_v2,
                "by_model": gate_models_v2,
            }

        ok_final, _, _ = self.verify_canonical_integrity()
        summary = DiagnosticSuiteSummary(
            suite_id=suite_id,
            rubric_version=rubric_version,
            random_seed=random_seed,
            total_planned_runs=len(schedule),
            total_completed_runs=len(manifests),
            execution_schedule=schedule,
            run_ids=[r.experiment_id for r in manifests],
            aggregate_metrics=agg,
            by_model_metrics=by_model,
            by_condition_metrics=by_cond,
            by_model_condition_metrics=by_mc,
            comparisons=comparisons,
            decision_gate=decision_gate,
            canonical_integrity_verified=ok_final and all(r.canonical_integrity_verified for r in manifests),
            source_modification_detected=any(r.source_modification_detected for r in manifests),
            patch_generated=any(r.patch_generated for r in manifests),
        )
        self.artifact_store.save_diagnostic_suite_summary(summary)
        return summary, manifests

