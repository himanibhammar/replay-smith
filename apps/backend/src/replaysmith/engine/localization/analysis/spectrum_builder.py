"""Builds statement execution spectra across passing and failing test runs."""

import logging
from typing import Dict, List, Optional, Set, Tuple
from replaysmith.engine.localization.analysis.evidence_analyzer import EvidenceAnalyzer
from replaysmith.engine.localization.analysis.ochiai import calculate_ochiai
from replaysmith.engine.localization.analysis.revision_comparator import RevisionComparator
from replaysmith.engine.localization.models import (
    LocalizationEvidenceSummary,
    SpectrumLocation,
    TestExecutionCoverage,
    TestExecutionOutcome,
)

logger = logging.getLogger("replaysmith.localization.spectrum")


class SpectrumBuilder:
    """Aggregates execution coverage records into Ochiai statement spectra."""

    @classmethod
    def build_spectrum(
        cls,
        executions: List[TestExecutionCoverage],
        source_root_filter: Optional[str] = None,
        strict_single_revision: bool = True,
    ) -> Tuple[List[SpectrumLocation], LocalizationEvidenceSummary]:
        """Transform test execution coverages into Ochiai line-level spectra with compatibility validation.

        Args:
            executions: List of TestExecutionCoverage records.
            source_root_filter: Optional prefix string to restrict files (e.g. 'demo_shop/').
            strict_single_revision: If True, exclude executions from non-dominant revisions.

        Returns:
            Tuple of (List[SpectrumLocation], LocalizationEvidenceSummary).
        """
        # 1. Deduplicate executions by unique execution_id
        unique_executions: List[TestExecutionCoverage] = []
        seen_ids: Set[str] = set()
        for e in executions:
            if e.execution_id not in seen_ids:
                seen_ids.add(e.execution_id)
                unique_executions.append(e)

        # 2. Check revision consistency
        is_single_rev, detected_revs, exclusions = RevisionComparator.check_revision_consistency(unique_executions)

        compatible_executions: List[TestExecutionCoverage] = []
        for e in unique_executions:
            if strict_single_revision and e.execution_id in exclusions:
                continue
            compatible_executions.append(e)

        # 3. Evaluate evidence quality
        evidence_summary = EvidenceAnalyzer.evaluate_evidence(
            all_executions=unique_executions,
            compatible_executions=compatible_executions,
            excluded_executions=exclusions,
            is_single_revision=is_single_rev,
            revisions_detected=detected_revs or ["unknown"],
        )

        failing_execs = [e for e in compatible_executions if e.outcome in (TestExecutionOutcome.FAILED, TestExecutionOutcome.ERROR)]
        passing_execs = [e for e in compatible_executions if e.outcome == TestExecutionOutcome.PASSED]

        total_failing = len(failing_execs)
        total_passing = len(passing_execs)

        if total_failing == 0 or total_passing == 0:
            # Insufficient passing or failing evidence; return empty spectrum with valid summary
            return [], evidence_summary

        # 4. Map statement coverage across all compatible executions
        # Key: (file_path, line_number) -> (Set[failing_exec_ids], Set[passing_exec_ids])
        statement_coverage: Dict[Tuple[str, int], Tuple[Set[str], Set[str]]] = {}

        for exec_rec in compatible_executions:
            exec_id = exec_rec.execution_id
            is_fail = exec_rec.outcome in (TestExecutionOutcome.FAILED, TestExecutionOutcome.ERROR)

            for file_path, file_cov in exec_rec.files_coverage.items():
                norm_path = file_path.replace("\\", "/")
                # Apply optional source root filter if provided
                if source_root_filter and not norm_path.startswith(source_root_filter):
                    continue

                for line in file_cov.executed_lines:
                    loc_key = (norm_path, line)
                    if loc_key not in statement_coverage:
                        statement_coverage[loc_key] = (set(), set())

                    fail_set, pass_set = statement_coverage[loc_key]
                    if is_fail:
                        fail_set.add(exec_id)
                    else:
                        pass_set.add(exec_id)

        # 5. Build SpectrumLocation instances
        spectrum_locations: List[SpectrumLocation] = []

        for (file_path, line_num), (fail_set, pass_set) in statement_coverage.items():
            ef = len(fail_set)
            ep = len(pass_set)
            nf = max(0, total_failing - ef)
            np = max(0, total_passing - ep)

            score = calculate_ochiai(ef=ef, ep=ep, nf=nf)

            spectrum_locations.append(
                SpectrumLocation(
                    file_path=file_path,
                    line_number=line_num,
                    ef=ef,
                    ep=ep,
                    nf=nf,
                    np=np,
                    ochiai_score=score,
                    failing_execution_ids=sorted(fail_set),
                    passing_execution_ids=sorted(pass_set),
                )
            )

        return spectrum_locations, evidence_summary

