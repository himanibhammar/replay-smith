"""Revision compatibility validator and cross-revision comparative analyzer."""

import logging
import os
import subprocess
from typing import Dict, List, Optional, Tuple
from replaysmith.engine.localization.models import RevisionDiffSummary, TestExecutionCoverage

logger = logging.getLogger("replaysmith.localization.revision")


class RevisionComparator:
    """Validates source revision consistency and analyzes differences across application revisions."""

    @classmethod
    def check_revision_consistency(
        cls,
        executions: List[TestExecutionCoverage],
    ) -> Tuple[bool, List[str], Dict[str, str]]:
        """Validate whether all execution spectra originate from the identical source revision.

        Args:
            executions: List of TestExecutionCoverage records.

        Returns:
            Tuple of (is_single_revision, list_of_detected_revisions, exclusion_reasons_by_id).
        """
        revisions = list({e.source_revision for e in executions if e.source_revision and e.source_revision != "unknown"})
        exclusion_reasons: Dict[str, str] = {}

        if len(revisions) <= 1:
            return True, revisions, exclusion_reasons

        # Identify dominant revision based on failing executions
        failing_revs = [e.source_revision for e in executions if e.outcome.value == "FAILED" and e.source_revision != "unknown"]
        dominant_rev = failing_revs[0] if failing_revs else revisions[0]

        for e in executions:
            if e.source_revision != dominant_rev and e.source_revision != "unknown":
                exclusion_reasons[e.execution_id] = (
                    f"Incompatible source revision '{e.source_revision}' (expected dominant revision '{dominant_rev}'). "
                    f"Cross-revision line spectra cannot be silently combined."
                )

        return False, revisions, exclusion_reasons

    @classmethod
    def compare_git_revisions(
        cls,
        repo_path: str,
        base_revision: str,
        comparison_revision: str,
    ) -> RevisionDiffSummary:
        """Inspect Git metadata to identify changed files and modified line ranges between revisions.

        Args:
            repo_path: Path to Git repository.
            base_revision: Commit hash or branch of base (e.g. buggy) variant.
            comparison_revision: Commit hash or branch of comparison (e.g. fixed) variant.

        Returns:
            RevisionDiffSummary record documenting code delta and potential line shifts.
        """
        changed_files: List[str] = []
        changed_lines: Dict[str, List[Dict[str, int]]] = {}
        warning: Optional[str] = None

        if not os.path.exists(repo_path):
            return RevisionDiffSummary(
                base_revision=base_revision,
                comparison_revision=comparison_revision,
                mapping_method="unavailable",
                uncertainty_warning=f"Repository path '{repo_path}' does not exist on host.",
            )

        try:
            cmd = ["git", "diff", "--name-only", base_revision, comparison_revision]
            res = subprocess.run(
                cmd,
                cwd=repo_path,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode == 0:
                changed_files = [line.strip() for line in res.stdout.splitlines() if line.strip()]
            else:
                warning = f"Git diff exited with code {res.returncode}: {res.stderr.strip()}"
        except Exception as exc:
            warning = f"Failed to execute git diff: {str(exc)}"

        return RevisionDiffSummary(
            base_revision=base_revision,
            comparison_revision=comparison_revision,
            changed_files=changed_files,
            changed_line_ranges=changed_lines,
            mapping_method="git_diff",
            uncertainty_warning=warning or (
                "Caution: Comparative cross-revision analysis does not guarantee identical line numbering."
                if changed_files else None
            ),
        )

