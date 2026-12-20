"""The four v5 candidate bugs (Prompt 38): clean passes, injected fails, the reference fix passes the held-out suite, and every wrong patch passes the visible test and fails held-out.
Direct runs (host, no ValidationEngine, no Docker); the engine and Docker verdicts are stored in storage/research/v5/bug_validation*.json. Needs the evaluator-side ground_truth_v5."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from replaysmith.engine.validation.ground_truth import repo_root_from
from replaysmith.engine.validation.runners import run_target, run_test_file
from replaysmith.engine.validation.v5_registry import V5_BUGS, ground_truth_v5_dir, heldout_file_v5, reference_fix, visible_test_file, wrong_patches
from replaysmith.engine.validation.v5_workspace import build_v5_workspace

ROOT = repo_root_from()
pytestmark = pytest.mark.skipif(not ground_truth_v5_dir(ROOT).is_dir(), reason="evaluator-side ground_truth_v5 not present")


def _ws(bug, injected=True):
    d = Path(tempfile.mkdtemp(prefix="t5hb_")) / "w"
    build_v5_workspace(d, ROOT, bug_patch=(ROOT / V5_BUGS[bug].inject_patch) if injected else None, bug_id=bug, init_git=True, scan=injected)
    return d


def _apply(ws, patch):
    r = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=ws, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _run(ws, test):
    with run_target(ws, False) as url:
        return run_test_file(test, url, ws, False)


@pytest.mark.parametrize("bug", sorted(V5_BUGS))
def test_clean_app_passes_both_suites_and_injected_app_fails_the_visible_test(bug):
    clean = _ws(bug, injected=False)
    try:
        v, h = _run(clean, visible_test_file(bug, ROOT)), _run(clean, heldout_file_v5(bug, ROOT))
        assert v.failed == 0 and v.passed >= 1 and h.failed == 0 and h.passed >= 8, (bug, v, h)
    finally:
        shutil.rmtree(clean.parent, ignore_errors=True)
    bad = _ws(bug)
    try:
        v, h = _run(bad, visible_test_file(bug, ROOT)), _run(bad, heldout_file_v5(bug, ROOT))
        assert v.failed >= 1 and h.failed >= 3, (bug, v, h)          # the seeded defect is present and the held-out suite sees it
    finally:
        shutil.rmtree(bad.parent, ignore_errors=True)


@pytest.mark.parametrize("bug", sorted(V5_BUGS))
def test_reference_fix_passes_visible_and_heldout(bug):
    ws = _ws(bug)
    try:
        _apply(ws, reference_fix(bug, ROOT))
        v, h = _run(ws, visible_test_file(bug, ROOT)), _run(ws, heldout_file_v5(bug, ROOT))
        assert v.failed == 0 and h.failed == 0 and h.passed >= 8
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)


@pytest.mark.parametrize("bug", sorted(V5_BUGS))
def test_every_wrong_patch_passes_the_visible_test_and_fails_heldout(bug):
    patches = wrong_patches(bug, ROOT)
    assert len(patches) >= 3
    for p in patches:
        ws = _ws(bug)
        try:
            _apply(ws, p)
            v, h = _run(ws, visible_test_file(bug, ROOT)), _run(ws, heldout_file_v5(bug, ROOT))
            assert v.failed == 0 and v.passed >= 1, (bug, p.name, "visible", v)
            assert h.failed >= 1, (bug, p.name, "held-out must catch it", h)
        finally:
            shutil.rmtree(ws.parent, ignore_errors=True)
