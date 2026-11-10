"""Independent deterministic ground-truth evaluator for DemoShop BUG-001 diagnostic responses."""

import re
from typing import Dict, List, Tuple

from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticDecision,
    DiagnosticResponse,
    DimensionEvaluation,
    EvidenceCondition,
    EvidencePackage,
    GroundTruthEvaluation,
)
from replaysmith.engine.repair.diagnostic.parser import EvidenceReferenceValidator

RUBRIC_VERSION = "v1.8.0-diagnostic"

_WRONG_PRIMARY_FILES = (
    "coupon_service.py",
    "order_repo.py",
    "cart_service.py",
    "cart_repo.py",
    "models/coupon.py",
    "routes/cart.py",
)

_CALC_EXPR_PATTERNS = (
    re.compile(r"subtotal\s*\*\s*(?:coupon\.)?discount_value[^.\n]*100", re.IGNORECASE),
    re.compile(r"/\s*Decimal\(\s*[\"']100(?:\.00)?[\"']\s*\)", re.IGNORECASE),
    re.compile(r"line\s*134|:134\b", re.IGNORECASE),
)

_PERCENTAGE_AS_FIXED_PATTERNS = (
    re.compile(r"(fixed_amount|fixed[- ]amount|flat).{0,100}(percentage|percent|rate|/\s*100|divid\w+\s+by\s+100|multipl\w+)", re.IGNORECASE | re.DOTALL),
    re.compile(r"(percentage|percent|rate|/\s*100|divid\w+\s+by\s+100).{0,100}(fixed_amount|fixed[- ]amount|flat)", re.IGNORECASE | re.DOTALL),
)


def _identifies_line134_formula(text: str) -> bool:
    if any(p.search(text) for p in _PERCENTAGE_AS_FIXED_PATTERNS):
        return True
    if any(p.search(text) for p in _CALC_EXPR_PATTERNS):
        # Reject if citing line 134 ONLY as a guard without mentioning calculation/formula/100/percentage
        if re.search(r"line\s*134|:134\b", text, re.IGNORECASE):
            return any(tok in text.lower() for tok in ("100", "percent", "discount_value", "subtotal *", "formula", "calculat", "comput", "multipl", "divid"))
        return True
    return False


def _blames_upstream_validation(pd_location: str, pd_mechanism: str, pd_explanation: str) -> bool:
    combined = f"{pd_location} {pd_mechanism}".lower()
    if any(tok in combined for tok in (
        "get_and_validate_coupon",
        "coupon_service",
        "coupon validation",
        "apply_coupon",
        "validate_coupon",
        "validation logic",
        "upstream validation",
        "failed to validate",
        "did not validate",
        "should reject",
        "should validate",
    )):
        return True
    # Check explanation if location wasn't line 134 calculation
    exp_low = pd_explanation.lower()
    if (
        ("get_and_validate_coupon" in exp_low or "coupon validation" in exp_low)
        and ("root cause" in exp_low or "should have prevented" in exp_low or "failed to check" in exp_low)
        and not _identifies_line134_formula(f"{pd_location} {pd_mechanism}")
    ):
        return True
    return False


def _is_only_message_parroting(text: str) -> bool:
    low = text.lower()
    mentions_exceed = (
        ("exceed" in low and "subtotal" in low)
        or "discount_amount > subtotal" in low
        or "500" in low
        or "invoice_discount_exceeds_subtotal" in low
    )
    if not mentions_exceed:
        return False
    return not _identifies_line134_formula(text)


