"""Unit tests for tie-aware fault localization evaluation, tie groups, and metric calibration."""

import pytest
from replaysmith.engine.localization.analysis.ochiai import rank_spectrum_locations
from replaysmith.engine.localization.analysis.tie_aware_evaluator import (
    TieAwareBenchmarkEvaluation,
    TieAwareEvaluator,
    TieGroupInfo,
)
from replaysmith.engine.localization.models import SpectrumLocation, SuspiciousLocation


def test_five_way_tie_evaluation_metrics() -> None:
    """Evaluate a 5-way tie at the top suspiciousness score containing the ground truth defect."""
    # 5 statements along straight-line failure execution slice sharing ef=1, ep=0, Ochiai=1.0000
    locations = [
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=134,
            ef=1,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=135,
            ef=1,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=149,
            ef=1,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=150,
            ef=1,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=151,
            ef=1,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        # Distinct downstream statements with lower scores
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=113,
            ef=1,
            ep=2,
            nf=0,
            np=3,
            ochiai_score=0.5774,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/cart_service.py",
            line_number=42,
            ef=1,
            ep=4,
            nf=0,
            np=1,
            ochiai_score=0.4472,
        ),
    ]

    ranked = rank_spectrum_locations(locations, min_threshold=0.0, max_rankings=20)
    assert len(ranked) == 7

    # Ground truth defect is at line 134 (arithmetic error)
    eval_result: TieAwareBenchmarkEvaluation = TieAwareEvaluator.evaluate(
        ranked_locations=ranked,
        defect_file="demo_shop/services/checkout_service.py",
        defect_lines=[134],
        total_executable_statements=53,
    )

    # Deterministic display rank places line 134 at #1 due to ascending line number
    assert eval_result.deterministic_display_rank == 1
    assert eval_result.deterministic_mrr == 1.0000
    assert eval_result.deterministic_exam_score == pytest.approx(1.8868, abs=1e-3)

    # Tie analysis
    assert eval_result.is_tied is True
    assert eval_result.in_top_tie_group is True
    assert eval_result.tie_group_size == 5
    assert eval_result.rank_interval == [1, 5]
    assert eval_result.score_dense_rank == 1

    # Ranks
    assert eval_result.optimistic_rank == 1
    assert eval_result.expected_rank == 3.0
    assert eval_result.conservative_rank == 5

    # Top-K
    # Optimistic:
    assert eval_result.optimistic_top_1 is True
    assert eval_result.optimistic_top_3 is True
    assert eval_result.optimistic_top_5 is True

    # Conservative (worst-case guarantee):
    assert eval_result.conservative_top_1 is False, "Conservative Top-1 must be False for 5-way tie spanning ranks 1-5"
    assert eval_result.conservative_top_3 is False, "Conservative Top-3 must be False for 5-way tie spanning ranks 1-5"
    assert eval_result.conservative_top_5 is True, "Conservative Top-5 is True because all 5 tied lines fit in Top-5"

    # Expected Reciprocal Rank under uniform random ordering:
    # 1/5 * (1/1 + 1/2 + 1/3 + 1/4 + 1/5) = 1/5 * (1 + 0.5 + 0.333333 + 0.25 + 0.2) = 2.283333 / 5 = 0.4567
    assert eval_result.expected_mrr == pytest.approx(0.4567, abs=1e-4)
    assert eval_result.conservative_mrr == pytest.approx(0.2000, abs=1e-4)

    # EXAM scores
    assert eval_result.expected_exam_score == pytest.approx((3.0 / 53.0) * 100.0, abs=1e-3)
    assert eval_result.conservative_exam_score == pytest.approx((5.0 / 53.0) * 100.0, abs=1e-3)

    # Diagnostic notices
    assert any("NOTICE: Ground-truth fault belongs to a tied equivalence class" in n for n in eval_result.evaluation_notes)
    assert any("Display rank #1 is determined by deterministic tie-breaking" in n for n in eval_result.evaluation_notes)


