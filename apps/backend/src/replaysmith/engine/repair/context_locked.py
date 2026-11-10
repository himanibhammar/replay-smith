"""Context-Locked Source Repair: immutable target descriptors, narrow response contract, focused context, and exact replacement validation."""

import ast
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from replaysmith.engine.repair.diff_validator import DiffValidationError, DiffValidator
from replaysmith.engine.repair.edits import (
    PatchMaterializer,
    SourceAnchorValidator,
    StructuredResponseParser,
)
from replaysmith.engine.repair.models import RepairContext
from replaysmith.engine.repair.region_strategy import (
    RegionAdapterRegistry,
    RegionGranularity,
    RegionSelectionError,
    RegionSpan,
)
from replaysmith.engine.repair.repository_intelligence.context_retriever import (
    _build_class_skeleton,
    _estimate_tokens,
)
from replaysmith.engine.repair.repository_intelligence.models import (
    SymbolDefinition,
    SymbolType,
)
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer
from replaysmith.engine.repair.workspace import IsolatedWorkspace, PatchApplicationError

logger = logging.getLogger("replaysmith.repair.context_locked")

FORBIDDEN_TARGET_IDENTITY_KEYS: Set[str] = {
    "file_path",
    "filepath",
    "file",
    "path",
    "target_file",
    "target_symbol",
    "symbol",
    "line_number",
    "start_line",
    "end_line",
    "file_sha256",
    "original_file_sha256",
    "source_region_sha256",
    "source_hash",
    "expected_file_sha256",
    "expected_snippet_sha256",
    "expected_source_snippet",
    "anchor_source_snippet",
    "edits",
    "shell",
    "shell_command",
    "command",
    "commands",
    "create_file",
    "delete_file",
    "target_id",
    "files",
    "operations",
}


class InsufficientTargetEvidenceError(ValueError):
    """Raised when localization/evidence cannot identify a valid editable source target."""
    pass


class DependencyReference(BaseModel):
    """Immutable read-only dependency or data-model reference descriptor."""

    model_config = ConfigDict(frozen=True)

    symbol_name: str = Field(..., description="Referenced dependency symbol name.")
    file_path: str = Field(..., description="Workspace-relative file defining the dependency.")
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    relationship_kind: str = Field(..., description="'callee' or 'data_model'.")
    read_only_summary: str = Field(..., description="Focused read-only source/attribute summary.")


class ImmutableTargetDescriptor(BaseModel):
    """Server-owned immutable descriptor locking exact file, symbol, lines, and hashes."""

    model_config = ConfigDict(frozen=True)

    target_id: str = Field(..., description="Unique deterministic target identifier.")
    relative_file_path: str = Field(..., description="Workspace-relative POSIX file path.")
    source_revision: str = Field(..., description="Target source revision.")
    original_file_sha256: str = Field(..., description="Baseline SHA-256 of the entire target file.")
    target_symbol: str = Field(..., description="Qualified enclosing AST symbol (Class.method or function).")
    symbol_type: str = Field(..., description="'method' or 'function'.")
    region_granularity: RegionGranularity = Field(..., description="AST region granularity.")
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    region_start_char: int = Field(..., ge=0)
    region_end_char: int = Field(..., ge=0)
    exact_source_region: str = Field(..., description="Exact verbatim source slice for the authorized region.")
    source_region_sha256: str = Field(..., description="SHA-256 of exact_source_region.")
    expected_base_indent: str = Field(default="", description="Leading whitespace prefix required by this region.")
    symbol_start_line: int = Field(..., ge=1)
    symbol_end_line: int = Field(..., ge=1)
    enclosing_compound_header: Optional[str] = Field(default=None)
    enclosing_compound_span: Optional[Tuple[int, int]] = Field(default=None)
    omitted_sibling_spans: Tuple[Tuple[int, int], ...] = Field(default_factory=tuple)
    decorators_preserved: Tuple[str, ...] = Field(default_factory=tuple)
    signature_preserved: Optional[str] = Field(default=None)
    docstring_preserved: Optional[str] = Field(default=None)
    relevant_imports: Tuple[str, ...] = Field(default_factory=tuple)
    relevant_dependencies: Tuple[DependencyReference, ...] = Field(default_factory=tuple)
    evidence_references: Tuple[str, ...] = Field(default_factory=tuple)
    selection_rationale: str = Field(..., description="Why ReplaySmith selected and locked this target.")

    def to_region_span(self) -> RegionSpan:
        return RegionSpan(
            start_line=self.start_line,
            end_line=self.end_line,
            region_start_char=self.region_start_char,
            region_end_char=self.region_end_char,
            exact_source_region=self.exact_source_region,
            source_region_sha256=self.source_region_sha256,
            expected_base_indent=self.expected_base_indent,
            region_granularity=self.region_granularity,
            target_symbol=self.target_symbol,
            symbol_type=self.symbol_type,
            symbol_start_line=self.symbol_start_line,
            symbol_end_line=self.symbol_end_line,
            enclosing_compound_header=self.enclosing_compound_header,
            enclosing_compound_span=self.enclosing_compound_span,
            omitted_sibling_spans=self.omitted_sibling_spans,
            decorators_preserved=self.decorators_preserved,
            signature_preserved=self.signature_preserved,
            docstring_preserved=self.docstring_preserved,
            rationale=self.selection_rationale,
        )


