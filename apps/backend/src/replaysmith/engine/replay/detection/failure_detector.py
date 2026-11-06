"""Generic failure detector classifying replay failures and generating empirical signatures."""

import logging
from typing import List, Optional
from urllib.parse import urlparse

from replaysmith.engine.replay.detection.failure_fingerprint import FailureFingerprintEngine
from replaysmith.engine.replay.models.failure_signature import FailureCategory, FailureSignature
from replaysmith.engine.replay.models.interaction_result import InteractionStatus, ReplayInteractionResult

logger = logging.getLogger("replaysmith.replay.failure_detector")

# Indicators of business invariant and financial calculation defects
BUSINESS_INVARIANT_KEYWORDS = {
    "calculation failure",
    "exceeds cart subtotal",
    "ledger integrity",
    "invariant",
    "negative balance",
    "bug-001",
    "oversell",
    "stock exhausted",
    "discount exceeds",
}


class FailureDetector:
    """Inspects replay execution evidence to categorize defects and generate empirical failure signatures."""

    @classmethod
    def detect_failure(
        cls,
        interaction_results: List[ReplayInteractionResult],
        target_bug_hint: Optional[str] = None,
    ) -> Optional[FailureSignature]:
        """
        Analyze sequential interaction results to identify the primary failure and build its signature.
        """
        failing_result: Optional[ReplayInteractionResult] = None

        # Locate the first non-successful interaction
        for res in interaction_results:
            if res.status in (InteractionStatus.FAILED, InteractionStatus.BLOCKED):
                failing_result = res
                break
            if res.actual_status_code and res.actual_status_code >= 400:
                failing_result = res
                break

        if not failing_result:
            return None

        status_code = failing_result.actual_status_code
        err_detail = failing_result.error_detail or ""
        err_class = failing_result.error_classification or ""

        # 1. Categorize Failure
        category = FailureCategory.UNKNOWN

        if err_class in ("CONNECTION_FAILURE", "REQUEST_TIMEOUT", "TRANSPORT_ERROR"):
            category = FailureCategory.TRANSPORT
        elif err_class in ("SECURITY_VIOLATION", "REDIRECT_SECURITY_VIOLATION"):
            category = FailureCategory.INFRASTRUCTURE
        elif status_code in (401, 403):
            category = FailureCategory.AUTHENTICATION
        elif status_code in (502, 503, 504):
            category = FailureCategory.INFRASTRUCTURE
        elif status_code == 500:
            # Check if 500 error represents an internal business invariant or financial calculation failure
            detail_lower = err_detail.lower()
            if any(kw in detail_lower for kw in BUSINESS_INVARIANT_KEYWORDS):
                category = FailureCategory.BUSINESS_INVARIANT
            else:
                category = FailureCategory.APPLICATION_EXCEPTION
        elif status_code and status_code >= 400:
            category = FailureCategory.HTTP_PROTOCOL

        # 2. Compute Stable Failure Fingerprint
        parsed_url = urlparse(failing_result.actual_url)
        path = parsed_url.path or "/"

        fingerprint = FailureFingerprintEngine.compute_fingerprint(
            status_code=status_code or 0,
            method=failing_result.actual_method,
            path_or_url=path,
            step_index=failing_result.sequence_index,
            error_message=err_detail,
        )

        notes = [
            f"Observed on interaction sequence {failing_result.sequence_index} ({failing_result.actual_method} {path})",
            f"Status: {status_code or 'N/A'}, Category: {category.value}",
        ]
        if target_bug_hint and target_bug_hint.lower() in err_detail.lower():
            notes.append(f"Matched target defect hint: '{target_bug_hint}'")

        evidence = {
            "actual_status_code": status_code,
            "actual_method": failing_result.actual_method,
            "actual_url": failing_result.actual_url,
            "error_classification": err_class,
            "sanitized_headers": failing_result.sanitized_response_headers,
            "response_body_summary": failing_result.response_body_summary,
        }

        return FailureSignature(
            failure_category=category,
            http_status=status_code,
            error_category=err_class,
            sanitized_error_message=err_detail,
            failing_interaction_id=failing_result.interaction_id,
            sequence_index=failing_result.sequence_index,
            fingerprint=fingerprint,
            evidence=evidence,
            reproducibility_notes=notes,
        )
