"""Pure, standalone Ochiai suspiciousness calculator and deterministic ranker."""

import math
from typing import List
from replaysmith.engine.localization.models import SpectrumLocation, SuspiciousLocation


def calculate_ochiai(ef: int, ep: int, nf: int) -> float:
    """Calculate the Ochiai suspiciousness coefficient for an individual statement.

    Formula:
        Ochiai(s) = ef / sqrt((ef + nf) * (ef + ep))

    Args:
        ef: Number of failing test executions that executed statement s.
        ep: Number of passing test executions that executed statement s.
        nf: Number of failing test executions that did NOT execute statement s.

    Returns:
        Ochiai suspiciousness score in range [0.0, 1.0], safely handling zero denominators.
    """
    if ef <= 0:
        return 0.0

    total_failing = ef + nf
    total_covering = ef + ep

    if total_failing <= 0 or total_covering <= 0:
        return 0.0

    denom_product = total_failing * total_covering
    if denom_product <= 0:
        return 0.0

    denominator = math.sqrt(denom_product)
    if denominator <= 0.0:
        return 0.0

    score = ef / denominator
    # Bound between 0.0 and 1.0, rounded to 6 decimal places for numerical stability
    bounded_score = max(0.0, min(1.0, score))
    return round(bounded_score, 6)


def rank_spectrum_locations(
    locations: List[SpectrumLocation],
    min_threshold: float = 0.0,
    max_rankings: int = 50,
) -> List[SuspiciousLocation]:
    """Sort spectrum locations by descending suspiciousness with deterministic tie-breaking.

    Tie-breaking hierarchy:
        1. Ochiai suspiciousness score (descending)
        2. Failing execution count 'ef' (descending)
        3. Passing execution count 'ep' (ascending)
        4. Normalized file path (alphabetical ascending)
        5. Line number (numerical ascending)

    Args:
        locations: List of SpectrumLocation instances.
        min_threshold: Minimum Ochiai score required for inclusion.
        max_rankings: Maximum number of locations to return.

    Returns:
        List of ranked SuspiciousLocation instances with 1-based ranks.
    """
    # Filter by minimum threshold
    qualifying = [loc for loc in locations if loc.ochiai_score >= min_threshold]

    # Deterministic sort
    sorted_locs = sorted(
        qualifying,
        key=lambda l: (
            -l.ochiai_score,
            -l.ef,
            l.ep,
            l.file_path,
            l.line_number,
        ),
    )

    ranked: List[SuspiciousLocation] = []
    for idx, loc in enumerate(sorted_locs[:max_rankings], start=1):
        explanation = (
            f"Line executed in {loc.ef} failing execution(s) and {loc.ep} passing execution(s) "
            f"(Ochiai={loc.ochiai_score:.4f}, ef={loc.ef}, ep={loc.ep}, nf={loc.nf})."
        )
        ranked.append(
            SuspiciousLocation(
                rank=idx,
                file_path=loc.file_path,
                line_number=loc.line_number,
                ochiai_score=loc.ochiai_score,
                ef=loc.ef,
                ep=loc.ep,
                nf=loc.nf,
                np=loc.np,
                total_contributing_executions=loc.ef + loc.ep,
                failing_execution_ids=list(loc.failing_execution_ids),
                passing_execution_ids=list(loc.passing_execution_ids),
                explanation=explanation,
            )
        )

    return ranked

