"""Validates synthesis quality and rejects weak, trivial, or misleading regression tests."""

import re
from typing import List, Optional

from replaysmith.engine.synthesis.models.synthesis_report import SynthesisQualityMetrics
from replaysmith.engine.synthesis.models.test_assertion import AssertionType
from replaysmith.engine.synthesis.models.test_case import SynthesizedTestCase
from replaysmith.engine.synthesis.models.verification import (
    BuggyFixedVerificationResult,
    VerificationOutcome,
)


class QualityValidator:
    """Evaluates synthesized tests against quality criteria, rejecting invalid tests."""

    def evaluate_quality(
        self,
        test_case: SynthesizedTestCase,
        generated_code: str,
        verification: Optional[BuggyFixedVerificationResult] = None,
    ) -> SynthesisQualityMetrics:
        """Calculate quality metrics and assign an overall test quality rating.

        Args:
            test_case: SynthesizedTestCase specification.
            generated_code: Python source code of generated test.
            verification: Optional BuggyFixedVerificationResult.

        Returns:
            SynthesisQualityMetrics instance.
        """
        reasons: List[str] = []
        is_rejected = False

        # 1. Rule 1: A test must not merely assert HTTP 500
        has_500_assert = any(
            a.assertion_type == AssertionType.HTTP_STATUS and a.expected_value == 500
            for a in test_case.assertions
        )
        if has_500_assert:
            is_rejected = True
            reasons.append("REJECTED: Test asserts HTTP 500 instead of expected correct behavior.")

        # 2. Rule 2: Must contain business or state invariants, not just status codes
        has_business_invariant = any(
            a.assertion_type in (AssertionType.BUSINESS_INVARIANT, AssertionType.FINANCIAL_LEDGER)
            for a in test_case.assertions
        )
        if not has_business_invariant:
            reasons.append("LOW: Test lacks domain business invariants, asserting only HTTP status codes.")

        # 3. Rule 3: Must not embed raw production secrets or default passwords in source code
        suspicious_secrets = ["bearer eyj", "sk-live-", "secret_api_key_"]
        has_embedded_secret = any(s in generated_code.lower() for s in suspicious_secrets)
        if "AlicePassword123!" in generated_code or "AdminPassword123!" in generated_code:
            has_embedded_secret = True
            reasons.append("REJECTED: Embedded default password string detected in generated code.")

        for line in generated_code.splitlines():
            if '"password":' in line.lower():
                if "os.environ" in line or "_require_credential" in line or "target_admin_password" in line.lower() or any(p in line for p in ("PSEUDO_", "None", "''", '""')):
                    continue
                if re.search(r'"password":\s*["\'](?!PSEUDO_)[^"\']+["\']', line, re.IGNORECASE):
                    has_embedded_secret = True
                    break
        if has_embedded_secret:
            is_rejected = True
            if "REJECTED: Embedded default password string detected in generated code." not in reasons:
                reasons.append("REJECTED: Real unredacted credentials or tokens detected in generated code.")

        # 4. Invariant coverage score
        total_assertions = len(test_case.assertions)
        invariant_assertions = sum(
            1 for a in test_case.assertions
            if a.assertion_type in (AssertionType.BUSINESS_INVARIANT, AssertionType.FINANCIAL_LEDGER, AssertionType.STATE_INTEGRITY)
        )
        invariant_coverage = round(invariant_assertions / max(1, total_assertions), 2)

        # 5. Interaction coverage ratio
        total_steps = len(test_case.steps)
        interaction_coverage = 1.0 if total_steps > 0 else 0.0

        # 6. Dynamic rebinding coverage
        rebinding_steps = sum(1 for s in test_case.steps if s.rebound_parameters or s.extracted_variables)
        rebinding_coverage = round(rebinding_steps / max(1, total_steps), 2)

        # 7. Verification results evaluation
        discriminating = False
        flakiness = 0.0
        if verification:
            discriminating = verification.is_discriminating
            flakiness = verification.flakiness_score

            if verification.outcome == VerificationOutcome.FALSE_PASS:
                is_rejected = True
                reasons.append("REJECTED: Test passes on buggy variant; fails to detect regression.")
            elif verification.outcome == VerificationOutcome.FALSE_FAILURE:
                is_rejected = True
                reasons.append("REJECTED: Test fails on fixed variant; test specification is incorrect.")
            elif verification.outcome == VerificationOutcome.ENVIRONMENT_ERROR:
                reasons.append("LOW: Verification suffered environment or transport errors.")
            elif verification.outcome == VerificationOutcome.FLAKY:
                reasons.append(f"MEDIUM: Test exhibited flakiness score of {flakiness}.")
            elif verification.outcome == VerificationOutcome.SUCCESS:
                reasons.append("CONFIRMED: Buggy variant cleanly fails on invariant; Fixed variant passes 100%.")

        # Compute overall grade
        if is_rejected:
            grade = "REJECTED"
        elif discriminating and flakiness == 0.0 and has_business_invariant:
            grade = "HIGH"
        elif discriminating and flakiness <= 0.10:
            grade = "MEDIUM"
        else:
            grade = "LOW"

        return SynthesisQualityMetrics(
            invariant_coverage_score=invariant_coverage,
            interaction_coverage_ratio=interaction_coverage,
            dynamic_rebinding_coverage=rebinding_coverage,
            discriminating_power=discriminating,
            flakiness_score=flakiness,
            overall_quality=grade,
            quality_reasons=reasons,
        )
