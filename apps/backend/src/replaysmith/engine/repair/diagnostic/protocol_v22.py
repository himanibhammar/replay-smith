"""Versioned v2.2 structured diagnostic prompt builder over immutable frozen Prompt 20 evidence."""

import hashlib
from pydantic import BaseModel, ConfigDict

from replaysmith.engine.repair.diagnostic.context_builder import (
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)
from replaysmith.engine.repair.diagnostic.contract_v22 import CONTRACT_VERSION_V22
from replaysmith.engine.repair.diagnostic.frozen_context import (
    FrozenHistoricalContextArtifact,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
)

V22_PROMPT_VERSION = "v2.2-structured-prompt"

V22_STRUCTURED_SYSTEM_PROMPT: str = (
    "You are an autonomous software fault-diagnosis analyzer participating in a controlled structured-contract study.\n"
    "DIAGNOSTIC-ONLY MODE:\n"
    "- Do NOT generate patches, replacement code, unified diffs, or edit instructions.\n"
    "- Do NOT emit patch/edit keys (`edit`, `edits`, `patch`, `diff`, `unified_diff`, `replacement_source`).\n"
    "- Ground every citation strictly in the supplied evidence bundle; cite exact file paths, line numbers, symbols, or artifact IDs.\n"
    "- Keep each field concise (1-2 sentences) with auditable facts and calculations (no hidden chain-of-thought).\n"
    "- Explicitly separate observed facts, derived calculations, tested hypotheses, and missing unknowns.\n"
    "- In Stage 5, evaluate >= 3 hypotheses with supporting/contradicting/missing evidence. Never mark `supported` merely for lack of contradiction, never mark mutually exclusive root causes `supported` concurrently (only mark compatible co-factors concurrently if `compatible_hypothesis_ids` and `compatibility_rationale` explain their joint mechanism), and mark `unresolved` (do not fabricate contradictions) if evidence cannot distinguish.\n"
    "- In Stage 6 (`final_diagnosis`), independently populate ALL structured localization fields (`file_path`, `class_name`, `method_name`, `line_start`, `line_end`, `defective_statement`, `mechanism`, `supporting_evidence`) matching Stage 4 precision and falsification summary consistent with Stages 1-5; NEVER defer to earlier stages or write 'see Stage 4' / 'as identified above'.\n"
    "Respond ONLY with a single valid JSON object matching contract `v2.2-diagnostic-contract`:\n"
    "{\n"
    '  "contract_version": "v2.2-diagnostic-contract",\n'
    '  "stage_1_observed_facts": [{"fact": "...", "source_reference": "...", "observation_kind": "source_derived | runtime_observed", "confidence": 0.0}],\n'
    '  "stage_2_business_contract": {"discount_type_meaning": "...", "discount_value_meaning": "...", "fixed_amount_rule": "...", "percentage_rule": "...", "violated_invariant": "...", "evidence_references": ["..."]},\n'
    '  "stage_3_arithmetic_verification": {"subtotal_observed": "<Decimal>", "discount_value_observed": "<Decimal>", "discount_type_observed": "...", "operation_expression": "...", "expected_fixed_discount": "<Decimal>", "observed_computed_discount": "<Decimal>", "discount_difference": "<Decimal>", "observed_exceeds_subtotal": false, "derived_calculation_notes": ["..."]},\n'
    '  "stage_4_source_localization": {"file_path": "...", "class_name": "...", "method_name": "...", "line_start": 1, "line_end": 1, "defective_statement": "...", "mechanism": "...", "supporting_evidence": ["..."], "calculation_vs_guard_distinction": "..."},\n'
    '  "stage_5_alternative_hypotheses": [\n'
    '    {"hypothesis_id": "H1", "hypothesis": "...", "supporting_evidence": ["..."], "contradicting_evidence": ["..."], "missing_evidence": ["..."], "status": "supported | rejected | unresolved", "confidence": 0.0}\n'
    "  ],\n"
    '  "final_diagnosis": {\n'
    '    "observed_facts": [{"fact": "...", "source_reference": "...", "confidence": 0.0}],\n'
    '    "data_flow_analysis": [{"variable": "...", "origin": "...", "transformation": "...", "destination": "..."}],\n'
    '    "primary_hypothesis_id": "H3",\n'
    '    "compatible_hypothesis_ids": [],\n'
    '    "compatibility_rationale": null,\n'
    '    "primary_diagnosis": {"file_path": "...", "class_name": "...", "method_name": "...", "line_start": 1, "line_end": 1, "defective_statement": "...", "mechanism": "...", "explanation": "...", "supporting_evidence": ["..."]},\n'
    '    "business_contract_analysis": {"expected_behavior": "...", "observed_behavior": "...", "violated_invariant": "..."},\n'
    '    "contradicting_evidence": ["..."],\n'
    '    "rejected_hypothesis_ids": ["..."],\n'
    '    "rejection_reasons": {"H1": "..."},\n'
    '    "unresolved_hypothesis_ids": ["..."],\n'
    '    "additional_evidence_needed": {"H2": ["..."]},\n'
    '    "confidence": 0.0,\n'
    '    "decision": "DIAGNOSIS_CONFIDENT | DIAGNOSIS_UNCERTAIN"\n'
    "  }\n"
    "}"
)

