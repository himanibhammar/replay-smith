"""Immutable historical context loader for controlled diagnostic protocol experiments."""

import hashlib
import json
from pathlib import Path
import re
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from replaysmith.engine.repair.diagnostic.context_builder import (
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)
from replaysmith.engine.repair.diagnostic.models import EvidenceCondition, EvidencePackage
from replaysmith.engine.repair.repository_intelligence.context_retriever import _estimate_tokens

PROMPT20_EXPECTED_CONTEXT_SHA256 = "d42f2af48cb7fdd5179b44be4a4c6c0074decef0839f56e67f783f093e7ae6b6"
PROMPT20_EXPECTED_USER_PROMPT_SHA256 = "13dd98e75118838e29b1a12f1c3e78925fae5b6eeb99cb929a97e957a0420256"
PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256 = "2f973107619787d0d4d9083cbf3927bc66872bf1affc3ca9b78e900cf6d321e9"
PROMPT20_EXPECTED_ESTIMATED_TOKENS = 3863

PROMPT20_USER_PROMPT_PREFIX = (
    "Analyze the failing software behavior under Evidence Condition CONDITION_A_PLUS_V2 "
    "and return ONLY the structured JSON diagnosis schema.\n"
    "Remember: DIAGNOSTIC-ONLY MODE. Do not output patches, unified diffs, or code edits. "
    "Clearly cite supplied references and state any missing evidence.\n\n"
)

_CODE_LINE_NUM_RE = re.compile(r"^\s*(\d+): ")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_supplied_files_lines_from_context(context_text: str) -> Dict[str, List[int]]:
    """Recover exact supplied file line numbers directly from the frozen context text."""
    lines_by_file: Dict[str, List[int]] = {
        "demo-shop/src/demo_shop/services/checkout_service.py": [],
        "demo-shop/src/demo_shop/models/coupon.py": [],
        "demo-shop/src/demo_shop/schemas/coupon.py": [],
        "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py": [],
    }
    current_key: Optional[str] = None
    in_code_block = False

    for line in context_text.splitlines():
        if line.startswith("--- Target File Imports") or line.startswith("--- Target Class Init & Method Source"):
            current_key = "demo-shop/src/demo_shop/services/checkout_service.py"
            in_code_block = False
            continue
        if line.startswith("# demo-shop/src/demo_shop/models/coupon.py"):
            current_key = "demo-shop/src/demo_shop/models/coupon.py"
            in_code_block = False
            continue
        if line.startswith("# demo-shop/src/demo_shop/schemas/coupon.py"):
            current_key = "demo-shop/src/demo_shop/schemas/coupon.py"
            in_code_block = False
            continue
        if line.startswith("- Relevant Synthesized Regression Assertions"):
            current_key = "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
            in_code_block = False
            continue
        if line.startswith("=== CONDITION A+"):
            current_key = None
            in_code_block = False
            continue
        if line.startswith("--- AP-"):
            current_key = None
            in_code_block = False
            continue

        if current_key is not None and line.strip().startswith("```python"):
            in_code_block = True
            continue
        if in_code_block and line.strip() == "```":
            in_code_block = False
            continue
        if in_code_block and current_key is not None:
            m = _CODE_LINE_NUM_RE.match(line)
            if m:
                lines_by_file[current_key].append(int(m.group(1)))

    return {k: sorted(set(v)) for k, v in lines_by_file.items() if v}


class FrozenHistoricalContextArtifact(BaseModel):
    """Immutable Prompt 20 CONDITION_A_PLUS_V2 evidence bundle and verified SHA-256 provenance."""

    model_config = ConfigDict(frozen=True)

    source_manifest_path: str
    source_manifest_sha256: str
    verified_manifest_ids: List[str] = Field(default_factory=list)
    experiment_id: str
    suite_id: str
    condition: EvidenceCondition
    system_prompt_text: str
    baseline_user_prompt_text: str
    context_text: str
    system_prompt_sha256: str
    context_sha256: str
    baseline_user_prompt_sha256: str
    baseline_combined_prompt_sha256: str
    estimated_context_tokens: int
    evidence_package: EvidencePackage