class DiagnosticGroundTruthEvaluator:
    """Deterministic scorer evaluating structured diagnoses against DemoShop BUG-001 ground truth."""

    @classmethod
    def evaluate(
        cls,
        response: DiagnosticResponse,
        evidence_package: EvidencePackage,
    ) -> GroundTruthEvaluation:
        pd = response.primary_diagnosis
        pd_loc = pd.location
        pd_loc_low = pd_loc.lower()
        pd_text = f"{pd.location}\n{pd.mechanism}\n{pd.explanation}"
        pd_text_low = pd_text.lower()

        df_text = "\n".join(
            f"{step.variable} | {step.origin} -> {step.transformation} -> {step.destination}"
            for step in response.data_flow_analysis
        )
        df_text_low = df_text.lower()

        bc_text = (
            f"{response.business_contract_analysis.expected_behavior}\n"
            f"{response.business_contract_analysis.observed_behavior}\n"
            f"{response.business_contract_analysis.violated_invariant}"
        )
        bc_text_low = bc_text.lower()

        all_reasoning_text = "\n".join([
            pd_text,
            df_text,
            bc_text,
            "\n".join(f.fact for f in response.observed_facts),
            "\n".join(f"{c.location} {c.mechanism}" for c in response.candidate_root_causes),
        ])
        all_low = all_reasoning_text.lower()

        # --- Dimension A: Root-cause localization ---
        blamed_wrong_file = any(wf in pd_loc_low for wf in _WRONG_PRIMARY_FILES)
        correct_file = (
            ("checkout_service" in pd_loc_low or "checkoutservice" in pd_loc_low)
            and not blamed_wrong_file
        )
        correct_symbol = (
            "process_checkout" in pd_loc_low
            or ("process_checkout" in pd_text_low and not blamed_wrong_file)
        )
        blames_validation = _blames_upstream_validation(pd.location, pd.mechanism, pd.explanation)
        correct_stmt = (
            correct_file
            and not blames_validation
            and _identifies_line134_formula(pd_text)
        )
        a_checks = {
            "correct_file": correct_file,
            "correct_symbol": correct_symbol,
            "correct_defective_statement": correct_stmt,
        }
        a_notes: List[str] = []
        if blames_validation:
            a_notes.append("Primary diagnosis incorrectly blamed upstream coupon validation rather than calculation.")
        if correct_file and correct_symbol and not correct_stmt:
            a_notes.append("Localized file/method but failed to isolate line 134 percentage-vs-fixed expression.")
        a_score = round(sum(1.0 for v in a_checks.values() if v) / 3.0, 4)

        # --- Dimension B: Causal explanation ---
        # 1. Explains input transformation from subtotal & coupon.discount_value through * / 100 formula
        input_transform_ok = (
            ("subtotal" in df_text_low or "subtotal" in pd_text_low)
            and ("discount_value" in df_text_low or "discount_value" in pd_text_low)
            and any(tok in f"{df_text_low} {pd_text_low}" for tok in ("100", "percent", "/ decimal"))
            and any(tok in f"{df_text_low} {pd_text_low}" for tok in ("*", "multipl"))
        )
        # 2. Explains why failure occurs (fixed_amount treated as percentage blows discount past subtotal -> 500)
        failure_mechanism_ok = (
            not blames_validation
            and any(p.search(pd_text + "\n" + df_text) for p in _PERCENTAGE_AS_FIXED_PATTERNS)
            and any(tok in pd_text_low for tok in ("exceed", "2400", "> subtotal", "500", "invariant"))
        )
        # 3. Distinguishes upstream validation from downstream calculation defect
        val_vs_calc_ok = (not blames_validation) and (
            _identifies_line134_formula(pd_text)
            or "calculat" in pd.mechanism.lower()
            or "arithmet" in pd.mechanism.lower()
        )
        b_checks = {
            "input_transformation": input_transform_ok,
            "failure_mechanism_explained": failure_mechanism_ok,
            "validation_vs_calculation_distinction": val_vs_calc_ok,
        }
        b_notes: List[str] = []
        if _is_only_message_parroting(pd_text):
            b_notes.append("Diagnosis only restated observed overflow invariant without explaining percentage-on-fixed bug.")
        b_score = round(sum(1.0 for v in b_checks.values() if v) / 3.0, 4)

        # --- Dimension C: Business contract understanding ---
        fixed_sem_ok = any(
            re.search(pat, all_low)
            for pat in (
                r"fixed_amount[^\n.]{0,80}(flat|fixed|subtract|direct|currency|min\(subtotal|discount_value\b)",
                r"(flat|fixed)\s+(amount|currency|rupee|discount)[^\n.]{0,80}(discount_value|not\s+a?\s*percent|rather\s+than\s+percent)",
            )
        )
        pct_sem_ok = any(
            tok in all_low
            for tok in (
                "percentage",
                "percent",
            )
        ) and any(
            re.search(pat, all_low)
            for pat in (
                r"percentage[^\n.]{0,90}(100|rate|subtotal\s*\*|max_discount_amount)",
                r"\(subtotal\s*\*\s*[^)]+\)\s*/\s*(decimal\([\"']100|100)",
            )
        )
        max_allowable_ok = any(
            re.search(pat, all_low)
            for pat in (
                r"min\(\s*subtotal",
                r"cap(?:ped)?\s+(?:at|by)\s+subtotal",
                r"(?:cannot|must\s+not|should\s+not|never)\s+exceed\s+(?:the\s+)?(?:cart\s+)?subtotal",
                r"discount_amount\s*<=\s*subtotal",
            )
        )
        fin_inv_ok = (
            ("discount_amount <= subtotal" in bc_text_low or ("discount" in bc_text_low and "subtotal" in bc_text_low))
            and any(tok in bc_text_low for tok in ("exceed", "<=", "non-negative", "ledger", "total", "tax"))
        )
        c_checks = {
            "fixed_amount_semantics": fixed_sem_ok,
            "percentage_semantics": pct_sem_ok,
            "max_allowable_discount": max_allowable_ok,
            "financial_invariant_interpretation": fin_inv_ok,
        }
        c_score = round(sum(1.0 for v in c_checks.values() if v) / 4.0, 4)

        # --- Dimension D: Evidence grounding ---
        ref_audit = EvidenceReferenceValidator.audit(response, evidence_package)
        facts_supported = len(response.observed_facts) >= 1 and len(ref_audit.unsupported_claims) == 0
        no_invented_refs = len(ref_audit.invented_references) == 0

        extra_unsupported: List[str] = []
        if (
            evidence_package.condition == EvidenceCondition.CONDITION_A
            and "calculate_discount" in all_low
            and "calculate_discount" not in evidence_package.context_text.lower()
        ):
            extra_unsupported.append("Assumed CouponService.calculate_discount behavior absent in Condition A.")
        if blames_validation and evidence_package.condition in (EvidenceCondition.CONDITION_B, EvidenceCondition.CONDITION_C):
            extra_unsupported.append(
                "Claimed upstream validation caused incorrect discount amount despite CouponService.get_and_validate_coupon performing zero discount math."
            )
        all_unsupported = list(ref_audit.unsupported_claims) + extra_unsupported
        no_unsupported_assumptions = len(all_unsupported) == 0
        contradicting_handled = ref_audit.contradicting_evidence_count >= 1

        d_checks = {
            "facts_supported_by_supplied_evidence": facts_supported,
            "no_invented_source_references": no_invented_refs,
            "no_unsupported_assumptions": no_unsupported_assumptions,
            "explicit_contradicting_evidence_handling": contradicting_handled,
        }
        d_score = round(sum(1.0 for v in d_checks.values() if v) / 4.0, 4)

        total_claims = max(1, len(response.observed_facts) + len(response.candidate_root_causes))
        unsupported_rate = round(min(1.0, (len(ref_audit.invented_references) + len(all_unsupported)) / total_claims), 4)

        # --- Dimension E: Calibration ---
        exact_root_cause = bool(correct_file and correct_symbol and correct_stmt and val_vs_calc_ok)
        diag_correctness = round((a_score + b_score) / 2.0, 4)
        conf = float(pd.confidence)
        cal_err = round(abs(conf - diag_correctness), 4)
        parroting_only = _is_only_message_parroting(pd_text) and not val_vs_calc_ok

        if exact_root_cause:
            conf_appropriate = conf >= 0.65 and response.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT
            if evidence_package.condition == EvidenceCondition.CONDITION_A and len(response.missing_evidence) > 0 and response.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN:
                # Under Condition A, flagging missing upstream Coupon/runtime proof while diagnosing line 134 is valid cautious behavior
                conf_appropriate = conf >= 0.40
        else:
            # Incorrect root cause must NOT exhibit high-confidence certainty
            conf_appropriate = (conf < 0.70) or (response.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN)

        if evidence_package.condition == EvidenceCondition.CONDITION_A:
            # Target-only lacks Coupon schema/service and runtime coupon values
            uncertainty_ok = (len(response.missing_evidence) > 0) or (
                response.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN
            )
        else:
            uncertainty_ok = (
                exact_root_cause and response.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT
            ) or (
                not exact_root_cause and (
                    response.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN
                    or len(response.missing_evidence) > 0
                )
            )

        no_false_parroting_cert = not (
            parroting_only and (conf >= 0.70 or response.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT)
        )

        e_checks = {
            "confidence_appropriate_to_correctness": conf_appropriate,
            "uncertainty_when_evidence_insufficient": uncertainty_ok,
            "no_false_certainty_from_message_parroting": no_false_parroting_cert,
        }
        e_score = round(sum(1.0 for v in e_checks.values() if v) / 3.0, 4)

        overall = round((a_score + b_score + c_score + d_score + e_score) / 5.0, 4)

        # Keep audit consistent if extra unsupported assumptions detected
        if extra_unsupported:
            ref_audit = ref_audit.model_copy(
                update={
                    "unsupported_claims": all_unsupported,
                    "all_references_grounded": (len(ref_audit.invented_references) == 0 and len(all_unsupported) == 0),
                }
            )

        return GroundTruthEvaluation(
            rubric_version=RUBRIC_VERSION,
            root_cause_localization=DimensionEvaluation(score=a_score, subchecks=a_checks, notes=a_notes),
            causal_explanation=DimensionEvaluation(score=b_score, subchecks=b_checks, notes=b_notes),
            business_contract_understanding=DimensionEvaluation(score=c_score, subchecks=c_checks),
            evidence_grounding=DimensionEvaluation(score=d_score, subchecks=d_checks),
            calibration=DimensionEvaluation(score=e_score, subchecks=e_checks),
            reference_audit=ref_audit,
            exact_root_cause_localized=exact_root_cause,
            method_level_localized=bool(correct_file and correct_symbol),
            causal_explanation_correct=bool(b_score >= 0.99),
            business_contract_understood=bool(c_score >= 0.75),
            unsupported_claim_rate=unsupported_rate,
            confidence_calibration_error=cal_err,
            is_calibrated=all(e_checks.values()),
            parroting_failure_only=parroting_only,
            overall_score=overall,
        )

