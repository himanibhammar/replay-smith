"""Unit tests for the two pre-registered HTTP-class improvements (docs/research/PREREG_http_class_improvement.md).

B: control-dependence propagation in localization (flag `control_dependence_propagation`, default off).
A: counterfactual neighbour mutations in the Necessity Map (flag `http_class_aware`, default off).
Pure unit tests: no application is started and no port is used.
"""
import textwrap
from pathlib import Path

import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.analysis.control_dependence import _guarded_lines, propagate_control_dependence
from replaysmith.engine.localization.models import (
    FileCoverageData,
    LocalizationConfiguration,
    SpectrumLocation,
    TestExecutionCoverage,
    TestExecutionOutcome,
)
from replaysmith.engine.localization.service.localization_service import FaultLocalizationService

SRC = textwrap.dedent('''\
    def add(items, qty):
        if qty > MAX:
            raise ValueError("too many")
        total = 0
        for i in items:
            total += i
        if total > 10:
            total = 10
        elif total < 0:
            total = 0
        else:
            total = total
        return total
''')


def _write(tmp_path) -> Path:
    root = tmp_path / "src"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "svc.py").write_text(SRC, encoding="utf-8")
    return root


def test_guarded_lines_maps_predicates_to_direct_body_only():
    g = _guarded_lines(SRC)
    assert g[2] == [3]                 # `if qty > MAX` guards the raise
    assert g[7] == [8]                 # `if total > 10`
    assert g[9] == [10]                # the `elif` is its own If node at its own line; its else branch is not propagated
    assert 11 not in g and 12 not in g


def _loc(line, ef, ep, score, nf=0, np=0):
    return SpectrumLocation(file_path="pkg/svc.py", line_number=line, ef=ef, ep=ep, nf=nf, np=np, ochiai_score=score)


def test_predicate_inherits_best_guarded_score_and_counts(tmp_path):
    root = _write(tmp_path)
    locs = [_loc(2, 2, 4, 0.577, 0, 3), _loc(3, 2, 1, 0.816, 0, 6), _loc(4, 2, 6, 0.5)]
    out = {l.line_number: l for l in propagate_control_dependence(locs, [root])}
    assert out[2].ochiai_score == 0.816 and (out[2].ef, out[2].ep) == (2, 1)      # predicate takes the consequence's score and counts
    assert out[3].ochiai_score == 0.816 and out[4].ochiai_score == 0.5            # nothing else changes
    assert len(out) == 3                                                          # no line is created


def test_uncovered_guarded_lines_are_not_invented_and_inputs_untouched(tmp_path):
    root = _write(tmp_path)
    locs = [_loc(2, 2, 4, 0.577)]                                                 # the guarded line 3 was never executed
    out = propagate_control_dependence(locs, [root])
    assert [(l.line_number, l.ochiai_score) for l in out] == [(2, 0.577)]
    assert locs[0].ochiai_score == 0.577


def test_missing_source_leaves_scores_unchanged(tmp_path):
    locs = [_loc(2, 2, 4, 0.577), _loc(3, 2, 1, 0.816)]
    out = propagate_control_dependence(locs, [tmp_path / "nowhere"])
    assert {(l.line_number, l.ochiai_score) for l in out} == {(2, 0.577), (3, 0.816)}


def _execs(fail_lines, pass_lines):
    def mk(i, outcome, lines):
        return TestExecutionCoverage(execution_id=f"e{i}", test_name=f"t{i}", outcome=outcome, source_revision="r",
                                     files_coverage={"pkg/svc.py": FileCoverageData(file_path="pkg/svc.py", executed_lines=lines)})
    return ([mk(i, TestExecutionOutcome.FAILED, l) for i, l in enumerate(fail_lines)]
            + [mk(10 + i, TestExecutionOutcome.PASSED, l) for i, l in enumerate(pass_lines)])


def test_service_default_is_unchanged_and_flag_changes_only_the_predicate(tmp_path):
    root = _write(tmp_path)
    ex = _execs([[2, 3, 4], [2, 3, 4]], [[2, 4], [2, 4], [2, 4], [2, 4]])        # line 3 (consequence) is covered only by failures
    svc = FaultLocalizationService(artifact_store=WorkflowArtifactStore(tmp_path / "store"), source_roots=[root])
    assert LocalizationConfiguration().control_dependence_propagation is False
    off = svc.analyze_executions(ex, LocalizationConfiguration())
    off2 = svc.analyze_executions(ex, LocalizationConfiguration(control_dependence_propagation=False))
    sig = lambda r: [(x.file_path, x.line_number, x.ochiai_score, x.ef, x.ep) for x in r.rankings]
    assert sig(off) == sig(off2)                                                  # default and explicit-off are identical
    assert off.rankings[0].line_number == 3 and next(x for x in off.rankings if x.line_number == 2).ochiai_score < off.rankings[0].ochiai_score
    on = svc.analyze_executions(ex, LocalizationConfiguration(control_dependence_propagation=True))
    p2 = next(x for x in on.rankings if x.line_number == 2)
    assert p2.ochiai_score == off.rankings[0].ochiai_score                        # predicate now ties with its consequence
    assert {(x.line_number, x.ochiai_score) for x in on.rankings if x.line_number != 2} == {(x.line_number, x.ochiai_score) for x in off.rankings if x.line_number != 2}