def load_frozen_prompt20_context(
    repo_root: Path,
    *,
    manifest_path: Optional[Path] = None,
) -> FrozenHistoricalContextArtifact:
    """
    Load and strictly verify the exact persisted Prompt 20 CONDITION_A_PLUS_V2 context.

    Does NOT call DiagnosticContextBuilder.build() and does NOT read live
    storage/benchmarks/localization/loc_demoshop_bug001_report.json.
    Raises ValueError immediately if any expected hash or structure check fails.
    """
    root = Path(repo_root).resolve()
    if manifest_path is not None:
        candidate_paths = [Path(manifest_path).resolve()]
        if not candidate_paths[0].exists():
            raise FileNotFoundError(f"Specified Prompt 20 manifest not found: {candidate_paths[0]}")
    else:
        exp_dir = root / "storage" / "workflows" / "repair" / "diagnostic_experiments"
        candidate_paths = sorted(exp_dir.glob("diag_condition_a_plus_v2_*.json"))
        if not candidate_paths:
            raise FileNotFoundError(f"No Prompt 20 CONDITION_A_PLUS_V2 manifests found in {exp_dir}")

    verified_records: List[tuple[Path, str, dict, str, str, str, str]] = []
    mismatch_reasons: List[str] = []

    for cand in candidate_paths:
        raw_bytes = cand.read_bytes()
        manifest_sha = hashlib.sha256(raw_bytes).hexdigest()
        data = json.loads(raw_bytes.decode("utf-8"))

        sys_text = data.get("system_prompt_text")
        usr_text = data.get("user_prompt_text")
        if not isinstance(sys_text, str) or not isinstance(usr_text, str):
            mismatch_reasons.append(f"{cand.name}: missing system_prompt_text or user_prompt_text")
            continue
        if not usr_text.startswith(PROMPT20_USER_PROMPT_PREFIX):
            mismatch_reasons.append(f"{cand.name}: user_prompt_text missing exact Prompt 20 header prefix")
            continue

        ctx_text = usr_text[len(PROMPT20_USER_PROMPT_PREFIX):]
        recomputed_ctx_sha = _sha256_text(ctx_text)
        recomputed_usr_sha = _sha256_text(usr_text)
        recomputed_sys_sha = _sha256_text(sys_text)
        recomputed_comb_sha = _sha256_text(sys_text + "\n---\n" + usr_text)

        if (
            recomputed_ctx_sha != PROMPT20_EXPECTED_CONTEXT_SHA256
            or data.get("context_sha256") != PROMPT20_EXPECTED_CONTEXT_SHA256
        ):
            mismatch_reasons.append(
                f"{cand.name}: context_sha256 mismatch (recomputed={recomputed_ctx_sha}, recorded={data.get('context_sha256')})"
            )
            continue
        if (
            recomputed_usr_sha != PROMPT20_EXPECTED_USER_PROMPT_SHA256
            or data.get("prompt_sha256") != PROMPT20_EXPECTED_USER_PROMPT_SHA256
        ):
            mismatch_reasons.append(
                f"{cand.name}: user_prompt_sha256 mismatch (recomputed={recomputed_usr_sha}, recorded={data.get('prompt_sha256')})"
            )
            continue
        if (
            recomputed_comb_sha != PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
            or data.get("combined_prompt_sha256") != PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
        ):
            mismatch_reasons.append(
                f"{cand.name}: combined_prompt_sha256 mismatch (recomputed={recomputed_comb_sha}, recorded={data.get('combined_prompt_sha256')})"
            )
            continue

        verified_records.append(
            (cand, manifest_sha, data, ctx_text, recomputed_sys_sha, recomputed_usr_sha, recomputed_comb_sha)
        )

    if not verified_records:
        raise ValueError(
            "Unable to verify any Prompt 20 CONDITION_A_PLUS_V2 manifest matching all three expected SHA-256 hashes: "
            + "; ".join(mismatch_reasons)
        )

    # Confirm all matching historical manifests share the exact identical context & prompt bytes
    chosen_cand, chosen_sha, chosen_data, ctx_text, sys_sha, usr_sha, comb_sha = verified_records[0]
    for other_cand, _, other_data, other_ctx, _, _, _ in verified_records[1:]:
        if other_data["user_prompt_text"] != chosen_data["user_prompt_text"] or other_ctx != ctx_text:
            raise ValueError(f"Inconsistent Prompt 20 payload between {chosen_cand.name} and {other_cand.name}")

    verify_no_ground_truth_leak(ctx_text)
    verify_a_plus_exclusions(chosen_data["user_prompt_text"])

    supplied_files_lines = _parse_supplied_files_lines_from_context(ctx_text)
    if 128 not in supplied_files_lines.get("demo-shop/src/demo_shop/services/checkout_service.py", []):
        raise ValueError("Frozen Prompt 20 context missing expected executable line 128 in checkout_service.py")

    supplied_symbols = sorted({
        "CheckoutService.__init__",
        "CheckoutService.process_checkout",
        "CouponService.get_and_validate_coupon",
        "CartRepository.get_active_cart_for_user",
        "ProductRepository.get_by_id",
        "OrderRepository.create_order",
        "OrderRepository.add_order_item",
        "OrderRepository.get_by_id",
        "CheckoutService.format_order_response",
        "DemoShopSettings.bug_mode",
        "DemoShopSettings.tax_rate",
        "Coupon.code",
        "Coupon.discount_type",
        "Coupon.discount_value",
        "CouponResponse.discount_type",
        "CouponResponse.discount_value",
    })
    allowed_refs = [
        "checkout_service.py",
        "CheckoutService.process_checkout",
        "POST /api/v1/checkout",
        "HTTP 500",
        "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
        "discount_amount <= subtotal",
        "Observed Failure Message",
        "Failing Business Invariant",
        "target imports",
        "CouponService.get_and_validate_coupon",
        "OrderRepository",
        "models/coupon.py",
        "schemas/coupon.py",
        "nec_report_bug001",
        "loc_98eef7eb6a39",
        "synth-a19f00f2eb",
        "test_regression_4e25e5bb",
        "flat200",
        "4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
        "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        "observed runtime",
        "necessity map",
        "localization",
        "regression assertion",
        "ap-b",
        "ap-c",
        "ap-d",
        "ap-e",
        "failing_coupon_workflow.json",
        "loc_demoshop_bug001_report.json",
        "provenance",
        "line mapping",
        "apply-coupon",
        "trigger (index 3)",
        "symptom (index 4)",
    ]

    est_tokens = _estimate_tokens(chosen_data["system_prompt_text"] + "\n" + chosen_data["user_prompt_text"])
    if est_tokens != PROMPT20_EXPECTED_ESTIMATED_TOKENS:
        raise ValueError(
            f"Unexpected estimated token count for frozen Prompt 20 prompt: {est_tokens} != {PROMPT20_EXPECTED_ESTIMATED_TOKENS}"
        )

    evidence_pkg = EvidencePackage(
        condition=EvidenceCondition.CONDITION_A_PLUS_V2,
        condition_label="Frozen Prompt 20 CONDITION_A_PLUS_V2 (immutable)",
        source_revision=str(chosen_data.get("source_revision", "main")),
        system_prompt=chosen_data["system_prompt_text"],
        user_prompt=chosen_data["user_prompt_text"],
        context_text=ctx_text,
        system_prompt_sha256=sys_sha,
        user_prompt_sha256=usr_sha,
        context_sha256=PROMPT20_EXPECTED_CONTEXT_SHA256,
        combined_prompt_sha256=comb_sha,
        estimated_tokens=est_tokens,
        supplied_files_lines=supplied_files_lines,
        supplied_symbols=supplied_symbols,
        allowed_source_references=allowed_refs,
        cleanroom_verified=True,
        supplied_artifacts_summary={
            "frozen_source_manifest_id": chosen_data["experiment_id"],
            "frozen_source_suite_id": chosen_data["suite_id"],
            "frozen_source_manifest_sha256": chosen_sha,
            "verified_manifest_ids": [d["experiment_id"] for _, _, d, *_ in verified_records],
            "target_lines": supplied_files_lines["demo-shop/src/demo_shop/services/checkout_service.py"],
        },
    )

    return FrozenHistoricalContextArtifact(
        source_manifest_path=str(chosen_cand),
        source_manifest_sha256=chosen_sha,
        verified_manifest_ids=[d["experiment_id"] for _, _, d, *_ in verified_records],
        experiment_id=str(chosen_data["experiment_id"]),
        suite_id=str(chosen_data["suite_id"]),
        condition=EvidenceCondition.CONDITION_A_PLUS_V2,
        system_prompt_text=chosen_data["system_prompt_text"],
        baseline_user_prompt_text=chosen_data["user_prompt_text"],
        context_text=ctx_text,
        system_prompt_sha256=sys_sha,
        context_sha256=PROMPT20_EXPECTED_CONTEXT_SHA256,
        baseline_user_prompt_sha256=usr_sha,
        baseline_combined_prompt_sha256=comb_sha,
        estimated_context_tokens=est_tokens,
        evidence_package=evidence_pkg,
    )
