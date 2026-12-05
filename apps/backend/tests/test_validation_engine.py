"""ValidationEngine end-to-end (host mode). Evaluator-side ground truth is required for the live cases and they skip if absent."""
import asyncio
from pathlib import Path

import pytest

from replaysmith.engine.validation.bugs import BUGS, heldout_file
from replaysmith.engine.validation.engine import STAGES, ValidationEngine
from replaysmith.engine.validation.ground_truth import ground_truth_dir, repo_root_from

ROOT = repo_root_from()
GT = ground_truth_dir(ROOT)
VIS = {"BUG-001": ROOT / "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
       "BUG-002": ROOT / "storage/benchmarks/validation/BUG-002/visible_synth.py",
       "BUG-003": ROOT / "storage/benchmarks/validation/BUG-003/visible_synth.py"}
need = pytest.mark.skipif(not GT.is_dir() or not all(v.is_file() for v in VIS.values()), reason="evaluator-side ground truth not present")


def engine(bug_id):
    return ValidationEngine(BUGS[bug_id], ROOT, VIS[bug_id], heldout_file(bug_id, ROOT))


def patch(bug_id, name):
    return (GT / bug_id / "patches" / f"{name}.patch").read_text(encoding="utf-8")


@need
def test_unsafe_patch_is_rejected_at_inspection_and_never_executed():
    bad = ("--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-a\n+b\n")
    r = asyncio.run(engine("BUG-001").validate(bad, "touches_tests"))
    assert not r.accepted and r.rejected_at == "patch_inspection"
    assert [s.name for s in r.stages] == STAGES
    assert all(s.verdict == "SKIP" for s in r.stages[1:])


@need
@pytest.mark.parametrize("bug", ["BUG-001", "BUG-002", "BUG-003"])
def test_positive_control_accepted(bug):
    r = asyncio.run(engine(bug).validate(patch(bug, "correct_fix"), "correct_fix"))
    assert r.accepted, r.render()
    assert [s.name for s in r.stages] == STAGES and all(s.duration_s >= 0 and s.ran_in for s in r.stages)
    assert r.overfit_suspected is False


@need
@pytest.mark.parametrize("bug,name,stage", [
    ("BUG-001", "wrong_a_hardcode_scenario_values", "heldout_suite"),
    ("BUG-001", "wrong_b_clamp_200", "heldout_suite"),
    ("BUG-001", "wrong_c_break_percentage", "demoshop_suite"),
    ("BUG-001", "wrong_d_har_scenario_only", "heldout_suite"),
    ("BUG-002", "wrong_remove_stock_check", "demoshop_suite"),
    ("BUG-003", "wrong_no_deduction", "demoshop_suite"),
])
def test_wrong_patches_rejected_at_named_stage(bug, name, stage):
    r = asyncio.run(engine(bug).validate(patch(bug, name), name))
    assert not r.accepted and r.rejected_at == stage, r.render()
    assert r.overfit_suspected is True            # visible stage passes while held-out fails (or inspector warns)
    assert r.stage("heldout_suite").verdict == "FAIL"
