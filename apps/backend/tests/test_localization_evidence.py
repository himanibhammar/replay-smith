"""Unit tests for evidence analyzer, quality grading, and diversity scoring."""

import pytest
from replaysmith.engine.localization.analysis.evidence_analyzer import EvidenceAnalyzer
from replaysmith.engine.localization.models import (
    EvidenceQualityGrade,
    FileCoverageData,
    TestExecutionCoverage,
    TestExecutionOutcome,
)


def _make_exec(
    exec_id: str,
    outcome: TestExecutionOutcome,
    revision: str = "rev_01",
    lines: list[int] = None,
) -> TestExecutionCoverage:
    lines = lines or [1, 2, 3]
    return TestExecutionCoverage(
        execution_id=exec_id,
        test_name=f"test_{exec_id}",
        outcome=outcome,
        source_revision=revision,
        files_coverage={
            "service.py": FileCoverageData(
                file_path="service.py",
                executed_lines=lines,
                total_statements=10,
            )
        },
    )


def test_evidence_insufficient_when_no_failing() -> None:
    executions = [
        _make_exec("p1", TestExecutionOutcome.PASSED),
        _make_exec("p2", TestExecutionOutcome.PASSED),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.INSUFFICIENT
    assert summary.failing_executions_count == 0
    assert summary.passing_executions_count == 2
    assert any("Zero failing test executions" in r for r in summary.quality_reasons)


def test_evidence_insufficient_when_no_passing() -> None:
    executions = [
        _make_exec("f1", TestExecutionOutcome.FAILED),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.INSUFFICIENT
    assert summary.failing_executions_count == 1
    assert summary.passing_executions_count == 0
    assert any("Zero passing test executions" in r for r in summary.quality_reasons)


def test_evidence_high_quality_diverse_single_revision() -> None:
    executions = [
        _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12]),
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_01", [1, 2, 3]),
        _make_exec("p2", TestExecutionOutcome.PASSED, "rev_01", [4, 5, 6]),
        _make_exec("p3", TestExecutionOutcome.PASSED, "rev_01", [7, 8, 9]),
        _make_exec("p4", TestExecutionOutcome.PASSED, "rev_01", [1, 5, 8]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.HIGH
    assert summary.is_single_revision is True
    assert summary.diversity_score >= 0.6
    assert summary.failing_executions_count == 1
    assert summary.passing_executions_count == 4


def test_evidence_cross_revision_detection() -> None:
    executions = [
        _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11]),
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_02", [1, 2]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.is_single_revision is False
    assert len(summary.source_revisions_detected) == 2
    assert any("Executions span multiple revisions" in r for r in summary.quality_reasons)
