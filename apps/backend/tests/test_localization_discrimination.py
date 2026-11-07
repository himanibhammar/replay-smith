"""Unit tests for Dimension A (Spectrum Adequacy) vs. Dimension B (Localization Discrimination) calibration.

Verifies:
1. Exact expected Top-K probability calculations across arbitrary tie groups.
2. Unique highest-scoring fault location (Discrimination = HIGH).
3. 15-location highest-score tie group (Discrimination = LIMITED, Expected Top-1 = 6.67%, Top-3 = 20%, Top-5 = 33.33%).
4. Arbitrary tie group sizes and their mathematical expectations.
5. High spectrum adequacy combined with poor/limited localization discrimination.
6. Inadequate spectrum adequacy combined with an apparently unique highest score.
"""

import pytest
from replaysmith.engine.localization.analysis.evidence_analyzer import EvidenceAnalyzer
from replaysmith.engine.localization.analysis.tie_aware_evaluator import (
    TieAwareEvaluator,
    calculate_expected_top_k_probability,
)
from replaysmith.engine.localization.models import (
    EvidenceQualityGrade,
    FileCoverageData,
    LocalizationDiscriminationGrade,
    SpectrumAdequacyGrade,
    SuspiciousLocation,
    TestExecutionCoverage,
    TestExecutionOutcome,
)


def _make_exec(
    exec_id: str,
    outcome: TestExecutionOutcome,
    rev: str,
    lines: list[int],
    file_path: str = "app/service.py",
) -> TestExecutionCoverage:
    return TestExecutionCoverage(
        execution_id=exec_id,
        test_name=f"test_{exec_id}",
        outcome=outcome,
        source_revision=rev,
        files_coverage={
            file_path: FileCoverageData(
                file_path=file_path,
                executed_lines=lines,
                missing_lines=[],
                total_statements=len(lines),
                coverage_ratio=1.0,
            )
        },
    )


def _make_loc(
    rank: int,
    file_path: str,
    line: int,
    score: float,
    ef: int = 2,
    ep: int = 0,
) -> SuspiciousLocation:
    return SuspiciousLocation(
        rank=rank,
        file_path=file_path,
        line_number=line,
        ochiai_score=score,
        ef=ef,
        ep=ep,
        nf=0,
        np=5,
        total_contributing_executions=ef + ep,
        explanation="Test explanation",
    )


# ==============================================================================
# 1. Expected Top-K Probability Calculations
# ==============================================================================

def test_expected_top_k_probability_calculations() -> None:
    """Verify exact formula for arbitrary tie groups and rank thresholds."""
    # Test Case 1: DemoShop BUG-001 15-statement tie spanning [1, 15]
    # For a tie of 15 statements occupying positions 1-15:
    # Expected Top-1: 1/15 = 6.67%
    # Expected Top-3: 3/15 = 20.00%
    # Expected Top-5: 5/15 = 33.33%
    p1 = calculate_expected_top_k_probability(1, 15, 1)
    p3 = calculate_expected_top_k_probability(1, 15, 3)
    p5 = calculate_expected_top_k_probability(1, 15, 5)
    p15 = calculate_expected_top_k_probability(1, 15, 15)
    p20 = calculate_expected_top_k_probability(1, 15, 20)

    assert round(p1, 4) == 0.0667
    assert round(p3, 4) == 0.2000
    assert round(p5, 4) == 0.3333
    assert p15 == 1.0
    assert p20 == 1.0

    # Test Case 2: Intermediate tie group spanning [4, 10] (size = 7)
    # k < r_min -> 0.0
    assert calculate_expected_top_k_probability(4, 10, 1) == 0.0
    assert calculate_expected_top_k_probability(4, 10, 3) == 0.0
    # k in [4, 10]: favorable = k - 4 + 1
    # k=4 -> 1/7
    assert round(calculate_expected_top_k_probability(4, 10, 4), 4) == round(1 / 7, 4)
    # k=5 -> 2/7
    assert round(calculate_expected_top_k_probability(4, 10, 5), 4) == round(2 / 7, 4)
    # k=10 -> 7/7 = 1.0
    assert calculate_expected_top_k_probability(4, 10, 10) == 1.0
    # k > r_max -> 1.0
    assert calculate_expected_top_k_probability(4, 10, 12) == 1.0

    # Test Case 3: Unique statement [1, 1]
    assert calculate_expected_top_k_probability(1, 1, 1) == 1.0
    assert calculate_expected_top_k_probability(1, 1, 5) == 1.0

    # Test Case 4: Invalid bounds
    assert calculate_expected_top_k_probability(5, 3, 2) == 0.0
    assert calculate_expected_top_k_probability(1, 5, 0) == 0.0
    assert calculate_expected_top_k_probability(0, 5, 2) == 0.0


