"""Prompt 27B Task 2: ground-truth separation guard must fail loudly."""

import json
import os
import sys
from pathlib import Path

import pytest

from replaysmith.engine.validation.ground_truth import (
    EVALUATOR_BANNER,
    GroundTruthLeakError,
    assert_agent_workspace_clean,
    build_manifest,
    find_leaks,
    ground_truth_dir,
    repo_root_from,
    verify_manifest,
    write_manifest,
)
from replaysmith.engine.validation.workspace import build_agent_workspace


@pytest.fixture
def fake_repo(tmp_path):
    root = tmp_path / "repo"
    (root / "demo-shop").mkdir(parents=True)
    (root / "apps").mkdir()
    gt = ground_truth_dir(root)
    (gt / "BUG-X" / "heldout").mkdir(parents=True)
    (gt / "BUG-X" / "fix.patch").write_text("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-bad\n+good_fix_text\n")
    (gt / "BUG-X" / "heldout" / "test_heldout_x.py").write_text("def test_secret_invariant():\n    assert 1\n")
    return root


@pytest.fixture
def clean_ws(tmp_path):
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "app.py").write_text("def f():\n    return 1\n")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_app.py").write_text("def test_f():\n    assert 1\n")
    return ws


def test_clean_workspace_passes(fake_repo, clean_ws):
    assert find_leaks(clean_ws, fake_repo) == []
    assert_agent_workspace_clean(clean_ws, fake_repo)


def test_real_agent_workspace_is_clean_and_excludes_benchmarks(tmp_path):
    ws = build_agent_workspace(tmp_path / "agent_ws")
    assert not (ws / "benchmarks").exists()
    assert not (ws / "tests" / "test_bug_benchmark.py").exists()
    assert find_leaks(ws) == []


@pytest.mark.parametrize(
    "make,needle",
    [
        (lambda ws: (ws / "tests" / "test_heldout_coupon.py").write_text("x"), "forbidden file name"),
        (lambda ws: (ws / "fix.patch").write_text("x"), "forbidden file name"),
        (lambda ws: (ws / "BUG_CATALOG.md").write_text("x"), "forbidden file name"),
        (lambda ws: (ws / "benchmarks").mkdir(), "forbidden directory"),
        (lambda ws: (ws / "heldout").mkdir(), "forbidden directory"),
        (lambda ws: (ws / "ground_truth").mkdir(), "forbidden directory"),
        (lambda ws: (ws / ".git").mkdir(), "forbidden directory"),
    ],
)
def test_guard_fails_loudly_on_forbidden_names(fake_repo, clean_ws, make, needle):
    make(clean_ws)
    with pytest.raises(GroundTruthLeakError, match=needle):
        assert_agent_workspace_clean(clean_ws, fake_repo)


def test_guard_catches_renamed_copy_by_hash(fake_repo, clean_ws):
    src = ground_truth_dir(fake_repo) / "BUG-X" / "fix.patch"
    (clean_ws / "src" / "innocent_name.txt").write_bytes(src.read_bytes())
    with pytest.raises(GroundTruthLeakError, match="content identical"):
        assert_agent_workspace_clean(clean_ws, fake_repo)


def test_guard_catches_evaluator_banner(fake_repo, clean_ws):
    (clean_ws / "src" / "notes.md").write_text(f"# {EVALUATOR_BANNER}\n")
    with pytest.raises(GroundTruthLeakError, match="evaluator banner"):
        assert_agent_workspace_clean(clean_ws, fake_repo)


def test_guard_rejects_workspace_inside_or_containing_ground_truth(fake_repo):
    gt = ground_truth_dir(fake_repo)
    with pytest.raises(GroundTruthLeakError, match="inside the ground-truth area"):
        assert_agent_workspace_clean(gt / "BUG-X", fake_repo)
    with pytest.raises(GroundTruthLeakError, match="CONTAINS the ground-truth area"):
        assert_agent_workspace_clean(fake_repo, fake_repo)


def test_guard_catches_symlink_or_junction_into_ground_truth(fake_repo, clean_ws):
    target, link = ground_truth_dir(fake_repo) / "BUG-X", clean_ws / "link"
    if sys.platform == "win32":  # directory junction needs no privileges
        import subprocess

        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        os.symlink(target, link)
    with pytest.raises(GroundTruthLeakError, match="symlink/junction"):
        assert_agent_workspace_clean(clean_ws, fake_repo)


def test_manifest_detects_tampering_and_lists_hashes_only(fake_repo):
    mpath = write_manifest(fake_repo)
    data = json.loads(mpath.read_text())
    assert set(data["files"]) == {"BUG-X/fix.patch", "BUG-X/heldout/test_heldout_x.py"}
    assert "good_fix_text" not in mpath.read_text()  # hashes only, never content
    assert verify_manifest(fake_repo) == []
    (ground_truth_dir(fake_repo) / "BUG-X" / "fix.patch").write_text("tampered")
    assert any("hash mismatch" in p for p in verify_manifest(fake_repo))


def test_tracked_manifest_matches_real_ground_truth_area():
    root = repo_root_from()
    if not ground_truth_dir(root).exists():
        pytest.skip("ground-truth area not present (gitignored, evaluator-side only)")
    assert verify_manifest(root) == []


def test_aider_adapter_refuses_workspace_with_leaked_material(tmp_path):
    import subprocess

    from replaysmith.engine.repair.aider import AiderAdapter, AiderRunConfig

    repo = tmp_path / "toy"
    (repo / "heldout").mkdir(parents=True)
    (repo / "heldout" / "x.py").write_text("x = 1\n")
    (repo / "a.py").write_text("a = 1\n")
    g = lambda *a: subprocess.run(["git", *a], cwd=repo, capture_output=True, check=True)
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t"); g("add", "."); g("commit", "-qm", "i")
    ad = AiderAdapter(AiderRunConfig(aider_python=Path("x"), edit_format="diff", command_override=[sys.executable, "-c", "print(1)"]),
                      proxy_url="http://127.0.0.1:1", proxy_token="tok-123456")
    with pytest.raises(GroundTruthLeakError, match="forbidden directory"):
        ad.run_sync("noop", repo, [])
