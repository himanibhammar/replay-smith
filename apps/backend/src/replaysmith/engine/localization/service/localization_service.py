"""Service layer coordinating fault localization lifecycle and reporting."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import uuid

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.analysis.evidence_analyzer import EvidenceAnalyzer
from replaysmith.engine.localization.analysis.ochiai import rank_spectrum_locations
from replaysmith.engine.localization.analysis.revision_comparator import RevisionComparator
from replaysmith.engine.localization.analysis.spectrum_builder import SpectrumBuilder
from replaysmith.engine.localization.analysis.tie_aware_evaluator import (
    TieAwareBenchmarkEvaluation,
    TieAwareEvaluator,
)
from replaysmith.engine.localization.models import (
    FaultLocalizationReport,
    LocalizationConfiguration,
    RevisionDiffSummary,
    TestExecutionCoverage,
)
from replaysmith.engine.localization.reporting.report_generator import (
    FaultLocalizationReportGenerator,
)

logger = logging.getLogger("replaysmith.localization.service")


class FaultLocalizationService:
    """High-level service for executing spectrum-based fault localization and persisting artifacts."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        source_roots: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.source_roots = source_roots or [Path.cwd()]
        self.report_generator = FaultLocalizationReportGenerator(source_roots=self.source_roots)

    def analyze_executions(
        self,
        executions: List[TestExecutionCoverage],
        configuration: Optional[LocalizationConfiguration] = None,
        workflow_id: Optional[str] = None,
        target_failure_hash: Optional[str] = None,
        synthesis_id: Optional[str] = None,
        known_defect_info: Optional[Dict[str, Any]] = None,
        comparison_executions: Optional[List[TestExecutionCoverage]] = None,
    ) -> FaultLocalizationReport:
        """Run complete fault localization analysis on the provided test execution traces."""
        config = configuration or LocalizationConfiguration()
        loc_id = f"loc_{uuid.uuid4().hex[:12]}"

        logger.info(
            "Starting fault localization %s (workflow=%s, executions=%d)",
            loc_id,
            workflow_id,
            len(executions),
        )

        # 1 & 2. Build execution spectrum and compute per-statement frequencies with evidence audit
        spectrum_locations, evidence_summary = SpectrumBuilder.build_spectrum(
            executions=executions,
            source_root_filter=config.source_root_filter,
            strict_single_revision=config.strict_single_revision,
        )

        # 2b. Optional (default off): control-dependence propagation, see analysis/control_dependence.py
        if config.control_dependence_propagation:
            from replaysmith.engine.localization.analysis.control_dependence import propagate_control_dependence
            spectrum_locations = propagate_control_dependence(spectrum_locations, self.source_roots)

        # 3. Ochiai ranking with deterministic tie-breaking
        ranked_locations = rank_spectrum_locations(
            locations=spectrum_locations,
            min_threshold=config.min_ochiai_threshold,
            max_rankings=config.max_rankings,
        )

        # 4. Comparative cross-revision analysis (if requested)
        revision_diff: Optional[RevisionDiffSummary] = None
        if comparison_executions:
            base_rev = evidence_summary.source_revisions_detected[0] if evidence_summary.source_revisions_detected else "unknown"
            comp_revs = [e.source_revision for e in comparison_executions if e.source_revision != "unknown"]
            comp_rev = comp_revs[0] if comp_revs else "comparison"
            revision_diff = RevisionComparator.compare_revisions(
                base_revision=base_rev,
                comparison_revision=comp_rev,
            )

        # 5. Evaluate against known defect ground truth (if benchmark info provided)
        known_defect_evaluation: Optional[Dict[str, Any]] = None
        tie_aware_evaluation: Optional[Dict[str, Any]] = None
        tie_eval_obj = None
        if known_defect_info:
            defect_file = known_defect_info.get("file_path", "")
            defect_lines = list(known_defect_info.get("lines", []))
            
            # Determine evaluation denominator:
            # If explicit total statements provided, use that; else total locations analyzed in spectrum
            denom = known_defect_info.get("total_executable_statements") or len(spectrum_locations) or len(ranked_locations)
            
            tie_eval = TieAwareEvaluator.evaluate(
                ranked_locations=ranked_locations,
                defect_file=defect_file,
                defect_lines=defect_lines,
                total_executable_statements=denom,
                spectrum_adequacy=evidence_summary.spectrum_adequacy,
            )
            tie_eval_obj = tie_eval
            tie_aware_evaluation = tie_eval.model_dump()
            
            # Backward-compatible known_defect_evaluation dictionary enriched with tie metrics:
            known_defect_evaluation = {
                "defect_file": defect_file,
                "defect_lines": sorted(defect_lines),
                "best_rank": tie_eval.deterministic_display_rank,
                "top_1_hit": tie_eval.optimistic_top_1,
                "top_3_hit": tie_eval.optimistic_top_3,
                "top_5_hit": tie_eval.optimistic_top_5,
                "mrr": tie_eval.deterministic_mrr,
                "matched_statements": tie_eval.matched_statements,
                # Tie-aware additions:
                "is_tied": tie_eval.is_tied,
                "tie_group_size": tie_eval.tie_group_size,
                "rank_interval": tie_eval.rank_interval,
                "in_top_tie_group": tie_eval.in_top_tie_group,
                "conservative_top_1": tie_eval.conservative_top_1,
                "conservative_top_3": tie_eval.conservative_top_3,
                "conservative_top_5": tie_eval.conservative_top_5,
                "expected_rank": tie_eval.expected_rank,
                "expected_mrr": tie_eval.expected_mrr,
                "conservative_mrr": tie_eval.conservative_mrr,
                "expected_exam_score": tie_eval.expected_exam_score,
                "conservative_exam_score": tie_eval.conservative_exam_score,
                "expected_top_1_prob": tie_eval.expected_top_1_prob,
                "expected_top_3_prob": tie_eval.expected_top_3_prob,
                "expected_top_5_prob": tie_eval.expected_top_5_prob,
                "discrimination_grade": tie_eval.discrimination_grade.value,
                "unique_suspiciousness_scores_count": tie_eval.unique_suspiciousness_scores_count,
                "highest_score_tie_group_size": tie_eval.highest_score_tie_group_size,
                "is_defect_distinguishable": tie_eval.is_defect_distinguishable,
                "evaluation_notes": tie_eval.evaluation_notes,
            }

        # Dimension B: Localization Discrimination Summary
        discrimination_summary = TieAwareEvaluator.build_discrimination_summary(
            ranked_locations=ranked_locations,
            tie_eval=tie_eval_obj,
        )

        # 6. Generate report
        report = self.report_generator.generate_report(
            localization_id=loc_id,
            ranked_locations=ranked_locations,
            evidence_summary=evidence_summary,
            configuration=config,
            workflow_id=workflow_id,
            target_failure_hash=target_failure_hash,
            synthesis_id=synthesis_id,
            known_defect_evaluation=known_defect_evaluation,
            tie_aware_evaluation=tie_aware_evaluation,
            discrimination_summary=discrimination_summary,
            revision_diff=revision_diff,
        )

        # 7. Persist report artifact
        self.artifact_store.save_localization_report(report)
        logger.info("Fault localization %s completed: %d ranked locations", loc_id, len(report.rankings))

        return report

    def get_report(self, localization_id: str) -> Optional[FaultLocalizationReport]:
        """Retrieve a stored fault localization report by its ID."""
        return self.artifact_store.load_localization_report(localization_id)

    def list_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors for all stored localization reports."""
        return self.artifact_store.list_localization_reports(workflow_id)
