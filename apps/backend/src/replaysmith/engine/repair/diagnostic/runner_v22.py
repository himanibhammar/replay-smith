"""Prospective v2.2 diagnostic benchmark runner with Layer A/Layer B separation and N/A-aware aggregation."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import statistics
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import uuid
from pydantic import BaseModel, Field

from replaysmith.core.logging import mask_sensitive_data
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic.contract_v22 import (
    CONTRACT_VERSION_V22,
    DiagnosticContractV22,
    DiagnosticContractV22Parser,
)
from replaysmith.engine.repair.diagnostic.evaluator_v2 import (
    DiagnosticEvaluationV2Result,
    DiagnosticEvaluatorV2,
    EVALUATOR_VERSION_V2,
)
from replaysmith.engine.repair.diagnostic.frozen_context import (
    FrozenHistoricalContextArtifact,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
)
from replaysmith.engine.repair.diagnostic.generic_evaluator import (
    GENERIC_VALIDATOR_VERSION,
    GenericContractEvaluationResult,
    GenericContractEvaluator,
)
from replaysmith.engine.repair.diagnostic.models import DiagnosticRunOutcome, ExperimentType
from replaysmith.engine.repair.diagnostic.posthoc_v2_evaluator import (
    aggregate_boolean_metric_with_na,
    aggregate_float_metric_with_na,
)
from replaysmith.engine.repair.diagnostic.protocol_v22 import (
    V22_PROMPT_VERSION,
    V22PromptPayload,
    build_v22_protocol_prompts,
)
from replaysmith.engine.repair.diagnostic.runner import (
    EXPECTED_BENCHMARK_HASHES,
    _build_default_ollama_client,
    compute_canonical_hashes,
)
from replaysmith.engine.repair.provider.client import (
    InfrastructureError,
    LLMClient,
    ProviderError,
    ProviderTimeoutError,
)
from replaysmith.engine.repair.provider.models import HealthStatus, LLMMessage, LLMRole

PROSPECTIVE_DEFAULT_MODELS: Tuple[str, ...] = (
    "qwen2.5-coder:7b-instruct",
    "qwen2.5-coder:14b-instruct-q4_K_M",
)

EXPECTED_OLLAMA_MODEL_DIGESTS: Dict[str, str] = {
    "qwen2.5-coder:7b-instruct": "dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364",
    "qwen2.5-coder:14b-instruct-q4_K_M": "9ec8897f747e246e970bc5cfdda85d22f1123dc2e3d34978a010a75968716849",
}


class ReproducibilitySpecV22(BaseModel):
    """Explicit prospective benchmark reproducibility configuration."""

    model_tags: List[str]
    expected_model_digests: Dict[str, str] = Field(default_factory=dict)
    prompt_version: str = V22_PROMPT_VERSION
    contract_version: str = CONTRACT_VERSION_V22
    generic_validator_version: str = GENERIC_VALIDATOR_VERSION
    benchmark_evaluator_version: str = EVALUATOR_VERSION_V2
    frozen_context_sha256: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    combined_prompt_sha256: str
    schedule_seed: int
    ollama_chat_seed_sent: bool = True
    temperature: float = 0.2
    context_window: int = 16384
    max_output_tokens: int = 2048
    repeat_penalty: float = 1.15
    response_format: str = "json"
    repeats_per_model: int = 5
    randomization_strategy: str = "seeded_interleaved_shuffle_via_random_Random"
    timeout_seconds: float = 600.0
    failure_handling_policy: str = (
        "INFRASTRUCTURE_FAILURE aborted/excluded from parse denominator; "
        "INVALID_OUTPUT preserved as A_MODEL_OUTPUT_FAILURE with downstream metrics strictly N/A; "
        "CANONICAL_TAMPER_ABORTED halts/flags on canonical hash drift."
    )
    raw_response_preservation_policy: str = (
        "Unconditionally persist raw_response_text, SHA-256 output_sha256, and request metadata before evaluation."
    )


class DiagnosticV22Manifest(BaseModel):
    """Immutable run manifest for one prospective v2.2 comparative episode."""

    experiment_id: str
    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    prompt_version: str = V22_PROMPT_VERSION
    contract_version: str = CONTRACT_VERSION_V22
    generic_validator_version: str = GENERIC_VALIDATOR_VERSION
    benchmark_evaluator_version: str = EVALUATOR_VERSION_V2
    attempt_number: int = Field(..., ge=1)
    execution_order: int = Field(..., ge=1)
    random_seed: int
    provider_name: str = "ollama"
    model_identifier: str
    model_digest: Optional[str] = None
    returned_model: Optional[str] = None
    model_identity_matched: bool = False
    generation_params: Dict[str, Any] = Field(default_factory=dict)
    frozen_source_manifest_id: str
    frozen_source_manifest_sha256: str
    context_sha256: str
    protocol_system_prompt_sha256: str
    protocol_user_prompt_sha256: str
    protocol_combined_prompt_sha256: str
    context_bytes_identical_to_prompt20: bool = True
    estimated_prompt_tokens: int = 0
    raw_response_text: str = ""
    output_sha256: Optional[str] = None
    parse_success: bool = False
    parse_error_code: Optional[str] = None
    parse_error_message: Optional[str] = None
    parsed_v22: Optional[DiagnosticContractV22] = None
    outcome: DiagnosticRunOutcome
    generic_evaluation: Optional[GenericContractEvaluationResult] = None
    benchmark_evaluation: Optional[DiagnosticEvaluationV2Result] = None
    attribution_categories: List[str] = Field(default_factory=list)
    not_assessable_capabilities: List[str] = Field(default_factory=list)
    latency_seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    source_modification_detected: bool = False
    patch_generated: bool = False
    canonical_hashes_before: Dict[str, str] = Field(default_factory=dict)
    canonical_hashes_after: Dict[str, str] = Field(default_factory=dict)
    canonical_integrity_verified: bool = True
    error_message: Optional[str] = None
    sampling_seed: Optional[int] = None
    options_sent: Dict[str, Any] = Field(default_factory=dict)
    ollama_version: Optional[str] = None
    infrastructure_failure_kind: Optional[str] = None
    partial_output_text: str = ""
    wall_elapsed_seconds: Optional[float] = None
    monotonic_elapsed_seconds: Optional[float] = None
    suspected_system_suspend: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class DiagnosticV22SuiteSummary(BaseModel):
    """Complete prospective v2.2 benchmark suite summary cleanly separating Layer A and Layer B."""

    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    reproducibility_spec: ReproducibilitySpecV22
    total_planned_runs: int
    total_completed_runs: int
    execution_schedule: List[Dict[str, Any]] = Field(default_factory=list)
    run_ids: List[str] = Field(default_factory=list)
    by_model_metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    metric_definitions: Dict[str, str] = Field(default_factory=dict)
    canonical_integrity_verified: bool = True
    source_modification_detected: bool = False
    patch_generated: bool = False
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def aggregate_v22_metrics(manifests: Sequence[DiagnosticV22Manifest]) -> Dict[str, Any]:
    """
    Aggregate Layer A (generic) and Layer B (BUG-001 oracle) v2.2 metrics,
    strictly excluding N/A / None and INFRASTRUCTURE_FAILURE from denominators
    and reporting the exact denominator alongside every rate.
    """
    attempted = [
        m
        for m in manifests
        if m.outcome not in (DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE, DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED)
    ]
    valid = [m for m in attempted if m.outcome == DiagnosticRunOutcome.DIAGNOSIS_VALID and m.benchmark_evaluation is not None and m.generic_evaluation is not None]
    invalid = [m for m in attempted if m.outcome == DiagnosticRunOutcome.INVALID_OUTPUT]
    infra = [m for m in manifests if m.outcome == DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE]

    def _bool_metric(vals_valid: Sequence[Optional[bool]], vals_attempted: Sequence[Optional[bool]]) -> Dict[str, Any]:
        return {
            "over_valid": aggregate_boolean_metric_with_na(vals_valid),
            "over_attempted": aggregate_boolean_metric_with_na(vals_attempted),
        }

    # For attempted denominators, INVALID_OUTPUT counts as False for validity/accuracy over attempted runs,
    # whereas semantic/reasoning scores over valid runs strictly exclude non-parsed outputs (None -> N/A when 0 valid).
    output_valid_flags: List[Optional[bool]] = [m.outcome == DiagnosticRunOutcome.DIAGNOSIS_VALID for m in attempted]

    layer_a = {
        "generic_contract_pass": _bool_metric(
            [m.generic_evaluation.passes_generic_contract for m in valid if m.generic_evaluation],
            [m.generic_evaluation.passes_generic_contract if m.generic_evaluation else False for m in attempted],
        ),
        "coordinate_consistency": aggregate_boolean_metric_with_na(
            [m.generic_evaluation.coordinate_consistency.consistent for m in valid if m.generic_evaluation]
        ),
        "internal_arithmetic_consistency": aggregate_boolean_metric_with_na(
            [m.generic_evaluation.arithmetic_consistency.all_consistent for m in valid if m.generic_evaluation]
        ),
        "provenance_grounding_clean": aggregate_boolean_metric_with_na(
            [m.generic_evaluation.provenance_audit.all_references_grounded for m in valid if m.generic_evaluation]
        ),
        "falsification_sound": aggregate_boolean_metric_with_na(
            [m.generic_evaluation.falsification.score >= 0.9999 for m in valid if m.generic_evaluation]
        ),
        "generic_calibration": aggregate_boolean_metric_with_na(
            [m.generic_evaluation.calibration.is_calibrated for m in valid if m.generic_evaluation]
        ),
        "generic_overall_score_mean": aggregate_float_metric_with_na(
            [m.generic_evaluation.generic_overall_score for m in valid if m.generic_evaluation]
        ),
    }

    layer_b = {
        "benchmark_scope": "BENCHMARK_SPECIFIC_DEMOSHOP_BUG001",
        "exact_root_cause_localized": _bool_metric(
            [m.benchmark_evaluation.exact_root_cause_localized for m in valid if m.benchmark_evaluation],
            [m.benchmark_evaluation.exact_root_cause_localized if m.benchmark_evaluation else False for m in attempted],
        ),
        "method_level_localized": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.method_level_localized for m in valid if m.benchmark_evaluation]
        ),
        "stage4_to_stage6_consistent": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.stage4_to_stage6_localization_consistent for m in valid if m.benchmark_evaluation]
        ),
        "arithmetic_all_passed": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.arithmetic.all_passed for m in valid if m.benchmark_evaluation]
        ),
        "complete_causal_chain": _bool_metric(
            [m.benchmark_evaluation.complete_causal_chain_correct for m in valid if m.benchmark_evaluation],
            [m.benchmark_evaluation.complete_causal_chain_correct if m.benchmark_evaluation else False for m in attempted],
        ),
        "causal_chain_score_mean": aggregate_float_metric_with_na(
            [m.benchmark_evaluation.causal_chain.overall_score for m in valid if m.benchmark_evaluation]
        ),
        "falsification_sound": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.falsification_sound for m in valid if m.benchmark_evaluation]
        ),
        "grounding_clean": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.reference_audit.all_references_grounded for m in valid if m.benchmark_evaluation]
        ),
        "unsupported_claim_rate_mean": aggregate_float_metric_with_na(
            [m.benchmark_evaluation.unsupported_claim_rate for m in valid if m.benchmark_evaluation]
        ),
        "calibrated": aggregate_boolean_metric_with_na(
            [m.benchmark_evaluation.calibration.is_calibrated for m in valid if m.benchmark_evaluation]
        ),
        "overall_score_mean": aggregate_float_metric_with_na(
            [m.benchmark_evaluation.overall_score for m in valid if m.benchmark_evaluation]
        ),
    }

    lats = [m.latency_seconds for m in attempted]
    return {
        "total_runs": len(manifests),
        "attempted_non_infra_runs": len(attempted),
        "valid_output_runs": len(valid),
        "invalid_output_runs": len(invalid),
        "infrastructure_failure_runs": len(infra),
        "output_validity": aggregate_boolean_metric_with_na(output_valid_flags),
        "layer_a_generic_metrics": layer_a,
        "layer_b_benchmark_metrics": layer_b,
        "median_latency_seconds": round(float(statistics.median(lats)), 3) if lats else "N/A",
        "total_prompt_tokens": sum(m.prompt_tokens for m in attempted),
        "total_completion_tokens": sum(m.completion_tokens for m in attempted),
    }


class DiagnosticV22Runner:
    """Prospective v2.2 runner wiring Prompt -> Parse -> Layer A -> Layer B -> Metrics -> Persisted Suite."""

    def __init__(
        self,
        artifact_store: WorkflowArtifactStore,
        repo_root: Path,
        frozen_context: FrozenHistoricalContextArtifact,
        expected_canonical_hashes: Optional[Dict[str, str]] = None,
        client_factory: Optional[Callable[[str, Dict[str, Any]], LLMClient]] = None,
    ) -> None:
        self.artifact_store = artifact_store
        self.repo_root = Path(repo_root).resolve()
        self.frozen_context = frozen_context
        self.expected_hashes = (
            dict(expected_canonical_hashes) if expected_canonical_hashes is not None else dict(EXPECTED_BENCHMARK_HASHES)
        )
        self.client_factory = client_factory or _build_default_ollama_client

    def verify_integrity_gate(self) -> Tuple[bool, Dict[str, str], Optional[str]]:
        if self.frozen_context.context_sha256 != PROMPT20_EXPECTED_CONTEXT_SHA256:
            return False, {}, f"Frozen context hash mismatch: {self.frozen_context.context_sha256}"
        try:
            current = compute_canonical_hashes(self.repo_root, tuple(self.expected_hashes.keys()))
        except FileNotFoundError as exc:
            return False, {}, str(exc)
        for path_key, expected_sha in self.expected_hashes.items():
            if expected_sha and current.get(path_key) != expected_sha:
                return False, current, f"Canonical hash mismatch for {path_key}"
        return True, current, None

    @staticmethod
    def build_randomized_schedule(
        models: Sequence[str] = PROSPECTIVE_DEFAULT_MODELS,
        attempts_per_cell: int = 5,
        random_seed: int = 20261125,
    ) -> List[Dict[str, Any]]:
        cells: List[str] = []
        for m in models:
            for _ in range(attempts_per_cell):
                cells.append(m)
        rng = random.Random(random_seed)
        rng.shuffle(cells)

        counters: Dict[str, int] = {}
        schedule: List[Dict[str, Any]] = []
        for idx, m in enumerate(cells, start=1):
            counters[m] = counters.get(m, 0) + 1
            schedule.append({
                "execution_order": idx,
                "model_identifier": m,
                "contract_version": CONTRACT_VERSION_V22,
                "attempt_number": counters[m],
            })
        return schedule

    @classmethod
    def from_settings(
        cls,
        repo_root: Path,
        frozen_context: FrozenHistoricalContextArtifact,
        **kwargs: Any,
    ) -> "DiagnosticV22Runner":
        """Construct a runner whose store comes from central settings (``storage/workflows/...``)."""
        store = WorkflowArtifactStore.from_settings(repo_root)
        return cls(artifact_store=store, repo_root=repo_root, frozen_context=frozen_context, **kwargs)

    def _persist_manifest(self, manifest: DiagnosticV22Manifest) -> DiagnosticV22Manifest:
        written = self.artifact_store.save_diagnostic_experiment_manifest(manifest)
        expected = self.artifact_store.diagnostic_experiments_dir
        if Path(written).resolve().parent != expected:
            raise RuntimeError(f"Manifest written outside intended directory {expected}: {written}")
        return manifest

    async def run_single_episode(
        self,
        *,
        suite_id: str,
        execution_order: int,
        attempt_number: int,
        random_seed: int,
        model_identifier: str,
        prompt_payload: V22PromptPayload,
        generation_params: Dict[str, Any],
        client: Optional[LLMClient] = None,
    ) -> DiagnosticV22Manifest:
        exp_id = f"diag_v22_{execution_order:02d}_{uuid.uuid4().hex[:8]}"
        ok_pre, pre_hashes, err_pre = self.verify_integrity_gate()
        if not ok_pre:
            return self._persist_manifest(
                DiagnosticV22Manifest(
                    experiment_id=exp_id,
                    suite_id=suite_id,
                    attempt_number=attempt_number,
                    execution_order=execution_order,
                    random_seed=random_seed,
                    model_identifier=model_identifier,
                    generation_params=dict(generation_params),
                    frozen_source_manifest_id=self.frozen_context.experiment_id,
                    frozen_source_manifest_sha256=self.frozen_context.source_manifest_sha256,
                    context_sha256=prompt_payload.context_sha256,
                    protocol_system_prompt_sha256=prompt_payload.system_prompt_sha256,
                    protocol_user_prompt_sha256=prompt_payload.user_prompt_sha256,
                    protocol_combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
                    estimated_prompt_tokens=prompt_payload.estimated_total_tokens,
                    outcome=DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED,
                    canonical_hashes_before=pre_hashes,
                    canonical_hashes_after=pre_hashes,
                    canonical_integrity_verified=False,
                    not_assessable_capabilities=["all_capabilities"],
                    error_message=err_pre,
                )
            )

        # Per-episode sampling seed (schedule seed + attempt number => paired across models, distinct across
        # repeats). An explicit "seed" in generation_params wins.
        sampling_seed = int(generation_params.get("seed", random_seed + attempt_number))
        generation_params = {**generation_params, "seed": sampling_seed}
        llm = client or self.client_factory(model_identifier, generation_params)
        health = await llm.health_check()
        model_digest = (health.details or {}).get("digest")
        get_version = getattr(llm, "get_server_version", None)
        meta: Dict[str, Any] = {
            "sampling_seed": sampling_seed,
            "ollama_version": (await get_version()) if get_version else None,
            "options_sent": {},
        }

        if health.status != HealthStatus.READY:
            return self._persist_manifest(
                DiagnosticV22Manifest(
                    experiment_id=exp_id,
                    suite_id=suite_id,
                    attempt_number=attempt_number,
                    execution_order=execution_order,
                    random_seed=random_seed,
                    model_identifier=model_identifier,
                    model_digest=model_digest,
                    **meta,
                    generation_params=dict(generation_params),
                    frozen_source_manifest_id=self.frozen_context.experiment_id,
                    frozen_source_manifest_sha256=self.frozen_context.source_manifest_sha256,
                    context_sha256=prompt_payload.context_sha256,
                    protocol_system_prompt_sha256=prompt_payload.system_prompt_sha256,
                    protocol_user_prompt_sha256=prompt_payload.user_prompt_sha256,
                    protocol_combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
                    estimated_prompt_tokens=prompt_payload.estimated_total_tokens,
                    outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                    canonical_hashes_before=pre_hashes,
                    canonical_hashes_after=pre_hashes,
                    canonical_integrity_verified=True,
                    not_assessable_capabilities=["all_capabilities"],
                    error_message=f"Provider health check {health.status.value}: {health.message}",
                )
            )

        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=prompt_payload.system_prompt),
            LLMMessage(role=LLMRole.USER, content=prompt_payload.user_prompt),
        ]

        try:
            resp = await llm.generate_structured(
                messages=messages,
                temperature=float(generation_params.get("temperature", 0.2)),
                max_tokens=int(generation_params.get("max_output_tokens", 2048)),
            )
        except (ProviderTimeoutError, ProviderError, Exception) as exc:
            meta["options_sent"] = dict(getattr(llm, "last_request_options", {}) or {})
            _, post_hashes, _ = self.verify_integrity_gate()
            infra_extra: Dict[str, Any] = {}
            if isinstance(exc, InfrastructureError):
                infra_extra = {
                    "infrastructure_failure_kind": exc.kind,
                    "partial_output_text": mask_sensitive_data(exc.partial_output),
                    "wall_elapsed_seconds": exc.wall_elapsed_seconds,
                    "monotonic_elapsed_seconds": exc.monotonic_elapsed_seconds,
                    "suspected_system_suspend": exc.suspected_system_suspend,
                    "latency_seconds": exc.wall_elapsed_seconds,
                }
            return self._persist_manifest(
                DiagnosticV22Manifest(
                    experiment_id=exp_id,
                    suite_id=suite_id,
                    attempt_number=attempt_number,
                    execution_order=execution_order,
                    random_seed=random_seed,
                    model_identifier=model_identifier,
                    model_digest=model_digest,
                    **meta,
                    generation_params=dict(generation_params),
                    frozen_source_manifest_id=self.frozen_context.experiment_id,
                    frozen_source_manifest_sha256=self.frozen_context.source_manifest_sha256,
                    context_sha256=prompt_payload.context_sha256,
                    protocol_system_prompt_sha256=prompt_payload.system_prompt_sha256,
                    protocol_user_prompt_sha256=prompt_payload.user_prompt_sha256,
                    protocol_combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
                    estimated_prompt_tokens=prompt_payload.estimated_total_tokens,
                    outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                    canonical_hashes_before=pre_hashes,
                    canonical_hashes_after=post_hashes,
                    canonical_integrity_verified=(pre_hashes == post_hashes),
                    not_assessable_capabilities=["all_capabilities"],
                    error_message=mask_sensitive_data(f"Provider request failed: {exc}"),
                    **infra_extra,
                )
            )

        meta["options_sent"] = dict(getattr(llm, "last_request_options", {}) or {})
        raw_text = mask_sensitive_data(resp.content or "")
        out_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        returned_model = resp.model or model_identifier
        id_matched = returned_model == model_identifier

        parsed_v22: Optional[DiagnosticContractV22] = None
        gen_eval: Optional[GenericContractEvaluationResult] = None
        bench_eval: Optional[DiagnosticEvaluationV2Result] = None
        attr_cats: List[str] = []
        not_assessable: List[str] = []
        parse_ok = False
        err_code: Optional[str] = None
        err_msg: Optional[str] = None

        if not id_matched:
            outcome = DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE
            err_msg = f"Model identity mismatch: requested {model_identifier}, returned {returned_model}"
            not_assessable = ["all_capabilities"]
        else:
            parse_res = DiagnosticContractV22Parser.parse(raw_content=raw_text, structured_data=resp.structured_data)
            parse_ok = parse_res.success
            err_code = parse_res.error_code
            err_msg = parse_res.error_message
            if parse_res.success and parse_res.parsed is not None:
                parsed_v22 = parse_res.parsed
                gen_eval = GenericContractEvaluator.evaluate(parse_res.parsed, self.frozen_context.evidence_package)
                bench_eval = DiagnosticEvaluatorV2.evaluate(parse_res.parsed, self.frozen_context.evidence_package)
                outcome = DiagnosticRunOutcome.DIAGNOSIS_VALID
                if not (
                    bench_eval.exact_root_cause_localized
                    and bench_eval.complete_causal_chain_correct
                    and bench_eval.falsification_sound
                    and bench_eval.arithmetic.all_passed
                    and bench_eval.reference_audit.all_references_grounded
                    and bench_eval.calibration.is_calibrated
                ):
                    attr_cats.append("D_DEMONSTRATED_REASONING_FAILURE")
            else:
                outcome = DiagnosticRunOutcome.INVALID_OUTPUT
                attr_cats = ["A_MODEL_OUTPUT_FAILURE"]
                not_assessable = ["all_downstream_semantic_capabilities"]

        ok_post, post_hashes, err_post = self.verify_integrity_gate()
        src_mod = (not ok_post) or (pre_hashes != post_hashes)
        if src_mod:
            outcome = DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED

        return self._persist_manifest(
            DiagnosticV22Manifest(
                experiment_id=exp_id,
                suite_id=suite_id,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                model_identifier=model_identifier,
                model_digest=model_digest,
                **meta,
                returned_model=returned_model,
                model_identity_matched=id_matched,
                generation_params=dict(generation_params),
                frozen_source_manifest_id=self.frozen_context.experiment_id,
                frozen_source_manifest_sha256=self.frozen_context.source_manifest_sha256,
                context_sha256=prompt_payload.context_sha256,
                protocol_system_prompt_sha256=prompt_payload.system_prompt_sha256,
                protocol_user_prompt_sha256=prompt_payload.user_prompt_sha256,
                protocol_combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
                estimated_prompt_tokens=prompt_payload.estimated_total_tokens,
                raw_response_text=raw_text,
                output_sha256=out_sha,
                parse_success=parse_ok,
                parse_error_code=err_code,
                parse_error_message=err_msg,
                parsed_v22=parsed_v22,
                outcome=outcome,
                generic_evaluation=gen_eval,
                benchmark_evaluation=bench_eval,
                attribution_categories=attr_cats,
                not_assessable_capabilities=not_assessable,
                latency_seconds=resp.latency_seconds,
                prompt_tokens=resp.usage.prompt_tokens,
                completion_tokens=resp.usage.completion_tokens,
                total_tokens=resp.usage.total_tokens,
                source_modification_detected=src_mod,
                canonical_hashes_before=pre_hashes,
                canonical_hashes_after=post_hashes,
                canonical_integrity_verified=(ok_post and not src_mod),
                error_message=err_post,
            )
        )

    async def run_suite(
        self,
        *,
        models: Sequence[str] = PROSPECTIVE_DEFAULT_MODELS,
        attempts_per_cell: int = 5,
        random_seed: int = 20261125,
        generation_params: Optional[Dict[str, Any]] = None,
        clients_by_model: Optional[Dict[str, LLMClient]] = None,
    ) -> Tuple[DiagnosticV22SuiteSummary, List[DiagnosticV22Manifest]]:
        """Run a controlled prospective v2.2 randomized comparison suite (never executes in offline readiness checks)."""
        params = dict(
            generation_params
            or {
                "base_url": "http://localhost:11434",
                "temperature": 0.2,
                "context_length": 16384,
                "max_output_tokens": 2048,
                "repeat_penalty": 1.15,
                "format": "json",
                "timeout_seconds": 600.0,
                "schedule_seed": random_seed,
                "ollama_chat_seed_sent": True,
            }
        )
        suite_id = f"diag_v22_suite_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
        prompt_payload = build_v22_protocol_prompts(self.frozen_context)
        schedule = self.build_randomized_schedule(
            models=models,
            attempts_per_cell=attempts_per_cell,
            random_seed=random_seed,
        )

        manifests: List[DiagnosticV22Manifest] = []
        for item in schedule:
            m = str(item["model_identifier"])
            man = await self.run_single_episode(
                suite_id=suite_id,
                execution_order=int(item["execution_order"]),
                attempt_number=int(item["attempt_number"]),
                random_seed=random_seed,
                model_identifier=m,
                prompt_payload=prompt_payload,
                generation_params=params,
                client=(clients_by_model or {}).get(m),
            )
            manifests.append(man)

        by_model: Dict[str, Dict[str, Any]] = {}
        for m in models:
            cell = [r for r in manifests if r.model_identifier == m]
            by_model[m] = aggregate_v22_metrics(cell)

        repro = ReproducibilitySpecV22(
            model_tags=list(models),
            expected_model_digests={m: EXPECTED_OLLAMA_MODEL_DIGESTS[m] for m in models if m in EXPECTED_OLLAMA_MODEL_DIGESTS},
            frozen_context_sha256=self.frozen_context.context_sha256,
            system_prompt_sha256=prompt_payload.system_prompt_sha256,
            user_prompt_sha256=prompt_payload.user_prompt_sha256,
            combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
            schedule_seed=random_seed,
            temperature=float(params.get("temperature", 0.2)),
            context_window=int(params.get("context_length", 16384)),
            max_output_tokens=int(params.get("max_output_tokens", 2048)),
            repeat_penalty=float(params.get("repeat_penalty", 1.15)),
            repeats_per_model=attempts_per_cell,
            timeout_seconds=float(params.get("timeout_seconds", 600.0)),
        )

        ok_final, _, _ = self.verify_integrity_gate()
        summary = DiagnosticV22SuiteSummary(
            suite_id=suite_id,
            reproducibility_spec=repro,
            total_planned_runs=len(schedule),
            total_completed_runs=len(manifests),
            execution_schedule=schedule,
            run_ids=[m.experiment_id for m in manifests],
            by_model_metrics=by_model,
            metric_definitions={
                "over_valid": "Denominator equals valid parsed outputs (DIAGNOSIS_VALID); N/A/None excluded cleanly.",
                "over_attempted": "Denominator equals non-infrastructure runs; INVALID_OUTPUT counts as False for validity/attempted yield.",
                "layer_a_generic_metrics": "Domain-agnostic v2.2 contract validity, coordinate consistency, internal math consistency, provenance, falsification, calibration.",
                "layer_b_benchmark_metrics": "DemoShop BUG-001 oracle localization, fixed-amount mechanism, arithmetic, and causal synthesis.",
            },
            canonical_integrity_verified=ok_final and all(m.canonical_integrity_verified for m in manifests),
            source_modification_detected=any(m.source_modification_detected for m in manifests),
            patch_generated=False,
        )
        self.artifact_store.save_diagnostic_suite_summary(summary)
        return summary, manifests