def _coerce_str_list(val: Any) -> List[str]:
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


class ContextLockedOperation(str, Enum):
    """Permitted operations under Context-Locked Source Repair."""
    REPLACE_REGION = "replace_region"
    NO_CHANGE = "NO_CHANGE"


class ContextLockedReasoning(BaseModel):
    """Model root-cause reasoning section."""

    model_config = ConfigDict(extra="forbid")

    observed_facts: List[str] = Field(default_factory=list)
    hypotheses: List[str] = Field(default_factory=list)
    root_cause: str = Field(..., min_length=1)
    intended_behavior: str = Field(..., min_length=1)
    regression_risks: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)

    @field_validator("observed_facts", "hypotheses", "regression_risks", mode="before")
    @classmethod
    def _coerce_lists(cls, v: Any) -> List[str]:
        return _coerce_str_list(v)


class ContextLockedEdit(BaseModel):
    """Single-region replacement or explicit NO_CHANGE decision without target identity fields."""

    model_config = ConfigDict(extra="forbid")

    operation: ContextLockedOperation = Field(..., description="'replace_region' or 'NO_CHANGE'.")
    replacement_source: str = Field(default="", description="Replacement source code for the server-locked region.")
    explanation: str = Field(..., min_length=1, description="Concise justification for the edit or NO_CHANGE.")

    @model_validator(mode="after")
    def _validate_edit_contract(self) -> "ContextLockedEdit":
        if self.operation == ContextLockedOperation.REPLACE_REGION:
            if not self.replacement_source or not self.replacement_source.strip():
                raise ValueError("'replacement_source' must be non-empty when operation is 'replace_region'.")
        elif self.operation == ContextLockedOperation.NO_CHANGE:
            if self.replacement_source and self.replacement_source.strip():
                raise ValueError("'replacement_source' must be empty when operation is 'NO_CHANGE'.")
        return self


class ContextLockedRepairResponse(BaseModel):
    """Narrow Context-Locked response schema (Section 4)."""

    model_config = ConfigDict(extra="forbid")

    reasoning: ContextLockedReasoning
    edit: ContextLockedEdit
    additional_dependency_requests: List[str] = Field(
        default_factory=list,
        description="Read-only suggestions if another dependency may also need evaluation by ReplaySmith.",
    )

    @field_validator("additional_dependency_requests", mode="before")
    @classmethod
    def _coerce_dep_reqs(cls, v: Any) -> List[str]:
        return _coerce_str_list(v)


class ContextLockedParseResult(BaseModel):
    """Typed result of parsing a Context-Locked model response."""
    success: bool
    parsed: Optional[ContextLockedRepairResponse] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    raw_json_obj: Optional[Dict[str, Any]] = None


class ContextLockedResponseParser:
    """Safely parses and validates narrow Context-Locked JSON responses."""

    @classmethod
    def _find_forbidden_keys(cls, obj: Dict[str, Any]) -> List[str]:
        found: List[str] = []
        for k, v in obj.items():
            if str(k).strip().lower() in FORBIDDEN_TARGET_IDENTITY_KEYS:
                found.append(str(k))
            if k == "edit" and isinstance(v, dict):
                for ek in v.keys():
                    if str(ek).strip().lower() in FORBIDDEN_TARGET_IDENTITY_KEYS:
                        found.append(f"edit.{ek}")
        return found

    @classmethod
    def parse(
        cls,
        raw_content: Optional[str] = None,
        structured_data: Optional[Dict[str, Any]] = None,
    ) -> ContextLockedParseResult:
        data: Optional[Dict[str, Any]] = None
        if isinstance(structured_data, dict) and "raw_json" not in structured_data:
            data = structured_data
        elif raw_content:
            cleaned = StructuredResponseParser._strip_markdown_fences(raw_content)
            try:
                loaded = json.loads(cleaned)
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError as exc:
                return ContextLockedParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message=f"Model returned invalid JSON: {exc}",
                )

        if data is None:
            return ContextLockedParseResult(
                success=False,
                error_code="MALFORMED_JSON",
                error_message="No valid JSON object found in model response.",
            )

        forbidden = cls._find_forbidden_keys(data)
        if forbidden:
            return ContextLockedParseResult(
                success=False,
                error_code="TARGET_IDENTITY_OVERRIDE_FORBIDDEN",
                error_message=(
                    f"Model attempted to supply server-controlled identity or filesystem fields: {forbidden}. "
                    "Return ONLY `reasoning`, `edit` (`operation`, `replacement_source`, `explanation`), and `additional_dependency_requests`."
                ),
                raw_json_obj=data,
            )

        try:
            validated = ContextLockedRepairResponse.model_validate(data)
            return ContextLockedParseResult(
                success=True,
                parsed=validated,
                raw_json_obj=data,
            )
        except ValidationError as exc:
            err_str = str(exc)
            err_code = "SCHEMA_VALIDATION_FAILED"
            if "operation" in err_str.lower() and "input should be" in err_str.lower():
                err_code = "UNSUPPORTED_OPERATION"
            elif "replacement_source" in err_str.lower() and "no_change" in err_str.lower():
                err_code = "AMBIGUOUS_NO_CHANGE"
            elif "extra inputs are not permitted" in err_str.lower():
                err_code = "FORBIDDEN_RESPONSE_FIELDS"
            return ContextLockedParseResult(
                success=False,
                error_code=err_code,
                error_message=f"Context-locked response schema validation failed: {err_str}",
                raw_json_obj=data,
            )


