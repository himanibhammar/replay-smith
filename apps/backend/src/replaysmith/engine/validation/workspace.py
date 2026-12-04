"""Build isolated DemoShop workspaces: agent-visible copies and evaluator-side validation copies."""

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation.ground_truth import assert_agent_workspace_clean, repo_root_from

# Benchmark-harness tests: encode the seeded bug itself (a correct fix MUST fail them) and read benchmarks/.
EXCLUDED_SUITE_FILES = {"test_bug_benchmark.py"}
_COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", ".pytest_cache", "*.egg-info")


def build_agent_workspace(dest: Path, repo_root: Optional[Path] = None, bug_patch: Optional[Path] = None) -> Path:
    """Copy ONLY src/, tests/ (minus benchmark-harness tests) and pyproject.toml from demo-shop. Guard-checked."""
    root = repo_root or repo_root_from()
    src_root = root / "demo-shop"
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copytree(src_root / "src", dest / "src", ignore=_COPY_IGNORE)
    shutil.copytree(src_root / "tests", dest / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", *EXCLUDED_SUITE_FILES))
    shutil.copy2(src_root / "pyproject.toml", dest / "pyproject.toml")
    if bug_patch is not None:
        apply_patch(dest, Path(bug_patch))
    assert_agent_workspace_clean(dest, root)
    return dest


def apply_patch(workspace: Path, patch_file: Path, check_only: bool = False) -> subprocess.CompletedProcess:
    args = ["git", "apply", "--whitespace=nowarn"]
    if check_only:
        args.append("--check")
    args.append(str(Path(patch_file).resolve()))
    p = subprocess.run(args, cwd=workspace, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"patch does not apply: {p.stderr.strip()[:500]}")
    return p