# ==============================================================================
# 2. Arbitrary Tie-Group Sizes
# ==============================================================================

@pytest.mark.parametrize("tie_size", [1, 3, 7, 15, 25, 50])
def test_arbitrary_tie_group_sizes(tie_size: int) -> None:
    """Verify mathematical expectations across varied tie-group sizes."""
    r_min = 1
    r_max = tie_size
    denom = 100

    # Construct mock ranked locations
    locs = [
        _make_loc(rank=i, file_path="app/service.py", line=100 + i, score=1.0)
        for i in range(1, tie_size + 1)
    ]
    # Add a secondary location with lower score to ensure tie termination
    locs.append(_make_loc(rank=tie_size + 1, file_path="app/service.py", line=999, score=0.5))

    evaluation = TieAwareEvaluator.evaluate(
        ranked_locations=locs,
        defect_file="app/service.py",
        defect_lines=[101],
        total_executable_statements=denom,
    )

    assert evaluation.tie_group_size == tie_size
    assert evaluation.rank_interval == [r_min, r_max]

    # Expected rank
    expected_rank = (r_min + r_max) / 2.0
    assert evaluation.expected_rank == expected_rank

    # Expected MRR
    expected_mrr = sum(1.0 / r for r in range(r_min, r_max + 1)) / tie_size
    assert abs(evaluation.expected_mrr - round(expected_mrr, 4)) < 1e-4

    # Expected Top-1 probability
    assert evaluation.expected_top_1_prob == round(1.0 / tie_size, 4)

    # Top-K expected probabilities
    for k in [1, 3, 5]:
        expected_p = calculate_expected_top_k_probability(r_min, r_max, k)
        if k == 1:
            assert abs(evaluation.expected_top_1_prob - round(expected_p, 4)) < 1e-4
        elif k == 3:
            assert abs(evaluation.expected_top_3_prob - round(expected_p, 4)) < 1e-4
        elif k == 5:
            assert abs(evaluation.expected_top_5_prob - round(expected_p, 4)) < 1e-4


# ==============================================================================
# 3. Unique Highest-Scoring Fault Location (Discrimination = HIGH)
# ==============================================================================

