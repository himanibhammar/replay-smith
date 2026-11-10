"""Generic structured source-edit protocol, anchor validation, and deterministic patch materializer."""

import ast
import difflib
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import py_compile
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple, Union
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.repository_intelligence.ast_analyzer import PythonASTAnalyzer
from replaysmith.engine.repair.workspace import IsolatedWorkspace, PatchApplicationError

logger = logging.getLogger("replaysmith.repair.edits")


class EditOperationType(str, Enum):
    """Supported deterministic source-edit operations."""
    REPLACE_EXACT = "replace_exact"
    INSERT_AFTER_EXACT = "insert_after_exact"
    DELETE_EXACT = "delete_exact"


def _coerce_evidence_refs(val: Any) -> List[str]:
    """Normalize evidence references cleanly to a list of strings."""
    if val is None:
        return []
    if isinstance(val, list):
        out: List[str] = []
        for item in val:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(json.dumps(item, sort_keys=True))
            else:
                out.append(str(item))
        return out
    if isinstance(val, str):
        return [val] if val.strip() else []
    return [str(val)]


class StructuredEdit(BaseModel):
    """Schema-validated single source-code edit operation."""

    model_config = ConfigDict(extra="forbid")

    operation: EditOperationType = Field(..., description="Structured edit operation type.")
    file_path: str = Field(..., min_length=1, description="Workspace-relative target source file path.")
    target_symbol: Optional[str] = Field(
        default=None,
        description="Enclosing symbol (e.g. ClassName.method_name) scoped for validation.",
    )
    expected_source_snippet: Optional[str] = Field(
        default=None,
        description="Verbatim source snippet required for replace_exact or delete_exact.",
    )
    replacement_source: Optional[str] = Field(
        default=None,
        description="Replacement source code required for replace_exact.",
    )
    anchor_source_snippet: Optional[str] = Field(
        default=None,
        description="Verbatim anchor snippet required for insert_after_exact.",
    )
    inserted_source: Optional[str] = Field(
        default=None,
        description="Source code to insert immediately after anchor for insert_after_exact.",
    )
    reason: str = Field(..., min_length=1, description="Technical rationale for this edit.")
    evidence_references: List[str] = Field(
        default_factory=list,
        description="References to localization, ReplayDD, or invariant evidence.",
    )
    expected_file_sha256: Optional[str] = Field(
        default=None,
        description="Optional baseline SHA-256 of the target file for stale-edit rejection.",
    )
    expected_snippet_sha256: Optional[str] = Field(
        default=None,
        description="Optional SHA-256 of the expected/anchor snippet for integrity confirmation.",
    )

    @field_validator("evidence_references", mode="before")
    @classmethod
    def _normalize_evidence(cls, v: Any) -> List[str]:
        return _coerce_evidence_refs(v)

    @model_validator(mode="after")
    def _validate_operation_fields(self) -> "StructuredEdit":
        if self.operation == EditOperationType.REPLACE_EXACT:
            if not self.expected_source_snippet:
                raise ValueError("'expected_source_snippet' must be non-empty for replace_exact.")
            if self.replacement_source is None:
                raise ValueError("'replacement_source' is required for replace_exact.")
            if self.anchor_source_snippet is not None or self.inserted_source is not None:
                raise ValueError("'anchor_source_snippet' and 'inserted_source' are invalid for replace_exact.")
        elif self.operation == EditOperationType.INSERT_AFTER_EXACT:
            if not self.anchor_source_snippet:
                raise ValueError("'anchor_source_snippet' must be non-empty for insert_after_exact.")
            if not self.inserted_source:
                raise ValueError("'inserted_source' must be non-empty for insert_after_exact.")
            if self.expected_source_snippet is not None or self.replacement_source is not None:
                raise ValueError("'expected_source_snippet' and 'replacement_source' are invalid for insert_after_exact.")
        elif self.operation == EditOperationType.DELETE_EXACT:
            if not self.expected_source_snippet:
                raise ValueError("'expected_source_snippet' must be non-empty for delete_exact.")
            if self.replacement_source is not None or self.anchor_source_snippet is not None or self.inserted_source is not None:
                raise ValueError("Invalid extra source fields supplied for delete_exact.")
        return self

    def anchor_text(self) -> str:
        """Return the verbatim anchor snippet regardless of operation variant."""
        if self.operation == EditOperationType.INSERT_AFTER_EXACT:
            return self.anchor_source_snippet or ""
        return self.expected_source_snippet or ""


