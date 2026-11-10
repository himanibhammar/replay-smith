"""Unified diff parser and strict security validator for generated patches."""

import logging
from pathlib import Path
import re
from typing import List, Optional, Tuple

logger = logging.getLogger("replaysmith.repair.diff_validator")

# Regex pattern matching standard unified diff chunk headers: @@ -1,5 +1,6 @@
CHUNK_HEADER_PATTERN = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")


class DiffValidationError(ValueError):
    """Raised when a candidate unified diff violates structural or security rules."""
    pass


class DiffValidationResult:
    """Detailed results of diff parsing and security validation."""

    def __init__(
        self,
        is_valid: bool,
        files_changed: List[str],
        lines_added: int,
        lines_removed: int,
        rejection_reason: Optional[str] = None,
    ) -> None:
        self.is_valid = is_valid
        self.files_changed = files_changed
        self.lines_added = lines_added
        self.lines_removed = lines_removed
        self.rejection_reason = rejection_reason

    def __repr__(self) -> str:
        return (
            f"DiffValidationResult(valid={self.is_valid}, files={self.files_changed}, "
            f"+{self.lines_added}/-{self.lines_removed}, reason={self.rejection_reason})"
        )


class DiffValidator:
    """Enforces strict structural validity, boundary enforcement, and anti-tamper rules on diffs."""

    PROHIBITED_PATTERNS = [
        re.compile(r"(^|/|\\)tests?(/|\\|$)", re.IGNORECASE),
        re.compile(r"(^|/|\\)test_[^/\\]*\.py$", re.IGNORECASE),
        re.compile(r"(^|/|\\)[^/\\]*_test\.py$", re.IGNORECASE),
        re.compile(r"(^|/|\\)conftest\.py$", re.IGNORECASE),
        re.compile(r"(^|/|\\)\.git(/|\\|$)", re.IGNORECASE),
        re.compile(r"(^|/|\\)storage(/|\\|$)", re.IGNORECASE),
        re.compile(r"(^|/|\\)benchmarks?(/|\\|$)", re.IGNORECASE),
        re.compile(r"\.env($|\..*)", re.IGNORECASE),
    ]

    CONFIG_AND_SECRET_PATTERNS = [
        re.compile(r"(^|/|\\)(config|settings)\.py$", re.IGNORECASE),
        re.compile(r"(^|/|\\)pyproject\.toml$", re.IGNORECASE),
        re.compile(r".*\.(toml|ini|yaml|yml|json|pem|key)$", re.IGNORECASE),
        re.compile(r".*(secret|credential|id_rsa).*", re.IGNORECASE),
    ]

    @classmethod
    def validate_target_path(
        cls,
        raw_path: str,
        synthesized_test_path: Optional[str] = None,
        allowed_extensions: Optional[List[str]] = None,
        prohibit_configs_and_secrets: bool = False,
    ) -> Optional[str]:
        """Validate a relative patch target path against security and anti-tamper rules.

        Raises DiffValidationError on absolute paths or path traversal.
        Returns a rejection reason string if target path is prohibited, or None if permitted.
        """
        cls._check_path_security(raw_path)
        clean = raw_path.strip().replace("\\", "/")
        extensions = allowed_extensions or [".py"]

        if synthesized_test_path:
            norm_synth = Path(synthesized_test_path).name
            if clean.endswith(norm_synth) or norm_synth in clean:
                return f"Patch attempts to modify synthesized regression test artifact: {raw_path}"

        for pat in cls.PROHIBITED_PATTERNS:
            if pat.search(clean):
                return f"Patch attempts to modify prohibited path: {raw_path}"

        if prohibit_configs_and_secrets:
            for pat in cls.CONFIG_AND_SECRET_PATTERNS:
                if pat.search(clean):
                    return f"Patch attempts to modify protected config or secret file: {raw_path}"

        if not any(clean.endswith(ext) for ext in extensions):
            return f"Target file {raw_path} does not have an allowed extension: {extensions}"

        return None

    @classmethod
    def validate_diff(
        cls,
        diff_text: str,
        synthesized_test_path: Optional[str] = None,
        allowed_extensions: Optional[List[str]] = None,
    ) -> DiffValidationResult:
        """Parse unified diff and check against all security and integrity invariants."""
        if not diff_text or not diff_text.strip():
            return DiffValidationResult(False, [], 0, 0, "Patch diff is empty.")

        clean_text = diff_text.strip("\r\n")
        lines = clean_text.splitlines()

        files_changed: List[str] = []
        lines_added = 0
        lines_removed = 0
        has_chunk = False

        current_file: Optional[str] = None
        extensions = allowed_extensions or [".py"]

        for i, line in enumerate(lines):
            # Check for file headers
            if line.startswith("--- "):
                old_file = line[4:].strip()
                if old_file.startswith("a/"):
                    old_file = old_file[2:]
                cls._check_path_security(old_file)
            elif line.startswith("+++ "):
                new_file = line[4:].strip()
                if new_file.startswith("b/"):
                    new_file = new_file[2:]
                cls._check_path_security(new_file)
                current_file = new_file
                if current_file not in files_changed:
                    files_changed.append(current_file)

                rejection = cls.validate_target_path(
                    current_file,
                    synthesized_test_path=synthesized_test_path,
                    allowed_extensions=extensions,
                )
                if rejection:
                    return DiffValidationResult(False, files_changed, 0, 0, rejection)

            elif line.startswith("@@"):
                match = CHUNK_HEADER_PATTERN.match(line)
                if not match:
                    return DiffValidationResult(
                        False,
                        files_changed,
                        0,
                        0,
                        f"Malformed chunk header on line {i+1}: '{line}'",
                    )
                has_chunk = True

            elif line.startswith("+") and not line.startswith("+++"):
                lines_added += 1
            elif line.startswith("-") and not line.startswith("---"):
                lines_removed += 1

        if not files_changed:
            return DiffValidationResult(False, [], 0, 0, "No valid modified files specified in unified diff header.")

        if not has_chunk:
            return DiffValidationResult(False, files_changed, 0, 0, "No unified diff chunk headers (@@ ... @@) found.")

        if lines_added == 0 and lines_removed == 0:
            return DiffValidationResult(False, files_changed, 0, 0, "Patch diff does not add or remove any lines.")

        return DiffValidationResult(
            is_valid=True,
            files_changed=files_changed,
            lines_added=lines_added,
            lines_removed=lines_removed,
        )

    @classmethod
    def _check_path_security(cls, raw_path: str) -> None:
        """Reject absolute paths and path traversal attempts."""
        clean = raw_path.strip().replace("\\", "/")
        if clean == "/dev/null":
            return

        # Check absolute paths
        if clean.startswith("/") or re.match(r"^[a-zA-Z]:", clean):
            raise DiffValidationError(f"Absolute paths not permitted in diff: '{raw_path}'")

        # Check path traversal
        segments = clean.split("/")
        if ".." in segments or "." in segments:
            raise DiffValidationError(f"Path traversal not permitted in diff: '{raw_path}'")