# ----------------------------------------------------------------------------------------------------------------- A: Necessity Map
import asyncio                                                    # noqa: E402
from types import SimpleNamespace                                 # noqa: E402

from replaysmith.engine.necessity.experiments.experiment_planner import ExperimentPlanner     # noqa: E402
from replaysmith.engine.necessity.models.experiment import (                                    # noqa: E402
    ExperimentResultSummary,
    ExperimentType,
    ExperimentValidity,
)
from replaysmith.engine.necessity.models.report import NecessityAnalysisConfiguration          # noqa: E402


def _inter(iid, method, payload):
    body = SimpleNamespace(json_payload=payload) if payload is not None else None
    return SimpleNamespace(interaction_id=iid, request=SimpleNamespace(method=method, body=body))


class _StubExecutor:
    """Deletion of i1 stops the failure (so i1 is necessary); a mutation of i1 either runs clean (status None) or errors with `mutation_status`."""

    def __init__(self, mutation_status=None):
        self.mutation_status, self.calls = mutation_status, []

    async def execute_experiment(self, experiment, base_template, target_failure_hash, timeout_seconds, authorized_target_origin):
        self.calls.append(experiment)
        reproduced = True
        status = None
        if experiment.experiment_type == ExperimentType.SINGLE_DELETION and experiment.target_interaction_id == "i1":
            reproduced = False
        if experiment.experiment_type == ExperimentType.TRIGGER_ISOLATION:
            reproduced, status = False, self.mutation_status
        return ExperimentResultSummary(experiment_id=experiment.experiment_id, experiment_type=experiment.experiment_type,
                                       target_interaction_id=experiment.target_interaction_id, target_failure_reproduced=reproduced,
                                       status_code_observed=status, validity=ExperimentValidity.VALID)


def _run(config, mutation_status=None, payload=None):
    template = SimpleNamespace(interactions=[_inter("i0", "POST", {"email": "a@b.c"}),
                                             _inter("i1", "POST", payload if payload is not None else {"product_id": 3, "quantity": 2, "note": "x", "flag": True})])
    ex = _StubExecutor(mutation_status)
    exps = asyncio.run(ExperimentPlanner(executor=ex, config=config).plan_and_execute(template, "H", None, "http://127.0.0.1:8001"))
    return [e for e in exps if e.experiment_type == ExperimentType.TRIGGER_ISOLATION], exps


def test_flag_default_off_plans_no_trigger_experiments():
    assert NecessityAnalysisConfiguration().http_class_aware is False
    trig, _ = _run(NecessityAnalysisConfiguration())
    assert trig == []                                             # exactly the original behaviour: no caller mutations, no trigger experiments


def test_flag_on_generates_neighbour_mutations_for_integer_fields_only():
    trig, _ = _run(NecessityAnalysisConfiguration(http_class_aware=True))
    assert [e.mutations for e in trig] == [[{"param": "product_id", "new_value": 4, "target_interaction_id": "i1"}],
                                           [{"param": "product_id", "new_value": 2, "target_interaction_id": "i1"}],
                                           [{"param": "quantity", "new_value": 3, "target_interaction_id": "i1"}],
                                           [{"param": "quantity", "new_value": 1, "target_interaction_id": "i1"}]]
    assert all(e.target_interaction_id == "i1" for e in trig)    # only the necessary interaction; booleans and strings are never mutated


def test_neighbour_mutations_cap_and_floor():
    mk = ExperimentPlanner._neighbour_mutations
    assert mk(_inter("x", "POST", {"a": 1})) == [{"param": "a", "new_value": 2}]               # v-1 = 0 is skipped
    assert len(mk(_inter("x", "POST", {"a": 5, "b": 5, "c": 5}))) == 4                          # capped at 4 experiments
    assert mk(_inter("x", "GET", None)) == [] and mk(_inter("x", "POST", {"s": "text", "t": True})) == []


def test_custom_mutations_take_precedence_and_server_error_is_not_isolating():
    cfg = NecessityAnalysisConfiguration(http_class_aware=True, custom_input_mutations={"i1": [{"param": "quantity", "new_value": 9}]})
    trig, _ = _run(cfg)
    assert len(trig) == 1                                         # caller-supplied list wins; no automatic mutations added
    trig, _ = _run(NecessityAnalysisConfiguration(http_class_aware=True), mutation_status=500)
    assert trig and all(e.result.validity == ExperimentValidity.EXECUTION_ERROR for e in trig)   # a 5xx after mutation is not evidence of prevention
    trig, _ = _run(NecessityAnalysisConfiguration(http_class_aware=True), mutation_status=None)
    assert trig and all(e.result.validity == ExperimentValidity.VALID for e in trig)             # a clean mutated run keeps its evidence


def test_nested_predicates_are_lifted_innermost_first(tmp_path):
    root = tmp_path / "src"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "svc.py").write_text("def f(a, b):\n    if a:\n        if b:\n            x = 1\n        y = 2\n    return 0\n", encoding="utf-8")
    locs = [_loc(2, 2, 4, 0.5), _loc(3, 2, 3, 0.55), _loc(4, 2, 0, 0.9), _loc(5, 2, 4, 0.4)]
    out = {l.line_number: l.ochiai_score for l in propagate_control_dependence(locs, [root])}
    assert out[3] == 0.9 and out[2] == 0.9                        # line 4 lifts the inner `if b`, whose lifted score then reaches the outer `if a`
    assert out[4] == 0.9 and out[5] == 0.4
