"""Guard for the FINAL test set (storage/research/final_test_set). Development code must never read it.

Any script that reads that directory must call ``require_final(args.final)`` first: it refuses unless ``--final`` was passed and the
working tree is clean, and returns the exact method commit that must be written into every output file.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FINAL_DIR = ROOT / "storage" / "research" / "final_test_set"


def _git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def require_final(final_flag: bool) -> str:
    if not final_flag:
        sys.exit("refusing: this script reads the FINAL test set; pass --final (see docs/research/FINAL_TEST_SET_RULES.md)")
    dirty = _git("status", "--porcelain")
    if dirty:
        sys.exit("refusing: the working tree is dirty; commit the method code first so the output can name the exact method commit\n" + dirty[:500])
    return _git("rev-parse", "HEAD")