class TargetSelector:
    """Dynamically derives ImmutableTargetDescriptor from ReplaySmith localization and AST evidence."""

    @staticmethod
    def _rank_candidates(context: RepairContext) -> List[Dict[str, Any]]:
        raw = list(context.suspicious_locations or []) or list(context.localization_rankings or [])
        # Stable sort: higher ochiai/suspiciousness score first, preserving upstream ranking on ties
        return sorted(
            raw,
            key=lambda item: float(item.get("ochiai", item.get("suspiciousness", 0.0)) or 0.0),
            reverse=True,
        )

    @classmethod
    def _extract_relevant_dependencies(
        cls,
        indexer: RepositoryIndexer,
        region_span: RegionSpan,
        primary_rel_path: str,
        file_content_norm: str,
    ) -> Tuple[DependencyReference, ...]:
        """Collect read-only dependency symbols invoked outside omitted sibling branches plus relevant models."""
        deps: List[DependencyReference] = []
        seen_names: Set[str] = set()

        # Find AST call names strictly within lines [symbol_start_line..region_end_line], skipping omitted sibling spans
        omitted_lines: Set[int] = set()
        for sb_s, sb_e in region_span.omitted_sibling_spans:
            omitted_lines.update(range(sb_s, sb_e + 1))

        active_called_attrs: Set[str] = set()
        referenced_identifiers: Set[str] = set()
        try:
            tree = ast.parse(file_content_norm)
            for node in ast.walk(tree):
                ln = getattr(node, "lineno", 0)
                if ln < region_span.symbol_start_line or ln > region_span.symbol_end_line:
                    continue
                if ln in omitted_lines:
                    continue
                # Restrict callee lookup cleanly to setup + locked region (and lines after omitted siblings)
                if isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Attribute):
                        active_called_attrs.add(node.func.attr)
                    elif isinstance(node.func, ast.Name):
                        active_called_attrs.add(node.func.id)
                elif isinstance(node, ast.Name) and region_span.start_line <= ln <= region_span.end_line:
                    referenced_identifiers.add(node.id.lower())
                elif isinstance(node, ast.Attribute) and region_span.start_line <= ln <= region_span.end_line:
                    if isinstance(node.value, ast.Name):
                        referenced_identifiers.add(node.value.id.lower())
        except SyntaxError:
            pass

        # 1. Callees from the non-omitted portion of the target symbol (never expose sibling-only clean solutions)
        for rel in indexer.find_callees(region_span.target_symbol):
            if rel.line_number in omitted_lines:
                continue
            if active_called_attrs and rel.target_symbol not in active_called_attrs:
                continue
            for sym in indexer.find_symbols_by_name(rel.target_symbol):
                if sym.name == region_span.target_symbol or sym.name in seen_names:
                    continue
                # Skip external tests
                if sym.symbol_type == SymbolType.TEST or "test" in sym.file_path.lower():
                    continue
                seen_names.add(sym.name)
                deps.append(
                    DependencyReference(
                        symbol_name=sym.name,
                        file_path=sym.file_path,
                        start_line=sym.start_line,
                        end_line=sym.end_line,
                        relationship_kind="callee",
                        read_only_summary="\n".join(sym.source_code.splitlines()[:28]),
                    )
                )
                if len(deps) >= 2:
                    break
            if len(deps) >= 2:
                break

        # 2. Data model / schema classes directly referenced by identifier inside the locked region (e.g. `coupon`)
        if referenced_identifiers:
            for sym in indexer.symbols:
                if sym.symbol_type != SymbolType.CLASS or sym.name in seen_names:
                    continue
                if "model" not in sym.file_path.lower() and "schema" not in sym.file_path.lower():
                    continue
                sym_lower = sym.name.lower()
                if sym_lower in referenced_identifiers or any(tok in sym_lower for tok in referenced_identifiers if len(tok) >= 4):
                    seen_names.add(sym.name)
                    deps.append(
                        DependencyReference(
                            symbol_name=sym.name,
                            file_path=sym.file_path,
                            start_line=sym.start_line,
                            end_line=sym.end_line,
                            relationship_kind="data_model",
                            read_only_summary="\n".join(sym.source_code.splitlines()[:28]),
                        )
                    )
                    if len(deps) >= 4:
                        break

        return tuple(deps)

    @classmethod
    def select_target(
        cls,
        workspace_root: Path,
        indexer: RepositoryIndexer,
        context: RepairContext,
        source_revision: str = "main",
    ) -> ImmutableTargetDescriptor:
        """Select and lock a single authorized edit target purely from dynamic evidence."""
        indexer.index()
        ws_resolved = Path(workspace_root).resolve()
        ranked_locs = cls._rank_candidates(context)

        if not ranked_locs:
            raise InsufficientTargetEvidenceError(
                "No suspicious_locations or localization_rankings supplied in RepairContext."
            )

        last_err: Optional[str] = None
        for rank_idx, loc in enumerate(ranked_locs):
            raw_file = str(loc.get("file_path") or "").strip()
            line_num = int(loc.get("line_number") or 1)
            ochiai_score = loc.get("ochiai", loc.get("suspiciousness"))
            if not raw_file:
                continue

            try:
                resolved_file = SourceAnchorValidator.resolve_workspace_file(ws_resolved, raw_file)
            except (DiffValidationError, FileNotFoundError) as exc:
                last_err = str(exc)
                continue

            rel_posix = resolved_file.relative_to(ws_resolved).as_posix()
            rejection = DiffValidator.validate_target_path(
                rel_posix,
                synthesized_test_path=context.synthesized_test_path,
                prohibit_configs_and_secrets=True,
            )
            if rejection:
                last_err = rejection
                continue

            try:
                adapter = RegionAdapterRegistry.get_adapter(rel_posix)
                raw_bytes = resolved_file.read_bytes()
                norm_text = raw_bytes.decode("utf-8").replace("\r\n", "\n")
                region_span = adapter.select_region(norm_text, rel_posix, line_num)
            except (RegionSelectionError, UnicodeDecodeError) as exc:
                last_err = str(exc)
                continue

            file_sha256 = PatchMaterializer.compute_sha256_bytes(raw_bytes)
            surrounding = adapter.extract_surrounding_context(norm_text, region_span)
            imports_tuple = tuple(
                l for l in (surrounding.get("imports_block") or "").splitlines() if l.strip()
            )
            deps_tuple = cls._extract_relevant_dependencies(
                indexer=indexer,
                region_span=region_span,
                primary_rel_path=rel_posix,
                file_content_norm=norm_text,
            )

            ev_refs: List[str] = [
                f"Fault localization rank #{rank_idx + 1}: {rel_posix}:{line_num}"
                + (f" (ochiai={ochiai_score})" if ochiai_score is not None else ""),
                f"Enclosing AST symbol: {region_span.target_symbol} ({region_span.symbol_type}, lines {region_span.symbol_start_line}-{region_span.symbol_end_line})",
                f"Failure fingerprint: {context.failure_fingerprint} ({context.failure_category})",
            ]
            if context.trigger_interactions:
                ev_refs.append(f"Necessity Map trigger interactions: {context.trigger_interactions}")
            if context.symptom_interactions:
                ev_refs.append(f"Necessity Map symptom interactions: {context.symptom_interactions}")
            if context.synthesized_test_hash:
                ev_refs.append(f"Synthesized regression test SHA-256: {context.synthesized_test_hash}")

            target_seed = f"{rel_posix}|{region_span.target_symbol}|{region_span.start_line}:{region_span.end_line}|{region_span.source_region_sha256}"
            target_id = f"tgt_{hashlib.sha256(target_seed.encode('utf-8')).hexdigest()[:12]}"
            rationale = (
                f"Selected rank #{rank_idx + 1} suspicious location '{rel_posix}:{line_num}' within "
                f"{region_span.symbol_type} '{region_span.target_symbol}'. {region_span.rationale}"
            )

            return ImmutableTargetDescriptor(
                target_id=target_id,
                relative_file_path=rel_posix,
                source_revision=source_revision,
                original_file_sha256=file_sha256,
                target_symbol=region_span.target_symbol,
                symbol_type=region_span.symbol_type,
                region_granularity=region_span.region_granularity,
                start_line=region_span.start_line,
                end_line=region_span.end_line,
                region_start_char=region_span.region_start_char,
                region_end_char=region_span.region_end_char,
                exact_source_region=region_span.exact_source_region,
                source_region_sha256=region_span.source_region_sha256,
                expected_base_indent=region_span.expected_base_indent,
                symbol_start_line=region_span.symbol_start_line,
                symbol_end_line=region_span.symbol_end_line,
                enclosing_compound_header=region_span.enclosing_compound_header,
                enclosing_compound_span=region_span.enclosing_compound_span,
                omitted_sibling_spans=region_span.omitted_sibling_spans,
                decorators_preserved=region_span.decorators_preserved,
                signature_preserved=region_span.signature_preserved,
                docstring_preserved=region_span.docstring_preserved,
                relevant_imports=imports_tuple,
                relevant_dependencies=deps_tuple,
                evidence_references=tuple(ev_refs),
                selection_rationale=rationale,
            )

        raise InsufficientTargetEvidenceError(
            f"Could not lock any authorized editable region from evidence ({last_err or 'no matching files'})."
        )