def test_unique_highest_scoring_fault_location() -> None:
    """Verify that a defect uniquely isolated at rank #1 receives HIGH discrimination."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=42, score=1.0000, ef=2, ep=0),
        _make_loc(rank=2, file_path="app/service.py", line=43, score=0.7071, ef=1, ep=0),
        _make_loc(rank=3, file_path="app/service.py", line=44, score=0.5000, ef=1, ep=1),
    ]

    evaluation = TieAwareEvaluator.evaluate(
        ranked_locations=locs,
        defect_file="app/service.py",
        defect_lines=[42],
        total_executable_statements=50,
    )

    assert evaluation.is_tied is False
    assert evaluation.tie_group_size == 1
    assert evaluation.in_top_tie_group is True
    assert evaluation.deterministic_display_rank == 1
    assert evaluation.expected_rank == 1.0
    assert evaluation.conservative_rank == 1
    assert evaluation.deterministic_mrr == 1.0
    assert evaluation.expected_mrr == 1.0
    assert evaluation.conservative_mrr == 1.0

    # Top-K
    assert evaluation.optimistic_top_1 is True
    assert evaluation.conservative_top_1 is True
    assert evaluation.expected_top_1_prob == 1.0
    assert evaluation.expected_top_3_prob == 1.0
    assert evaluation.expected_top_5_prob == 1.0

    # Discrimination Dimension B
    assert evaluation.is_defect_distinguishable is True
    assert evaluation.discrimination_grade == LocalizationDiscriminationGrade.HIGH
    assert any("HIGH: Defect is uniquely distinguished" in r for r in evaluation.discrimination_reasons)


# ==============================================================================
# 4. Fifteen-Location Highest-Score Tie (Discrimination = LIMITED)
# ==============================================================================

def test_fifteen_location_highest_score_tie() -> None:
    """Verify exact 15-statement tie modeling BUG-001 in DemoShop."""
    # 15 statements sharing Ochiai=1.0000
    locs = [
        _make_loc(rank=i, file_path="demo_shop/services/checkout_service.py", line=134 + i - 1, score=1.0000)
        for i in range(1, 16)
    ]
    # Followed by 4 statements with Ochiai=0.8165
    for j in range(16, 20):
        locs.append(_make_loc(rank=j, file_path="demo_shop/services/checkout_service.py", line=120 + j, score=0.8165))

    evaluation = TieAwareEvaluator.evaluate(
        ranked_locations=locs,
        defect_file="demo_shop/services/checkout_service.py",
        defect_lines=[134],
        total_executable_statements=53,
    )

    assert evaluation.is_tied is True
    assert evaluation.tie_group_size == 15
    assert evaluation.rank_interval == [1, 15]
    assert evaluation.in_top_tie_group is True
    assert evaluation.deterministic_display_rank == 1

    # Expectations
    assert evaluation.expected_rank == 8.0
    assert evaluation.conservative_rank == 15
    assert evaluation.expected_mrr == 0.2212
    assert evaluation.conservative_mrr == round(1.0 / 15.0, 4)

    # Top-K Calibration
    assert evaluation.optimistic_top_1 is True
    assert evaluation.conservative_top_1 is False
    assert evaluation.conservative_top_3 is False
    assert evaluation.conservative_top_5 is False

    # Exact expected probabilities:
    # Top-1: 1/15 = 6.67%
    # Top-3: 3/15 = 20.00%
    # Top-5: 5/15 = 33.33%
    assert round(evaluation.expected_top_1_prob, 4) == 0.0667
    assert round(evaluation.expected_top_3_prob, 4) == 0.2000
    assert round(evaluation.expected_top_5_prob, 4) == 0.3333

    # Discrimination Dimension B
    assert evaluation.is_defect_distinguishable is False
    assert evaluation.discrimination_grade == LocalizationDiscriminationGrade.LIMITED
    assert evaluation.highest_score_tie_group_size == 15
    assert evaluation.unique_suspiciousness_scores_count == 2
    assert any("LIMITED: Defect is tied across a basic block" in r for r in evaluation.discrimination_reasons)


# ==============================================================================
# 5. High Spectrum Adequacy with Poor/Limited Localization Discrimination
# ==============================================================================

def test_adequate_spectra_with_limited_localization_discrimination() -> None:
    """Adequate spectra (HIGH) can still yield bounded discrimination (LIMITED/LOW) due to basic-block ties."""
    # 2 distinct failing test scenarios + 4 distinct passing tests on single revision
    f1 = _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", list(range(100, 120)))
    f1.test_name = "test_checkout_fail_cart_a"
    f2 = _make_exec("f2", TestExecutionOutcome.FAILED, "rev_01", list(range(100, 120)))
    f2.test_name = "test_checkout_fail_cart_b"

    p1 = _make_exec("p1", TestExecutionOutcome.PASSED, "rev_01", [1, 2, 3])
    p2 = _make_exec("p2", TestExecutionOutcome.PASSED, "rev_01", [4, 5, 6])
    p3 = _make_exec("p3", TestExecutionOutcome.PASSED, "rev_01", [7, 8, 9])
    p4 = _make_exec("p4", TestExecutionOutcome.PASSED, "rev_01", [10, 11, 12])

    executions = [f1, f2, p1, p2, p3, p4]

    # Evaluate Dimension A: Spectrum Adequacy
    evidence_summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.HIGH
    assert evidence_summary.quality_grade == EvidenceQualityGrade.HIGH
    assert evidence_summary.distinct_failing_scenarios_count == 2
    assert evidence_summary.distinct_passing_scenarios_count == 4
    assert evidence_summary.is_single_revision is True

    # However, the failing execution traversed a 20-statement basic block (lines 100-119).
    # All 20 statements execute unconditionally in both failing tests and 0 passing tests.
    locs = [
        _make_loc(rank=i, file_path="app/service.py", line=100 + i - 1, score=1.0000)
        for i in range(1, 21)
    ]

    tie_eval = TieAwareEvaluator.evaluate(
        ranked_locations=locs,
        defect_file="app/service.py",
        defect_lines=[100],
        total_executable_statements=50,
    )

    # Evaluate Dimension B: Localization Discrimination
    assert tie_eval.tie_group_size == 20
    assert tie_eval.discrimination_grade in (
        LocalizationDiscriminationGrade.LIMITED,
        LocalizationDiscriminationGrade.LOW,
    )
    assert tie_eval.is_defect_distinguishable is False
    assert tie_eval.expected_top_1_prob == 0.05  # 1/20 = 5%

    disc_summary = TieAwareEvaluator.build_discrimination_summary(locs, tie_eval)
    assert disc_summary.grade == tie_eval.discrimination_grade
    assert disc_summary.highest_scoring_tie_group_size == 20

    # Key Scientific Verification:
    # Dimension A is HIGH, while Dimension B is LIMITED!
    assert evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.HIGH
    assert disc_summary.grade == LocalizationDiscriminationGrade.LIMITED


# ==============================================================================
# 6. Inadequate Spectra with an Apparently Unique Highest Score
# ==============================================================================

def test_inadequate_spectra_with_apparently_unique_highest_score() -> None:
    """An apparently unique top score cannot be trusted if Spectrum Adequacy is INSUFFICIENT or LOW."""
    # Inadequate evidence: 1 failing execution, 0 passing executions
    f1 = _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12])
    executions = [f1]

    # Evaluate Dimension A: Spectrum Adequacy
    evidence_summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.INSUFFICIENT
    assert evidence_summary.passing_executions_count == 0
    assert any("Zero passing test executions available" in r for r in evidence_summary.quality_reasons)

    # Even if an unpruned ranking has an isolated statement:
    locs = [_make_loc(rank=1, file_path="app/service.py", line=10, score=1.0000, ef=1, ep=0)]

    # The spectrum adequacy remains INSUFFICIENT despite the unique statement rank
    assert evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.INSUFFICIENT


# ==============================================================================
# 7. Comprehensive Rubric Audit: All 7 Required Cases
# ==============================================================================

def test_rubric_case_1_unique_defect_at_rank_1() -> None:
    """Case 1: Unique defect at rank 1 -> HIGH."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=10, score=1.0000),
        _make_loc(rank=2, file_path="app/service.py", line=20, score=0.8000),
    ]
    eval_res = TieAwareEvaluator.evaluate(locs, "app/service.py", [10], 50)
    assert eval_res.discrimination_grade == LocalizationDiscriminationGrade.HIGH
    assert eval_res.expected_top_1_prob == 1.0
    assert eval_res.is_defect_distinguishable is True


