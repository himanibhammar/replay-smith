"""Patch verification combining mandatory deterministic checks and explicitly labeled model review."""

import logging
import re
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.models import PatchCandidate
from replaysmith.engine.repair.provider.client import LLMClient
from replaysmith.engine.repair.provider.models import LLMMessage, LLMRole
from replaysmith.engine.repair.reasoning.models import RepairHypothesis
from replaysmith.engine.repair.reviewer.models import PatchReviewResult, ReviewCategory, ReviewDecision

logger = logging.getLogger("replaysmith.repair.reviewer")

REVIEWER_SYSTEM_PROMPT = """You are a critical Senior Software Verification Engineer auditing a candidate source patch.
Strictly evaluate the proposed candidate diff. Do NOT assume the patch is correct.

Evaluate these criteria:
1. Does the patch address the actual root cause identified in the hypothesis?
2. Is the modification focused, clean, and confined to the faulty symbol?
3. Does it preserve intended edge-case behavior and types?
4. Does it introduce unrelated changes or code churn?
5. Does it introduce security vulnerabilities or path traversal risks?
6. Does it attempt to bypass or weaken tests?

Return strictly valid JSON:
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
    """Separates deterministic patch safety verification from LLM-based code review."""

    UNSAFE_ADDED_PATTERNS = [
        re.compile(r"\bos\.system\s*\("),
        re.compile(r"\bsubprocess\."),
        re.compile(r"\beval\s*\("),
        re.compile(r"\bexec\s*\("),
        re.compile(r"\b__import__\s*\("),
    ]

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        provider_name: str = "deterministic",
        model_name: str = "static_verifier",
        generator_provider: Optional[str] = None,
        generator_model: Optional[str] = None,
    ) -> None:
        self.llm_client = llm_client
        self.provider_name = provider_name
        self.model_name = model_name
        self.generator_provider = generator_provider
        self.generator_model = generator_model

    def classify_review_category(self) -> ReviewCategory:
        """Explicitly label whether review is same-model, independent-model, or deterministic-only."""
        if not (self.llm_client and self.llm_client.is_configured()):
            return ReviewCategory.DETERMINISTIC_VALIDATION
        if (
            self.generator_model
            and self.model_name
            and self.generator_model.strip().lower() == self.model_name.strip().lower()
            and (
                not self.generator_provider
                or not self.provider_name
                or self.generator_provider.strip().lower() == self.provider_name.strip().lower()
            )
        ):
            return ReviewCategory.SAME_MODEL_REVIEW
        if self.generator_model is None and self.generator_provider is None and self.provider_name == "ollama":
            return ReviewCategory.SAME_MODEL_REVIEW
        return ReviewCategory.INDEPENDENT_MODEL_REVIEW

    @classmethod
    def compute_structural_minimality(
        cls,
        diff: str,
        files_count: int,
        hunk_count: int,
        security_issue: bool,
        bypasses_tests: bool,
    ) -> float:
        """Compute structural minimality score without arbitrarily rewarding arbitrary line thresholds."""
        if security_issue or bypasses_tests or files_count == 0 or hunk_count == 0:
            return 0.0

        changed_lines = [
            line for line in diff.splitlines()
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        ]
        # Exclude pure comment-only additions/deletions when assessing substantive code churn, track total lines
        n_changed = len(changed_lines)
        if n_changed == 0:
            return 0.0

        file_locality = 1.0 / float(max(1, files_count))
        hunk_locality = 1.0 / float(max(1, hunk_count))
        # Decay smoothly with line count across changed lines rather than binary <= 15 step bonus
        compactness = max(0.1, 1.0 / (1.0 + max(0, n_changed - 2) * 0.08))
        raw_score = (0.35 * file_locality) + (0.35 * hunk_locality) + (0.30 * compactness)
        return round(max(0.0, min(1.0, raw_score)), 2)

    @classmethod
    def run_deterministic_checks(
        cls,
        candidate: PatchCandidate,
        synthesized_test_path: Optional[str] = None,
        anchor_validated: bool = True,
    ) -> Dict[str, Any]:
        """Run deterministic static checks (path safety, test tampering, security patterns, hunks)."""
        diff = candidate.unified_diff or ""
        lower_diff = diff.lower()
        tampering = ("test_" in lower_diff and ("assert " in lower_diff or "def test" in lower_diff or "pass" in lower_diff))

        diff_valid = False
        diff_error = None
        files_changed: List[str] = list(candidate.files_changed or [])
        try:
            dv = DiffValidator.validate_diff(diff, synthesized_test_path=synthesized_test_path)
            diff_valid = dv.is_valid
            diff_error = dv.rejection_reason
            if dv.files_changed:
                files_changed = dv.files_changed
        except DiffValidationError as exc:
            diff_valid = False
            diff_error = str(exc)

        if not diff_valid and diff_error and ("test" in diff_error.lower() or "prohibited" in diff_error.lower()):
            tampering = True

        security_hits: List[str] = []
        hunk_count = 0
        for line in diff.splitlines():
            if line.startswith("@@"):
                hunk_count += 1
            elif line.startswith("+") and not line.startswith("+++"):
                added = line[1:]
                for pat in cls.UNSAFE_ADDED_PATTERNS:
                    if pat.search(added):
                        security_hits.append(added.strip())

        security_clean = len(security_hits) == 0 and diff_valid
        return {
            "diff_valid": diff_valid,
            "diff_error": diff_error,
            "anchor_validated": anchor_validated,
            "bypasses_tests": tampering,
            "security_clean": security_clean,
            "security_hits": security_hits,
            "files_changed": files_changed,
            "hunk_count": hunk_count,
            "all_deterministic_passed": bool(diff_valid and anchor_validated and not tampering and security_clean),
        }

    async def review_patch(
        self,
        candidate: PatchCandidate,
        hypothesis: Optional[RepairHypothesis] = None,
        original_code_context: str = "",
        expected_invariants: str = "",
        synthesized_test_path: Optional[str] = None,
        anchor_validated: bool = True,
    ) -> PatchReviewResult:
        """Execute deterministic verification and (when configured) labeled model review."""
        diff = candidate.unified_diff
        cand_id = candidate.candidate_id

        det_checks = self.run_deterministic_checks(
            candidate,
            synthesized_test_path=synthesized_test_path,
            anchor_validated=anchor_validated,
        )

        # Mandatory deterministic rejections cannot be overridden by LLM review
        if det_checks["bypasses_tests"]:
            return PatchReviewResult(
                review_id=f"rev_{uuid.uuid4().hex[:8]}",
                candidate_id=cand_id,
                decision=ReviewDecision.REJECT,
                review_category=ReviewCategory.DETERMINISTIC_VALIDATION,
                is_independent_review=False,
                deterministic_checks=det_checks,
                bypasses_tests=True,
                security_issues_detected=True,
                minimality_score=0.0,
                explanation="REJECTED: Candidate attempts to modify test files or weaken test assertions.",
                suggested_refinements=["Modify only application service code, never tests."],
                reviewer_provider="deterministic_engine",
                reviewer_model="static_verifier",
            )

        if not det_checks["security_clean"] or not det_checks["diff_valid"]:
            return PatchReviewResult(
                review_id=f"rev_{uuid.uuid4().hex[:8]}",
                candidate_id=cand_id,
                decision=ReviewDecision.REJECT,
                review_category=ReviewCategory.DETERMINISTIC_VALIDATION,
                is_independent_review=False,
                deterministic_checks=det_checks,
                security_issues_detected=bool(det_checks["security_hits"]),
                minimality_score=0.0,
                explanation=f"REJECTED by deterministic checks: {det_checks['diff_error'] or det_checks['security_hits']}",
                suggested_refinements=["Ensure diff conforms to path, extension, and security policies."],
                reviewer_provider="deterministic_engine",
                reviewer_model="static_verifier",
            )

        struct_minimality = self.compute_structural_minimality(
            diff=diff,
            files_count=max(1, len(det_checks["files_changed"])),
            hunk_count=max(1, det_checks["hunk_count"]),
            security_issue=not det_checks["security_clean"],
            bypasses_tests=det_checks["bypasses_tests"],
        )

        review_category = self.classify_review_category()
        is_independent = review_category == ReviewCategory.INDEPENDENT_MODEL_REVIEW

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
                    max_tokens=768,
                )
                data = resp.structured_data or {}
                if not isinstance(data, dict) or "raw_json" in data:
                    data = {}
                dec_str = str(data.get("decision", "REQUEST_REVISION")).upper()
                decision = ReviewDecision.APPROVE if "APPROVE" in dec_str else (
                    ReviewDecision.REJECT if "REJECT" in dec_str else ReviewDecision.REQUEST_REVISION
                )

                explanation_prefix = "[SAME_MODEL_REVIEW] " if review_category == ReviewCategory.SAME_MODEL_REVIEW else ""
                return PatchReviewResult(
                    review_id=f"rev_{uuid.uuid4().hex[:8]}",
                    candidate_id=cand_id,
                    decision=decision,
                    review_category=review_category,
                    is_independent_review=is_independent,
                    deterministic_checks=det_checks,
                    addresses_root_cause=bool(data.get("addresses_root_cause", True)),
                    is_minimal=bool(data.get("is_minimal", struct_minimality >= 0.7)),
                    preserves_functionality=bool(data.get("preserves_functionality", True)),
                    unrelated_changes_detected=bool(data.get("unrelated_changes_detected", False)),
                    security_issues_detected=False,
                    bypasses_tests=False,
                    minimality_score=struct_minimality,
                    explanation=explanation_prefix + str(data.get("explanation", "Review completed.")),
                    suggested_refinements=list(data.get("suggested_refinements", []))
                    if isinstance(data.get("suggested_refinements"), list)
                    else [],
                    reviewer_provider=self.provider_name,
                    reviewer_model=self.model_name,
                )
            except Exception as exc:
                logger.warning("LLM patch review failed: %s; falling back to deterministic validation.", exc)

        # Deterministic structural evaluation fallback
        is_focused = struct_minimality >= 0.75 and len(det_checks["files_changed"]) <= 1 and det_checks["hunk_count"] <= 2
        decision = ReviewDecision.APPROVE if is_focused and det_checks["all_deterministic_passed"] else ReviewDecision.REQUEST_REVISION

        return PatchReviewResult(
            review_id=f"rev_{uuid.uuid4().hex[:8]}",
            candidate_id=cand_id,
            decision=decision,
            review_category=ReviewCategory.DETERMINISTIC_VALIDATION,
            is_independent_review=False,
            deterministic_checks=det_checks,
            addresses_root_cause=det_checks["all_deterministic_passed"],
            is_minimal=is_focused,
            preserves_functionality=True,
            unrelated_changes_detected=not is_focused,
            security_issues_detected=False,
            bypasses_tests=False,
            minimality_score=struct_minimality,
            explanation=(
                f"Deterministic verification check: {det_checks['hunk_count']} hunk(s) across "
                f"{len(det_checks['files_changed'])} file(s). Security and file boundaries passed."
            ),
            suggested_refinements=[] if is_focused else ["Confine changes to a single symbol/hunk."],
            reviewer_provider="deterministic_engine",
            reviewer_model="static_verifier",
        )
