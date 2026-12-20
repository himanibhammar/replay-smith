"""v5 workspace builder and runtime-derived leak scan (Prompt 38). Needs the evaluator-side ground_truth_v5 directory (local, git-ignored)."""
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from replaysmith.engine.validation.ground_truth import repo_root_from
from replaysmith.engine.validation.v5_leakscan import V5LeakError, find_v5_leaks
from replaysmith.engine.validation.v5_registry import V5_BUGS, ground_truth_v5_dir, heldout_file_v5, reference_fix, wrong_patches
from replaysmith.engine.validation.v5_workspace import build_v5_workspace, tree_hash

ROOT = repo_root_from()
pytestmark = pytest.mark.skipif(not ground_truth_v5_dir(ROOT).is_dir(), reason="evaluator-side ground_truth_v5 not present")


def _build(bug, init_git=False, patch=True):
    d = Path(tempfile.mkdtemp(prefix="t5ws_")) / "w"
    build_v5_workspace(d, ROOT, bug_patch=(ROOT / V5_BUGS[bug].inject_patch) if patch else None, bug_id=bug, init_git=init_git, scan=patch)
    return d


@pytest.mark.parametrize("bug", sorted(V5_BUGS))
def test_clean_baseline_has_no_gate_annotations_ids_or_evaluator_files(bug):
    ws = _build(bug)
    try:
        text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in ws.rglob("*") if p.is_file() and p.suffix in {".py", ".toml", ".md"})
        for needle in ("bug_mode", "BUG_MODE", "is_buggy", "BUGGY", "seeded bug", "seeded-bug", "seeded_bug", "GROUND_TRUTH", "held-out", "heldout"):
            assert needle not in text, needle
        assert not any(w in text for w in ("HB-00", "TB-00", "BUG-00"))
        assert not (ws / "benchmarks").exists() and not list(ws.rglob("*.patch"))
        assert find_v5_leaks(ws, ROOT, bug) == []
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)


def test_build_is_deterministic_and_single_commit():
    a, b = _build("HB-001", init_git=True), _build("HB-001", init_git=True)
    try:
        assert tree_hash(a) == tree_hash(b)
        assert subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=a, capture_output=True, text=True).stdout.strip() == "1"
    finally:
        shutil.rmtree(a.parent, ignore_errors=True); shutil.rmtree(b.parent, ignore_errors=True)


def test_each_injection_changes_the_defect_files_only():
    clean = _build("HB-001", patch=False)
    try:
        for bug in sorted(V5_BUGS):
            ws = _build(bug)
            try:
                changed = {p.relative_to(ws).as_posix() for p in ws.rglob("*.py") if p.is_file() and (clean / p.relative_to(ws)).exists() and p.read_bytes() != (clean / p.relative_to(ws)).read_bytes()}
                from replaysmith.engine.validation.v5_registry import DEFECT_FILES
                assert changed == set(DEFECT_FILES[bug]), (bug, changed)
            finally:
                shutil.rmtree(ws.parent, ignore_errors=True)
    finally:
        shutil.rmtree(clean.parent, ignore_errors=True)


# ---- planted leaks MUST abort (the scan is derived at runtime from the evaluator-side data)
def test_planted_reference_fix_patch_file_is_caught():
    ws = _build("HB-002")
    try:
        shutil.copy(reference_fix("HB-002", ROOT), ws / "notes.patch")
        assert any("evaluator" in f for f in find_v5_leaks(ws, ROOT, "HB-002"))
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)


def test_planted_fixed_source_is_caught():
    ws = _build("HB-003")
    try:
        # restore one defect file to its clean form: the reference fix is now "already applied"
        clean = _build("HB-003", patch=False)
        target = "src/demo_shop/services/tax_service.py"
        shutil.copy(clean / target, ws / target)
        shutil.rmtree(clean.parent, ignore_errors=True)
        assert any("reference fix" in f for f in find_v5_leaks(ws, ROOT, "HB-003"))
        with pytest.raises(V5LeakError):
            from replaysmith.engine.validation.v5_leakscan import assert_v5_workspace_clean
            assert_v5_workspace_clean(ws, ROOT, "HB-003")
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)


def test_planted_heldout_test_name_and_marker_are_caught():
    ws = _build("HB-001")
    try:
        names = [l.split("(")[0].replace("def ", "") for l in heldout_file_v5("HB-001", ROOT).read_text(encoding="utf-8").splitlines() if l.startswith("def test_") and len(l) > 30]
        (ws / "src" / "demo_shop" / "extra.py").write_text(f"# see {names[0]}\nBUG_MODE = False  # seeded-bug switch (HB-001)\n", encoding="utf-8")
        found = " | ".join(find_v5_leaks(ws, ROOT, "HB-001"))
        assert "held-out test name" in found and "seeded-bug switch" in found and "benchmark bug id" in found
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)


def test_planted_wrong_patch_content_is_caught_and_extra_history_is_caught():
    ws = _build("HB-004", init_git=True)
    try:
        wp = wrong_patches("HB-004", ROOT)[0]
        (ws / "docs.txt").write_text(wp.read_text(encoding="utf-8"), encoding="utf-8")
        assert any("evaluator patch content" in f for f in find_v5_leaks(ws, ROOT, "HB-004"))
        (ws / "docs.txt").unlink()
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-q", "--allow-empty", "-m", "second"], cwd=ws, check=True)
        assert any("commits" in f for f in find_v5_leaks(ws, ROOT, "HB-004", include_git=True))
    finally:
        shutil.rmtree(ws.parent, ignore_errors=True)
