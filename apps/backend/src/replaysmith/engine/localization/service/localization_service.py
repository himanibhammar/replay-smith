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
        if known_defect_info:
            defect_file = known_defect_info.get("file_path", "")
            defect_lines_set = set(known_defect_info.get("lines", []))
            
            best_rank: Optional[int] = None
            matched_statements: List[Dict[str, Any]] = []

            norm_defect_file = defect_file.replace("\\", "/").lstrip("/")

            for ranked in ranked_locations:
                r_file = ranked.file_path.replace("\\", "/").lstrip("/")
                if r_file.endswith(norm_defect_file) or norm_defect_file.endswith(r_file):
                    if ranked.line_number in defect_lines_set:
                        if best_rank is None:
                            best_rank = ranked.rank
                        matched_statements.append({
                            "rank": ranked.rank,
                            "file_path": ranked.file_path,
                            "line_number": ranked.line_number,
                            "ochiai_score": ranked.ochiai_score,
                        })

            top_1 = (best_rank == 1) if best_rank is not None else False
            top_3 = (best_rank <= 3) if best_rank is not None else False
            top_5 = (best_rank <= 5) if best_rank is not None else False
            mrr = (1.0 / best_rank) if best_rank is not None else 0.0

            known_defect_evaluation = {
                "defect_file": defect_file,
                "defect_lines": sorted(list(defect_lines_set)),
                "best_rank": best_rank,
                "top_1_hit": top_1,
                "top_3_hit": top_3,
                "top_5_hit": top_5,
                "mrr": round(mrr, 4),
                "matched_statements": matched_statements,
            }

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