class ModelHypothesisPayload(BaseModel):
    """Compact schema for model-submitted root-cause hypothesis within structured repair output."""

    summary: str = Field(..., min_length=1, description="Explanation of the suspected defect.")
    observed_facts: List[str] = Field(default_factory=list, description="Empirical observations from evidence.")
    inferences: List[str] = Field(default_factory=list, description="Model causal inferences.")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="Confidence score [0.0, 1.0].")

    @field_validator("observed_facts", "inferences", mode="before")
    @classmethod
    def _coerce_lists(cls, v: Any) -> List[str]:
        return _coerce_evidence_refs(v)


class ModelRepairPlanPayload(BaseModel):
    """Compact schema for model-submitted repair plan within structured repair output."""

    target_symbols: List[str] = Field(default_factory=list, description="Symbols expected to be modified.")
    intended_behavior: str = Field(default="", description="Intended post-repair behavior.")
    regression_risks: List[str] = Field(default_factory=list, description="Potential regression risks.")

    @field_validator("target_symbols", "regression_risks", mode="before")
    @classmethod
    def _coerce_lists(cls, v: Any) -> List[str]:
        return _coerce_evidence_refs(v)


class StructuredRepairResponse(BaseModel):
    """Top-level schema for model-proposed hypothesis, plan, and structured source edits."""

    hypothesis: ModelHypothesisPayload
    repair_plan: ModelRepairPlanPayload
    edits: List[StructuredEdit] = Field(..., min_length=1, description="Ordered sequence of exact source edits.")


class AnchoredFileSnapshot(BaseModel):
    """Baseline cryptographic snapshot captured when source context is provided to the model."""

    file_path: str = Field(..., description="Normalized workspace-relative POSIX path.")
    file_sha256: str = Field(..., description="SHA-256 hex digest of the file bytes.")
    source_revision: str = Field(default="main", description="Git source revision or label.")
    snippet_hashes: Dict[str, str] = Field(
        default_factory=dict,
        description="Map of snippet SHA-256 hex digest -> verbatim LF-normalized snippet.",
    )


class AnchoredSourceContext(BaseModel):
    """Exact source context slice anchored by file revision, symbol, and cryptographic digests."""

    file_path: str
    symbol_name: str
    start_line: int
    end_line: int
    source_revision: str = "main"
    file_sha256: str
    snippet_sha256: str
    exact_source_snippet: str
    numbered_source_lines: str
    full_function_context: str = ""


class EditAuditRecord(BaseModel):
    """Immutable provenance record for a single validated and applied structured edit."""

    edit_index: int
    operation: EditOperationType
    file_path: str
    target_symbol: Optional[str] = None
    original_file_sha256: str
    target_snippet_sha256: str
    resulting_file_sha256: str
    matched_start_line: int
    matched_end_line: int
    anchor_hash_verified: bool = True
    symbol_verified: bool = True


class MaterializedPatchResult(BaseModel):
    """Result of structured-edit validation, unified-diff generation, and round-trip verification."""

    success: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    unified_diff: str = ""
    diff_sha256: str = ""
    structured_edits_sha256: str = ""
    files_changed: List[str] = Field(default_factory=list)
    lines_added: int = 0
    lines_removed: int = 0
    audit_records: List[EditAuditRecord] = Field(default_factory=list)
    round_trip_verified: bool = False
    syntax_verified: bool = False


class StructuredResponseParseResult(BaseModel):
    """Result of parsing raw model output into StructuredRepairResponse."""

    success: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    parsed: Optional[StructuredRepairResponse] = None
    raw_json_obj: Optional[Dict[str, Any]] = None


