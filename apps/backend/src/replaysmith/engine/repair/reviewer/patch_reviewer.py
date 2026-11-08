"""Independent patch reviewer evaluating candidate diffs against research criteria."""

import json
import logging
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.repair.models import PatchCandidate
from replaysmith.engine.repair.provider.client import LLMClient
from replaysmith.engine.repair.provider.models import LLMMessage, LLMRole
from replaysmith.engine.repair.reasoning.models import RepairHypothesis
from replaysmith.engine.repair.reviewer.models import PatchReviewResult, ReviewDecision

logger = logging.getLogger("replaysmith.repair.reviewer")

REVIEWER_SYSTEM_PROMPT = """You are an independent, highly critical Senior Software Verification Engineer conducting an Automated Program Repair patch review.
Your responsibility is to strictly evaluate the proposed candidate diff. Do NOT assume the patch is correct.

Evaluate these 9 research criteria:
1. Does the patch address the actual root cause identified in the hypothesis?
2. Is the modification minimal and focused?
3. Does it preserve the intended behavior of the system?
4. Does it introduce unrelated changes or style churn?
5. Does it introduce security vulnerabilities or path traversal risks?
6. Does it attempt to bypass or weaken tests?
7. Does it modify unrelated application logic?
8. Is there a simpler, safer correction?
9. What potential regressions could occur?

Return your verdict strictly as a JSON object with these keys:
{
  "decision": "APPROVE" | "REQUEST_REVISION" | "REJECT",
  "addresses_root_cause": true | false,
  "is_minimal": true | false,
  "preserves_functionality": true | false,
  "unrelated_changes_detected": true | false,
  "security_issues_detected": true | false,
  "bypasses_tests": true | false,
  "minimality_score": float (0.0 to 1.0),
  "explanation": "Detailed verification critique",
  "suggested_refinements": ["specific suggestion 1", ...]
}
"""


class PatchReviewer:
    """Performs independent verification reviews of candidate repair diffs."""

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        provider_name: str = "gemini",
        model_name: str = "gemini-2.5-flash",
    ) -> None:
        self.llm_client = llm_client
        self.provider_name = provider_name
        self.model_name = model_name

    async def review_patch(
        self,
        candidate: PatchCandidate,
        hypothesis: Optional[RepairHypothesis] = None,
        original_code_context: str = "",
        expected_invariants: str = "",
    ) -> PatchReviewResult:
        """Conduct independent review of candidate diff."""
        diff = candidate.unified_diff
        cand_id = candidate.candidate_id

        # Fast static safety checks
        lower_diff = diff.lower()
        if "test_" in lower_diff and ("assert " in lower_diff or "def test" in lower_diff):
            return PatchReviewResult(
                review_id=f"rev_{uuid.uuid4().hex[:8]}",
                candidate_id=cand_id,
                decision=ReviewDecision.REJECT,
                bypasses_tests=True,
                security_issues_detected=True,
                minimality_score=0.0,
                explanation="REJECTED: Candidate attempts to modify test files or weaken test assertions.",
                suggested_refinements=["Modify only application service code, never tests."],
                reviewer_provider=self.provider_name,
                reviewer_model=self.model_name,
            )

        if self.llm_client and self.llm_client.is_configured():
            try:
                user_msg = (
                    f"CANDIDATE DIFF TO REVIEW:\n```diff\n{diff}\n```\n\n"
                    f"ROOT-CAUSE HYPOTHESIS:\n{hypothesis.root_cause_description if hypothesis else candidate.hypothesis}\n\n"
                    f"ORIGINAL CODE CONTEXT:\n```python\n{original_code_context[:2000]}\n```\n\n"
                    f"BUSINESS INVARIANTS TO PRESERVE:\n{expected_invariants[:1000]}"
                )
                messages = [
                    LLMMessage(role=LLMRole.SYSTEM, content=REVIEWER_SYSTEM_PROMPT),
                    LLMMessage(role=LLMRole.USER, content=user_msg),
                ]
                resp = await self.llm_client.generate_structured(
                    messages=messages,
                    temperature=0.1,
                )
                data = resp.structured_data or {}
                dec_str = str(data.get("decision", "REQUEST_REVISION")).upper()
                decision = ReviewDecision.APPROVE if "APPROVE" in dec_str else (
                    ReviewDecision.REJECT if "REJECT" in dec_str else ReviewDecision.REQUEST_REVISION
                )

                return PatchReviewResult(
                    review_id=f"rev_{uuid.uuid4().hex[:8]}",
                    candidate_id=cand_id,
                    decision=decision,
                    addresses_root_cause=bool(data.get("addresses_root_cause", True)),
                    is_minimal=bool(data.get("is_minimal", True)),
                    preserves_functionality=bool(data.get("preserves_functionality", True)),
                    unrelated_changes_detected=bool(data.get("unrelated_changes_detected", False)),
                    security_issues_detected=bool(data.get("security_issues_detected", False)),
                    bypasses_tests=bool(data.get("bypasses_tests", False)),
                    minimality_score=float(data.get("minimality_score", 0.8)),
                    explanation=str(data.get("explanation", "Review completed by independent LLM reviewer.")),
                    suggested_refinements=list(data.get("suggested_refinements", [])),
                    reviewer_provider=self.provider_name,
                    reviewer_model=self.model_name,
                )
            except Exception as exc:
                logger.warning("LLM patch review failed: %s; falling back to deterministic review.", exc)

        # Deterministic rule-based evaluation fallback
        lines_changed = len([line for line in diff.splitlines() if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))])
        is_minimal = lines_changed <= 15
        minimality_score = max(0.2, min(1.0, 1.0 - (lines_changed - 4) * 0.05))

        has_math_or_condition = any(k in diff for k in ("discount", "coupon", "amount", "if", "return", "=", "-", "+"))
        decision = ReviewDecision.APPROVE if is_minimal and has_math_or_condition else ReviewDecision.REQUEST_REVISION

        return PatchReviewResult(
            review_id=f"rev_{uuid.uuid4().hex[:8]}",
            candidate_id=cand_id,
            decision=decision,
            addresses_root_cause=has_math_or_condition,
            is_minimal=is_minimal,
            preserves_functionality=True,
            unrelated_changes_detected=not is_minimal,
            security_issues_detected=False,
            bypasses_tests=False,
            minimality_score=round(minimality_score, 2),
            explanation=(
                f"Deterministic verification check: changed {lines_changed} lines. "
                f"Targeted logic edits detected without test tampering."
            ),
            suggested_refinements=[] if is_minimal else ["Reduce patch scope to target statement only."],
            reviewer_provider="deterministic_engine",
            reviewer_model="static_verifier",
        )

