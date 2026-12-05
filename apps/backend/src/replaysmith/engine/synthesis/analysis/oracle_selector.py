"""Selects, ranks, and prioritizes expected-behavior oracles and assertion candidates."""

import re
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.synthesis.analysis.contract_extractor import ExtractedContract
from replaysmith.engine.synthesis.models.test_assertion import (
    AssertionProvenance,
    AssertionType,
    SynthesizedAssertion,
)


class OracleSelector:
    """Prioritizes oracles based on the Section 14 evidence hierarchy."""

    def select_assertions(
        self,
        contract: ExtractedContract,
        user_assertions: Optional[List[Dict[str, Any]]] = None,
    ) -> List[SynthesizedAssertion]:
        """Select concrete synthesized assertions for a single interaction contract.

        Args:
            contract: ExtractedContract for this interaction.
            user_assertions: Optional explicit user-supplied assertions for this step.

        Returns:
            List of prioritized SynthesizedAssertion instances.
        """
        assertions: List[SynthesizedAssertion] = []
        step_idx = contract.step_index

        # 1. User-specified assertions (Highest priority: Section 14.1)
        if user_assertions:
            for u in user_assertions:
                if u.get("target_step_index", u.get("step_index")) == step_idx and u.get("expression"):
                    raw_expr = u.get("expression", "").strip()
                    py_expr = self._format_invariant_expression(raw_expr)
                    assertions.append(
                        SynthesizedAssertion(
                            assertion_id=f"assert-user-{uuid.uuid4().hex[:6]}",
                            target_step_index=step_idx,
                            assertion_type=AssertionType(u.get("assertion_type", AssertionType.BUSINESS_INVARIANT)),
                            provenance=AssertionProvenance.USER_SPECIFIED,
                            expression=py_expr,
                            expected_value=u.get("expected_value"),
                            description=u.get("description", "Explicit user-specified invariant rule."),
                            confidence=1.0,
                            source_evidence=["User explicit rule input."],
                        )
                    )

        # 2. Business invariants (Primary Regression Oracle: Section 14.4)
        # Evaluated BEFORE status codes so that financial/business invariants detect regressions
        # directly from response evidence, even when the server reports HTTP error.
        for inv in contract.business_invariants:
            py_expr = self._format_invariant_expression(inv)
            assertions.append(
                SynthesizedAssertion(
                    assertion_id=f"assert-inv-{step_idx}-{uuid.uuid4().hex[:6]}",
                    target_step_index=step_idx,
                    assertion_type=AssertionType.BUSINESS_INVARIANT,
                    provenance=AssertionProvenance.INFERRED_INVARIANT,
                    expression=py_expr,
                    expected_value=True,
                    description=f"Business invariant: {inv}",
                    confidence=0.92,
                    source_evidence=[f"Inferred business contract from {contract.description}."],
                )
            )

        # 3. Required response fields (Schema contract)
        for field in contract.required_response_fields:
            assertions.append(
                SynthesizedAssertion(
                    assertion_id=f"assert-field-{step_idx}-{field}",
                    target_step_index=step_idx,
                    assertion_type=AssertionType.RESPONSE_SCHEMA,
                    provenance=AssertionProvenance.API_CONTRACT,
                    expression=f"'{field}' in data",
                    expected_value=True,
                    description=f"Response JSON contains required field '{field}'.",
                    confidence=0.90,
                    source_evidence=[f"Schema requirement on {contract.endpoint}."],
                )
            )

        # 4. HTTP Status Code assertion (API contract)
        # Evaluated after business invariants. Strictly omit if expected status is unknown.
        expected_status = contract.expected_status_code
        if expected_status is not None and expected_status < 400:
            assertions.append(
                SynthesizedAssertion(
                    assertion_id=f"assert-status-{step_idx}",
                    target_step_index=step_idx,
                    assertion_type=AssertionType.HTTP_STATUS,
                    provenance=AssertionProvenance.API_CONTRACT,
                    expression=f"response.status_code == {expected_status}",
                    expected_value=expected_status,
                    description=f"Expected successful HTTP status {expected_status} on {contract.endpoint}.",
                    confidence=0.95,
                    source_evidence=[f"Contract specification for {contract.http_method} {contract.endpoint}."],
                )
            )

        # 5. Failure-must-not-recur (negative oracle). A >=400 baseline is the reported symptom, so no expected status
        # can be invented (see ContractExtractor); but a regression test for a bug report can still assert that the
        # reported failure does not reproduce. Uses only the recorded symptom, never a fixed-application behaviour.
        if contract.observed_failure_status is not None and not any(a.assertion_type == AssertionType.HTTP_STATUS for a in assertions):
            msg = contract.observed_failure_message
            cond = f"response.status_code == {contract.observed_failure_status}"
            if msg:
                cond += f" and {msg!r} in response.text"
            assertions.append(
                SynthesizedAssertion(
                    assertion_id=f"assert-norecur-{step_idx}",
                    target_step_index=step_idx,
                    assertion_type=AssertionType.HTTP_STATUS,
                    provenance=AssertionProvenance.INFERRED_INVARIANT,
                    expression=f"not ({cond})",
                    expected_value=True,
                    description=f"The reported failure (HTTP {contract.observed_failure_status}) must not recur on {contract.endpoint}.",
                    confidence=0.6,
                    source_evidence=["Recorded failing baseline response (symptom, not an expected value)."],
                    unresolved_limitations=["Negative oracle: any response other than the reported failure passes, "
                                            "including a different wrong one."],
                )
            )

        return assertions

    def _format_invariant_expression(self, invariant_str: str) -> str:
        """Convert a declarative invariant description into a safe python assertion expression."""
        expr = invariant_str.strip()

        # Specific known compound invariant expressions
        if expr == "discount_amount <= subtotal":
            return "'discount_amount' in data and 'subtotal' in data and float(data.get('discount_amount', 0)) <= float(data.get('subtotal', 0))"

        if expr == "discount_amount >= 0.00" or expr == "discount_amount >= 0.0":
            return "'discount_amount' in data and float(data.get('discount_amount', 0)) >= 0.0"

        if expr == "total_amount == round((subtotal - discount_amount) + tax_amount, 2)":
            return "'total_amount' in data and 'subtotal' in data and 'discount_amount' in data and 'tax_amount' in data and float(data.get('total_amount', 0)) == round((float(data.get('subtotal', 0)) - float(data.get('discount_amount', 0))) + float(data.get('tax_amount', 0)), 2)"

        if expr == "len(access_token) > 0":
            return "'access_token' in data and len(data.get('access_token', '')) > 0"

        if expr == "applied_coupon_code is not None":
            return "'applied_coupon_code' in data and data.get('applied_coupon_code') is not None"

        if expr == "applied_coupon_code == 'FLAT200'":
            return "'applied_coupon_code' in data and data.get('applied_coupon_code') == 'FLAT200'"

        if expr == "len(items) > 0":
            return "'items' in data and len(data.get('items', [])) > 0"

        if expr == "id is not None":
            return "'id' in data and data.get('id') is not None"

        # Numeric field equality or comparison: field == <float/int>
        m_num = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s*(==|<=|>=|<|>|!=)\s*([0-9]+(?:\.[0-9]+)?)$", expr)
        if m_num:
            field, op, val = m_num.groups()
            return f"'{field}' in data and float(data.get('{field}', 0)) {op} {val}"

        # String field equality: field == 'string'
        m_str = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s*(==|!=)\s*(['\"][^'\"]*['\"])$", expr)
        if m_str:
            field, op, val = m_str.groups()
            return f"'{field}' in data and data.get('{field}') {op} {val}"

        # Null check: field is not None
        m_not_null = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s+is\s+not\s+None$", expr)
        if m_not_null:
            field = m_not_null.group(1)
            return f"'{field}' in data and data.get('{field}') is not None"

        return expr