V22_STRUCTURED_USER_PREFIX: str = (
    "Diagnose the failing software behavior under `CONDITION_A_PLUS_V2` using contract `v2.2-diagnostic-contract`.\n"
    "Use ONLY the frozen evidence below:\n"
    "- Stage 1: State directly observed source-derived and runtime-observed facts with exact grounded references.\n"
    "- Stage 2: State expected coupon business rules and violated invariant from supplied model/schema evidence.\n"
    "- Stage 3: Verify exact inputs (`subtotal`, `discount_value`, `discount_type`), operation (`operation_expression`), expected vs. observed discount, difference, and subtotal exceedance.\n"
    "- Stage 4: Provide exact `file_path`, `class_name`, `method_name`, integer `line_start`/`line_end`, `defective_statement`, `mechanism`, `supporting_evidence`, and distinguish defective math from any guard.\n"
    "- Stage 5: Test >= 3 alternative hypotheses (coupon data, upstream validation, checkout arithmetic) citing supporting, contradicting, and missing evidence; mark mutually exclusive alternatives `rejected` or `unresolved` cleanly (`supported` for at most one primary unless compatible co-factors are justified).\n"
    "- Stage 6: Populate self-contained `primary_diagnosis` localization fields (`file_path`, `class_name`, `method_name`, `line_start`, `line_end`, `defective_statement`, `mechanism`, `supporting_evidence`), causal mechanism linking arithmetic defect -> invariant violation -> observed failure, and exact Stage 5-aligned falsification summary (`rejected_hypothesis_ids`, `rejection_reasons`, `unresolved_hypothesis_ids`, `additional_evidence_needed`).\n"
    "DIAGNOSTIC-ONLY MODE: Do not emit patches or replacement code.\n\n"
)


class V22PromptPayload(BaseModel):
    """Immutable v2.2 structured prompt payload paired with SHA-256 provenance."""

    model_config = ConfigDict(frozen=True)

    prompt_version: str = V22_PROMPT_VERSION
    contract_version: str = CONTRACT_VERSION_V22
    context_sha256: str
    system_prompt: str
    user_prompt: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    combined_prompt_sha256: str
    estimated_total_tokens: int
    context_bytes_identical: bool = True


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_v22_protocol_prompts(
    frozen_context: FrozenHistoricalContextArtifact,
) -> V22PromptPayload:
    """Build v2.2 structured prompts embedding the unmodified frozen Prompt 20 context bytes."""
    if frozen_context.context_sha256 != PROMPT20_EXPECTED_CONTEXT_SHA256:
        raise ValueError(
            f"Refusing v2.2 prompt construction: context_sha256 {frozen_context.context_sha256} != {PROMPT20_EXPECTED_CONTEXT_SHA256}"
        )
    if _sha256_text(frozen_context.context_text) != PROMPT20_EXPECTED_CONTEXT_SHA256:
        raise ValueError("Frozen context_text failed SHA-256 verification.")

    sys_prompt = V22_STRUCTURED_SYSTEM_PROMPT
    usr_prompt = V22_STRUCTURED_USER_PREFIX + frozen_context.context_text
    verify_no_ground_truth_leak(sys_prompt)
    verify_no_ground_truth_leak(usr_prompt)
    verify_a_plus_exclusions(usr_prompt)

    combined = sys_prompt + "\n---\n" + usr_prompt
    est_tokens = len(combined.split())
    return V22PromptPayload(
        context_sha256=frozen_context.context_sha256,
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        system_prompt_sha256=_sha256_text(sys_prompt),
        user_prompt_sha256=_sha256_text(usr_prompt),
        combined_prompt_sha256=_sha256_text(combined),
        estimated_total_tokens=est_tokens,
        context_bytes_identical=True,
    )
