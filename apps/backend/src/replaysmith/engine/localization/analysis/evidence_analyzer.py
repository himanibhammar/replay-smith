"""Evaluates test diversity, failure evidence sufficiency, and scientific confidence."""

from typing import Dict, List
from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    EvidenceQualityGrade,
    LocalizationEvidenceSummary,
    SpectrumAdequacyGrade,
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
                spectrum_adequacy=SpectrumAdequacyGrade.INSUFFICIENT,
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
                spectrum_adequacy=SpectrumAdequacyGrade.INSUFFICIENT,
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

        # 4. Compute Test Diversity Score & Distinct Counts
        # Separate total execution counts from distinct test scenarios
        distinct_fail_names = {e.test_name for e in failing_execs if e.test_name}
        distinct_pass_names = {e.test_name for e in passing_execs if e.test_name}
        distinct_test_names = len({e.test_name for e in compatible_executions if e.test_name})
        distinct_test_types = len({e.test_type for e in compatible_executions if e.test_type})

        n_distinct_fail = max(1, len(distinct_fail_names)) if failing_execs else 0
        n_distinct_pass = len(distinct_pass_names)

        diversity_score = round(min(1.0, (distinct_test_names / max(1, len(compatible_executions))) * 0.7 + (distinct_test_types / 3.0) * 0.3), 2)

        # 5. Determine Calibrated Evidence Quality Grade
        # Rigorous Scientific Standard:
        # A single failing test cannot differentiate statements within the executed basic block / slice.
        # HIGH requires multiple distinct failing scenarios (>= 2) + diverse passing contrast (>= 3).
        # MEDIUM is assigned when there is 1 failing scenario with solid passing contrast (>= 2).
        if not is_single_revision:
            grade = EvidenceQualityGrade.LOW
            reasons.append("LOW: Incompatible source revisions detected. Line semantic correlation is degraded.")
        elif partial_or_failed:
            grade = EvidenceQualityGrade.LOW
            reasons.append("LOW: Truncated or failed runtime coverage collections observed.")
        elif n_distinct_fail >= 2 and n_distinct_pass >= 3 and is_single_revision:
            grade = EvidenceQualityGrade.HIGH
            reasons.append(
                f"HIGH: Multiple distinct failing scenarios ({n_distinct_fail} distinct failing tests) "
                f"and robust passing contrast ({n_distinct_pass} passing tests) on single revision '{revisions_detected[0]}'."
            )
        elif n_fail >= 1 and n_distinct_pass >= 2 and is_single_revision:
            grade = EvidenceQualityGrade.MEDIUM
            if n_distinct_fail <= 1:
                reasons.append(
                    f"MEDIUM: Single failure scenario observed ({n_distinct_fail} distinct failing test case). "
                    f"Passing contrast is strong ({n_distinct_pass} tests on revision '{revisions_detected[0]}'), "
                    f"but fault discrimination within the executed failure path is bounded. "
                    f"Multiple distinct failing scenarios are required for HIGH grade."
                )
            else:
                reasons.append(
                    f"MEDIUM: Limited passing execution count ({n_distinct_pass} passing tests). "
                    f"Additional passing tests required for HIGH grade."
                )
        else:
            grade = EvidenceQualityGrade.LOW
            reasons.append(
                f"LOW: Sparse execution spectra ({n_fail} failing, {n_pass} passing). "
                f"Insufficient execution diversity for confident discrimination."
            )

        return LocalizationEvidenceSummary(
            spectrum_adequacy=grade,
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
            distinct_test_names_count=distinct_test_names,
            distinct_failing_scenarios_count=n_distinct_fail,
            distinct_passing_scenarios_count=n_distinct_pass,
            distinct_test_types_count=distinct_test_types,
        )
