"""Isolated workspace management ensuring generated patches never touch canonical working tree."""

import asyncio
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.models import PatchCandidate

logger = logging.getLogger("replaysmith.repair.workspace")


class PatchApplicationError(Exception):
    """Raised when a candidate patch cannot be applied cleanly to the isolated workspace."""
    pass


class IsolatedWorkspace:
    """Manages an ephemeral, isolated workspace directory for patch application and test validation."""

    def __init__(
        self,
        base_source_dir: Path,
        base_revision: str = "main",
        workspace_mode: str = "copy",
    ) -> None:
        self.base_source_dir = Path(base_source_dir).resolve()
        self.base_revision = base_revision
        self.workspace_mode = workspace_mode
        self._temp_dir: Optional[tempfile.TemporaryDirectory] = None
        self.workspace_path: Optional[Path] = None
        self.is_active = False

    def __enter__(self) -> "IsolatedWorkspace":
        self.setup()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.cleanup()

    def setup(self) -> Path:
        """Create the isolated workspace directory and stage target application source."""
        if self.is_active and self.workspace_path:
            return self.workspace_path

        self._temp_dir = tempfile.TemporaryDirectory(prefix="replaysmith_repair_ws_")
        self.workspace_path = Path(self._temp_dir.name).resolve()

        logger.info("Initializing isolated repair workspace at: %s", self.workspace_path)

        if not self.base_source_dir.exists():
            raise FileNotFoundError(f"Base source directory not found: {self.base_source_dir}")

        # Copy target repository / source files into isolated workspace
        # Ignore pycache, pytest_cache, .git, and temporary databases
        def _ignore_patterns(path: str, names: List[str]) -> List[str]:
            ignored = []
            for n in names:
                if n in ("__pycache__", ".pytest_cache", ".git", ".venv", "venv"):
                    ignored.append(n)
                elif n.endswith(".db") or n.endswith(".sqlite") or n.endswith(".tmp"):
                    ignored.append(n)
            return ignored

        # Target structure: if base_source_dir is demo-shop, copy its contents
        target_dest = self.workspace_path
        if self.base_source_dir.is_dir():
            shutil.copytree(
                self.base_source_dir,
                target_dest / self.base_source_dir.name,
                ignore=_ignore_patterns,
                dirs_exist_ok=True,
            )

        self.is_active = True
        return self.workspace_path

    def cleanup(self) -> None:
        """Safely remove ephemeral workspace files."""
        if self._temp_dir:
            try:
                self._temp_dir.cleanup()
                logger.info("Cleaned up isolated repair workspace at: %s", self.workspace_path)
            except Exception as exc:
                logger.warning("Failed cleaning up temporary workspace %s: %s", self.workspace_path, exc)
            finally:
                self._temp_dir = None
                self.workspace_path = None
                self.is_active = False

    def apply_patch(self, candidate: PatchCandidate) -> Dict[str, Any]:
        """Apply candidate unified diff inside isolated workspace only.
        
        Returns dictionary with applied files and verified resulting changes.
        """
        if not self.is_active or not self.workspace_path:
            raise RuntimeError("Isolated workspace is not active.")

        # Stage 1: Validate diff syntax and safety boundaries
        diff_res = DiffValidator.validate_diff(candidate.unified_diff)
        if not diff_res.is_valid:
            raise PatchApplicationError(f"Diff validation rejected: {diff_res.rejection_reason}")

        applied_files: List[str] = []
        parsed_chunks = self._parse_unified_diff(candidate.unified_diff)

        for file_rel_path, chunks in parsed_chunks.items():
            # Resolve target file inside isolated workspace
            target_file = self._resolve_target_file(file_rel_path)
            if not target_file or not target_file.exists():
                raise PatchApplicationError(
                    f"Target file for patch '{file_rel_path}' does not exist in isolated workspace."
                )

            # Apply parsed chunks to file
            try:
                self._apply_chunks_to_file(target_file, chunks)
                applied_files.append(str(target_file.relative_to(self.workspace_path)))
            except Exception as exc:
                raise PatchApplicationError(f"Failed applying chunk to {file_rel_path}: {exc}") from exc

        return {
            "success": True,
            "applied_files": applied_files,
            "files_count": len(applied_files),
            "lines_added": diff_res.lines_added,
            "lines_removed": diff_res.lines_removed,
        }

    def _resolve_target_file(self, rel_path: str) -> Optional[Path]:
        """Find the corresponding file inside the isolated workspace."""
        if not self.workspace_path:
            return None
        clean_rel = rel_path.lstrip("/\\")

        # Try various subpath prefixes inside isolated workspace
        candidates = [
            self.workspace_path / clean_rel,
            self.workspace_path / self.base_source_dir.name / clean_rel,
        ]
        # Also check stripping leading components like 'demo-shop/' or 'src/'
        parts = Path(clean_rel).parts
        if len(parts) > 1:
            candidates.append(self.workspace_path / Path(*parts[1:]))
            candidates.append(self.workspace_path / self.base_source_dir.name / Path(*parts[1:]))
            if len(parts) > 2:
                candidates.append(self.workspace_path / self.base_source_dir.name / Path(*parts[2:]))

        for cand in candidates:
            resolved = cand.resolve()
            # Security: Ensure resolved file is strictly within isolated workspace
            try:
                resolved.relative_to(self.workspace_path)
                if resolved.exists() and resolved.is_file():
                    return resolved
            except ValueError:
                continue

        return None

    @staticmethod
    def parse_unified_diff(diff_text: str) -> Dict[str, List[Dict[str, Any]]]:
        """Parse unified diff into per-file chunk structures."""
        files: Dict[str, List[Dict[str, Any]]] = {}
        current_file: Optional[str] = None
        current_chunks: List[Dict[str, Any]] = []
        current_chunk: Optional[Dict[str, Any]] = None

        chunk_header_re = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")

        for line in diff_text.splitlines():
            if line.startswith("--- "):
                if current_file and current_chunks:
                    files[current_file] = current_chunks
                current_file = None
                current_chunks = []
                current_chunk = None
            elif line.startswith("+++ "):
                if current_file and current_chunks:
                    files[current_file] = current_chunks
                path_part = line[4:].strip()
                if path_part.startswith("b/"):
                    path_part = path_part[2:]
                current_file = path_part
                current_chunks = []
                current_chunk = None
            elif line.startswith("@@"):
                match = chunk_header_re.match(line)
                if match:
                    old_start = int(match.group(1))
                    old_count = int(match.group(2)) if match.group(2) is not None else 1
                    new_start = int(match.group(3))
                    new_count = int(match.group(4)) if match.group(4) is not None else 1
                    current_chunk = {
                        "old_start": old_start,
                        "old_count": old_count,
                        "new_start": new_start,
                        "new_count": new_count,
                        "lines": [],
                    }
                    current_chunks.append(current_chunk)
            elif current_chunk is not None:
                if line.startswith((" ", "-", "+", "\\")):
                    current_chunk["lines"].append(line)
                elif line == "":
                    # Tolerate blank trailing-space-trimmed context lines inside hunks
                    current_chunk["lines"].append(" ")

        if current_file and current_chunks:
            files[current_file] = current_chunks

        return files

    def _parse_unified_diff(self, diff_text: str) -> Dict[str, List[Dict[str, Any]]]:
        """Backwards-compatible instance wrapper for parse_unified_diff."""
        return self.parse_unified_diff(diff_text)

    @staticmethod
    def apply_chunks_to_text(
        original_text: str,
        chunks: List[Dict[str, Any]],
        file_label: str = "<file>",
        newline_style: Optional[str] = None,
    ) -> str:
        """Apply parsed unified diff chunks cleanly to text while preserving newline convention."""
        detected_newline = newline_style or ("\r\n" if "\r\n" in original_text else "\n")
        norm_text = original_text.replace("\r\n", "\n")
        file_lines = norm_text.splitlines(keepends=True)

        sorted_chunks = sorted(chunks, key=lambda c: c["old_start"], reverse=True)

        for chunk in sorted_chunks:
            old_start = chunk["old_start"]
            old_count = chunk.get("old_count", 1)
            lines = chunk["lines"]

            context_and_removed: List[str] = []
            replacement_lines: List[str] = []
            no_newline_after_prev = False

            for idx, l in enumerate(lines):
                if l.startswith("\\"):
                    # Marks that the previous line has no trailing newline
                    if no_newline_after_prev and replacement_lines:
                        replacement_lines[-1] = replacement_lines[-1].rstrip("\n")
                    continue
                if l.startswith(" "):
                    body = l[1:]
                    line_val = body + "\n"
                    context_and_removed.append(body)
                    replacement_lines.append(line_val)
                    no_newline_after_prev = True
                elif l.startswith("-"):
                    context_and_removed.append(l[1:])
                    no_newline_after_prev = False
                elif l.startswith("+"):
                    replacement_lines.append(l[1:] + "\n")
                    no_newline_after_prev = True

            # Determine expected match index
            if old_count == 0 and not context_and_removed:
                match_idx = max(0, old_start)
            else:
                match_idx = None
                target_start_idx = max(0, old_start - 1)
                expected_slice = [line.rstrip("\r\n") for line in context_and_removed]

                check_slice = [
                    line.rstrip("\r\n")
                    for line in file_lines[target_start_idx : target_start_idx + len(context_and_removed)]
                ]
                if check_slice == expected_slice:
                    match_idx = target_start_idx
                else:
                    search_min = max(0, target_start_idx - 25)
                    search_max = min(len(file_lines), target_start_idx + 26)
                    for candidate_idx in range(search_min, search_max):
                        cur_slice = [
                            line.rstrip("\r\n")
                            for line in file_lines[candidate_idx : candidate_idx + len(context_and_removed)]
                        ]
                        if cur_slice == expected_slice:
                            match_idx = candidate_idx
                            break

                if match_idx is None:
                    raise PatchApplicationError(
                        f"Hunk at line {old_start} failed to match file content in {file_label}."
                    )

            # Check if last context/removed line matched an EOF line without trailing '\n'
            matched_slice = file_lines[match_idx : match_idx + len(context_and_removed)]
            if (
                matched_slice
                and not matched_slice[-1].endswith("\n")
                and replacement_lines
                and lines
                and lines[-1].startswith(" ")
            ):
                replacement_lines[-1] = replacement_lines[-1].rstrip("\n")

            file_lines[match_idx : match_idx + len(context_and_removed)] = replacement_lines

        merged = "".join(file_lines)
        if detected_newline == "\r\n":
            merged = merged.replace("\n", "\r\n")
        return merged

    def _apply_chunks_to_file(self, target_file: Path, chunks: List[Dict[str, Any]]) -> None:
        """Apply diff chunks to target file using context-matching while preserving encoding and newlines."""
        raw_bytes = target_file.read_bytes()
        orig_mode = target_file.stat().st_mode
        newline_style = "\r\n" if b"\r\n" in raw_bytes else "\n"
        original_text = raw_bytes.decode("utf-8")

        merged_text = self.apply_chunks_to_text(
            original_text=original_text,
            chunks=chunks,
            file_label=target_file.name,
            newline_style=newline_style,
        )

        # Write back modified content atomically preserving exact newline bytes and file permissions
        temp_file = target_file.with_suffix(".patch_tmp")
        with open(temp_file, "w", encoding="utf-8", newline="") as f:
            f.write(merged_text)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(temp_file, orig_mode)
        temp_file.replace(target_file)
        logger.info("Successfully patched isolated file: %s", target_file)
