"""Unit tests for the Ochiai suspiciousness coefficient and deterministic ranking."""

import math
import pytest
from replaysmith.engine.localization.analysis.ochiai import calculate_ochiai, rank_spectrum_locations
from replaysmith.engine.localization.models import SpectrumLocation


def test_ochiai_standard_calculation():
    """Verify exact formula calculation against mathematical ground truth."""
    # ef=1, ep=0, nf=0 -> 1 / sqrt(1 * 1) = 1.0
    assert calculate_ochiai(ef=1, ep=0, nf=0) == 1.0

    # ef=1, ep=1, nf=0 -> 1 / sqrt(1 * 2) = 1 / sqrt(2) ≈ 0.707107
    expected_1_1 = round(1.0 / math.sqrt(2.0), 6)
    assert calculate_ochiai(ef=1, ep=1, nf=0) == expected_1_1

    # ef=1, ep=3, nf=0 -> 1 / sqrt(1 * 4) = 0.5
    assert calculate_ochiai(ef=1, ep=3, nf=0) == 0.5

    # ef=2, ep=2, nf=2 -> 2 / sqrt(4 * 4) = 0.5
    assert calculate_ochiai(ef=2, ep=2, nf=2) == 0.5

    # ef=3, ep=1, nf=1 -> 3 / sqrt(4 * 4) = 0.75
    assert calculate_ochiai(ef=3, ep=1, nf=1) == 0.75


def test_ochiai_zero_denominators_and_boundaries():
    """Verify safe zero denominator handling and boundaries."""
    # Statement never executed in any failing test (ef=0) -> 0.0
    assert calculate_ochiai(ef=0, ep=5, nf=2) == 0.0
    assert calculate_ochiai(ef=0, ep=0, nf=0) == 0.0
    assert calculate_ochiai(ef=0, ep=0, nf=5) == 0.0

    # Negative inputs guarded
    assert calculate_ochiai(ef=-1, ep=2, nf=1) == 0.0
    assert calculate_ochiai(ef=1, ep=-5, nf=-2) == 0.0

    # ef + nf = 0 (no failing executions)
    assert calculate_ochiai(ef=0, ep=3, nf=0) == 0.0


def test_ochiai_deterministic_tie_breaking():
    """Verify deterministic ranking with multi-level tie-breaking hierarchy."""
    locs = [
        # Same score (0.5), but loc_b has higher ef (2 vs 1)
        SpectrumLocation(file_path="service.py", line_number=20, ef=1, ep=3, nf=0, ochiai_score=0.5),
        SpectrumLocation(file_path="service.py", line_number=30, ef=2, ep=2, nf=2, ochiai_score=0.5),
        # Higher score (1.0) -> must be rank 1
        SpectrumLocation(file_path="service.py", line_number=10, ef=1, ep=0, nf=0, ochiai_score=1.0),
        # Tied score (0.5) and same ef (1), but loc_d has lower ep (1 vs 3) -> loc_d has higher score actually (0.707107)
        SpectrumLocation(file_path="other.py", line_number=15, ef=1, ep=1, nf=0, ochiai_score=0.707107),
    ]

    ranked = rank_spectrum_locations(locs)
    assert len(ranked) == 4

    # Rank 1: Highest score (1.0)
    assert ranked[0].line_number == 10
    assert ranked[0].rank == 1

    # Rank 2: Next highest score (0.707107)
    assert ranked[1].line_number == 15
    assert ranked[1].rank == 2

    # Rank 3: Tied score (0.5), higher ef (2 vs 1) wins
    assert ranked[2].line_number == 30
    assert ranked[2].ef == 2
    assert ranked[2].rank == 3

    # Rank 4: Tied score (0.5), lower ef
    assert ranked[3].line_number == 20
    assert ranked[3].rank == 4


def test_ochiai_alphabetical_and_line_tie_breaking():
    """Verify alphabetical and line tie-breaking when scores and counts are identical."""
    locs = [
        SpectrumLocation(file_path="b_file.py", line_number=50, ef=1, ep=1, nf=0, ochiai_score=0.707107),
        SpectrumLocation(file_path="a_file.py", line_number=20, ef=1, ep=1, nf=0, ochiai_score=0.707107),
        SpectrumLocation(file_path="a_file.py", line_number=10, ef=1, ep=1, nf=0, ochiai_score=0.707107),
    ]

    ranked = rank_spectrum_locations(locs)
    assert [r.file_path for r in ranked] == ["a_file.py", "a_file.py", "b_file.py"]
    assert [r.line_number for r in ranked] == [10, 20, 50]


def test_ochiai_threshold_and_max_limit():
    """Verify min_threshold and max_rankings filtering."""
    locs = [
        SpectrumLocation(file_path="f.py", line_number=1, ef=1, ep=0, nf=0, ochiai_score=1.0),
        SpectrumLocation(file_path="f.py", line_number=2, ef=1, ep=1, nf=0, ochiai_score=0.707107),
        SpectrumLocation(file_path="f.py", line_number=3, ef=0, ep=5, nf=1, ochiai_score=0.0),
    ]

    # Filter with min_threshold > 0.0
    filtered = rank_spectrum_locations(locs, min_threshold=0.1)
    assert len(filtered) == 2
    assert all(r.ochiai_score >= 0.1 for r in filtered)

    # Max rankings limit
    limited = rank_spectrum_locations(locs, max_rankings=1)
    assert len(limited) == 1
    assert limited[0].rank == 1
    assert limited[0].line_number == 1

