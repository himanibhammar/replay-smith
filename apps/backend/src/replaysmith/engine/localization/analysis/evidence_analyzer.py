"""Evaluates test diversity, failure evidence sufficiency, and scientific confidence."""

from typing import Dict, List
from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    EvidenceQualityGrade,
    LocalizationEvidenceSummary,
    TestExecutionCoverage,
    TestExecutionOutcome,
)


class EvidenceAnalyzer:
    """Evaluates the scientific rigor of execution spectra and assigns quality grades."""

    @classmethod
    def analyze_evidence(
        cls,
        executions: List[TestExecutionCoverage],
        strict_single_revision: bool = True,
    ) -> LocalizationEvidenceSummary:
        """High-level evidence analysis directly from a list of test executions."""
        from replaysmith.engine.localization.analysis.revision_comparator import (
            RevisionComparator,
        )

        is_single_rev, detected_revs, exclusions = RevisionComparator.check_revision_consistency(
            executions
        )
        compatible = [
            e for e in executions
            if not (strict_single_revision and e.execution_id in exclusions)
        ]

        return cls.evaluate_evidence(
            all_executions=executions,
            compatible_executions=compatible,
            excluded_executions=exclusions,
            is_single_revision=is_single_rev,
            revisions_detected=detected_revs or ["unknown"],
        )

    @classmethod
    def evaluate_evidence(
        cls,
        all_executions: List[TestExecutionCoverage],
        compatible_executions: List[TestExecutionCoverage],
        excluded_executions: Dict[str, str],
        is_single_revision: bool,
        revisions_detected: List[str],
    ) -> LocalizationEvidenceSummary:
        """Analyze execution records and derive evidence quality grade and explanations.

        Args:
            all_executions: Full set of provided test execution coverages.
            compatible_executions: Executions that passed compatibility checks.
            excluded_executions: Map of excluded execution ID to exclusion reason.
            is_single_revision: True if all compatible executions share the same revision.
            revisions_detected: Distinct revision IDs observed across executions.

        Returns:
            LocalizationEvidenceSummary instance.
        """
        reasons: List[str] = []

        passing_execs = [e for e in compatible_executions if e.outcome == TestExecutionOutcome.PASSED]
        failing_execs = [e for e in compatible_executions if e.outcome in (TestExecutionOutcome.FAILED, TestExecutionOutcome.ERROR)]

        n_pass = len(passing_execs)
        n_fail = len(failing_execs)

        # 1. Check for coverage extraction failures
        partial_or_failed = [
            e.execution_id for e in compatible_executions
            if e.collection_status in (CoverageCollectionStatus.FAILED, CoverageCollectionStatus.PARTIAL)
        ]
        if partial_or_failed:
            reasons.append(f"Incomplete or partial coverage observed in {len(partial_or_failed)} execution(s).")

        # 2. Check revision compatibility
        if not is_single_revision:
            reasons.append(
                f"Executions span multiple revisions ({revisions_detected}). "
                f"Excluded {len(excluded_executions)} incompatible executions to preserve line semantics."
            )

        # 3. Check execution counts sufficiency
        if n_fail == 0:
            reasons.append("INSUFFICIENT: Zero failing test executions available. Cannot localize without failure evidence.")
            return LocalizationEvidenceSummary(
                quality_grade=EvidenceQualityGrade.INSUFFICIENT,
                total_executions=len(all_executions),
                passing_executions_count=n_pass,
                failing_executions_count=n_fail,
                compatible_executions_count=len(compatible_executions),
                excluded_executions_count=len(excluded_executions),
                exclusion_reasons=excluded_executions,
                source_revisions_detected=revisions_detected,
                is_single_revision=is_single_revision,
                quality_reasons=reasons,
                diversity_score=0.0,
            )

        if n_pass == 0:
            reasons.append(
                "INSUFFICIENT: Zero passing test executions available. "
                "Ochiai coefficient requires both passing and failing spectra to discriminate suspicious statements."
            )
            return LocalizationEvidenceSummary(
                quality_grade=EvidenceQualityGrade.INSUFFICIENT,
                total_executions=len(all_executions),
                passing_executions_count=n_pass,
                failing_executions_count=n_fail,
                compatible_executions_count=len(compatible_executions),
                excluded_executions_count=len(excluded_executions),
                exclusion_reasons=excluded_executions,
                source_revisions_detected=revisions_detected,
                is_single_revision=is_single_revision,
                quality_reasons=reasons,
                diversity_score=0.0,
            )

        # 4. Compute Test Diversity Score
        # Diversity measures how many distinct endpoints/test categories are exercised
        distinct_test_types = len({e.test_type for e in compatible_executions})
        distinct_test_names = len({e.test_name for e in compatible_executions})
        diversity_score = round(min(1.0, (distinct_test_names / max(1, len(compatible_executions))) * 0.7 + (distinct_test_types / 3.0) * 0.3), 2)

        # 5. Determine Final Quality Grade
        if n_fail >= 1 and n_pass >= 3 and is_single_revision and not partial_or_failed:
            grade = EvidenceQualityGrade.HIGH
            reasons.append(f"HIGH: Sufficient comparable execution diversity ({n_fail} failing, {n_pass} passing on revision '{revisions_detected[0]}').")
        elif n_fail >= 1 and n_pass >= 1 and is_single_revision:
            grade = EvidenceQualityGrade.MEDIUM
            reasons.append(f"MEDIUM: Limited passing execution count ({n_pass} passing). Consider adding more passing functional tests.")
        elif not is_single_revision or partial_or_failed:
            grade = EvidenceQualityGrade.LOW
        else:
            grade = EvidenceQualityGrade.LOW

        return LocalizationEvidenceSummary(
            quality_grade=grade,
            total_executions=len(all_executions),
            passing_executions_count=n_pass,
            failing_executions_count=n_fail,
            compatible_executions_count=len(compatible_executions),
            excluded_executions_count=len(excluded_executions),
            exclusion_reasons=excluded_executions,
            source_revisions_detected=revisions_detected,
            is_single_revision=is_single_revision,
            quality_reasons=reasons,
            diversity_score=diversity_score,
        )
