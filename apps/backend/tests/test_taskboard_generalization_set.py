"""TaskBoard (second application): ground-truth separation, injected-bug switches and the evaluator-only manifest."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import taskboard_validate as tv  # noqa: E402

GT = ROOT / "storage/benchmarks/ground_truth_taskboard"
MANIFEST = ROOT / "docs/research/taskboard_ground_truth_manifest.json"


def test_agent_workspace_contains_no_ground_truth_or_heldout():
    ws = tv.workspace()
    try:
        names = [p.as_posix().lower() for p in ws.rglob("*") if p.is_file()]
        assert names and not any("ground_truth" in n or "heldout" in n or "fix.patch" in n or "wrong_" in n for n in names)
    finally:
        import shutil
        shutil.rmtree(ws, ignore_errors=True)


@pytest.mark.parametrize("bug", tv.BUGS)
def test_injected_patch_applies_and_reverses(bug):
    import shutil
    ws = tv.workspace()
    try:
        patch = ROOT / "taskboard-app/benchmarks/injected" / f"{bug.replace('-', '_')}_inject.patch"
        before = (ws / "src/task_board/services.py").read_text(encoding="utf-8")
        tv.apply(ws, patch)
        assert (ws / "src/task_board/services.py").read_text(encoding="utf-8") != before
        tv.apply(ws, patch, reverse=True)
        assert (ws / "src/task_board/services.py").read_text(encoding="utf-8") == before
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def test_clean_app_suite_passes_and_buggy_app_suite_still_passes():
    """The application's own suite does not expose the seeded defects (they are only found by visible/held-out tests)."""
    import shutil
    for bug in (None, "TB-001"):
        ws = tv.workspace()
        try:
            if bug:
                tv.apply(ws, ROOT / "taskboard-app/benchmarks/injected" / f"{bug.replace('-', '_')}_inject.patch")
            assert tv.pytest(ws, "tests"), bug
        finally:
            shutil.rmtree(ws, ignore_errors=True)


@pytest.mark.skipif(not GT.exists(), reason="evaluator-only TaskBoard ground truth is not present on this machine")
def test_manifest_hashes_match_evaluator_files_and_cover_every_bug():
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for rel, h in m["sha256"].items():
        assert hashlib.sha256((GT / rel).read_bytes()).hexdigest() == h, rel
    for bug in tv.BUGS:
        assert (GT / bug / "fix.patch").exists() and len(list((GT / bug / "heldout").glob("test_*.py"))) == 1
        assert len([r for r in m["sha256"] if r.startswith(f"{bug}/patches/wrong_")]) >= 2           # >= 2 plausible wrong patches per bug