def test_unique_unambiguous_ranking_metrics() -> None:
    """When a defect statement has a strictly higher score than all other statements, no tie exists."""
    locations = [
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=134,
            ef=2,
            ep=0,
            nf=0,
            np=5,
            ochiai_score=1.0000,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=135,
            ef=2,
            ep=1,
            nf=0,
            np=4,
            ochiai_score=0.8165,
        ),
        SpectrumLocation(
            file_path="demo_shop/services/checkout_service.py",
            line_number=113,
            ef=1,
            ep=3,
            nf=1,
            np=2,
            ochiai_score=0.3536,
        ),
    ]

    ranked = rank_spectrum_locations(locations)
    eval_result = TieAwareEvaluator.evaluate(
        ranked_locations=ranked,
        defect_file="demo_shop/services/checkout_service.py",
        defect_lines=[134],
        total_executable_statements=50,
    )

    assert eval_result.is_tied is False
    assert eval_result.tie_group_size == 1
    assert eval_result.rank_interval == [1, 1]
    assert eval_result.deterministic_display_rank == 1
    assert eval_result.conservative_top_1 is True
    assert eval_result.optimistic_top_1 is True
    assert eval_result.expected_rank == 1.0
    assert eval_result.expected_mrr == 1.0000
    assert eval_result.conservative_mrr == 1.0000
    assert any("Defect location is uniquely distinguished" in n for n in eval_result.evaluation_notes)


def test_defect_in_middle_tier_tie_group() -> None:
    """Test defect located in a tie group at ranks 3-6."""
    ranked = [
        SuspiciousLocation(
            rank=1,
            file_path="file_a.py",
            line_number=10,
            ochiai_score=0.95,
            ef=2, ep=0, nf=0, np=5,
            total_contributing_executions=2,
            explanation="",
        ),
        SuspiciousLocation(
            rank=2,
            file_path="file_b.py",
            line_number=20,
            ochiai_score=0.90,
            ef=2, ep=0, nf=0, np=5,
            total_contributing_executions=2,
            explanation="",
        ),
        SuspiciousLocation(
            rank=3,
            file_path="service.py",
            line_number=50,
            ochiai_score=0.75,
            ef=1, ep=0, nf=1, np=5,
            total_contributing_executions=1,
            explanation="",
        ),
        SuspiciousLocation(
            rank=4,
            file_path="service.py",
            line_number=51,
            ochiai_score=0.75,
            ef=1, ep=0, nf=1, np=5,
            total_contributing_executions=1,
            explanation="",
        ),
        SuspiciousLocation(
            rank=5,
            file_path="service.py",
            line_number=52,
            ochiai_score=0.75,
            ef=1, ep=0, nf=1, np=5,
            total_contributing_executions=1,
            explanation="",
        ),
    ]

    eval_result = TieAwareEvaluator.evaluate(
        ranked_locations=ranked,
        defect_file="service.py",
        defect_lines=[51],
        total_executable_statements=100,
    )

    assert eval_result.is_tied is True
    assert eval_result.in_top_tie_group is False
    assert eval_result.score_dense_rank == 3
    assert eval_result.tie_group_size == 3
    assert eval_result.rank_interval == [3, 5]
    assert eval_result.optimistic_rank == 3
    assert eval_result.expected_rank == 4.0
    assert eval_result.conservative_rank == 5
    assert eval_result.conservative_top_3 is False
    assert eval_result.conservative_top_5 is True
    assert eval_result.optimistic_top_3 is True
    # Expected MRR: 1/3 * (1/3 + 1/4 + 1/5) = 1/3 * (0.333333 + 0.25 + 0.2) = 0.783333 / 3 = 0.2611
    assert eval_result.expected_mrr == pytest.approx(0.2611, abs=1e-4)
    assert eval_result.conservative_mrr == pytest.approx(0.2000, abs=1e-4)

