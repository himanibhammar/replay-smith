"""Unit tests for root-cause hypotheses, repair planning, independent review, and candidate selection."""

import pytest

from replaysmith.engine.repair.models import CandidateValidationStatus, PatchCandidate, PatchValidationResult
from replaysmith.engine.repair.reasoning.models import (
    EvidenceCategory,
    EvidenceReference,
    RepairHypothesis,
    RepairPlan,
)
from replaysmith.engine.repair.reviewer.candidate_selector import CandidateSelector
from replaysmith.engine.repair.reviewer.models import PatchReviewResult, ReviewDecision
from replaysmith.engine.repair.reviewer.patch_reviewer import PatchReviewer


def test_hypothesis_schema_and_evidence_categories():
    hyp = RepairHypothesis(
        hypothesis_id="hyp_001",
        root_cause_description="Coupon multiplier incorrectly applied to fixed-amount discounts.",
        suspected_source_locations=[{"file_path": "checkout_service.py", "line": 134, "ochiai": 1.0}],
        supporting_evidence=[
            EvidenceReference(
                source="ReplayDD",
                reference_id="req_4",
                category=EvidenceCategory.OBSERVED_FACT,
                description="Status 500 occurred during coupon application.",
            ),
            EvidenceReference(
                source="Ochiai",
                reference_id="line_134",
                category=EvidenceCategory.STATIC_INFERENCE,
                description="Top-ranked suspicious statement with score 1.0.",
            ),
        ],
        expected_business_behavior="Deduct exact coupon value once.",
        actual_observed_behavior="Deducted coupon value multiplied by item count.",
        confidence_level=0.9,
        confidence_rationale="Empirically confirmed by synthesized regression assertion and spectrum.",
        proposed_correction="Remove item quantity multiplier from fixed discount calculation.",
    )

    assert hyp.hypothesis_id == "hyp_001"
    assert hyp.supporting_evidence[0].category == EvidenceCategory.OBSERVED_FACT
    assert hyp.supporting_evidence[1].category == EvidenceCategory.STATIC_INFERENCE


def test_repair_plan_schema():
    hyp = RepairHypothesis(
        hypothesis_id="hyp_002",
        root_cause_description="Test defect",
        expected_business_behavior="Success",
        actual_observed_behavior="Failure",
        confidence_rationale="Observed in logs",
        proposed_correction="Fix calculation",
    )

    plan = RepairPlan(
        plan_id="plan_001",
        hypothesis_id=hyp.hypothesis_id,
        hypothesis=hyp,
        exact_intended_behavior="Establish financial discount invariant.",
        proposed_modification="Update line 134 to use fixed subtraction.",
        files_expected_to_change=["checkout_service.py"],
        tests_required_to_validate=["test_regression.py"],
    )

    assert plan.plan_id == "plan_001"
    assert plan.files_expected_to_change == ["checkout_service.py"]


@pytest.mark.asyncio
async def test_patch_reviewer_rejection_of_test_tampering():
    reviewer = PatchReviewer()
    tampered_candidate = PatchCandidate(
        candidate_id="cand_tampered",
        repair_id="rep_test",
        unified_diff="""--- a/tests/test_checkout.py
+++ b/tests/test_checkout.py
@@ -10,1 +10,1 @@
-    assert resp.status_code == 200
+    assert True
""",
        hypothesis="Bypass failing check",
    )

    review_result = await reviewer.review_patch(tampered_candidate)
    assert review_result.decision == ReviewDecision.REJECT
    assert review_result.bypasses_tests is True
    assert "attempts to modify test files" in review_result.explanation


@pytest.mark.asyncio
async def test_patch_reviewer_deterministic_minimal_patch():
    reviewer = PatchReviewer()
    clean_candidate = PatchCandidate(
        candidate_id="cand_clean",
        repair_id="rep_test",
        unified_diff="""--- a/src/demo_shop/services/checkout_service.py
+++ b/src/demo_shop/services/checkout_service.py
@@ -134,1 +134,1 @@
-        discount_amount = coupon.amount * total_items
+        discount_amount = coupon.amount
""",
        hypothesis="Fix fixed discount",
    )

    review_result = await reviewer.review_patch(clean_candidate)
    assert review_result.decision == ReviewDecision.APPROVE
    assert review_result.is_minimal is True
    assert review_result.minimality_score >= 0.8


def test_candidate_selector_rubric():
    cand_a = PatchCandidate(
        candidate_id="cand_pass",
        repair_id="rep_test",
        unified_diff="--- a/checkout_service.py\n+++ b/checkout_service.py\n@@ -1,1 +1,1 @@\n- x\n+ y\n",
        hypothesis="Good patch",
    )
    val_a = PatchValidationResult(
        candidate_id="cand_pass",
        repair_id="rep_test",
        validation_status=CandidateValidationStatus.VALIDATED,
        regression_passed=True,
        existing_suite_passed=True,
        financial_invariants_passed=True,
    )
    rev_a = PatchReviewResult(
        review_id="rev_a",
        candidate_id="cand_pass",
        decision=ReviewDecision.APPROVE,
        explanation="Approved",
    )

    score_a = CandidateSelector.score_candidate(cand_a, val_a, rev_a)
    assert score_a.is_eligible is True
    assert score_a.overall_score >= 100.0

    # Ineligible candidate failing regression
    cand_b = PatchCandidate(
        candidate_id="cand_fail",
        repair_id="rep_test",
        unified_diff="--- a/checkout_service.py\n+++ b/checkout_service.py\n@@ -1,1 +1,1 @@\n- a\n+ b\n",
        hypothesis="Bad patch",
    )
    val_b = PatchValidationResult(
        candidate_id="cand_fail",
        repair_id="rep_test",
        validation_status=CandidateValidationStatus.REJECTED,
        regression_passed=False,
        existing_suite_passed=True,
        financial_invariants_passed=False,
    )

    score_b = CandidateSelector.score_candidate(cand_b, val_b, None)
    assert score_b.is_eligible is False

    # Select best
    best_cand, best_score = CandidateSelector.select_best_candidate([
        (cand_a, val_a, rev_a),
        (cand_b, val_b, None),
    ])
    assert best_cand is not None
    assert best_cand.candidate_id == "cand_pass"