class StructuredResponseParser:
    """Safely extracts and validates StructuredRepairResponse from model text or JSON."""

    @staticmethod
    def _strip_markdown_fences(text: str) -> str:
        stripped = (text or "").strip()
        if "```json" in stripped:
            parts = stripped.split("```json", 1)
            if len(parts) > 1:
                return parts[1].split("```", 1)[0].strip()
        if "```" in stripped:
            for block in stripped.split("```"):
                cand = block.strip()
                if cand.startswith("{") and cand.endswith("}"):
                    return cand
        first_brace = stripped.find("{")
        last_brace = stripped.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            return stripped[first_brace : last_brace + 1]
        return stripped

    @classmethod
    def parse(
        cls,
        raw_content: Optional[str] = None,
        structured_data: Optional[Dict[str, Any]] = None,
    ) -> StructuredResponseParseResult:
        """Parse and validate model structured repair output without fixture fallback."""
        data: Optional[Dict[str, Any]] = None
        if isinstance(structured_data, dict) and "raw_json" not in structured_data:
            data = structured_data
        elif raw_content:
            cleaned = cls._strip_markdown_fences(raw_content)
            try:
                loaded = json.loads(cleaned)
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError as exc:
                return StructuredResponseParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message=f"Model returned invalid JSON: {exc}",
                )

        if data is None:
            return StructuredResponseParseResult(
                success=False,
                error_code="MALFORMED_JSON",
                error_message="No valid JSON object could be parsed from model response.",
            )

        if "edits" in data and isinstance(data["edits"], list) and len(data["edits"]) == 0:
            return StructuredResponseParseResult(
                success=False,
                error_code="EMPTY_EDITS",
                error_message="Model returned an empty 'edits' list; at least one structured edit is required.",
                raw_json_obj=data,
            )

        try:
            validated = StructuredRepairResponse.model_validate(data)
            return StructuredResponseParseResult(
                success=True,
                parsed=validated,
                raw_json_obj=data,
            )
        except ValidationError as exc:
            err_str = str(exc)
            err_code = "SCHEMA_VALIDATION_FAILED"
            if "operation" in err_str.lower() and "input should be" in err_str.lower():
                err_code = "UNSUPPORTED_OPERATION"
            elif "too_short" in err_str.lower() or "at least 1 item" in err_str.lower():
                err_code = "EMPTY_EDITS"
            return StructuredResponseParseResult(
                success=False,
                error_code=err_code,
                error_message=f"Structured response schema validation failed: {err_str}",
                raw_json_obj=data,
            )