class FocusedContextPackage(BaseModel):
    """Focused prompt package and token budget record for Context-Locked Source Repair."""

    model_config = ConfigDict(frozen=True)

    target_id: str
    context_text: str
    estimated_tokens: int
    token_budget: int
    truncated: bool = False


class FocusedContextBuilder:
    """Assembles clean, unambiguous prompt context adhering to Section 3.3."""

    @classmethod
    def build(
        cls,
        descriptor: ImmutableTargetDescriptor,
        workspace_root: Path,
        indexer: RepositoryIndexer,
        context: RepairContext,
        token_budget: int = 4000,
    ) -> FocusedContextPackage:
        indexer.index()
        ws_resolved = Path(workspace_root).resolve()
        full_file = (ws_resolved / descriptor.relative_file_path).resolve()
        norm_text = full_file.read_bytes().decode("utf-8").replace("\r\n", "\n")

        adapter = RegionAdapterRegistry.get_adapter(descriptor.relative_file_path)
        surrounding = adapter.extract_surrounding_context(norm_text, descriptor.to_region_span())

        # Class outline (if method)
        class_outline = ""
        if "." in descriptor.target_symbol:
            cls_name = descriptor.target_symbol.split(".", 1)[0]
            cls_syms = [
                s for s in indexer.find_symbols_by_name(cls_name)
                if s.symbol_type == SymbolType.CLASS and s.file_path in descriptor.relative_file_path
            ]
            for cs in cls_syms[:1]:
                class_methods = [
                    s for s in indexer._symbols_by_file.get(cs.file_path, [])
                    if s.parent_symbol == cs.name and s.symbol_type == SymbolType.METHOD
                ]
                class_outline = _build_class_skeleton(cs, class_methods)

        indent_width = len(descriptor.expected_base_indent)
        indent_char_desc = "tabs" if "\t" in descriptor.expected_base_indent else "spaces"

        sections: List[str] = []

        # 1. Selected target identity
        sections.append(
            "=== 1. LOCKED EDIT TARGET (IMMUTABLE SERVER SELECTION) ===\n"
            f"- target_id: {descriptor.target_id}\n"
            f"- file_path: {descriptor.relative_file_path}\n"
            f"- target_symbol: {descriptor.target_symbol} ({descriptor.symbol_type})\n"
            f"- region_granularity: {descriptor.region_granularity.value}\n"
            f"- region_lines: {descriptor.start_line}-{descriptor.end_line}\n"
            f"- required_base_indentation: {indent_width} {indent_char_desc}\n"
            f"- selection_rationale: {descriptor.selection_rationale}"
        )

        # 2. Exact original source region
        sections.append(
            f"=== 2. EXACT ORIGINAL SOURCE REGION (lines {descriptor.start_line}-{descriptor.end_line} — ONLY THIS BLOCK WILL BE REPLACED) ===\n"
            f"```python\n{descriptor.exact_source_region}\n```"
        )

        # 3. Necessary imports
        if descriptor.relevant_imports:
            sections.append(
                "=== 3. TARGET FILE IMPORTS (READ-ONLY — ALREADY IMPORTED) ===\n"
                f"```python\n" + "\n".join(descriptor.relevant_imports) + "\n```"
            )

        # 4. Relevant class & function surrounding context
        fn_ctx_parts: List[str] = []
        if class_outline:
            fn_ctx_parts.append(f"# Enclosing class outline:\n{class_outline}")
        if descriptor.signature_preserved:
            fn_ctx_parts.append(f"# Target signature (preserved): {descriptor.signature_preserved}")
        if descriptor.docstring_preserved:
            fn_ctx_parts.append(f'# Docstring (preserved): """{descriptor.docstring_preserved}"""')
        if surrounding.get("setup_context"):
            fn_ctx_parts.append(
                "# Setup leading up to locked target region:\n"
                + surrounding["setup_context"]
                + f"\n# >>> [LOCKED TARGET REGION: lines {descriptor.start_line}-{descriptor.end_line}] <<<"
            )
        if surrounding.get("downstream_context"):
            fn_ctx_parts.append(
                "# Downstream code consuming results after locked region (must remain compatible):\n"
                + surrounding["downstream_context"]
            )
        sections.append(
            "=== 4. SURROUNDING CLASS & FUNCTION CONTEXT (READ-ONLY) ===\n"
            "```python\n" + "\n".join(fn_ctx_parts) + "\n```"
        )

        # 5. Separated Read-Only Dependency Reference
        if descriptor.relevant_dependencies:
            dep_blocks = []
            for dep in descriptor.relevant_dependencies:
                dep_blocks.append(
                    f"# [READ-ONLY {dep.relationship_kind.upper()}: {dep.symbol_name} in {dep.file_path}:{dep.start_line}-{dep.end_line}]\n"
                    f"```python\n{dep.read_only_summary}\n```"
                )
            sections.append(
                "=== 5. READ-ONLY REFERENCE MATERIAL (NOT AN AUTHORIZED EDIT TARGET — DO NOT EMIT THESE FILE PATHS) ===\n"
                + "\n\n".join(dep_blocks)
            )

        # 6, 7, 8: Observed failure, failed invariant, test assertions
        assertions = list(getattr(context, "test_assertions", []) or [])
        sections.append(
            "=== 6-8. OBSERVED FAILURE, INVARIANTS & REGRESSION ASSERTIONS ===\n"
            f"- Failure Fingerprint: {context.failure_fingerprint}\n"
            f"- Failure Category: {context.failure_category}\n"
            f"- Trigger Interactions (Necessity Map): {context.trigger_interactions}\n"
            f"- Symptom Interactions (Necessity Map): {context.symptom_interactions}\n"
            f"- Localization Discrimination Grade: {context.discrimination_grade}\n"
            f"- Evidence References: {list(descriptor.evidence_references)}\n"
            f"- Required Regression Assertions & Invariants: {assertions}"
        )

        # 9. What must remain unchanged
        sections.append(
            "=== 9. STRICT IMMUTABILITY CONSTRAINTS ===\n"
            f"- You are ONLY authorizing replacement code for lines {descriptor.start_line}-{descriptor.end_line} inside `{descriptor.target_symbol}`.\n"
            "- Imports, function signature, annotations, decorators, docstring, setup code, downstream code, sibling files, and all tests MUST remain untouched.\n"
            "- Preserve exact leading base indentation of the locked region "
            f"({indent_width} {indent_char_desc} per line at the block's outer level).\n"
            "- If you believe NO code change should be made to this region, return `operation: \"NO_CHANGE\"` with `replacement_source: \"\"` and an explanation.\n"
            "- NEVER return file paths, target symbols, line numbers, file hashes, shell commands, or unified diff headers (`---`/`+++`/`@@`)."
        )

        full_text = "\n\n".join(sections)
        est_tokens = _estimate_tokens(full_text)
        truncated = False
        if est_tokens > token_budget and descriptor.relevant_dependencies:
            # Drop optional read-only dependencies section cleanly if exceeding token ceiling
            trimmed = [s for idx, s in enumerate(sections) if not s.startswith("=== 5. READ-ONLY")]
            full_text = "\n\n".join(trimmed)
            est_tokens = _estimate_tokens(full_text)
            truncated = True

        return FocusedContextPackage(
            target_id=descriptor.target_id,
            context_text=full_text,
            estimated_tokens=est_tokens,
            token_budget=token_budget,
            truncated=truncated,
        )


