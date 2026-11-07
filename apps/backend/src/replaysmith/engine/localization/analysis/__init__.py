"""Analysis layer for spectrum-based fault localization."""

from replaysmith.engine.localization.analysis.evidence_analyzer import EvidenceAnalyzer
from replaysmith.engine.localization.analysis.ochiai import calculate_ochiai, rank_spectrum_locations
from replaysmith.engine.localization.analysis.revision_comparator import RevisionComparator
from replaysmith.engine.localization.analysis.spectrum_builder import SpectrumBuilder
from replaysmith.engine.localization.analysis.tie_aware_evaluator import (
    TieAwareBenchmarkEvaluation,
    TieAwareEvaluator,
    TieGroupInfo,
)

__all__ = [
    "EvidenceAnalyzer",
    "RevisionComparator",
    "SpectrumBuilder",
    "TieAwareBenchmarkEvaluation",
    "TieAwareEvaluator",
    "TieGroupInfo",
    "calculate_ochiai",
    "rank_spectrum_locations",
]