class SourceAnchorValidator:
    """Independently resolves workspace paths and validates exact source anchors."""

    @staticmethod
    def resolve_workspace_file(workspace_root: Path, raw_file_path: str) -> Path:
        """Resolve raw relative file path strictly inside workspace_root.

        Raises DiffValidationError on absolute paths or traversal.
        Raises FileNotFoundError if the file does not exist within workspace_root.
        """
        DiffValidator._check_path_security(raw_file_path)

        ws_resolved = Path(workspace_root).resolve()
        clean_rel = raw_file_path.strip().replace("\\", "/").lstrip("/")

        candidates = [ws_resolved / clean_rel, ws_resolved / "src" / clean_rel]
        parts = Path(clean_rel).parts
        # Allow stripping one leading project folder prefix (e.g. 'demo-shop/') if ws_resolved IS demo-shop
        if len(parts) > 1 and (ws_resolved.name == parts[0] or parts[0] in ("src",)):
            candidates.append(ws_resolved / Path(*parts[1:]))
        # Also allow nested project folder if ws_resolved contains demo-shop/ (including src/ layout)
        for sub in ws_resolved.iterdir() if ws_resolved.is_dir() else []:
            if sub.is_dir() and sub.name not in (".git", "__pycache__", ".pytest_cache"):
                candidates.append(sub / clean_rel)
                candidates.append(sub / "src" / clean_rel)
                if len(parts) > 1:
                    candidates.append(sub / Path(*parts[1:]))
                    candidates.append(sub / "src" / Path(*parts[1:]))

        for cand in candidates:
            resolved = cand.resolve()
            try:
                resolved.relative_to(ws_resolved)
            except ValueError:
                continue
            # Also confirm resolved isn't a symlink escaping workspace
            if os.path.islink(cand) and ws_resolved not in resolved.parents:
                raise DiffValidationError(f"Symlink target escapes workspace: '{raw_file_path}'")
            if resolved.exists() and resolved.is_file():
                return resolved

        # Fallback: unique suffix match strictly inside workspace_root (excluding caches/.git)
        if ws_resolved.is_dir():
            suffix_matches: List[Path] = []
            suffix_tail = f"/{clean_rel}"
            for found in ws_resolved.rglob(Path(clean_rel).name):
                if not found.is_file():
                    continue
                if any(part in (".git", "__pycache__", ".pytest_cache", ".venv", "venv") for part in found.parts):
                    continue
                resolved_f = found.resolve()
                try:
                    rel_str = resolved_f.relative_to(ws_resolved).as_posix()
                except ValueError:
                    continue
                if rel_str == clean_rel or rel_str.endswith(suffix_tail):
                    suffix_matches.append(resolved_f)
            if len(suffix_matches) == 1:
                return suffix_matches[0]

        raise FileNotFoundError(
            f"Target source file '{raw_file_path}' does not exist within workspace '{ws_resolved}'."
        )

    @staticmethod
    def _line_offset_table(text: str) -> List[int]:
        """Build character start offset table for 1-indexed lines."""
        starts = [0]
        for idx, ch in enumerate(text):
            if ch == "\n":
                starts.append(idx + 1)
        return starts

    @staticmethod
    def _char_span_to_lines(line_starts: List[int], start_char: int, end_char: int) -> Tuple[int, int]:
        """Map character [start_char, end_char) span to inclusive 1-indexed (start_line, end_line)."""
        import bisect

        start_line = bisect.bisect_right(line_starts, start_char)
        effective_end = max(start_char, end_char - 1)
        end_line = bisect.bisect_right(line_starts, effective_end)
        return start_line, end_line

    @classmethod
    def locate_unique_anchor(
        cls,
        file_content_norm: str,
        rel_posix: str,
        anchor_snippet_norm: str,
        target_symbol: Optional[str] = None,
    ) -> Tuple[Optional[Tuple[int, int, int, int, bool]], Optional[str], Optional[str]]:
        """Verify target symbol and locate unique verbatim match for anchor_snippet_norm.

        Returns ((match_start, match_end, start_line, end_line, symbol_verified), error_code, error_message).
        """
        if not anchor_snippet_norm:
            return None, "CONTEXT_MISMATCH", "Anchor source snippet is empty."

        matched_symbols = []
        symbol_verified = False

        # Parse AST if Python source and check target symbol existence when specified
        if rel_posix.endswith(".py"):
            analyzer = PythonASTAnalyzer(file_path=rel_posix, source_code=file_content_norm)
            if not analyzer.is_valid():
                return None, "SYNTAX_ERROR", f"Current source file '{rel_posix}' is not valid Python AST."
            if target_symbol:
                syms = analyzer.extract_symbols()
                clean_sym = target_symbol.strip()
                matched_symbols = [
                    s for s in syms
                    if s.name == clean_sym or s.name.endswith(f".{clean_sym}") or clean_sym.endswith(f".{s.name}")
                ]
                if not matched_symbols:
                    return (
                        None,
                        "TARGET_SYMBOL_NOT_FOUND",
                        f"Target symbol '{target_symbol}' was not found in '{rel_posix}'.",
                    )
                symbol_verified = True

        # Find all non-overlapping verbatim occurrences (or all starting offsets)
        occurrences: List[Tuple[int, int]] = []
        search_pos = 0
        while True:
            idx = file_content_norm.find(anchor_snippet_norm, search_pos)
            if idx == -1:
                break
            occurrences.append((idx, idx + len(anchor_snippet_norm)))
            search_pos = idx + 1

        if len(occurrences) == 0:
            return (
                None,
                "CONTEXT_MISMATCH",
                f"Expected source snippet was not found (0 occurrences) in '{rel_posix}'. "
                "Verify exact indentation, tokens, and current file content.",
            )

        line_starts = cls._line_offset_table(file_content_norm)

        if len(occurrences) == 1:
            start_c, end_c = occurrences[0]
            s_line, e_line = cls._char_span_to_lines(line_starts, start_c, end_c)
            if target_symbol and matched_symbols:
                in_symbol = any(
                    sym.start_line <= s_line and e_line <= sym.end_line
                    for sym in matched_symbols
                )
                if not in_symbol:
                    return (
                        None,
                        "TARGET_SYMBOL_MISMATCH",
                        f"Snippet matched lines {s_line}-{e_line}, which falls outside target_symbol '{target_symbol}'.",
                    )
            return (start_c, end_c, s_line, e_line, symbol_verified), None, None

        # Multiple occurrences in file: require unambiguous symbol-scoped location
        if target_symbol and matched_symbols:
            scoped_matches: List[Tuple[int, int, int, int]] = []
            for start_c, end_c in occurrences:
                s_line, e_line = cls._char_span_to_lines(line_starts, start_c, end_c)
                if any(sym.start_line <= s_line and e_line <= sym.end_line for sym in matched_symbols):
                    scoped_matches.append((start_c, end_c, s_line, e_line))

            if len(scoped_matches) == 1:
                sc, ec, sl, el = scoped_matches[0]
                return (sc, ec, sl, el, symbol_verified), None, None
            elif len(scoped_matches) > 1:
                return (
                    None,
                    "AMBIGUOUS_ANCHOR",
                    f"Source snippet appears {len(scoped_matches)} times inside symbol '{target_symbol}' in '{rel_posix}'. "
                    "Provide a longer, unique surrounding snippet.",
                )
            else:
                return (
                    None,
                    "TARGET_SYMBOL_MISMATCH",
                    f"Source snippet matched {len(occurrences)} time(s) in '{rel_posix}', none inside '{target_symbol}'.",
                )

        return (
            None,
            "AMBIGUOUS_ANCHOR",
            f"Source snippet appears {len(occurrences)} times in '{rel_posix}' and cannot be uniquely located.",
        )


