"""Report generator and source context extractor for fault localization."""

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from replaysmith.engine.localization.models import (
    EvidenceQualityGrade,
    FaultLocalizationReport,
    LocalizationConfiguration,
    LocalizationDiscriminationSummary,
    LocalizationEvidenceSummary,
    RevisionDiffSummary,
    SourceContextLine,
    SuspiciousLocation,
)

logger = logging.getLogger("replaysmith.localization.reporting")


class SourceContextExtractor:
    """Safely extracts source code context lines around suspicious statements with path traversal defense."""

    def __init__(self, allowed_source_roots: Optional[List[Union[str, Path]]] = None) -> None:
        self.allowed_roots: List[Path] = [
            Path(r).resolve() for r in (allowed_source_roots or [Path.cwd()])
        ]

    def _resolve_safe_source_path(self, relative_path: str) -> Optional[Path]:
        """Verify that the requested file resolves within one of the allowed source roots."""
        clean_path = relative_path.replace("\\", "/").lstrip("/")
        # Path traversal guard
        if ".." in clean_path.split("/"):
            logger.warning("Path traversal sequence detected in source path: %s", relative_path)
            return None

        for root in self.allowed_roots:
            candidate = (root / clean_path).resolve()
            try:
                candidate.relative_to(root)
                if candidate.exists() and candidate.is_file():
                    return candidate
            except ValueError:
                continue

            # Also check if clean_path is inside root/src or subpackages
            for sub in ["src", "demo-shop/src", "demo_shop/src", "apps/backend/src"]:
                candidate = (root / sub / clean_path).resolve()
                try:
                    candidate.relative_to(root)
                    if candidate.exists() and candidate.is_file():
                        return candidate
                except ValueError:
                    continue

        return None

    def extract_context(
        self,
        file_path: str,
        line_number: int,
        window_size: int = 5,
    ) -> List[SourceContextLine]:
        """Extract lines within window_size before and after the target line."""
        resolved = self._resolve_safe_source_path(file_path)
        if not resolved:
            return []

        try:
            with open(resolved, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except Exception as exc:
            logger.warning("Could not read source file %s: %s", resolved, exc)
            return []

        total_lines = len(lines)
        if line_number < 1 or line_number > total_lines:
            return []

        start_idx = max(0, line_number - 1 - window_size)
        end_idx = min(total_lines, line_number + window_size)

        context_lines: List[SourceContextLine] = []
        for idx in range(start_idx, end_idx):
            curr_line_num = idx + 1
            content = lines[idx].rstrip("\r\n")
            context_lines.append(
                SourceContextLine(
                    line_number=curr_line_num,
                    content=content,
                    is_target=(curr_line_num == line_number),
                )
            )

        return context_lines


def generate_explanation(
    ochiai_score: float,
    ef: int,
    ep: int,
    total_failing: int,
    total_passing: int,
    quality_grade: EvidenceQualityGrade,
) -> str:
    """Generate human-readable scientific rationale for suspiciousness ranking."""
    if quality_grade == EvidenceQualityGrade.INSUFFICIENT:
        return (
            f"Ochiai score: {ochiai_score:.4f} (UNRELIABLE due to insufficient evidence: "
            f"{total_failing} failing, {total_passing} passing executions). "
            f"Executed in {ef} failing and {ep} passing run(s)."
        )

    if ep == 0 and ef > 0:
        return (
            f"Statement executed exclusively in failing executions ({ef}/{total_failing} failing, "
            f"0/{total_passing} passing). Ochiai suspiciousness score: {ochiai_score:.4f}."
        )
    elif ef == total_failing and ep > 0:
        return (
            f"Statement executed in all failing executions ({ef}/{total_failing}) and {ep}/{total_passing} "
            f"passing executions. Ochiai suspiciousness score: {ochiai_score:.4f}."
        )
    else:
        return (
            f"Statement executed in {ef}/{total_failing} failing runs and {ep}/{total_passing} "
            f"passing runs. Ochiai suspiciousness score: {ochiai_score:.4f}."
        )


class FaultLocalizationReportGenerator:
    """Assembles comprehensive FaultLocalizationReport domain objects from Ochiai rankings and spectra."""

    def __init__(
        self,
        source_roots: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        self.context_extractor = SourceContextExtractor(source_roots)

    def generate_report(
        self,
        localization_id: str,
        ranked_locations: List[SuspiciousLocation],
        evidence_summary: LocalizationEvidenceSummary,
        configuration: LocalizationConfiguration,
        workflow_id: Optional[str] = None,
        target_failure_hash: Optional[str] = None,
        synthesis_id: Optional[str] = None,
        known_defect_evaluation: Optional[Dict[str, Any]] = None,
        tie_aware_evaluation: Optional[Dict[str, Any]] = None,
        discrimination_summary: Optional[LocalizationDiscriminationSummary] = None,
        revision_diff: Optional[RevisionDiffSummary] = None,
    ) -> FaultLocalizationReport:
        """Construct full FaultLocalizationReport with source context and explanations."""
        suspicious_locations: List[SuspiciousLocation] = []

        total_failing = evidence_summary.failing_executions_count
        total_passing = evidence_summary.passing_executions_count

        for ranked in ranked_locations[: configuration.max_rankings]:
            # Extract source context if enabled
            context_lines: List[SourceContextLine] = []
            if configuration.include_source_context:
                context_lines = self.context_extractor.extract_context(
                    file_path=ranked.file_path,
                    line_number=ranked.line_number,
                    window_size=configuration.context_window_size,
                )

            # Generate natural explanation
            explanation = generate_explanation(
                ochiai_score=ranked.ochiai_score,
                ef=ranked.ef,
                ep=ranked.ep,
                total_failing=total_failing,
                total_passing=total_passing,
                quality_grade=evidence_summary.quality_grade,
            )

            suspicious_locations.append(
                SuspiciousLocation(
                    rank=ranked.rank,
                    file_path=ranked.file_path,
                    line_number=ranked.line_number,
                    ochiai_score=ranked.ochiai_score,
                    ef=ranked.ef,
                    ep=ranked.ep,
                    nf=ranked.nf,
                    np=ranked.np,
                    total_contributing_executions=ranked.total_contributing_executions,
                    failing_execution_ids=ranked.failing_execution_ids,
                    passing_execution_ids=ranked.passing_execution_ids,
                    source_revision=ranked.source_revision,
                    evidence_quality=evidence_summary.quality_grade,
                    explanation=explanation,
                    source_context=context_lines,
                )
            )

        top_1 = suspicious_locations[0] if suspicious_locations else None

        return FaultLocalizationReport(
            localization_id=localization_id,
            workflow_id=workflow_id,
            target_failure_hash=target_failure_hash,
            synthesis_id=synthesis_id,
            configuration=configuration,
            evidence_summary=evidence_summary,
            rankings=suspicious_locations,
            top_1_location=top_1,
            known_defect_evaluation=known_defect_evaluation,
            tie_aware_evaluation=tie_aware_evaluation,
            discrimination_summary=discrimination_summary,
            revision_diff=revision_diff,
        )

    @staticmethod
    def format_markdown(report: FaultLocalizationReport) -> str:
        """Format the report into clean GitHub Flavored Markdown distinguishing Spectrum Adequacy and Localization Discrimination."""
        lines = [
            f"# Fault Localization Report: `{report.localization_id}`",
            "",
            f"- **Workflow ID**: `{report.workflow_id or 'N/A'}`",
            f"- **Failure Fingerprint**: `{report.target_failure_hash or 'N/A'}`",
            "",
            "## Evidence Evaluation Dimensions",
            "",
            "### Dimension A: Spectrum Adequacy",
            f"- **Adequacy Grade**: **{report.evidence_summary.spectrum_adequacy.value}**",
            f"- **Diversity Score**: `{report.evidence_summary.diversity_score:.2f}`",
            f"- **Compatible Executions**: {report.evidence_summary.compatible_executions_count} "
            f"({report.evidence_summary.failing_executions_count} failing, "
            f"{report.evidence_summary.passing_executions_count} passing)",
            f"- **Distinct Scenarios**: {report.evidence_summary.distinct_failing_scenarios_count} failing scenario(s), "
            f"{report.evidence_summary.distinct_passing_scenarios_count} passing scenario(s)",
            f"- **Single Revision**: {'Yes' if report.evidence_summary.is_single_revision else 'No'}",
        ]

        if report.discrimination_summary:
            ds = report.discrimination_summary
            p1_str = f"{ds.expected_top_1_prob * 100.0:.2f}%" if ds.expected_top_1_prob is not None else "N/A"
            p3_str = f"{ds.expected_top_3_prob * 100.0:.2f}%" if ds.expected_top_3_prob is not None else "N/A"
            p5_str = f"{ds.expected_top_5_prob * 100.0:.2f}%" if ds.expected_top_5_prob is not None else "N/A"
            lines.extend([
                "",
                "### Dimension B: Localization Discrimination",
                f"- **Discrimination Grade**: **{ds.grade.value}**",
                f"- **Highest Suspiciousness Score**: `{ds.highest_suspiciousness_score:.4f}`",
                f"- **Highest-Score Tie Group Size**: {ds.highest_scoring_tie_group_size} statement(s)",
                f"- **Unique Suspiciousness Scores**: {ds.unique_suspiciousness_scores_count}",
                f"- **Defect Distinguishable**: {'Yes' if ds.is_defect_distinguishable else 'No (Tied in basic block)'}",
                f"- **Expected Rank**: #{ds.expected_rank if ds.expected_rank is not None else 'N/A'}",
                f"- **Expected MRR**: `{ds.expected_mrr:.4f}`" if ds.expected_mrr is not None else "- **Expected MRR**: `N/A`",
                f"- **Expected Top-1 Probability**: `{p1_str}`",
                f"- **Expected Top-3 Probability**: `{p3_str}`",
                f"- **Expected Top-5 Probability**: `{p5_str}`",
            ])

        lines.extend([
            "",
            "## Suspicious Locations Ranking (Ochiai)",
            "",
            "| Rank | File | Line | Ochiai Score | ef (Fail) | ep (Pass) | Explanation |",
            "| :--- | :--- | :--- | :----------- | :-------- | :-------- | :---------- |",
        ])

        for loc in report.rankings[:15]:
            score_str = f"{loc.ochiai_score:.4f}"
            expl_short = loc.explanation.split(".")[0]
            lines.append(
                f"| #{loc.rank} | `{loc.file_path}` | {loc.line_number} | **{score_str}** | {loc.ef} | {loc.ep} | {expl_short} |"
            )

        if report.tie_aware_evaluation:
            te = report.tie_aware_evaluation
            p1_val = te.get('expected_top_1_prob', 0.0) * 100.0
            p3_val = te.get('expected_top_3_prob', 0.0) * 100.0
            p5_val = te.get('expected_top_5_prob', 0.0) * 100.0
            disc_grade_val = te.get('discrimination_grade', 'N/A')
            if hasattr(disc_grade_val, 'value'):
                disc_grade_val = disc_grade_val.value
            lines.extend([
                "",
                "## Ground Truth Benchmark Evaluation (Tie-Aware)",
                "",
                f"- **Defect File**: `{te.get('defect_file')}`",
                f"- **Defect Lines**: `{te.get('defect_lines')}`",
                f"- **Evaluation Denominator**: {te.get('total_executable_statements')} executable statements",
                f"- **Tied Equivalence Group**: {'Yes' if te.get('is_tied') else 'No'} (Group size: {te.get('tie_group_size')}, Rank interval: {te.get('rank_interval')})",
                f"- **Belongs to Top Tie Group**: {'Yes' if te.get('in_top_tie_group') else 'No'}",
                f"- **Localization Discrimination**: **{disc_grade_val}**",
                "",
                "### Metric Calibration Matrix",
                "",
                "| Metric | Deterministic Display | Tie-Aware Expected | Conservative (Worst-Case) |",
                "| :--- | :---: | :---: | :---: |",
                f"| **Rank** | #{te.get('deterministic_display_rank')} | #{te.get('expected_rank')} | #{te.get('conservative_rank')} |",
                f"| **Top-1** | {'Yes (Optimistic)' if te.get('optimistic_top_1') else 'No (Optimistic)'} | {p1_val:.2f}% (Expected Prob) | {'Yes (Conservative)' if te.get('conservative_top_1') else 'No (Conservative)'} |",
                f"| **Top-3** | {'Yes (Optimistic)' if te.get('optimistic_top_3') else 'No (Optimistic)'} | {p3_val:.2f}% (Expected Prob) | {'Yes (Conservative)' if te.get('conservative_top_3') else 'No (Conservative)'} |",
                f"| **Top-5** | {'Yes (Optimistic)' if te.get('optimistic_top_5') else 'No (Optimistic)'} | {p5_val:.2f}% (Expected Prob) | {'Yes (Conservative)' if te.get('conservative_top_5') else 'No (Conservative)'} |",
                f"| **Reciprocal Rank (MRR)** | `{te.get('deterministic_mrr', 0.0):.4f}` | `{te.get('expected_mrr', 0.0):.4f}` | `{te.get('conservative_mrr', 0.0):.4f}` |",
                f"| **EXAM Score** | `{te.get('deterministic_exam_score', 0.0):.2f}%` | `{te.get('expected_exam_score', 0.0):.2f}%` | `{te.get('conservative_exam_score', 0.0):.2f}%` |",
                "",
                "### Evaluation Diagnostic Notes",
                "",
            ])
            for note in te.get("evaluation_notes", []):
                lines.append(f"> [!NOTE]  \n> {note}")
        elif report.known_defect_evaluation:
            lines.extend([
                "",
                "## Ground Truth Benchmark Evaluation",
                "",
                f"- **Defect File**: `{report.known_defect_evaluation.get('defect_file')}`",
                f"- **Defect Lines**: `{report.known_defect_evaluation.get('defect_lines')}`",
                f"- **Best Defect Rank**: #{report.known_defect_evaluation.get('best_rank')}",
                f"- **Top-1 Hit**: {'Yes' if report.known_defect_evaluation.get('top_1_hit') else 'No'}",
                f"- **Top-3 Hit**: {'Yes' if report.known_defect_evaluation.get('top_3_hit') else 'No'}",
                f"- **Top-5 Hit**: {'Yes' if report.known_defect_evaluation.get('top_5_hit') else 'No'}",
                f"- **MRR (Mean Reciprocal Rank)**: `{report.known_defect_evaluation.get('mrr', 0.0):.4f}`",
            ])

        return "\n".join(lines)

        return "\n".join(lines)
