"""Unit tests for execution spectrum construction, revision compatibility, and evidence analysis."""

import pytest
from replaysmith.engine.localization.analysis.spectrum_builder import SpectrumBuilder
from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    EvidenceQualityGrade,
    FileCoverageData,
    TestExecutionCoverage,
    TestExecutionOutcome,
)


def _make_sample_coverage(
    exec_id: str,
    outcome: TestExecutionOutcome,
    rev: str = "rev-commit-1",
    lines_dict: dict[str, list[int]] | None = None,
) -> TestExecutionCoverage:
    files_cov = {}
    if lines_dict:
        for p, lines in lines_dict.items():
            files_cov[p] = FileCoverageData(
                file_path=p,
                executed_lines=lines,
                missing_lines=[],
                total_statements=len(lines) + 5,
                coverage_ratio=0.8,
            )
    return TestExecutionCoverage(
        execution_id=exec_id,
        test_name=f"test_{exec_id}",
        test_type="unit",
        outcome=outcome,
        source_revision=rev,
        files_coverage=files_cov,
    )


def test_spectrum_builder_standard_passing_failing():
    """Verify correct ef, ep, nf, np derivation from passing and failing executions."""
    exec_fail = _make_sample_coverage(
        exec_id="fail-1",
        outcome=TestExecutionOutcome.FAILED,
        lines_dict={"src/app.py": [10, 20, 30]},
    )
    exec_pass_1 = _make_sample_coverage(
        exec_id="pass-1",
        outcome=TestExecutionOutcome.PASSED,
        lines_dict={"src/app.py": [10, 40]},
    )
    exec_pass_2 = _make_sample_coverage(
        exec_id="pass-2",
        outcome=TestExecutionOutcome.PASSED,
        lines_dict={"src/app.py": [10, 50]},
    )

    locs, summary = SpectrumBuilder.build_spectrum([exec_fail, exec_pass_1, exec_pass_2])

    assert summary.quality_grade in (EvidenceQualityGrade.HIGH, EvidenceQualityGrade.MEDIUM)
    assert summary.passing_executions_count == 2
    assert summary.failing_executions_count == 1
    assert summary.compatible_executions_count == 3
    assert summary.excluded_executions_count == 0

    # Line 10: Executed by fail-1, pass-1, pass-2 -> ef=1, ep=2, nf=0, np=0
    l10 = next(l for l in locs if l.line_number == 10)
    assert l10.ef == 1
    assert l10.ep == 2
    assert l10.nf == 0
    assert l10.np == 0
    assert "fail-1" in l10.failing_execution_ids
    assert "pass-1" in l10.passing_execution_ids
    assert "pass-2" in l10.passing_execution_ids

    # Line 20: Executed only by fail-1 -> ef=1, ep=0, nf=0, np=2
    l20 = next(l for l in locs if l.line_number == 20)
    assert l20.ef == 1
    assert l20.ep == 0
    assert l20.nf == 0
    assert l20.np == 2
    assert l20.ochiai_score == 1.0  # Suspected fault!

    # Line 40: Executed only by pass-1 -> ef=0, ep=1, nf=1, np=1
    l40 = next(l for l in locs if l.line_number == 40)
    assert l40.ef == 0
    assert l40.ep == 1
    assert l40.ochiai_score == 0.0


def test_spectrum_builder_deduplication():
    """Verify repeated execution records with identical ID are deduplicated."""
    e1 = _make_sample_coverage("run-1", TestExecutionOutcome.FAILED, lines_dict={"a.py": [1, 2]})
    e1_dup = _make_sample_coverage("run-1", TestExecutionOutcome.FAILED, lines_dict={"a.py": [1, 2]})
    e2 = _make_sample_coverage("run-2", TestExecutionOutcome.PASSED, lines_dict={"a.py": [1]})

    locs, summary = SpectrumBuilder.build_spectrum([e1, e1_dup, e2])
    assert summary.total_executions == 2
    assert summary.failing_executions_count == 1
    assert summary.passing_executions_count == 1


def test_spectrum_builder_revision_compatibility_exclusion():
    """Verify incompatible source revisions are safely excluded and audited."""
    e_fail_rev1 = _make_sample_coverage("fail-1", TestExecutionOutcome.FAILED, rev="rev-A", lines_dict={"a.py": [10]})
    e_pass_rev1 = _make_sample_coverage("pass-1", TestExecutionOutcome.PASSED, rev="rev-A", lines_dict={"a.py": [10]})
    # Incompatible execution on different branch/revision
    e_pass_rev2 = _make_sample_coverage("pass-2", TestExecutionOutcome.PASSED, rev="rev-B", lines_dict={"a.py": [10, 20]})

    locs, summary = SpectrumBuilder.build_spectrum(
        [e_fail_rev1, e_pass_rev1, e_pass_rev2],
        strict_single_revision=True,
    )

    assert summary.is_single_revision is False
    assert summary.excluded_executions_count == 1
    assert "pass-2" in summary.exclusion_reasons
    assert "Incompatible source revision 'rev-B'" in summary.exclusion_reasons["pass-2"]
    assert summary.compatible_executions_count == 2


def test_spectrum_builder_insufficient_evidence_when_no_failing():
    """Verify insufficient evidence reporting when zero failing executions exist."""
    e_pass_1 = _make_sample_coverage("pass-1", TestExecutionOutcome.PASSED, lines_dict={"a.py": [10]})
    e_pass_2 = _make_sample_coverage("pass-2", TestExecutionOutcome.PASSED, lines_dict={"a.py": [20]})

    locs, summary = SpectrumBuilder.build_spectrum([e_pass_1, e_pass_2])
    assert summary.quality_grade == EvidenceQualityGrade.INSUFFICIENT
    assert summary.failing_executions_count == 0
    assert len(locs) == 0
    assert any("Zero failing test executions" in r for r in summary.quality_reasons)


def test_spectrum_builder_insufficient_evidence_when_no_passing():
    """Verify insufficient evidence reporting when zero passing executions exist."""
    e_fail = _make_sample_coverage("fail-1", TestExecutionOutcome.FAILED, lines_dict={"a.py": [10]})

    locs, summary = SpectrumBuilder.build_spectrum([e_fail])
    assert summary.quality_grade == EvidenceQualityGrade.INSUFFICIENT
    assert summary.passing_executions_count == 0
    assert len(locs) == 0
    assert any("Zero passing test executions" in r for r in summary.quality_reasons)


def test_spectrum_builder_source_root_filter():
    """Verify source_root_filter excludes non-matching file paths."""
    e_fail = _make_sample_coverage(
        "fail-1",
        TestExecutionOutcome.FAILED,
        lines_dict={
            "demo_shop/services/checkout.py": [10, 20],
            "third_party/lib.py": [5, 6],
        },
    )
    e_pass = _make_sample_coverage(
        "pass-1",
        TestExecutionOutcome.PASSED,
        lines_dict={
            "demo_shop/services/checkout.py": [10],
            "third_party/lib.py": [5],
        },
    )

    locs, _ = SpectrumBuilder.build_spectrum(
        [e_fail, e_pass],
        source_root_filter="demo_shop/",
    )

    paths = {l.file_path for l in locs}
    assert paths == {"demo_shop/services/checkout.py"}
    assert not any("third_party" in p for p in paths)