class PatchMaterializer:
    """Validates structured edits against exact anchors and deterministically generates unified diffs."""

    @staticmethod
    def compute_sha256_bytes(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def compute_sha256_text(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _find_baseline_snapshot(
        baseline_snapshots: Optional[Dict[str, AnchoredFileSnapshot]],
        rel_posix: str,
        raw_path: str,
    ) -> Optional[AnchoredFileSnapshot]:
        if not baseline_snapshots:
            return None
        clean_raw = raw_path.strip().replace("\\", "/").lstrip("/")
        if rel_posix in baseline_snapshots:
            return baseline_snapshots[rel_posix]
        if clean_raw in baseline_snapshots:
            return baseline_snapshots[clean_raw]
        for key, snap in baseline_snapshots.items():
            norm_key = key.replace("\\", "/").lstrip("/")
            if norm_key == rel_posix or rel_posix.endswith(norm_key) or norm_key.endswith(rel_posix):
                return snap
        return None

    @staticmethod
    def _format_unified_diff(orig_norm: str, new_norm: str, rel_posix: str) -> str:
        """Build standard git-compatible unified diff preserving exact EOF newline behavior."""
        orig_lines = orig_norm.splitlines(keepends=True)
        new_lines = new_norm.splitlines(keepends=True)

        diff_iter = difflib.unified_diff(
            orig_lines,
            new_lines,
            fromfile=f"a/{rel_posix}",
            tofile=f"b/{rel_posix}",
            n=3,
        )
        out_chunks: List[str] = []
        for line in diff_iter:
            if line.endswith("\n"):
                out_chunks.append(line)
            else:
                out_chunks.append(line + "\n\\ No newline at end of file\n")
        return "".join(out_chunks)

    @classmethod
    def materialize(
        cls,
        edits: List[StructuredEdit],
        workspace_root: Path,
        baseline_snapshots: Optional[Dict[str, AnchoredFileSnapshot]] = None,
        synthesized_test_path: Optional[str] = None,
        allowed_extensions: Optional[List[str]] = None,
        apply_to_workspace: bool = False,
    ) -> MaterializedPatchResult:
        """Validate all edits, apply cleanly, verify syntax & diff round-trip, and emit unified diff."""
        if not edits:
            return MaterializedPatchResult(
                success=False,
                error_code="EMPTY_EDITS",
                error_message="No structured edits were supplied for patch materialization.",
            )

        ws_resolved = Path(workspace_root).resolve()
        working_bytes: Dict[Path, bytes] = {}
        original_bytes: Dict[Path, bytes] = {}
        newline_styles: Dict[Path, str] = {}
        file_modes: Dict[Path, int] = {}
        rel_paths: Dict[Path, str] = {}
        edited_files: Set[Path] = set()
        audit_records: List[EditAuditRecord] = []

        structured_edits_payload = json.dumps(
            [e.model_dump(mode="json") for e in edits],
            sort_keys=True,
        )
        structured_edits_sha256 = cls.compute_sha256_text(structured_edits_payload)

        for idx, edit in enumerate(edits):
            # 1. Resolve file strictly inside workspace_root & enforce security checks
            try:
                resolved_file = SourceAnchorValidator.resolve_workspace_file(ws_resolved, edit.file_path)
            except DiffValidationError as exc:
                err_msg = str(exc)
                err_code = "ABSOLUTE_PATH" if "absolute path" in err_msg.lower() else "PATH_TRAVERSAL"
                return MaterializedPatchResult(
                    success=False,
                    error_code=err_code,
                    error_message=err_msg,
                    structured_edits_sha256=structured_edits_sha256,
                )
            except FileNotFoundError as exc:
                return MaterializedPatchResult(
                    success=False,
                    error_code="FILE_NOT_FOUND",
                    error_message=str(exc),
                    structured_edits_sha256=structured_edits_sha256,
                )

            rel_posix = resolved_file.relative_to(ws_resolved).as_posix()

            # Check prohibited files (tests, benchmarks, storage, .git, .env, config, secrets)
            try:
                rejection = DiffValidator.validate_target_path(
                    rel_posix,
                    synthesized_test_path=synthesized_test_path,
                    allowed_extensions=allowed_extensions or [".py"],
                    prohibit_configs_and_secrets=True,
                )
            except DiffValidationError as exc:
                return MaterializedPatchResult(
                    success=False,
                    error_code="PATH_TRAVERSAL",
                    error_message=str(exc),
                    structured_edits_sha256=structured_edits_sha256,
                )
            if rejection:
                return MaterializedPatchResult(
                    success=False,
                    error_code="PROHIBITED_FILE",
                    error_message=rejection,
                    structured_edits_sha256=structured_edits_sha256,
                )

            # 2. Load file state once into working copy
            if resolved_file not in working_bytes:
                try:
                    raw = resolved_file.read_bytes()
                    raw.decode("utf-8")
                except UnicodeDecodeError as exc:
                    return MaterializedPatchResult(
                        success=False,
                        error_code="ENCODING_ERROR",
                        error_message=f"File '{rel_posix}' is not valid UTF-8: {exc}",
                        structured_edits_sha256=structured_edits_sha256,
                    )
                original_bytes[resolved_file] = raw
                working_bytes[resolved_file] = raw
                newline_styles[resolved_file] = "\r\n" if b"\r\n" in raw else "\n"
                file_modes[resolved_file] = resolved_file.stat().st_mode
                rel_paths[resolved_file] = rel_posix

            current_raw = working_bytes[resolved_file]
            current_file_sha = cls.compute_sha256_bytes(current_raw)

            # 3. Stale-file protection against baseline snapshots and explicit expected_file_sha256
            baseline_snap = cls._find_baseline_snapshot(baseline_snapshots, rel_posix, edit.file_path)
            if resolved_file not in edited_files and baseline_snap is not None:
                if current_file_sha != baseline_snap.file_sha256:
                    return MaterializedPatchResult(
                        success=False,
                        error_code="STALE_FILE_HASH",
                        error_message=(
                            f"Stale edit rejected for '{rel_posix}': workspace file hash "
                            f"{current_file_sha[:12]} does not match captured baseline {baseline_snap.file_sha256[:12]}."
                        ),
                        structured_edits_sha256=structured_edits_sha256,
                    )

            if edit.expected_file_sha256 and current_file_sha != edit.expected_file_sha256:
                return MaterializedPatchResult(
                    success=False,
                    error_code="STALE_FILE_HASH",
                    error_message=(
                        f"Stale edit rejected for '{rel_posix}': current hash {current_file_sha[:12]} "
                        f"differs from expected_file_sha256 {edit.expected_file_sha256[:12]}."
                    ),
                    structured_edits_sha256=structured_edits_sha256,
                )

            # 4. Compute anchor snippet hash & verify snippet hash if given
            current_text_raw = current_raw.decode("utf-8")
            current_norm = current_text_raw.replace("\r\n", "\n")

            anchor_raw = edit.anchor_text()
            anchor_norm = anchor_raw.replace("\r\n", "\n")
            actual_snippet_sha_raw = cls.compute_sha256_text(anchor_raw)
            actual_snippet_sha_norm = cls.compute_sha256_text(anchor_norm)

            if edit.expected_snippet_sha256:
                if edit.expected_snippet_sha256 not in (actual_snippet_sha_raw, actual_snippet_sha_norm):
                    return MaterializedPatchResult(
                        success=False,
                        error_code="SNIPPET_HASH_MISMATCH",
                        error_message=(
                            f"Anchor snippet SHA-256 mismatch in edit {idx} for '{rel_posix}': "
                            f"computed {actual_snippet_sha_norm[:12]} != expected {edit.expected_snippet_sha256[:12]}."
                        ),
                        structured_edits_sha256=structured_edits_sha256,
                    )

            # 5. Locate unique anchor (and verify target symbol + symbol-scoped disambiguation)
            located, err_code, err_msg = SourceAnchorValidator.locate_unique_anchor(
                file_content_norm=current_norm,
                rel_posix=rel_posix,
                anchor_snippet_norm=anchor_norm,
                target_symbol=edit.target_symbol,
            )
            if located is None:
                return MaterializedPatchResult(
                    success=False,
                    error_code=err_code,
                    error_message=err_msg,
                    structured_edits_sha256=structured_edits_sha256,
                )

            match_start, match_end, s_line, e_line, symbol_verified = located

            # 6. Apply edit operation deterministically to LF-normalized text
            if edit.operation == EditOperationType.REPLACE_EXACT:
                rep_norm = (edit.replacement_source or "").replace("\r\n", "\n")
                new_norm = current_norm[:match_start] + rep_norm + current_norm[match_end:]
            elif edit.operation == EditOperationType.INSERT_AFTER_EXACT:
                ins_norm = (edit.inserted_source or "").replace("\r\n", "\n")
                prefix = ""
                if (
                    not anchor_norm.endswith("\n")
                    and not ins_norm.startswith("\n")
                    and match_end < len(current_norm)
                    and current_norm[match_end] == "\n"
                ):
                    prefix = "\n"
                new_norm = current_norm[:match_end] + prefix + ins_norm + current_norm[match_end:]
            elif edit.operation == EditOperationType.DELETE_EXACT:
                del_end = match_end
                # If deleting an entire line without its trailing '\n', also remove the orphaned '\n'
                if (
                    not anchor_norm.endswith("\n")
                    and (match_start == 0 or current_norm[match_start - 1] == "\n")
                    and del_end < len(current_norm)
                    and current_norm[del_end] == "\n"
                ):
                    del_end += 1
                new_norm = current_norm[:match_start] + current_norm[del_end:]
            else:
                return MaterializedPatchResult(
                    success=False,
                    error_code="UNSUPPORTED_OPERATION",
                    error_message=f"Unsupported operation: {edit.operation}",
                    structured_edits_sha256=structured_edits_sha256,
                )

            # Restore file's original newline convention before computing bytes
            nl = newline_styles[resolved_file]
            new_text_with_nl = new_norm.replace("\n", nl) if nl == "\r\n" else new_norm
            new_raw = new_text_with_nl.encode("utf-8")
            new_file_sha = cls.compute_sha256_bytes(new_raw)

            working_bytes[resolved_file] = new_raw
            edited_files.add(resolved_file)

            audit_records.append(
                EditAuditRecord(
                    edit_index=idx,
                    operation=edit.operation,
                    file_path=rel_posix,
                    target_symbol=edit.target_symbol,
                    original_file_sha256=current_file_sha,
                    target_snippet_sha256=actual_snippet_sha_norm,
                    resulting_file_sha256=new_file_sha,
                    matched_start_line=s_line,
                    matched_end_line=e_line,
                    anchor_hash_verified=True,
                    symbol_verified=symbol_verified,
                )
            )

        # 7. Verify AST + py_compile syntax across every modified file and generate unified diffs
        per_file_diffs: List[str] = []
        changed_rel_files: List[str] = []
        ordered_files = sorted(edited_files, key=lambda p: rel_paths[p])

        for fpath in ordered_files:
            rel_posix = rel_paths[fpath]
            orig_raw = original_bytes[fpath]
            final_raw = working_bytes[fpath]

            if orig_raw == final_raw:
                continue

            orig_norm = orig_raw.decode("utf-8").replace("\r\n", "\n")
            final_norm = final_raw.decode("utf-8").replace("\r\n", "\n")

            if rel_posix.endswith(".py"):
                try:
                    ast.parse(final_norm, filename=rel_posix)
                except SyntaxError as syn_err:
                    return MaterializedPatchResult(
                        success=False,
                        error_code="SYNTAX_ERROR",
                        error_message=f"Resulting Python file '{rel_posix}' has syntax error at line {syn_err.lineno}: {syn_err.msg}",
                        audit_records=audit_records,
                        structured_edits_sha256=structured_edits_sha256,
                    )
                # Verify py_compile on a temporary copy cleanly
                with tempfile.NamedTemporaryFile(mode="w", suffix=".py", encoding="utf-8", newline="", delete=False) as tf:
                    tf.write(final_raw.decode("utf-8"))
                    tmp_py_path = Path(tf.name)
                try:
                    py_compile.compile(str(tmp_py_path), doraise=True)
                except py_compile.PyCompileError as cmp_err:
                    return MaterializedPatchResult(
                        success=False,
                        error_code="SYNTAX_ERROR",
                        error_message=f"Resulting file '{rel_posix}' failed py_compile: {cmp_err}",
                        audit_records=audit_records,
                        structured_edits_sha256=structured_edits_sha256,
                    )
                finally:
                    try:
                        tmp_py_path.unlink(missing_ok=True)
                    except OSError:
                        pass

            file_diff = cls._format_unified_diff(orig_norm, final_norm, rel_posix)
            if file_diff:
                per_file_diffs.append(file_diff)
                changed_rel_files.append(rel_posix)

        combined_diff = "".join(per_file_diffs)
        if not combined_diff.strip():
            return MaterializedPatchResult(
                success=False,
                error_code="NO_EFFECTIVE_CHANGE",
                error_message="Structured edits produced no textual changes to any file.",
                audit_records=audit_records,
                structured_edits_sha256=structured_edits_sha256,
            )

        # 8. Validate generated unified diff through standard DiffValidator security gates
        try:
            diff_val = DiffValidator.validate_diff(
                combined_diff,
                synthesized_test_path=synthesized_test_path,
                allowed_extensions=allowed_extensions or [".py"],
            )
        except DiffValidationError as exc:
            return MaterializedPatchResult(
                success=False,
                error_code="DIFF_VALIDATION_FAILED",
                error_message=f"Generated diff violated security policy: {exc}",
                unified_diff=combined_diff,
                audit_records=audit_records,
                structured_edits_sha256=structured_edits_sha256,
            )

        if not diff_val.is_valid:
            return MaterializedPatchResult(
                success=False,
                error_code="DIFF_VALIDATION_FAILED",
                error_message=f"Generated diff failed validation: {diff_val.rejection_reason}",
                unified_diff=combined_diff,
                audit_records=audit_records,
                structured_edits_sha256=structured_edits_sha256,
            )

        # 9. Deterministic Round-Trip Verification: apply generated diff to clean original files
        try:
            parsed_chunks_map = IsolatedWorkspace.parse_unified_diff(combined_diff)
            if set(parsed_chunks_map.keys()) != set(changed_rel_files):
                return MaterializedPatchResult(
                    success=False,
                    error_code="ROUND_TRIP_FAILED",
                    error_message=(
                        f"Round-trip parsed file set {sorted(parsed_chunks_map.keys())} "
                        f"does not match changed files {changed_rel_files}."
                    ),
                    unified_diff=combined_diff,
                    audit_records=audit_records,
                    structured_edits_sha256=structured_edits_sha256,
                )

            for fpath in ordered_files:
                rel_posix = rel_paths[fpath]
                if rel_posix not in parsed_chunks_map:
                    continue
                orig_text = original_bytes[fpath].decode("utf-8")
                expected_bytes = working_bytes[fpath]
                reconstructed_text = IsolatedWorkspace.apply_chunks_to_text(
                    original_text=orig_text,
                    chunks=parsed_chunks_map[rel_posix],
                    file_label=rel_posix,
                    newline_style=newline_styles[fpath],
                )
                reconstructed_bytes = reconstructed_text.encode("utf-8")
                if reconstructed_bytes != expected_bytes:
                    return MaterializedPatchResult(
                        success=False,
                        error_code="ROUND_TRIP_FAILED",
                        error_message=(
                            f"Round-trip diff reapplication mismatch on '{rel_posix}': "
                            f"reconstructed sha={cls.compute_sha256_bytes(reconstructed_bytes)[:12]} != "
                            f"materialized sha={cls.compute_sha256_bytes(expected_bytes)[:12]}"
                        ),
                        unified_diff=combined_diff,
                        audit_records=audit_records,
                        structured_edits_sha256=structured_edits_sha256,
                    )
        except PatchApplicationError as exc:
            return MaterializedPatchResult(
                success=False,
                error_code="ROUND_TRIP_FAILED",
                error_message=f"Round-trip unified diff application failed: {exc}",
                unified_diff=combined_diff,
                audit_records=audit_records,
                structured_edits_sha256=structured_edits_sha256,
            )

        # 10. Persist to target workspace copy if explicitly requested
        if apply_to_workspace:
            for fpath in ordered_files:
                if fpath not in working_bytes or original_bytes[fpath] == working_bytes[fpath]:
                    continue
                temp_file = fpath.with_suffix(".mat_tmp")
                with open(temp_file, "w", encoding="utf-8", newline="") as f:
                    f.write(working_bytes[fpath].decode("utf-8"))
                    f.flush()
                    os.fsync(f.fileno())
                os.chmod(temp_file, file_modes[fpath])
                temp_file.replace(fpath)

        diff_sha256 = cls.compute_sha256_text(combined_diff)
        return MaterializedPatchResult(
            success=True,
            unified_diff=combined_diff,
            diff_sha256=diff_sha256,
            structured_edits_sha256=structured_edits_sha256,
            files_changed=changed_rel_files,
            lines_added=diff_val.lines_added,
            lines_removed=diff_val.lines_removed,
            audit_records=audit_records,
            round_trip_verified=True,
            syntax_verified=True,
        )

