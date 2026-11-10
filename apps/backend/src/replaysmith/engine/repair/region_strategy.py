"""Generic language-adapter abstraction and Python AST region strategy for Context-Locked Source Repair."""

from abc import ABC, abstractmethod
import ast
from enum import Enum
import hashlib
import logging
import py_compile
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("replaysmith.repair.region_strategy")


class RegionGranularity(str, Enum):
    """Granularity of an authorized source edit region."""
    STATEMENT_BLOCK = "statement_block"
    METHOD_BODY = "method_body"
    FUNCTION_BODY = "function_body"


class RegionSelectionError(ValueError):
    """Raised when a valid AST-bounded target region cannot be extracted."""
    pass


class RegionSpan(BaseModel):
    """Immutable AST and byte-offset specification of an authorized edit region."""

    model_config = ConfigDict(frozen=True)

    start_line: int = Field(..., ge=1, description="1-indexed inclusive start line.")
    end_line: int = Field(..., ge=1, description="1-indexed inclusive end line.")
    region_start_char: int = Field(..., ge=0, description="LF-normalized start character offset.")
    region_end_char: int = Field(..., ge=0, description="LF-normalized end character offset.")
    exact_source_region: str = Field(..., description="Verbatim unnumbered source text of the region.")
    source_region_sha256: str = Field(..., description="SHA-256 hex digest of exact_source_region.")
    expected_base_indent: str = Field(default="", description="Leading whitespace indent expected on top-level lines.")
    region_granularity: RegionGranularity = Field(..., description="Selected AST granularity.")
    target_symbol: str = Field(..., description="Qualified enclosing symbol (e.g. ClassName.method or func).")
    symbol_type: str = Field(..., description="Symbol kind ('method' or 'function').")
    symbol_start_line: int = Field(..., ge=1, description="1-indexed start line of enclosing symbol.")
    symbol_end_line: int = Field(..., ge=1, description="1-indexed end line of enclosing symbol.")
    enclosing_compound_header: Optional[str] = Field(
        default=None,
        description="Immediate enclosing control-flow header if a statement_block branch was chosen.",
    )
    enclosing_compound_span: Optional[Tuple[int, int]] = Field(
        default=None,
        description="Inclusive lines of enclosing compound statement.",
    )
    omitted_sibling_spans: Tuple[Tuple[int, int], ...] = Field(
        default_factory=tuple,
        description="Sibling branch line ranges (e.g. else/except) outside the target branch.",
    )
    decorators_preserved: Tuple[str, ...] = Field(
        default_factory=tuple,
        description="Decorator strings preserved outside the editable region.",
    )
    signature_preserved: Optional[str] = Field(
        default=None,
        description="Canonical def signature preserved outside the editable region.",
    )
    docstring_preserved: Optional[str] = Field(
        default=None,
        description="Preserved docstring text if present.",
    )
    rationale: str = Field(..., description="Deterministic explanation for why this region was selected.")


def compute_line_starts(norm_text: str) -> List[int]:
    """Build 0-based character start index list for each 1-indexed line in LF-normalized text."""
    starts = [0]
    for idx, ch in enumerate(norm_text):
        if ch == "\n":
            starts.append(idx + 1)
    return starts


def line_span_to_char_span(norm_text: str, start_line: int, end_line: int) -> Tuple[int, int]:
    """Convert inclusive 1-indexed (start_line, end_line) to [char_start, char_end) excluding trailing newline."""
    lines = norm_text.splitlines()
    if start_line < 1 or end_line < start_line or end_line > len(lines):
        raise RegionSelectionError(
            f"Invalid line span {start_line}-{end_line} for source with {len(lines)} lines."
        )
    starts = compute_line_starts(norm_text)
    char_start = starts[start_line - 1]
    if end_line < len(starts):
        char_end = starts[end_line] - 1
        # Clamp if source had trailing newline creating extra entry after last content line
        if char_end < char_start:
            char_end = len(norm_text)
    else:
        char_end = len(norm_text)
        if norm_text.endswith("\n"):
            char_end -= 1
    return char_start, max(char_start, char_end)


