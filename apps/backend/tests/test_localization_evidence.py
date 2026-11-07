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


def test_evidence_medium_quality_single_failing_scenario() -> None:
    """A single failing test with diverse passing tests should receive MEDIUM grade."""
    executions = [
        _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12]),
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_01", [1, 2, 3]),
        _make_exec("p2", TestExecutionOutcome.PASSED, "rev_01", [4, 5, 6]),
        _make_exec("p3", TestExecutionOutcome.PASSED, "rev_01", [7, 8, 9]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.MEDIUM
    assert summary.is_single_revision is True
    assert summary.distinct_failing_scenarios_count == 1
    assert summary.distinct_passing_scenarios_count == 3
    assert any("Single failure scenario observed" in r for r in summary.quality_reasons)


def test_evidence_repeated_failing_test_remains_medium() -> None:
    """Multiple repetitions of the same failing test do not increase distinct failure diversity."""
    f1_a = _make_exec("f1_run1", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12])
    f1_b = _make_exec("f1_run2", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12])
    f1_a.test_name = "test_checkout_bug"
    f1_b.test_name = "test_checkout_bug"  # Same test repeated

    executions = [
        f1_a,
        f1_b,
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_01", [1, 2, 3]),
        _make_exec("p2", TestExecutionOutcome.PASSED, "rev_01", [4, 5, 6]),
        _make_exec("p3", TestExecutionOutcome.PASSED, "rev_01", [7, 8, 9]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.MEDIUM
    assert summary.failing_executions_count == 2
    assert summary.distinct_failing_scenarios_count == 1
    assert any("Single failure scenario observed" in r for r in summary.quality_reasons)


def test_evidence_high_quality_multiple_distinct_failing_scenarios() -> None:
    """Multiple distinct failing test scenarios with diverse passing tests receive HIGH grade."""
    f1 = _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 12])
    f1.test_name = "test_checkout_flat200_cart_a"
    f2 = _make_exec("f2", TestExecutionOutcome.FAILED, "rev_01", [10, 11, 13])
    f2.test_name = "test_checkout_flat200_cart_b"

    executions = [
        f1,
        f2,
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_01", [1, 2, 3]),
        _make_exec("p2", TestExecutionOutcome.PASSED, "rev_01", [4, 5, 6]),
        _make_exec("p3", TestExecutionOutcome.PASSED, "rev_01", [7, 8, 9]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.quality_grade == EvidenceQualityGrade.HIGH
    assert summary.is_single_revision is True
    assert summary.distinct_failing_scenarios_count == 2
    assert summary.distinct_passing_scenarios_count == 3
    assert any("Multiple distinct failing scenarios" in r for r in summary.quality_reasons)


def test_evidence_cross_revision_detection() -> None:
    executions = [
        _make_exec("f1", TestExecutionOutcome.FAILED, "rev_01", [10, 11]),
        _make_exec("p1", TestExecutionOutcome.PASSED, "rev_02", [1, 2]),
    ]

    summary = EvidenceAnalyzer.analyze_evidence(executions)
    assert summary.is_single_revision is False
    assert len(summary.source_revisions_detected) == 2
    assert any("Executions span multiple revisions" in r for r in summary.quality_reasons)
