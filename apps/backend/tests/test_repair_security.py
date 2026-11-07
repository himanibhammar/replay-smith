"""Security and sandboxing tests for Automated Program Repair (APR)."""

import os
from pathlib import Path
import pytest
import tempfile

from replaysmith.engine.repair.context_builder import redact_sensitive_dict
from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.models import PatchCandidate
from replaysmith.engine.repair.workspace import IsolatedWorkspace, PatchApplicationError


def test_security_rejects_modifying_env_files():
    diff = (
        "--- a/.env\n"
        "+++ b/.env\n"
        "@@ -1,1 +1,1 @@\n"
        "-SECRET_KEY=123\n"
        "+SECRET_KEY=456\n"
    )
    res = DiffValidator.validate_diff(diff)
    assert not res.is_valid
    assert "prohibited path" in res.rejection_reason.lower()


def test_security_rejects_modifying_git_internals():
    diff = (
        "--- a/.git/config\n"
        "+++ b/.git/config\n"
        "@@ -1,1 +1,1 @@\n"
        "-old\n"
        "+new\n"
    )
    res = DiffValidator.validate_diff(diff)
    assert not res.is_valid
    assert "prohibited path" in res.rejection_reason.lower()


def test_security_rejects_modifying_storage_benchmarks():
    diff = (
        "--- a/storage/benchmarks/synthesis/test_regression.py\n"
        "+++ b/storage/benchmarks/synthesis/test_regression.py\n"
        "@@ -1,1 +1,1 @@\n"
        "-assert False\n"
        "+assert True\n"
    )
    res = DiffValidator.validate_diff(diff)
    assert not res.is_valid
    assert "prohibited path" in res.rejection_reason.lower()


def test_security_rejects_path_traversal_with_dots():
    diff = (
        "--- a/sub/../../etc/shadow\n"
        "+++ b/sub/../../etc/shadow\n"
        "@@ -1,1 +1,1 @@\n"
        "-x\n"
        "+y\n"
    )
    with pytest.raises(DiffValidationError):
        DiffValidator.validate_diff(diff)


def test_security_workspace_never_touches_canonical_directory():
    with tempfile.TemporaryDirectory() as canonical_tmp:
        canonical_path = Path(canonical_tmp)
        test_file = canonical_path / "service.py"
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("def calculate():\n    return 100\n")

        # Create isolated workspace
        workspace = IsolatedWorkspace(base_source_dir=canonical_path)
        with workspace as ws:
            ws_path = ws.setup()
            # Verify workspace is in a different location than canonical
            assert ws_path != canonical_path

            # Apply candidate patch to isolated workspace
            cand = PatchCandidate(
                repair_id="rep-1",
                unified_diff=(
                    "--- a/service.py\n"
                    "+++ b/service.py\n"
                    "@@ -1,2 +1,2 @@\n"
                    " def calculate():\n"
                    "-    return 100\n"
                    "+    return 200\n"
                ),
            )
            res = ws.apply_patch(cand)
            assert res["success"]

        # CRITICAL ASSERTION: The canonical file MUST remain completely unchanged!
        with open(test_file, "r", encoding="utf-8") as f:
            content = f.read()
        assert "return 100" in content
        assert "return 200" not in content