def _node_end_line(node: ast.AST) -> int:
    return int(getattr(node, "end_lineno", getattr(node, "lineno", 1)))


def _leading_ws(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


class LanguageRegionAdapter(ABC):
    """Extensible language-specific strategy for target region selection and validation."""

    @abstractmethod
    def supports_file(self, rel_path: str) -> bool:
        """Return True if this adapter handles files with rel_path's language extension."""

    @abstractmethod
    def select_region(
        self,
        file_content_norm: str,
        rel_posix: str,
        target_line: int,
    ) -> RegionSpan:
        """Select the smallest meaningful AST-bounded edit region containing target_line."""

    @abstractmethod
    def validate_replacement(
        self,
        orig_norm: str,
        new_norm: str,
        region_span: RegionSpan,
        replacement_norm: str,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """Verify syntax, indentation, scope, signature/decorator preservation, and zero out-of-region mutations."""

    @abstractmethod
    def extract_surrounding_context(
        self,
        file_content_norm: str,
        region_span: RegionSpan,
    ) -> Dict[str, str]:
        """Extract clean read-only imports, setup lines, and downstream consumer lines around region_span."""


class PythonRegionAdapter(LanguageRegionAdapter):
    """Python AST adapter supporting function bodies, method bodies, and nested statement blocks."""

    SMALL_FUNCTION_LINE_THRESHOLD = 20
    MAX_STATEMENT_BLOCK_LINES = 45

    def supports_file(self, rel_path: str) -> bool:
        return rel_path.lower().endswith(".py")

    def _find_enclosing_function(
        self,
        tree: ast.AST,
        target_line: int,
    ) -> Tuple[Optional[ast.ClassDef], ast.FunctionDef | ast.AsyncFunctionDef]:
        """Locate the innermost enclosing FunctionDef/AsyncFunctionDef and its optional ClassDef."""
        matches: List[Tuple[Optional[ast.ClassDef], ast.FunctionDef | ast.AsyncFunctionDef]] = []

        class _Visitor(ast.NodeVisitor):
            def __init__(self) -> None:
                self.class_stack: List[ast.ClassDef] = []

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                self.class_stack.append(node)
                self.generic_visit(node)
                self.class_stack.pop()

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self._check_fn(node)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self._check_fn(node)

            def _check_fn(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
                if node.lineno <= target_line <= _node_end_line(node):
                    cls_parent = self.class_stack[-1] if self.class_stack else None
                    matches.append((cls_parent, node))
                self.generic_visit(node)

        _Visitor().visit(tree)
        if not matches:
            raise RegionSelectionError(
                f"Line {target_line} does not fall inside any Python function or method."
            )
        cls_node, fn_node = min(matches, key=lambda pair: _node_end_line(pair[1]) - pair[1].lineno)
        return cls_node, fn_node

    @staticmethod
    def _collect_suite_candidates(
        exec_stmts: Sequence[ast.stmt],
        target_line: int,
    ) -> List[Tuple[ast.stmt, List[ast.stmt], List[Tuple[int, int]]]]:
        """Collect (compound_node, suite_stmts, sibling_branch_spans) enclosing target_line."""
        candidates: List[Tuple[ast.stmt, List[ast.stmt], List[Tuple[int, int]]]] = []

        def _suite_bounds(stmts: Sequence[ast.stmt]) -> Tuple[int, int]:
            return stmts[0].lineno, _node_end_line(stmts[-1])

        def _walk_stmts(stmts: Sequence[ast.stmt]) -> None:
            for st in stmts:
                if not (st.lineno <= target_line <= _node_end_line(st)):
                    continue
                branches: List[Tuple[str, List[ast.stmt]]] = []
                if isinstance(st, ast.If):
                    if st.body:
                        branches.append(("if_body", st.body))
                    if st.orelse:
                        branches.append(("orelse", st.orelse))
                elif isinstance(st, ast.Try):
                    if st.body:
                        branches.append(("try_body", st.body))
                    for idx, handler in enumerate(st.handlers):
                        if handler.body:
                            branches.append((f"except_{idx}", handler.body))
                    if st.orelse:
                        branches.append(("try_else", st.orelse))
                    if st.finalbody:
                        branches.append(("finally", st.finalbody))
                elif isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
                    if st.body:
                        branches.append(("loop_body", st.body))
                    if st.orelse:
                        branches.append(("loop_else", st.orelse))
                elif isinstance(st, (ast.With, ast.AsyncWith)):
                    if st.body:
                        branches.append(("with_body", st.body))

                for b_name, b_stmts in branches:
                    b_start, b_end = _suite_bounds(b_stmts)
                    if b_start <= target_line <= b_end:
                        siblings: List[Tuple[int, int]] = []
                        for other_name, other_stmts in branches:
                            if other_name != b_name and other_stmts:
                                siblings.append(_suite_bounds(other_stmts))
                        # For elif chains represented as orelse=[If(...)], include whole sibling span from header
                        if b_name == "if_body" and isinstance(st, ast.If) and st.orelse:
                            # Include the `else:` keyword line right after if_body through end of orelse
                            siblings = [(b_end + 1, _node_end_line(st))]
                        candidates.append((st, list(b_stmts), siblings))
                        _walk_stmts(b_stmts)

        _walk_stmts(exec_stmts)
        return candidates

    def select_region(
        self,
        file_content_norm: str,
        rel_posix: str,
        target_line: int,
    ) -> RegionSpan:
        try:
            tree = ast.parse(file_content_norm, filename=rel_posix)
        except SyntaxError as exc:
            raise RegionSelectionError(f"Cannot parse '{rel_posix}': {exc}") from exc

        cls_node, fn_node = self._find_enclosing_function(tree, target_line)
        lines = file_content_norm.splitlines()

        target_symbol = f"{cls_node.name}.{fn_node.name}" if cls_node else fn_node.name
        symbol_type = "method" if cls_node else "function"
        decorators = tuple(ast.unparse(d) for d in fn_node.decorator_list)
        args_str = ast.unparse(fn_node.args)
        ret_str = f" -> {ast.unparse(fn_node.returns)}" if fn_node.returns is not None else ""
        async_prefix = "async " if isinstance(fn_node, ast.AsyncFunctionDef) else ""
        sig_str = f"{async_prefix}def {fn_node.name}({args_str}){ret_str}"

        doc_text = ast.get_docstring(fn_node)
        has_docstring_stmt = (
            doc_text is not None
            and len(fn_node.body) > 0
            and isinstance(fn_node.body[0], ast.Expr)
            and isinstance(fn_node.body[0].value, ast.Constant)
            and isinstance(fn_node.body[0].value.value, str)
        )
        exec_stmts = fn_node.body[1:] if (has_docstring_stmt and len(fn_node.body) > 1) else fn_node.body
        if not exec_stmts:
            raise RegionSelectionError(f"Symbol '{target_symbol}' has no executable statements.")

        full_body_start = exec_stmts[0].lineno
        full_body_end = _node_end_line(exec_stmts[-1])
        full_body_lines = full_body_end - full_body_start + 1

        chosen_start = full_body_start
        chosen_end = full_body_end
        granularity = RegionGranularity.METHOD_BODY if cls_node else RegionGranularity.FUNCTION_BODY
        compound_header: Optional[str] = None
        compound_span: Optional[Tuple[int, int]] = None
        omitted_siblings: List[Tuple[int, int]] = []
        rationale = (
            f"Selected complete {symbol_type} executable body ({full_body_start}-{full_body_end}) "
            f"while preserving signature, annotations, decorators, and docstring."
        )

        # Look for a well-grounded smaller statement block if function/method exceeds threshold
        if full_body_lines > self.SMALL_FUNCTION_LINE_THRESHOLD:
            suite_cands = self._collect_suite_candidates(exec_stmts, target_line)
            viable = []
            for comp_node, suite_stmts, siblings in suite_cands:
                s_start = suite_stmts[0].lineno
                s_end = _node_end_line(suite_stmts[-1])
                s_len = s_end - s_start + 1
                if s_len < full_body_lines and s_len <= self.MAX_STATEMENT_BLOCK_LINES:
                    # Prefer substantive suite (>= 2 statements or >= 3 lines)
                    if len(suite_stmts) >= 2 or s_len >= 3:
                        viable.append((comp_node, suite_stmts, s_start, s_end, s_len, siblings))

            if viable:
                # Choose innermost (smallest span) substantive AST suite containing target_line
                comp_node, suite_stmts, s_start, s_end, s_len, siblings = min(
                    viable, key=lambda item: item[4]
                )
                chosen_start = s_start
                chosen_end = s_end
                granularity = RegionGranularity.STATEMENT_BLOCK
                compound_span = (comp_node.lineno, _node_end_line(comp_node))
                if 1 <= comp_node.lineno <= len(lines):
                    compound_header = lines[comp_node.lineno - 1].rstrip()
                # Gather sibling spans from all ancestors whose branch we are inside so prompt hides irrelevant alternatives
                seen_sibs: Set[Tuple[int, int]] = set()
                for _, _, _, _, _, sib_list in viable:
                    for sb in sib_list:
                        if sb not in seen_sibs and not (sb[0] <= chosen_start <= chosen_end <= sb[1]):
                            seen_sibs.add(sb)
                            omitted_siblings.append(sb)
                rationale = (
                    f"Selected innermost AST compound statement block ({s_start}-{s_end}, {s_len} lines) "
                    f"enclosing line {target_line} inside {target_symbol} ({full_body_lines} executable lines), "
                    f"minimizing blast radius cleanly."
                )

        char_start, char_end = line_span_to_char_span(file_content_norm, chosen_start, chosen_end)
        exact_region = file_content_norm[char_start:char_end]
        region_sha = hashlib.sha256(exact_region.encode("utf-8")).hexdigest()
        first_line = exact_region.splitlines()[0] if exact_region.splitlines() else ""
        base_indent = _leading_ws(first_line)

        return RegionSpan(
            start_line=chosen_start,
            end_line=chosen_end,
            region_start_char=char_start,
            region_end_char=char_end,
            exact_source_region=exact_region,
            source_region_sha256=region_sha,
            expected_base_indent=base_indent,
            region_granularity=granularity,
            target_symbol=target_symbol,
            symbol_type=symbol_type,
            symbol_start_line=fn_node.lineno,
            symbol_end_line=_node_end_line(fn_node),
            enclosing_compound_header=compound_header,
            enclosing_compound_span=compound_span,
            omitted_sibling_spans=tuple(omitted_siblings),
            decorators_preserved=decorators,
            signature_preserved=sig_str,
            docstring_preserved=doc_text if has_docstring_stmt else None,
            rationale=rationale,
        )

    @staticmethod
    def _collect_symbol_signatures(tree: ast.AST) -> Tuple[
        Dict[Tuple[Optional[str], str, int], ast.AST],
        Dict[Tuple[Optional[str], str, int], ast.AST],
    ]:
        """Collect function/async-function AST nodes keyed both by occurrence ordinal and by definition line."""
        by_ordinal: Dict[Tuple[Optional[str], str, int], ast.AST] = {}
        by_lineno: Dict[Tuple[Optional[str], str, int], ast.AST] = {}
        seen_counts: Dict[Tuple[Optional[str], str], int] = {}

        class _V(ast.NodeVisitor):
            def __init__(self) -> None:
                self.cls_stack: List[str] = []

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                self.cls_stack.append(node.name)
                self.generic_visit(node)
                self.cls_stack.pop()

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self._rec(node)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self._rec(node)

            def _rec(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
                cls_n = self.cls_stack[-1] if self.cls_stack else None
                base_k = (cls_n, node.name)
                idx = seen_counts.get(base_k, 0)
                seen_counts[base_k] = idx + 1
                by_ordinal[(cls_n, node.name, idx)] = node
                by_lineno[(cls_n, node.name, node.lineno)] = node
                self.generic_visit(node)

        _V().visit(tree)
        return by_ordinal, by_lineno

    @staticmethod
    def _top_level_symbol_counts(tree: ast.Module) -> Tuple[List[str], List[Tuple[str, Optional[str]]]]:
        """Collect top-level import dumps and (scope_name, def_name) entries to detect duplicates/class edits."""
        imports: List[str] = []
        defs: List[Tuple[str, Optional[str]]] = []
        for stmt in tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                imports.append(ast.dump(stmt))
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs.append((stmt.name, None))
            elif isinstance(stmt, ast.ClassDef):
                defs.append((stmt.name, "<class>"))
                for sub in stmt.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        defs.append((sub.name, stmt.name))
        return imports, defs

    def validate_replacement(
        self,
        orig_norm: str,
        new_norm: str,
        region_span: RegionSpan,
        replacement_norm: str,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        # 1. Basic syntax / diff-marker / empty checks on replacement_norm
        if not replacement_norm or not replacement_norm.strip():
            return False, "EMPTY_REPLACEMENT", "replacement_source must contain executable Python statements."

        for line in replacement_norm.splitlines():
            if line.startswith(("@@", "--- ", "+++ ")):
                return (
                    False,
                    "DIFF_SYNTAX_IN_REPLACEMENT",
                    "replacement_source must be pure Python code, not unified diff headers (`---`/`+++`/`@@`).",
                )

        # 2. Strict indentation & scope containment check (no silent auto-fixing)
        expected_indent = region_span.expected_base_indent
        uses_tabs = "\t" in expected_indent
        non_empty_lines = [l for l in replacement_norm.splitlines() if l.strip()]
        if not non_empty_lines:
            return False, "EMPTY_REPLACEMENT", "replacement_source contains only blank lines."

        for idx, line in enumerate(non_empty_lines):
            ws = _leading_ws(line)
            if not uses_tabs and "\t" in ws:
                return (
                    False,
                    "INVALID_INDENTATION",
                    f"Tab indentation detected on replacement line {idx + 1}; target region uses spaces ({len(expected_indent)} spaces).",
                )
            if uses_tabs and " " in ws:
                return (
                    False,
                    "INVALID_INDENTATION",
                    f"Space indentation mixed on replacement line {idx + 1}; target region uses tabs.",
                )
            if len(ws) < len(expected_indent) or not line.startswith(expected_indent):
                return (
                    False,
                    "OUT_OF_REGION_SCOPE_ESCAPE",
                    f"Line {idx + 1} has indentation width {len(ws)} (< required {len(expected_indent)}) or mismatches "
                    f"expected prefix, escaping locked target region scope.",
                )

        # First executable/comment line must start exactly at base indent (cannot be over-indented)
        first_ws = _leading_ws(non_empty_lines[0])
        if first_ws != expected_indent:
            return (
                False,
                "INVALID_INDENTATION",
                f"First non-blank replacement line starts with {len(first_ws)} whitespace chars, "
                f"expected exactly {len(expected_indent)}.",
            )

        # 3. Parse standalone dedented replacement block to prevent structural spillover
        dedented_lines = [
            line[len(expected_indent):] if len(line) >= len(expected_indent) and line.strip() else ""
            for line in replacement_norm.splitlines()
        ]
        dedented_block = "\n".join(dedented_lines)
        try:
            rep_tree = ast.parse(dedented_block, filename="<replacement_region>")
        except SyntaxError as exc:
            return (
                False,
                "SYNTAX_ERROR",
                f"Replacement block alone is not syntactically complete Python (line {exc.lineno}: {exc.msg}).",
            )

        if not rep_tree.body:
            return False, "EMPTY_REPLACEMENT", "Replacement parsed to zero Python AST statements."

        for stmt in rep_tree.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                return (
                    False,
                    "OUT_OF_REGION_IMPORT_CHANGE",
                    "Import statements are not permitted inside an edit region unless separately authorized.",
                )
            if isinstance(stmt, ast.ClassDef):
                return (
                    False,
                    "CLASS_LEVEL_MUTATION",
                    "Class definitions are prohibited inside an authorized replacement region.",
                )

        # 4. Parse original and full reconstructed Python modules + py_compile
        try:
            orig_tree = ast.parse(orig_norm, filename="<original>")
        except SyntaxError as exc:
            return False, "ORIGINAL_SYNTAX_ERROR", f"Original source failed AST parse: {exc}"

        try:
            new_tree = ast.parse(new_norm, filename="<candidate>")
            compile(new_norm, "<candidate>", "exec")
        except SyntaxError as exc:
            return (
                False,
                "SYNTAX_ERROR",
                f"Reconstructed Python module failed syntax validation at line {exc.lineno}: {exc.msg}",
            )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", encoding="utf-8", newline="", delete=False) as tf:
            tf.write(new_norm)
            tmp_py = Path(tf.name)
        try:
            py_compile.compile(str(tmp_py), doraise=True)
        except py_compile.PyCompileError as cmp_err:
            return False, "SYNTAX_ERROR", f"Reconstructed Python file failed py_compile: {cmp_err}"
        finally:
            try:
                tmp_py.unlink(missing_ok=True)
            except OSError:
                pass

        # 5. Verify imports & top-level / class-level symbol integrity & zero duplicates
        orig_imports, orig_defs = self._top_level_symbol_counts(orig_tree)
        new_imports, new_defs = self._top_level_symbol_counts(new_tree)
        if orig_imports != new_imports:
            return False, "OUT_OF_REGION_IMPORT_CHANGE", "Module imports outside target region were altered."
        if len(new_defs) != len(set(new_defs)):
            return (
                False,
                "DUPLICATE_SYMBOL_DEFINITION",
                "Edited module introduces duplicate function or method definitions.",
            )
        if orig_defs != new_defs:
            return (
                False,
                "CLASS_LEVEL_MUTATION",
                "Class methods or top-level definitions outside target region were added, removed, or renamed.",
            )

        # 6. Verify target symbol exists & signature/decorators/docstring remain intact
        if "." in region_span.target_symbol:
            cls_name, fn_name = region_span.target_symbol.split(".", 1)
        else:
            cls_name, fn_name = None, region_span.target_symbol

        orig_by_ord, orig_by_line = self._collect_symbol_signatures(orig_tree)
        new_by_ord, new_by_line = self._collect_symbol_signatures(new_tree)

        orig_fn = orig_by_line.get((cls_name, fn_name, region_span.symbol_start_line))
        # Determine target's ordinal key so sibling line shifts below target region don't trigger false positives
        target_ord_key = next((k for k, v in orig_by_ord.items() if v is orig_fn), None)
        new_fn = new_by_ord.get(target_ord_key) if target_ord_key is not None else new_by_line.get((cls_name, fn_name, region_span.symbol_start_line))

        if new_fn is None:
            return (
                False,
                "TARGET_SYMBOL_MISSING_AFTER_EDIT",
                f"Authorized target symbol '{region_span.target_symbol}' disappeared from edited module.",
            )

        if orig_fn is not None:
            if [ast.dump(d) for d in orig_fn.decorator_list] != [ast.dump(d) for d in new_fn.decorator_list]:  # type: ignore[attr-defined]
                return False, "DECORATOR_MODIFIED", f"Decorators for '{region_span.target_symbol}' were modified."
            if type(orig_fn) is not type(new_fn):
                return False, "SIGNATURE_MODIFIED", "Function sync/async modifier was altered."
            if ast.dump(orig_fn.args) != ast.dump(new_fn.args):  # type: ignore[attr-defined]
                return False, "SIGNATURE_MODIFIED", f"Function parameters for '{region_span.target_symbol}' were modified."
            if ast.dump(orig_fn.returns) != ast.dump(new_fn.returns) if (orig_fn.returns or new_fn.returns) else False:  # type: ignore[attr-defined]
                return False, "SIGNATURE_MODIFIED", f"Return annotation for '{region_span.target_symbol}' was modified."
            if ast.get_docstring(orig_fn) != ast.get_docstring(new_fn):
                return False, "DOCSTRING_MODIFIED", f"Docstring for '{region_span.target_symbol}' was modified."
            if orig_fn.lineno != new_fn.lineno:  # type: ignore[attr-defined]
                return (
                    False,
                    "TARGET_SYMBOL_MISSING_AFTER_EDIT",
                    f"Authorized target symbol '{region_span.target_symbol}' shifted definition line ({orig_fn.lineno} -> {new_fn.lineno}).",
                )

        # Check all non-target functions/classes in module remain AST-identical (comparing AST ignoring line shifts)
        if set(orig_by_ord.keys()) != set(new_by_ord.keys()):
            extra_keys = set(new_by_ord.keys()) - set(orig_by_ord.keys())
            missing_keys = set(orig_by_ord.keys()) - set(new_by_ord.keys())
            return (
                False,
                "DUPLICATE_SYMBOL_DEFINITION" if extra_keys else "OUT_OF_REGION_SYMBOL_MUTATION",
                f"Symbol set changed outside authorized target region (added={sorted(extra_keys)}, removed={sorted(missing_keys)}).",
            )

        for key, o_node in orig_by_ord.items():
            if key == target_ord_key:
                continue
            n_node = new_by_ord.get(key)
            if n_node is None or ast.dump(o_node) != ast.dump(n_node):
                return (
                    False,
                    "OUT_OF_REGION_SYMBOL_MUTATION",
                    f"Sibling symbol '{key[1]}' outside locked target region was modified.",
                )

        return True, None, None

    def extract_surrounding_context(
        self,
        file_content_norm: str,
        region_span: RegionSpan,
    ) -> Dict[str, str]:
        """Extract clean imports and read-only surrounding code without sibling alternative branches/comment noise."""
        lines = file_content_norm.splitlines()
        try:
            tree = ast.parse(file_content_norm)
        except SyntaxError:
            tree = None

        # 1. Top-level imports header
        import_lines: List[str] = []
        if tree is not None:
            for stmt in tree.body:
                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    s_l = stmt.lineno
                    e_l = _node_end_line(stmt)
                    import_lines.extend(lines[s_l - 1 : e_l])

        # Build set of omitted sibling line indices + standalone comment banners outside region
        omitted_lines: Set[int] = set()
        for sb_start, sb_end in region_span.omitted_sibling_spans:
            omitted_lines.update(range(sb_start, sb_end + 1))

        # Clean setup lines inside enclosing symbol before region_span.start_line
        setup_lines: List[str] = []
        downstream_lines: List[str] = []

        fn_start = region_span.symbol_start_line
        fn_end = region_span.symbol_end_line

        for ln in range(fn_start, region_span.start_line):
            if ln in omitted_lines:
                continue
            raw_line = lines[ln - 1]
            stripped = raw_line.strip()
            # Filter standalone inline comment banners inside method bodies to prevent misleading alternative-variant hints
            if ln > region_span.symbol_start_line and stripped.startswith("#"):
                continue
            setup_lines.append(f"{ln}: {raw_line}")

        # Focus downstream window right after the locked region (and after omitted siblings)
        max_downstream_end = min(fn_end, region_span.end_line + 30)
        for ln in range(region_span.end_line + 1, max_downstream_end + 1):
            if ln in omitted_lines:
                continue
            raw_line = lines[ln - 1]
            stripped = raw_line.strip()
            if stripped.startswith("#"):
                continue
            downstream_lines.append(f"{ln}: {raw_line}")

        return {
            "imports_block": "\n".join(import_lines[:40]),
            "setup_context": "\n".join(setup_lines[-45:]),
            "downstream_context": "\n".join(downstream_lines[:20]),
        }


class RegionAdapterRegistry:
    """Dispatches file paths to configured language-specific edit-region adapters."""

    _ADAPTERS: List[LanguageRegionAdapter] = [PythonRegionAdapter()]

    @classmethod
    def get_adapter(cls, rel_path: str) -> LanguageRegionAdapter:
        for adapter in cls._ADAPTERS:
            if adapter.supports_file(rel_path):
                return adapter
        raise RegionSelectionError(f"No edit-region language adapter supports '{rel_path}'.")