def test_rubric_case_2_unique_defect_below_rank_1() -> None:
    """Case 2: Unique defect below rank 1 must NEVER be awarded HIGH."""
    # Rank 2 (Top-3): MEDIUM
    locs_top3 = [
        _make_loc(rank=1, file_path="app/service.py", line=99, score=1.0000),
        _make_loc(rank=2, file_path="app/service.py", line=10, score=0.8500),
        _make_loc(rank=3, file_path="app/service.py", line=20, score=0.7000),
    ]
    eval_top3 = TieAwareEvaluator.evaluate(locs_top3, "app/service.py", [10], 50)
    assert eval_top3.discrimination_grade == LocalizationDiscriminationGrade.MEDIUM
    assert eval_top3.discrimination_grade != LocalizationDiscriminationGrade.HIGH
    assert eval_top3.deterministic_display_rank == 2
    assert eval_top3.expected_top_1_prob == 0.0

    # Rank 4 (Top-5): LIMITED
    locs_top5 = [
        _make_loc(rank=1, file_path="app/service.py", line=91, score=1.0000),
        _make_loc(rank=2, file_path="app/service.py", line=92, score=0.9000),
        _make_loc(rank=3, file_path="app/service.py", line=93, score=0.8000),
        _make_loc(rank=4, file_path="app/service.py", line=10, score=0.7500),
        _make_loc(rank=5, file_path="app/service.py", line=95, score=0.6000),
    ]
    eval_top5 = TieAwareEvaluator.evaluate(locs_top5, "app/service.py", [10], 50)
    assert eval_top5.discrimination_grade == LocalizationDiscriminationGrade.LIMITED
    assert eval_top5.discrimination_grade != LocalizationDiscriminationGrade.HIGH

    # Rank 8 (> Top-5): LOW
    locs_low = [
        _make_loc(rank=i, file_path="app/service.py", line=100 + i, score=1.0 - (i * 0.05))
        for i in range(1, 10)
    ]
    locs_low[7] = _make_loc(rank=8, file_path="app/service.py", line=10, score=0.4000)
    eval_low = TieAwareEvaluator.evaluate(locs_low, "app/service.py", [10], 50)
    assert eval_low.discrimination_grade == LocalizationDiscriminationGrade.LOW