class ContextLockedMaterializationResult(BaseModel):
    """Deterministic validation and unified-diff materialization outcome for a Context-Locked replacement."""
    success: bool
    is_no_change: bool = False
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    target_id: str
    replacement_sha256: Optional[str] = None
    unified_diff: str = ""
    diff_sha256: Optional[str] = None
    files_changed: List[str] = Field(default_factory=list)
    lines_added: int = 0
    lines_removed: int = 0
    round_trip_verified: bool = False
    syntax_verified: bool = False
    out_of_region_verified: bool = False


class ContextLockedMaterializer:
    """Applies strict Section 5 validation on replacement_source against ImmutableTargetDescriptor."""

    @classmethod
    def validate_and_materialize(
        cls,
        descriptor: ImmutableTargetDescriptor,
        response: ContextLockedRepairResponse,
        workspace_root: Path,
        expected_source_revision: Optional[str] = None,
        synthesized_test_path: Optional[str] = None,
        apply_to_workspace: bool = False,
    ) -> ContextLockedMaterializationResult:
        # 1. Handle explicit NO_CHANGE without forcing a patch
        if response.edit.operation == ContextLockedOperation.NO_CHANGE:
            return ContextLockedMaterializationResult(
                success=False,
                is_no_change=True,
                error_code="NO_CHANGE",
                error_message=response.edit.explanation,
                target_id=descriptor.target_id,
            )

        # 2. Verify source revision matches
        if expected_source_revision and descriptor.source_revision != expected_source_revision:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="SOURCE_REVISION_MISMATCH",
                error_message=(
                    f"Target descriptor revision '{descriptor.source_revision}' differs from "
                    f"active revision '{expected_source_revision}'."
                ),
                target_id=descriptor.target_id,
            )

        ws_resolved = Path(workspace_root).resolve()

        # 3. Resolve & re-verify target file path containment and security policy
        try:
            target_file = SourceAnchorValidator.resolve_workspace_file(ws_resolved, descriptor.relative_file_path)
            rel_posix = target_file.relative_to(ws_resolved).as_posix()
            rejection = DiffValidator.validate_target_path(
                rel_posix,
                synthesized_test_path=synthesized_test_path,
                allowed_extensions=[".py"],
                prohibit_configs_and_secrets=True,
            )
            if rejection:
                return ContextLockedMaterializationResult(
                    success=False,
                    error_code="PROHIBITED_FILE",
                    error_message=rejection,
                    target_id=descriptor.target_id,
                )
        except (DiffValidationError, FileNotFoundError) as exc:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="TARGET_FILE_ERROR",
                error_message=str(exc),
                target_id=descriptor.target_id,
            )

        # 4. Verify original file hash & target-region hash (stale-source protection)
        orig_raw = target_file.read_bytes()
        actual_file_sha = PatchMaterializer.compute_sha256_bytes(orig_raw)
        if actual_file_sha != descriptor.original_file_sha256:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="STALE_FILE_HASH",
                error_message=(
                    f"Workspace file '{rel_posix}' SHA-256 ({actual_file_sha[:12]}) differs from "
                    f"locked descriptor SHA-256 ({descriptor.original_file_sha256[:12]})."
                ),
                target_id=descriptor.target_id,
            )

        newline_style = "\r\n" if b"\r\n" in orig_raw else "\n"
        orig_norm = orig_raw.decode("utf-8").replace("\r\n", "\n")

        actual_slice = orig_norm[descriptor.region_start_char : descriptor.region_end_char]
        actual_region_sha = PatchMaterializer.compute_sha256_text(actual_slice)
        if actual_slice != descriptor.exact_source_region or actual_region_sha != descriptor.source_region_sha256:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="STALE_REGION_HASH",
                error_message=(
                    f"Locked region SHA-256 ({actual_region_sha[:12]}) does not match "
                    f"descriptor ({descriptor.source_region_sha256[:12]})."
                ),
                target_id=descriptor.target_id,
            )

        # 5. Prepare replacement_source without guessing or re-indenting malformed code
        rep_norm = response.edit.replacement_source.replace("\r\n", "\n")
        if not descriptor.exact_source_region.endswith("\n") and rep_norm.endswith("\n"):
            # Strip only the single trailing newline delimiter separating lines[end_line] from '\n'
            rep_norm = rep_norm[:-1]

        rep_sha = PatchMaterializer.compute_sha256_text(rep_norm)
        if rep_norm == descriptor.exact_source_region:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="NO_EFFECTIVE_CHANGE",
                error_message="replacement_source is identical to the existing target region.",
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
            )

        new_norm = (
            orig_norm[: descriptor.region_start_char]
            + rep_norm
            + orig_norm[descriptor.region_end_char :]
        )

        # 6. Validate syntax, indentation, scope, signature/decorators/docstring, and sibling AST invariance
        try:
            adapter = RegionAdapterRegistry.get_adapter(rel_posix)
        except RegionSelectionError as exc:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="UNSUPPORTED_LANGUAGE",
                error_message=str(exc),
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
            )

        ok, err_code, err_msg = adapter.validate_replacement(
            orig_norm=orig_norm,
            new_norm=new_norm,
            region_span=descriptor.to_region_span(),
            replacement_norm=rep_norm,
        )
        if not ok:
            return ContextLockedMaterializationResult(
                success=False,
                error_code=err_code,
                error_message=err_msg,
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
            )

        # 7. Construct unified diff deterministically & validate diff rules
        unified_diff = PatchMaterializer._format_unified_diff(orig_norm, new_norm, rel_posix)
        if not unified_diff.strip():
            return ContextLockedMaterializationResult(
                success=False,
                error_code="NO_EFFECTIVE_CHANGE",
                error_message="Unified diff generation yielded empty patch.",
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
            )

        try:
            diff_val = DiffValidator.validate_diff(
                unified_diff,
                synthesized_test_path=synthesized_test_path,
                allowed_extensions=[".py"],
            )
            if not diff_val.is_valid:
                return ContextLockedMaterializationResult(
                    success=False,
                    error_code="DIFF_VALIDATION_FAILED",
                    error_message=diff_val.rejection_reason,
                    target_id=descriptor.target_id,
                    replacement_sha256=rep_sha,
                    unified_diff=unified_diff,
                )
        except DiffValidationError as exc:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="DIFF_VALIDATION_FAILED",
                error_message=str(exc),
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
                unified_diff=unified_diff,
            )

        # 8. Deterministic round-trip verification & out-of-region diff line-range check
        new_text_nl = new_norm.replace("\n", newline_style) if newline_style == "\r\n" else new_norm
        expected_bytes = new_text_nl.encode("utf-8")

        try:
            chunks_map = IsolatedWorkspace.parse_unified_diff(unified_diff)
            if set(chunks_map.keys()) != {rel_posix}:
                return ContextLockedMaterializationResult(
                    success=False,
                    error_code="OUT_OF_REGION_MODIFICATION",
                    error_message=f"Diff touches unexpected files {list(chunks_map.keys())}, expected only [{rel_posix}].",
                    target_id=descriptor.target_id,
                    replacement_sha256=rep_sha,
                    unified_diff=unified_diff,
                )

            # Assert every changed/added line index lies strictly within authorized target lines
            for chunk in chunks_map[rel_posix]:
                curr_old_ln = int(chunk["old_start"])
                for diff_line in chunk["lines"]:
                    if diff_line.startswith(" "):
                        curr_old_ln += 1
                    elif diff_line.startswith("-"):
                        if not (descriptor.start_line <= curr_old_ln <= descriptor.end_line):
                            return ContextLockedMaterializationResult(
                                success=False,
                                error_code="OUT_OF_REGION_MODIFICATION",
                                error_message=(
                                    f"Diff modified original line {curr_old_ln}, outside authorized target region "
                                    f"{descriptor.start_line}-{descriptor.end_line}."
                                ),
                                target_id=descriptor.target_id,
                                replacement_sha256=rep_sha,
                                unified_diff=unified_diff,
                            )
                        curr_old_ln += 1
                    elif diff_line.startswith("+"):
                        if not (descriptor.start_line <= curr_old_ln <= descriptor.end_line + 1):
                            return ContextLockedMaterializationResult(
                                success=False,
                                error_code="OUT_OF_REGION_MODIFICATION",
                                error_message=(
                                    f"Diff inserted line at position {curr_old_ln}, outside authorized target region "
                                    f"{descriptor.start_line}-{descriptor.end_line}."
                                ),
                                target_id=descriptor.target_id,
                                replacement_sha256=rep_sha,
                                unified_diff=unified_diff,
                            )

            reconstructed_text = IsolatedWorkspace.apply_chunks_to_text(
                original_text=orig_raw.decode("utf-8"),
                chunks=chunks_map[rel_posix],
                file_label=rel_posix,
                newline_style=newline_style,
            )
            reconstructed = reconstructed_text.encode("utf-8")
            if reconstructed != expected_bytes:
                return ContextLockedMaterializationResult(
                    success=False,
                    error_code="ROUND_TRIP_FAILED",
                    error_message="Round-trip diff reapplication byte mismatch.",
                    target_id=descriptor.target_id,
                    replacement_sha256=rep_sha,
                    unified_diff=unified_diff,
                )

            # Verify prefix and suffix lines outside [start_line, end_line] are completely identical
            orig_lines_chk = orig_norm.splitlines()
            recon_lines_chk = reconstructed_text.replace("\r\n", "\n").splitlines()
            prefix_count = descriptor.start_line - 1
            suffix_count = len(orig_lines_chk) - descriptor.end_line
            if recon_lines_chk[:prefix_count] != orig_lines_chk[:prefix_count] or (
                suffix_count > 0 and recon_lines_chk[-suffix_count:] != orig_lines_chk[-suffix_count:]
            ):
                return ContextLockedMaterializationResult(
                    success=False,
                    error_code="OUT_OF_REGION_MODIFICATION",
                    error_message="Surrounding lines outside authorized target region changed after round-trip.",
                    target_id=descriptor.target_id,
                    replacement_sha256=rep_sha,
                    unified_diff=unified_diff,
                )
        except PatchApplicationError as exc:
            return ContextLockedMaterializationResult(
                success=False,
                error_code="ROUND_TRIP_FAILED",
                error_message=f"Round-trip diff application error: {exc}",
                target_id=descriptor.target_id,
                replacement_sha256=rep_sha,
                unified_diff=unified_diff,
            )

        if apply_to_workspace:
            orig_mode = target_file.stat().st_mode
            tmp_f = target_file.with_suffix(".ctx_tmp")
            with open(tmp_f, "w", encoding="utf-8", newline="") as f:
                f.write(expected_bytes.decode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp_f, orig_mode)
            tmp_f.replace(target_file)

        diff_sha = PatchMaterializer.compute_sha256_text(unified_diff)
        return ContextLockedMaterializationResult(
            success=True,
            target_id=descriptor.target_id,
            replacement_sha256=rep_sha,
            unified_diff=unified_diff,
            diff_sha256=diff_sha,
            files_changed=[rel_posix],
            lines_added=diff_val.lines_added,
            lines_removed=diff_val.lines_removed,
            round_trip_verified=True,
            syntax_verified=True,
            out_of_region_verified=True,
        )