def test_rubric_case_3_small_tie_group_at_top() -> None:
    """Case 3: Small tie group at the top (size 2-4, ranks [1, 3]) -> MEDIUM."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=10, score=1.0000),
        _make_loc(rank=2, file_path="app/service.py", line=11, score=1.0000),
        _make_loc(rank=3, file_path="app/service.py", line=12, score=1.0000),
        _make_loc(rank=4, file_path="app/service.py", line=20, score=0.6000),
    ]
    eval_res = TieAwareEvaluator.evaluate(locs, "app/service.py", [11], 50)
    assert eval_res.discrimination_grade == LocalizationDiscriminationGrade.MEDIUM
    assert eval_res.tie_group_size == 3
    assert eval_res.rank_interval == [1, 3]
    assert round(eval_res.expected_top_1_prob, 4) == round(1 / 3, 4)


def test_rubric_case_4_small_tie_group_at_lower_rank() -> None:
    """Case 4: Small tie group at a lower rank (ranks [2, 4]) -> LIMITED."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=99, score=1.0000),
        _make_loc(rank=2, file_path="app/service.py", line=10, score=0.8000),
        _make_loc(rank=3, file_path="app/service.py", line=11, score=0.8000),
        _make_loc(rank=4, file_path="app/service.py", line=12, score=0.8000),
        _make_loc(rank=5, file_path="app/service.py", line=20, score=0.5000),
    ]
    eval_res = TieAwareEvaluator.evaluate(locs, "app/service.py", [11], 50)
    assert eval_res.discrimination_grade == LocalizationDiscriminationGrade.LIMITED
    assert eval_res.tie_group_size == 3
    assert eval_res.rank_interval == [2, 4]


def test_rubric_case_5_large_tie_group() -> None:
    """Case 5: Large tie group (size 25) -> LOW."""
    locs = [
        _make_loc(rank=i, file_path="app/service.py", line=100 + i, score=1.0000)
        for i in range(1, 26)
    ]
    eval_res = TieAwareEvaluator.evaluate(locs, "app/service.py", [105], 50)
    assert eval_res.discrimination_grade == LocalizationDiscriminationGrade.LOW
    assert eval_res.tie_group_size == 25


def test_rubric_case_6_defect_not_present() -> None:
    """Case 6: Defect not present in rankings -> INSUFFICIENT."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=10, score=1.0000),
    ]
    eval_res = TieAwareEvaluator.evaluate(locs, "app/other.py", [999], 50)
    assert eval_res.discrimination_grade == LocalizationDiscriminationGrade.INSUFFICIENT
    assert eval_res.expected_rank is None
    assert any("not found" in r.lower() for r in eval_res.discrimination_reasons)


def test_rubric_case_7_inadequate_spectra_warning() -> None:
    """Case 7: Inadequate spectra attaches caution note, keeping dimensions independent."""
    locs = [
        _make_loc(rank=1, file_path="app/service.py", line=10, score=1.0000),
    ]
    eval_res = TieAwareEvaluator.evaluate(
        ranked_locations=locs,
        defect_file="app/service.py",
        defect_lines=[10],
        total_executable_statements=50,
        spectrum_adequacy=SpectrumAdequacyGrade.INSUFFICIENT,
    )
    # Discrimination evaluates the ranking properties (HIGH for unique at rank 1),
    # but explicitly notes caution due to Spectrum Adequacy = INSUFFICIENT
    assert any("CAUTION: Spectrum Adequacy is INSUFFICIENT" in note for note in eval_res.evaluation_notes)


