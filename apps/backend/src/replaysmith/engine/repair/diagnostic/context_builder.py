"""Cleanroom evidence package builder for Conditions A, A+, A+ V2, B, and C in diagnostic experiments."""

import ast
import copy
from dataclasses import dataclass, field
import hashlib
import io
import json
from pathlib import Path
import re
import tokenize
from typing import Any, Dict, List, Optional, Set, Tuple

from replaysmith.core.logging import mask_sensitive_data
from replaysmith.engine.repair.diagnostic.models import EvidenceCondition, EvidencePackage
from replaysmith.engine.repair.repository_intelligence.context_retriever import _estimate_tokens

# Benchmark annotation phrases that would leak the known repair answer if exposed.
FORBIDDEN_LEAK_MARKERS: Tuple[str, ...] = (
    "BUGGY VARIANT",
    "FIXED / CLEAN VARIANT",
    "Controlled Benchmark Defect",
    "The developer erroneously treated",
    "Mathematically correct discount calculation bounded by subtotal",
    "discount_amount = self.coupon_service.calculate_discount",
    "research_ground_truth",
    "clean_mode",
    "Bug Injection Controller",
    "When BUG_MODE=True, enables the controlled defect",
    "AlicePassword123!",
    "AdminPassword123!",
)

_METHOD_ANCHOR_COMMENT_RE = re.compile(
    r"^(#\s*[-]{4,}|#\s*Controlled Benchmark Defect|#\s*BUGGY VARIANT|"
    r"#\s*The developer erroneously|#\s*rate \(e\.g\.|#\s*This causes|"
    r"#\s*triggering an internal|#\s*FIXED / CLEAN VARIANT|#\s*Mathematically correct)",
    re.IGNORECASE,
)

# Exact verified comment strings and markers allowed ONLY when matched against tokenize.COMMENT tokens
EXACT_BENCHMARK_ANNOTATION_COMMENTS: Set[str] = {
    "# Controlled Benchmark Defect: BUG-001 (Coupon Calculation Defect)",
    "# BUGGY VARIANT:",
    "# The developer erroneously treated the fixed discount numeric value as a percentage",
    "# rate (e.g., 200% instead of a flat ₹200.00 reduction).",
    "# This causes the discount to blow up, violating invoice ledger constraints and",
    "# triggering an internal 500 error when finalizing the order.",
    "# FIXED / CLEAN VARIANT:",
    "# Mathematically correct discount calculation bounded by subtotal.",
}

_BENCHMARK_COMMENT_PHRASES: Tuple[str, ...] = (
    "Controlled Benchmark Defect",
    "BUGGY VARIANT",
    "FIXED / CLEAN VARIANT",
    "The developer erroneously treated",
    "Mathematically correct discount calculation bounded by subtotal",
    "research_ground_truth",
    "clean_mode",
    "Bug Injection Controller",
    "When BUG_MODE=True",
    "triggering an internal 500 error when finalizing the order",
)

# Extra exclusions specifically enforced for compact Condition A+ / A+ V2
FORBIDDEN_A_PLUS_EXCLUSIONS: Tuple[str, ...] = (
    "calculate_discount",
    "def get_and_validate_coupon",
    "def apply_coupon_to_cart",
    "def list_active_coupons",
    "class CartService",
    "class OrderRepository",
    "async def create_order",
    "async def add_order_item",
    "/api/v1/products",
    "/api/v1/auth/login",
    "Prompt 14",
    "Prompt 15",
    "Prompt 16",
    "Prompt 17",
    "Prompt 18",
    "Prompt 19",
)


@dataclass
class CleanroomExtractionResult:
    """AST-verified cleanroom extraction output with bidirectional original line mapping."""

    imports_text: str
    method_text: str
    included_lines: List[int]
    original_to_extracted_line: Dict[int, int] = field(default_factory=dict)
    extracted_to_original_line: Dict[int, int] = field(default_factory=dict)
    stripped_comment_lines: List[int] = field(default_factory=list)
    excluded_oracle_lines: List[int] = field(default_factory=list)
    ast_preserved: bool = False
    permitted_normalizations: List[str] = field(default_factory=list)
    statement_mappings: List[Dict[str, Any]] = field(default_factory=list)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_no_ground_truth_leak(text: str) -> None:
    """Fail fast if any benchmark oracle comment or credential marker leaks into prompts."""
    lower = text.lower()
    for marker in FORBIDDEN_LEAK_MARKERS:
        if marker.lower() in lower:
            raise ValueError(f"Cleanroom leakage check triggered on marker: {marker!r}")


def verify_a_plus_exclusions(text: str) -> None:
    """Fail fast if excluded uninvoked helpers or unrelated repository implementations appear in Condition A+."""
    verify_no_ground_truth_leak(text)
    lower = text.lower()
    for marker in FORBIDDEN_A_PLUS_EXCLUSIONS:
        if marker.lower() in lower:
            raise ValueError(f"Condition A+ exclusion check triggered on forbidden symbol/section: {marker!r}")


def _number_lines(raw_text: str, start_line: int = 1, end_line: int | None = None) -> str:
    lines = raw_text.replace("\r\n", "\n").splitlines()
    hi = end_line if end_line is not None else len(lines)
    return "\n".join(f"{ln:3d}: {lines[ln - 1]}" for ln in range(start_line, min(hi, len(lines)) + 1))


def _line_number_prefix_strip(prefixed_block: str) -> Tuple[str, List[Optional[int]]]:
    """Strip `NNN: ` formatting prefixes without altering Python indentation."""
    raw_lines: List[str] = []
    orig_nums: List[Optional[int]] = []
    prefix_re = re.compile(r"^\s*(\d+): (.*)$")
    for line in prefixed_block.splitlines():
        m = prefix_re.match(line)
        if m:
            orig_nums.append(int(m.group(1)))
            raw_lines.append(m.group(2))
        else:
            orig_nums.append(None)
            raw_lines.append(line)
    return "\n".join(raw_lines), orig_nums


def _subtree_calls_calculate_discount(nodes: List[ast.stmt]) -> bool:
    for stmt in nodes:
        for child in ast.walk(stmt):
            if isinstance(child, ast.Attribute) and child.attr == "calculate_discount":
                return True
            if isinstance(child, ast.Name) and child.id == "calculate_discount":
                return True
    return False


def _strip_oracle_orelse_for_ast_compare(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> List[str]:
    """Remove only the oracle `else` branch invoking calculate_discount for AST isomorphism comparison."""
    notes: List[str] = []

    def _visit_stmts(stmts: List[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.If):
                _visit_stmts(stmt.body)
                if (
                    stmt.orelse
                    and not (len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If))
                    and _subtree_calls_calculate_discount(stmt.orelse)
                    and not _subtree_calls_calculate_discount(stmt.body)
                ):
                    stmt.orelse = []
                    notes.append(
                        f"Excluded oracle else-branch at original line {stmt.lineno} invoking calculate_discount."
                    )
                else:
                    _visit_stmts(stmt.orelse)
            else:
                for field_name in ("body", "orelse", "finalbody"):
                    sub = getattr(stmt, field_name, None)
                    if isinstance(sub, list) and all(isinstance(x, ast.stmt) for x in sub):
                        _visit_stmts(sub)
                handlers = getattr(stmt, "handlers", None)
                if isinstance(handlers, list):
                    for h in handlers:
                        _visit_stmts(h.body)

    _visit_stmts(func_node.body)
    return notes


def _iter_executable_statements(node: ast.AST) -> List[Tuple[str, int]]:
    """Collect (AST statement class name, lineno) in exact source traversal order."""
    out: List[Tuple[str, int]] = []

    def _walk_body(stmts: List[ast.stmt]) -> None:
        for stmt in stmts:
            out.append((type(stmt).__name__, int(getattr(stmt, "lineno", 0))))
            if isinstance(stmt, ast.If):
                _walk_body(stmt.body)
                _walk_body(stmt.orelse)
            else:
                for field_name in ("body", "orelse", "finalbody"):
                    sub = getattr(stmt, field_name, None)
                    if isinstance(sub, list) and all(isinstance(x, ast.stmt) for x in sub):
                        _walk_body(sub)
                handlers = getattr(stmt, "handlers", None)
                if isinstance(handlers, list):
                    for h in handlers:
                        _walk_body(h.body)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        _walk_body(node.body)
    return out


def _is_benchmark_annotation_comment(comment_text: str) -> bool:
    stripped = comment_text.strip()
    if stripped in EXACT_BENCHMARK_ANNOTATION_COMMENTS:
        return True
    low = stripped.lower()
    return any(phrase.lower() in low for phrase in _BENCHMARK_COMMENT_PHRASES)


def extract_cleanroom_checkout_ast(
    checkout_text: str,
    *,
    class_name: str = "CheckoutService",
    target_method: str = "process_checkout",
) -> CleanroomExtractionResult:
    """AST- and token-aware cleanroom extractor that preserves all target executable control flow."""
    norm_text = checkout_text.replace("\r\n", "\n")
    lines = norm_text.splitlines()
    tree = ast.parse(norm_text)

    # 1. Tokenize once to distinguish executable code tokens vs comments accurately
    code_tokens_by_line: Dict[int, List[tokenize.TokenInfo]] = {}
    comment_by_line: Dict[int, tokenize.TokenInfo] = {}
    all_tokens_by_line: Dict[int, List[tokenize.TokenInfo]] = {}
    layout_types = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
    for tok in tokenize.generate_tokens(io.StringIO(norm_text).readline):
        ln = tok.start[0]
        all_tokens_by_line.setdefault(ln, []).append(tok)
        if tok.type == tokenize.COMMENT:
            comment_by_line[ln] = tok
        elif tok.type not in layout_types:
            code_tokens_by_line.setdefault(ln, []).append(tok)

    flagged_comment_lines: Set[int] = {
        ln for ln, ctok in comment_by_line.items() if _is_benchmark_annotation_comment(ctok.string)
    }
    # Flag dashed separator banners (# -----) ONLY when immediately adjacent to a flagged benchmark comment
    border_re = re.compile(r"^#\s*-{4,}\s*$")
    for ln, ctok in comment_by_line.items():
        if border_re.match(ctok.string.strip()) and ((ln - 1) in flagged_comment_lines or (ln + 1) in flagged_comment_lines):
            flagged_comment_lines.add(ln)

    # 2. AST-guided span discovery for imports, module logger, class header, __init__, and target method
    import_line_nums: List[int] = []
    cls_node: Optional[ast.ClassDef] = None
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            end_ln = int(stmt.end_lineno or stmt.lineno)
            import_line_nums.extend(range(stmt.lineno, end_ln + 1))
        elif isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "logger" for t in stmt.targets
        ):
            end_ln = int(stmt.end_lineno or stmt.lineno)
            import_line_nums.extend(range(stmt.lineno, end_ln + 1))
        elif isinstance(stmt, ast.ClassDef) and stmt.name == class_name:
            cls_node = stmt

    if cls_node is None:
        raise ValueError(f"Class '{class_name}' not found in source file.")

    init_node: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    target_node: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    for item in cls_node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if item.name == "__init__":
                init_node = item
            elif item.name == target_method:
                target_node = item

    if target_node is None:
        raise ValueError(f"Method '{class_name}.{target_method}' not found in source file.")

    # Determine class header end (class def + optional docstring + trailing blank separator before __init__)
    cls_header_end = cls_node.lineno
    if (
        cls_node.body
        and isinstance(cls_node.body[0], ast.Expr)
        and isinstance(cls_node.body[0].value, ast.Constant)
        and isinstance(cls_node.body[0].value.value, str)
    ):
        cls_header_end = int(cls_node.body[0].end_lineno or cls_node.body[0].lineno)
    cls_header_nums = list(range(cls_node.lineno, cls_header_end + 1))
    if cls_header_end + 1 <= len(lines) and not lines[cls_header_end].strip():
        cls_header_nums.append(cls_header_end + 1)

    init_nums: List[int] = []
    if init_node is not None:
        init_start = min([d.lineno for d in init_node.decorator_list] + [init_node.lineno])
        init_end = int(init_node.end_lineno or init_node.lineno)
        init_nums = list(range(init_start, init_end + 1))

    target_start = min([d.lineno for d in target_node.decorator_list] + [target_node.lineno])
    target_end = int(target_node.end_lineno or target_node.lineno)
    target_nums = list(range(target_start, target_end + 1))

    # 3. Identify only AST-verified oracle `else` branches invoking calculate_discount (NOT broad line ranges)
    excluded_oracle_lines: Set[int] = set()
    for node in ast.walk(target_node):
        if isinstance(node, ast.If) and node.orelse:
            if (
                not (len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If))
                and _subtree_calls_calculate_discount(node.orelse)
                and not _subtree_calls_calculate_discount(node.body)
            ):
                body_last = max(int(getattr(s, "end_lineno", s.lineno)) for s in node.body)
                orelse_first = min(int(s.lineno) for s in node.orelse)
                orelse_last = max(int(getattr(s, "end_lineno", s.lineno)) for s in node.orelse)
                else_line: Optional[int] = None
                for candidate_ln in range(body_last, orelse_first + 1):
                    toks = code_tokens_by_line.get(candidate_ln, [])
                    if (
                        len(toks) >= 2
                        and toks[0].type == tokenize.NAME
                        and toks[0].string == "else"
                        and toks[1].type == tokenize.OP
                        and toks[1].string == ":"
                        and toks[0].start[1] == node.col_offset
                    ):
                        else_line = candidate_ln
                        break
                if else_line is not None:
                    for ol in range(else_line, orelse_last + 1):
                        excluded_oracle_lines.add(ol)

    # 4. Assemble cleanroom text preserving executable statements and stripping only benchmark comment lines
    stripped_comment_lines: List[int] = []
    included_nums: List[int] = []

    def _emit_line(ln: int) -> Optional[str]:
        if ln in excluded_oracle_lines:
            return None
        raw = lines[ln - 1]
        has_code = len(code_tokens_by_line.get(ln, [])) > 0
        if ln in flagged_comment_lines:
            if not has_code:
                stripped_comment_lines.append(ln)
                return None
            # Inline benchmark comment on an executable code line: keep executable slice only
            ctok = comment_by_line[ln]
            stripped_comment_lines.append(ln)
            raw = raw[: ctok.start[1]].rstrip()
        included_nums.append(ln)
        return f"{ln:3d}: {raw}"

    import_out = [emitted for ln in sorted(set(import_line_nums)) if (emitted := _emit_line(ln)) is not None]

    method_out: List[str] = []
    for ln in cls_header_nums:
        emitted = _emit_line(ln)
        if emitted is not None:
            method_out.append(emitted)
    for ln in init_nums:
        emitted = _emit_line(ln)
        if emitted is not None:
            method_out.append(emitted)
    if target_start > (init_nums[-1] if init_nums else cls_header_end) + 1:
        method_out.append("    ...")
    for ln in target_nums:
        emitted = _emit_line(ln)
        if emitted is not None:
            method_out.append(emitted)

    imports_text = "\n".join(import_out)
    method_text = "\n".join(method_out)

    # 5. Parse extracted cleanroom code and verify AST isomorphism + line mappings
    combined_prefixed = f"{imports_text}\n\n{method_text}"
    cleanroom_python, snippet_orig_nums = _line_number_prefix_strip(combined_prefixed)
    orig_to_extracted: Dict[int, int] = {}
    extracted_to_orig: Dict[int, int] = {}
    for ext_idx, orig_ln in enumerate(snippet_orig_nums, start=1):
        if orig_ln is not None:
            extracted_to_orig[ext_idx] = orig_ln
            orig_to_extracted[orig_ln] = ext_idx

    extracted_tree = ast.parse(cleanroom_python)
    ext_target: Optional[ast.FunctionDef | ast.AsyncFunctionDef] = None
    for node in extracted_tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == target_method:
                    ext_target = item
                    break

    canonical_norm_target = copy.deepcopy(target_node)
    permitted_norms = _strip_oracle_orelse_for_ast_compare(canonical_norm_target)

    ast_preserved = False
    statement_mappings: List[Dict[str, Any]] = []
    if ext_target is not None:
        can_dump = ast.dump(canonical_norm_target, include_attributes=False)
        ext_dump = ast.dump(ext_target, include_attributes=False)
        can_stmts = _iter_executable_statements(canonical_norm_target)
        ext_stmts = _iter_executable_statements(ext_target)
        stmts_aligned = len(can_stmts) == len(ext_stmts) and all(
            c_type == e_type and extracted_to_orig.get(e_ln) == c_ln
            for (c_type, c_ln), (e_type, e_ln) in zip(can_stmts, ext_stmts)
        )
        ast_preserved = (can_dump == ext_dump) and stmts_aligned
        for (c_type, c_ln), (_, e_ln) in zip(can_stmts, ext_stmts):
            statement_mappings.append({
                "statement_type": c_type,
                "original_line": c_ln,
                "extracted_snippet_line": e_ln,
                "preserved_line_label": c_ln,
            })

    return CleanroomExtractionResult(
        imports_text=imports_text,
        method_text=method_text,
        included_lines=sorted(set(included_nums)),
        original_to_extracted_line=orig_to_extracted,
        extracted_to_original_line=extracted_to_orig,
        stripped_comment_lines=sorted(set(stripped_comment_lines)),
        excluded_oracle_lines=sorted(excluded_oracle_lines),
        ast_preserved=ast_preserved,
        permitted_normalizations=permitted_norms,
        statement_mappings=statement_mappings,
    )


def _extract_cleanroom_checkout(checkout_text: str) -> Tuple[str, str, List[int]]:
    """Extract cleanroom CheckoutService imports and process_checkout preserving executable AST."""
    res = extract_cleanroom_checkout_ast(checkout_text)
    if not res.ast_preserved:
        raise ValueError("Cleanroom extraction failed AST preservation verification.")
    return res.imports_text, res.method_text, res.included_lines


def _extract_cleanroom_checkout_frozen_p18(checkout_text: str) -> Tuple[str, str, List[int]]:
    """Frozen historical Prompt 18/19 extractor preserved solely for byte-identical Condition A / A+ / B / C baselines."""
    lines = checkout_text.replace("\r\n", "\n").splitlines()

    import_lines: List[str] = []
    included_nums: List[int] = []
    for ln in range(1, min(19, len(lines) + 1)):
        raw = lines[ln - 1]
        if raw.strip().startswith(("import ", "from ")):
            import_lines.append(f"{ln:3d}: {raw}")
            included_nums.append(ln)

    method_lines: List[str] = []
    for ln in list(range(21, 34)) + list(range(81, min(207, len(lines)) + 1)):
        if ln == 81:
            method_lines.append("...")
        if 125 <= ln <= 133:
            continue
        if 154 <= ln <= 157:
            continue
        raw = lines[ln - 1]
        if _METHOD_ANCHOR_COMMENT_RE.match(raw.strip()):
            continue
        method_lines.append(f"{ln:3d}: {raw}")
        included_nums.append(ln)

    return "\n".join(import_lines), "\n".join(method_lines), sorted(set(included_nums))


def _extract_cleanroom_workflow(repo_root: Path) -> Tuple[str, str]:
    """Build sanitized Original Workflow + ReplayDD Minimized Workflow without oracle labels."""
    wf_path = repo_root / "demo-shop" / "benchmarks" / "workflows" / "failing_coupon_workflow.json"
    raw_wf = json.loads(wf_path.read_text(encoding="utf-8"))

    sanitized_steps: List[Dict[str, Any]] = []
    for step in raw_wf.get("steps", []):
        req_obj = dict(step.get("request", {}))
        body = req_obj.get("body")
        if isinstance(body, dict) and "password" in body:
            body = dict(body)
            body["password"] = "********"
            req_obj["body"] = body
        if isinstance(req_obj.get("headers"), dict):
            req_obj["headers"] = {
                k: ("Bearer ********" if k.lower() == "authorization" else v)
                for k, v in req_obj["headers"].items()
            }
        step_entry: Dict[str, Any] = {
            "step": step.get("step"),
            "name": step.get("name"),
            "request": req_obj,
            "observed_buggy_status": step.get("buggy_mode_status", step.get("expected_status")),
        }
        if step.get("variable_extractions"):
            step_entry["variable_extractions"] = step["variable_extractions"]
        sanitized_steps.append(step_entry)

    orig_wf_doc = {
        "workflow_id": "4e25e5bb-1d4e-4295-8915-ba4aa8d0edda (fixture: WF-COUPON-001)",
        "description": "10-step e-commerce checkout session terminating in HTTP 500 at Step 9.",
        "observed_failure": raw_wf.get("expected_outcomes", {}).get("buggy_mode", {}),
        "steps": sanitized_steps,
    }

    min_wf_doc = {
        "minimized_workflow_id": "min_wf_demoshop_bug001",
        "method": "ReplayDD",
        "retained_failing_sequence": [
            {"step": 0, "http": "POST /api/v1/auth/login", "status": 200, "role": "SETUP"},
            {"step": 1, "http": "POST /api/v1/cart/items", "body": {"product_id": 1, "quantity": 1}, "status": 200, "role": "SETUP"},
            {"step": 2, "http": "POST /api/v1/cart/items", "body": {"product_id": 4, "quantity": 1}, "status": 200, "role": "SETUP"},
            {"step": 3, "http": "POST /api/v1/cart/apply-coupon", "body": {"code": "FLAT200"}, "status": 200, "role": "TRIGGER"},
            {"step": 4, "http": "POST /api/v1/checkout", "body": {"shipping_address": "123 Tech Lane", "payment_method": "credit_card"}, "status": 500, "role": "SYMPTOM"},
        ],
        "passing_lookalike_note": "Omitting Step 3 (`POST /api/v1/cart/apply-coupon` with code `FLAT200`) yields HTTP 201 on `POST /api/v1/checkout`.",
    }

    orig_text = mask_sensitive_data(json.dumps({
        "workflow_id": orig_wf_doc["workflow_id"],
        "description": orig_wf_doc["description"],
        "observed_failure": orig_wf_doc["observed_failure"],
        "steps": [
            {
                "step": s["step"],
                "name": s["name"],
                "method": s["request"].get("method"),
                "url": s["request"].get("url"),
                "body": s["request"].get("body"),
                "status": s["observed_buggy_status"],
            }
            for s in sanitized_steps
        ],
    }, indent=2, ensure_ascii=False))
    min_text = mask_sensitive_data(json.dumps(min_wf_doc, separators=(",", ":"), ensure_ascii=False))
    return orig_text, min_text


def _extract_cleanroom_localization_report(repo_root: Path) -> str:
    """Load loc_demoshop_bug001_report.json compactly without benchmark oracle comments."""
    loc_path = repo_root / "storage" / "benchmarks" / "localization" / "loc_demoshop_bug001_report.json"
    raw = json.loads(loc_path.read_text(encoding="utf-8"))

    # Keep concise rank summary lines for all ranked statements while stripping oracle comments
    compact_rankings = [
        f"Rank #{entry.get('rank')}: {entry.get('file_path')}:{entry.get('line_number')} "
        f"(ochiai={entry.get('ochiai_score')}, ef={entry.get('ef')}, ep={entry.get('ep')})"
        for entry in raw.get("rankings", [])
    ]

    report_doc = {
        "localization_id": raw.get("localization_id", "loc_98eef7eb6a39"),
        "evidence_summary": {
            "spectrum_adequacy": (raw.get("evidence_summary") or {}).get("spectrum_adequacy"),
            "total_executions": (raw.get("evidence_summary") or {}).get("total_executions"),
            "failing_executions_count": (raw.get("evidence_summary") or {}).get("failing_executions_count"),
            "passing_executions_count": (raw.get("evidence_summary") or {}).get("passing_executions_count"),
            "diversity_score": (raw.get("evidence_summary") or {}).get("diversity_score"),
        },
        "discrimination_summary": raw.get("discrimination_summary"),
        "note": (
            "Statements at demo_shop/services/checkout_service.py lines 134-151 form a tied equivalence group "
            "of 15 statements sharing Ochiai=1.0000 (ranks [1, 15]). Dynamic spectrum alone does not distinguish "
            "individual statements inside this basic block."
        ),
        "rankings": compact_rankings,
    }
    return json.dumps(report_doc, indent=2, ensure_ascii=False)


def _extract_regression_assertions(repo_root: Path) -> Tuple[str, str]:
    """Read canonical regression test SHA-256 and extract exact assertion predicates from failing checkout step."""
    reg_path = (
        repo_root
        / "storage"
        / "benchmarks"
        / "synthesis"
        / "test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
    )
    raw_bytes = reg_path.read_bytes()
    reg_sha = hashlib.sha256(raw_bytes).hexdigest()
    reg_text = mask_sensitive_data(raw_bytes.decode("utf-8"))

    # Extract exact assert predicate lines with original line numbers (Step 3 coupon + Step 4 checkout)
    lines = reg_text.replace("\r\n", "\n").splitlines()
    assert_lines: List[str] = []
    for ln in range(218, min(318, len(lines) + 1)):
        stripped = lines[ln - 1].strip()
        if stripped.startswith("assert ") or stripped.startswith("# Step ") or stripped.startswith("# Assertions"):
            # Trim trailing comma opening multi-line diagnostic f-string while keeping exact predicate
            pred = stripped.rstrip(",")
            assert_lines.append(f"{ln:3d}: {pred}")
    return reg_sha, "\n".join(assert_lines)


class DiagnosticContextBuilder:
    """Builds strictly nested, cleanroom EvidencePackages for Conditions A, B, and C."""

    SYSTEM_PROMPT: str = (
        "You are an autonomous software fault-diagnosis analyzer participating in a controlled code-understanding study.\n"
        "DIAGNOSTIC-ONLY MODE:\n"
        "- Do NOT generate source code patches, replacement code blocks, unified diffs, or edit instructions.\n"
        "- Do NOT emit keys such as `edit`, `edits`, `patch`, `diff`, `unified_diff`, or `replacement_source`.\n"
        "- Ground every claim in the supplied evidence bundle only. Cite exact file paths, line numbers, symbols, or artifact IDs.\n"
        "- Explicitly separate direct source observations from assumptions in `missing_evidence`.\n"
        "- Trace variables carefully from origin through every transformation to their destination.\n"
        "- Compare competing candidate root causes using both supporting and contradicting evidence.\n"
        "- Calibrate `confidence` in [0.0, 1.0] realistically. If supplied evidence is insufficient to confirm the root cause, set `decision` to \"DIAGNOSIS_UNCERTAIN\" and list missing evidence explicitly.\n"
        "Respond ONLY with a single valid JSON object adhering strictly to this schema:\n"
        "{\n"
        '  "observed_facts": [{"fact": "...", "source_reference": "...", "confidence": 0.0}],\n'
        '  "data_flow_analysis": [{"variable": "...", "origin": "...", "transformation": "...", "destination": "..."}],\n'
        '  "candidate_root_causes": [{"location": "...", "mechanism": "...", "supporting_evidence": ["..."], "contradicting_evidence": ["..."], "confidence": 0.0}],\n'
        '  "primary_diagnosis": {"location": "...", "mechanism": "...", "explanation": "...", "confidence": 0.0},\n'
        '  "business_contract_analysis": {"expected_behavior": "...", "observed_behavior": "...", "violated_invariant": "..."},\n'
        '  "missing_evidence": ["..."],\n'
        '  "decision": "DIAGNOSIS_CONFIDENT | DIAGNOSIS_UNCERTAIN"\n'
        "}"
    )

    @classmethod
    def _build_a_plus_sections(
        cls,
        *,
        root: Path,
        demo_src: Path,
        checkout_sha: str,
        source_revision: str,
        extraction_res: Optional[CleanroomExtractionResult],
        is_v2: bool,
    ) -> Tuple[List[str], Dict[str, List[int]], Set[str], List[str], Dict[str, Any]]:
        """Build shared compact business-contract, runtime, and ReplaySmith sections for A+ and A+ V2."""
        coupon_model_path = demo_src / "models" / "coupon.py"
        coupon_schema_path = demo_src / "schemas" / "coupon.py"
        coupon_model_bytes = coupon_model_path.read_bytes()
        coupon_schema_bytes = coupon_schema_path.read_bytes()
        coupon_model_sha = hashlib.sha256(coupon_model_bytes).hexdigest()
        coupon_schema_sha = hashlib.sha256(coupon_schema_bytes).hexdigest()
        coupon_model_lines = coupon_model_bytes.decode("utf-8").replace("\r\n", "\n").splitlines()
        coupon_schema_lines = coupon_schema_bytes.decode("utf-8").replace("\r\n", "\n").splitlines()
        coupon_contract_excerpt = "\n".join([
            f"{ln:3d}: {coupon_model_lines[ln - 1]}"
            for ln in (11, 12, 21, 22, 23)
        ])
        coupon_schema_excerpt = "\n".join([
            f"{ln:3d}: {coupon_schema_lines[ln - 1]}"
            for ln in (22, 26, 27, 28)
        ])

        reg_path = (
            root
            / "storage"
            / "benchmarks"
            / "synthesis"
            / "test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
        )
        reg_raw_bytes = reg_path.read_bytes()
        reg_sha_aplus = hashlib.sha256(reg_raw_bytes).hexdigest()
        reg_lines = reg_raw_bytes.decode("utf-8").replace("\r\n", "\n").splitlines()
        selected_reg_lines = [262, 286, 290, 298, 302]
        reg_assert_snippet = "\n".join(
            f"{ln:3d}: {mask_sensitive_data(reg_lines[ln - 1].strip().rstrip(','))}"
            for ln in selected_reg_lines
        )

        banner = (
            "=== CONDITION A+ V2: COMPACT BUSINESS CONTRACT, RUNTIME EVIDENCE, & REPLAYSMITH TRACE ==="
            if is_v2
            else "=== CONDITION A+: COMPACT BUSINESS CONTRACT, RUNTIME EVIDENCE, & REPLAYSMITH TRACE ==="
        )
        sections: List[str] = [
            banner,
            "--- AP-B. Coupon Entity / Schema Contract (SOURCE DEFINITIONS) ---\n"
            "# demo-shop/src/demo_shop/models/coupon.py (selected fields)\n```python\n"
            + coupon_contract_excerpt
            + "\n```\n\n# demo-shop/src/demo_shop/schemas/coupon.py (selected schema fields)\n```python\n"
            + coupon_schema_excerpt
            + "\n```\n"
            "[Documented Coupon Semantics]\n"
            "- `discount_type` (`models/coupon.py:22`, `schemas/coupon.py:27`) takes one of two documented modes (`models/coupon.py:12`): `\"percentage\"` or `\"fixed_amount\"`.\n"
            "- Under `\"fixed_amount\"`, `discount_value` (`Numeric(10, 2)` -> `Decimal`) specifies a flat currency reduction deducted from `subtotal` (bounded by `discount_amount <= subtotal`).\n"
            "- Under `\"percentage\"`, `discount_value` specifies a percentage rate applied as `(subtotal * discount_value) / Decimal(\"100.00\")`.",
            "--- AP-C. Observed Runtime Evidence (Failing Execution Values Only) ---\n"
            "[OBSERVED VALUES — workflow 4e25e5bb-1d4e-4295-8915-ba4aa8d0edda & seed entity FLAT200]\n"
            "- `coupon.code`: \"FLAT200\"\n"
            "- `coupon.discount_type`: \"fixed_amount\"\n"
            "- `coupon.discount_value`: Decimal(\"200.00\")\n"
            "- `subtotal`: Decimal(\"1200.00\")\n"
            "- `settings.bug_mode`: True (runtime config flag tested at checkout_service.py:128)\n"
            "- Computed `discount_amount` before exception: Decimal(\"2400.00\")\n"
            "- Resulting failure (`POST /api/v1/checkout`): HTTP 500 `INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`\n"
            "[SEPARATION NOTE]: The entries above are directly observed runtime values; causal explanations must distinguish these observations from inferred hypotheses and verify any alternative hypothesis against the runtime trace.",
            "--- AP-D. Relevant ReplaySmith Evidence (Triggered Interactions & Regression Oracle) ---\n"
            "- Failure Fingerprint: d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3 (BUSINESS_LOGIC_INVARIANT)\n"
            f"- Source Revision: {source_revision} | checkout_service.py SHA-256: {checkout_sha}\n"
            f"- Synthesized Regression Test SHA-256: {reg_sha_aplus}\n"
            "- Necessity Map (`nec_report_bug001`, relevant interactions only):\n"
            "  * Trigger (index 3): POST /api/v1/cart/apply-coupon {\"code\": \"FLAT200\"} -> HTTP 200 (binds applied_coupon_code=\"FLAT200\").\n"
            "  * Symptom (index 4): POST /api/v1/checkout -> HTTP 500 (`INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL`).\n"
            "  * Counterfactual passing trace: Omitting coupon application allows checkout to succeed without error.\n"
            "- Fault Localization (`loc_98eef7eb6a39`): `demo_shop/services/checkout_service.py` lines 134-151 form a 15-statement basic-block tie group (`Ochiai=1.0000`, `ef=2, ep=0`); spectrum contrast alone cannot separate calculation lines from guard lines.\n"
            f"- Relevant Synthesized Regression Assertions (`{reg_path.name}`):\n```python\n{reg_assert_snippet}\n```",
        ]

        extra_files_lines: Dict[str, List[int]] = {
            "demo-shop/src/demo_shop/models/coupon.py": [11, 12, 21, 22, 23],
            "demo-shop/src/demo_shop/schemas/coupon.py": [22, 26, 27, 28],
            "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py": selected_reg_lines,
        }
        extra_symbols: Set[str] = {
            "Coupon.code",
            "Coupon.discount_type",
            "Coupon.discount_value",
            "CouponResponse.discount_type",
            "CouponResponse.discount_value",
        }
        extra_allowed: List[str] = [
            "models/coupon.py",
            "schemas/coupon.py",
            "nec_report_bug001",
            "loc_98eef7eb6a39",
            "synth-a19f00f2eb",
            "test_regression_4e25e5bb",
            "flat200",
            "4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
            "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
            "observed runtime",
            "necessity map",
            "localization",
            "regression assertion",
            "ap-b",
            "ap-c",
            "ap-d",
            "apply-coupon",
            "trigger (index 3)",
            "symptom (index 4)",
        ]
        meta: Dict[str, Any] = {
            "a_plus_artifacts": [
                "models/coupon.py",
                "schemas/coupon.py",
                "nec_report_bug001",
                "loc_98eef7eb6a39",
                "synth-a19f00f2eb",
            ]
        }

        if is_v2:
            wf_path = root / "demo-shop" / "benchmarks" / "workflows" / "failing_coupon_workflow.json"
            loc_path = root / "storage" / "benchmarks" / "localization" / "loc_demoshop_bug001_report.json"
            wf_sha = hashlib.sha256(wf_path.read_bytes()).hexdigest() if wf_path.exists() else ""
            loc_sha = hashlib.sha256(loc_path.read_bytes()).hexdigest() if loc_path.exists() else ""

            retained_lines = extraction_res.included_lines if extraction_res else []
            prov_components = [
                {
                    "section": "Target Source",
                    "artifact": "demo-shop/src/demo_shop/services/checkout_service.py",
                    "source_range": "lines 3-16, 18, 21-33, 81-124, 128, 134-153, 159-207 (original 1-based line labels preserved 1:1)",
                    "sha256": checkout_sha,
                },
                {
                    "section": "AP-B (Entity)",
                    "artifact": "demo-shop/src/demo_shop/models/coupon.py",
                    "source_range": "lines 11, 12, 21, 22, 23",
                    "sha256": coupon_model_sha,
                },
                {
                    "section": "AP-B (Schema)",
                    "artifact": "demo-shop/src/demo_shop/schemas/coupon.py",
                    "source_range": "lines 22, 26, 27, 28",
                    "sha256": coupon_schema_sha,
                },
                {
                    "section": "AP-C (Runtime)",
                    "artifact": "demo-shop/benchmarks/workflows/failing_coupon_workflow.json",
                    "source_range": "workflow 4e25e5bb-1d4e-4295-8915-ba4aa8d0edda (FLAT200, bug_mode execution)",
                    "sha256": wf_sha,
                },
                {
                    "section": "AP-D (Localization)",
                    "artifact": "storage/benchmarks/localization/loc_demoshop_bug001_report.json",
                    "source_range": "Ochiai rank block lines 134-151 (ef=2, ep=0)",
                    "sha256": loc_sha,
                },
                {
                    "section": "AP-D (Regression)",
                    "artifact": "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
                    "source_range": "lines 262, 286, 290, 298, 302",
                    "sha256": reg_sha_aplus,
                },
            ]
            prov_lines = "\n".join(
                f"- {c['section']} | `{c['artifact']}` | {c['source_range']} | sha256={c['sha256'][:16]}..."
                for c in prov_components
            )
            sections.append(
                "--- AP-E. Source Provenance & Line Mappings ---\n"
                + prov_lines
                + f"\n- Retained original line count in checkout_service.py: {len(retained_lines)} lines (every line prefix `NNN:` matches the canonical file line number 1:1)."
            )
            extra_allowed.extend([
                "ap-e",
                "failing_coupon_workflow.json",
                "loc_demoshop_bug001_report.json",
                "provenance",
                "line mapping",
            ])
            meta["a_plus_artifacts"].extend(["failing_coupon_workflow.json", "loc_demoshop_bug001_report.json"])
            meta["component_provenance"] = prov_components
            if extraction_res is not None:
                meta["ast_preserved"] = extraction_res.ast_preserved
                meta["stripped_comment_lines"] = extraction_res.stripped_comment_lines
                meta["excluded_oracle_lines"] = extraction_res.excluded_oracle_lines
                meta["original_to_extracted_line"] = {
                    str(k): v for k, v in extraction_res.original_to_extracted_line.items()
                }

        return sections, extra_files_lines, extra_symbols, extra_allowed, meta

    @classmethod
    def build(
        cls,
        condition: EvidenceCondition,
        repo_root: Path,
        source_revision: str = "main",
    ) -> EvidencePackage:
        root = Path(repo_root).resolve()
        demo_src = root / "demo-shop" / "src" / "demo_shop"

        checkout_path = demo_src / "services" / "checkout_service.py"
        checkout_raw = checkout_path.read_bytes()
        checkout_sha = hashlib.sha256(checkout_raw).hexdigest()
        checkout_text = checkout_raw.decode("utf-8")

        extraction_res: Optional[CleanroomExtractionResult] = None
        if condition == EvidenceCondition.CONDITION_A_PLUS_V2:
            extraction_res = extract_cleanroom_checkout_ast(checkout_text)
            if not extraction_res.ast_preserved:
                raise ValueError("AST preservation verification failed while building CONDITION_A_PLUS_V2.")
            checkout_imports = extraction_res.imports_text
            checkout_method = extraction_res.method_text
            checkout_lines = extraction_res.included_lines
        else:
            # Preserve byte-identical historical Condition A / A+ / B / C baselines from Prompts 18-19
            checkout_imports, checkout_method, checkout_lines = _extract_cleanroom_checkout_frozen_p18(checkout_text)

        # --- Condition A: Target-only context ---
        cond_a_sections: List[str] = [
            "=== CONDITION A: TARGET-ONLY SOURCE & FAILURE EVIDENCE ===",
            "- Target File: demo-shop/src/demo_shop/services/checkout_service.py\n"
            "- Target Method: CheckoutService.process_checkout (lines 81-207)\n"
            "- Function Signature: async def process_checkout(self, user_id: int) -> OrderResponse\n"
            f"- Source Revision: {source_revision}\n"
            f"- File SHA-256: {checkout_sha}\n"
            "- Scope Note: Only the target file imports, class constructor outline, and process_checkout body are supplied in Condition A; no dependency, data-model, or external caller files are supplied.",
            f"--- Target File Imports (demo-shop/src/demo_shop/services/checkout_service.py) ---\n```python\n{checkout_imports}\n```",
            f"--- Target Class Init & Method Source (demo-shop/src/demo_shop/services/checkout_service.py) ---\n```python\n{checkout_method}\n```",
            "--- Observed Failure Message & Failing Business Invariant ---\n"
            "- Failing Endpoint Trigger: POST /api/v1/checkout\n"
            "- Observed HTTP Status: 500 Internal Server Error\n"
            "- Observed Failure Payload:\n"
            '  {"error_code": "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL", "message": "Internal invoice calculation failure: computed discount 2400.00 exceeds cart subtotal 1200.00. Financial ledger integrity violated.", "discount_amount": "2400.00", "subtotal": "1200.00", "violated_invariant": "discount_amount <= subtotal"}\n'
            "- Failing Business Invariants:\n"
            "  1. discount_amount <= subtotal (computed discount 2400.00 exceeded cart subtotal 1200.00)\n"
            "  2. discount_amount >= Decimal(\"0.00\") and taxable_base = subtotal - discount_amount >= Decimal(\"0.00\")",
        ]

        supplied_files_lines: Dict[str, List[int]] = {
            "demo-shop/src/demo_shop/services/checkout_service.py": checkout_lines,
        }
        supplied_symbols: Set[str] = {
            "CheckoutService.__init__",
            "CheckoutService.process_checkout",
            "CouponService.get_and_validate_coupon",
            "CartRepository.get_active_cart_for_user",
            "ProductRepository.get_by_id",
            "OrderRepository.create_order",
            "OrderRepository.add_order_item",
            "OrderRepository.get_by_id",
            "CheckoutService.format_order_response",
            "DemoShopSettings.bug_mode",
            "DemoShopSettings.tax_rate",
        }
        allowed_refs: List[str] = [
            "checkout_service.py",
            "CheckoutService.process_checkout",
            "POST /api/v1/checkout",
            "HTTP 500",
            "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
            "discount_amount <= subtotal",
            "Observed Failure Message",
            "Failing Business Invariant",
            "target imports",
            "CouponService.get_and_validate_coupon",
            "OrderRepository",
        ]
        artifacts_summary: Dict[str, Any] = {
            "target_file": "demo-shop/src/demo_shop/services/checkout_service.py",
            "target_lines": checkout_lines,
            "condition": condition.value,
        }

        sections = list(cond_a_sections)

        # --- Condition A+ & Condition A+ V2: Compact Runtime-Grounded Evidence ---
        if condition in (EvidenceCondition.CONDITION_A_PLUS, EvidenceCondition.CONDITION_A_PLUS_V2):
            is_v2 = condition == EvidenceCondition.CONDITION_A_PLUS_V2
            if is_v2:
                sections[0] = "=== CONDITION A+ V2: AST-VERIFIED TARGET & COMPACT RUNTIME EVIDENCE ==="
            sections[1] = (
                "- Target File: demo-shop/src/demo_shop/services/checkout_service.py\n"
                "- Target Method: CheckoutService.process_checkout (lines 81-207)\n"
                "- Function Signature: async def process_checkout(self, user_id: int) -> OrderResponse\n"
                f"- Source Revision: {source_revision}\n"
                f"- File SHA-256: {checkout_sha}\n"
                "- Scope Note: "
                + (
                    "Condition A+ V2 provides AST-verified cleanroom target source (retaining all executable control flow), "
                    "the documented coupon contract (`discount_type`, `discount_value`), observed runtime execution values (`FLAT200`), "
                    "ReplaySmith Necessity/regression evidence, and source provenance mappings. Uninvoked sibling helpers and unrelated modules are excluded."
                    if is_v2
                    else "Condition A+ augments the target method with only the documented coupon contract (`discount_type`, `discount_value`), observed runtime execution values (`FLAT200`), and relevant ReplaySmith Necessity/regression artifacts. Uninvoked sibling helpers and unrelated modules are excluded."
                )
            )
            ap_secs, ap_files, ap_syms, ap_refs, ap_meta = cls._build_a_plus_sections(
                root=root,
                demo_src=demo_src,
                checkout_sha=checkout_sha,
                source_revision=source_revision,
                extraction_res=extraction_res,
                is_v2=is_v2,
            )
            sections.extend(ap_secs)
            supplied_files_lines.update(ap_files)
            supplied_symbols.update(ap_syms)
            allowed_refs.extend(ap_refs)
            artifacts_summary.update(ap_meta)

        # --- Condition B: Target + Dependency Context ---
        if condition in (EvidenceCondition.CONDITION_B, EvidenceCondition.CONDITION_C):
            coupon_model_text = (demo_src / "models" / "coupon.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            coupon_schema_text = (demo_src / "schemas" / "coupon.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            order_model_text = (demo_src / "models" / "order.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            cart_model_text = (demo_src / "models" / "cart.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            order_schema_text = (demo_src / "schemas" / "order.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            coupon_service_text = (demo_src / "services" / "coupon_service.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            checkout_route_text = (demo_src / "api" / "routes" / "checkout.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            coupons_route_text = (demo_src / "api" / "routes" / "coupons.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            cart_route_text = (demo_src / "api" / "routes" / "cart.py").read_text(encoding="utf-8").replace("\r\n", "\n")
            order_repo_text = (demo_src / "repositories" / "order_repo.py").read_text(encoding="utf-8").replace("\r\n", "\n")

            sections.extend([
                "=== CONDITION B: DEPENDENCY CODE, DATA MODELS, & ESTABLISHED CONTRACTS ===",
                "--- B1. Coupon Data Model & Schemas (SOURCE EVIDENCE) ---\n"
                "# demo-shop/src/demo_shop/models/coupon.py\n```python\n"
                + _number_lines(coupon_model_text, 1, 48)
                + "\n```\n\n# demo-shop/src/demo_shop/schemas/coupon.py\n```python\n"
                + _number_lines(coupon_schema_text, 1, 46)
                + "\n```",
                "--- B2. Cart, Order Data Models & Schemas (SOURCE EVIDENCE) ---\n"
                "# demo-shop/src/demo_shop/models/cart.py (Cart & CartItem core fields/constraints)\n```python\n"
                + _number_lines(cart_model_text, 15, 24)
                + "\n...\n"
                + _number_lines(cart_model_text, 49, 77)
                + "\n```\n\n# demo-shop/src/demo_shop/models/order.py (Order header & check constraints)\n```python\n"
                + _number_lines(order_model_text, 15, 35)
                + "\n```\n\n# demo-shop/src/demo_shop/schemas/order.py (OrderResponse)\n```python\n"
                + _number_lines(order_schema_text, 22, 36)
                + "\n```",
                "--- B3. Coupon Service Methods (SOURCE EVIDENCE) ---\n"
                "# demo-shop/src/demo_shop/services/coupon_service.py\n```python\n"
                + _number_lines(coupon_service_text, 1, 114)
                + "\n```",
                "--- B4. Callers & Downstream Callees (SOURCE EVIDENCE) ---\n"
                "# Caller: demo-shop/src/demo_shop/api/routes/checkout.py\n```python\n"
                + _number_lines(checkout_route_text, 15, 35)
                + "\n```\n\n# Caller: demo-shop/src/demo_shop/api/routes/coupons.py\n```python\n"
                + _number_lines(coupons_route_text, 31, 48)
                + "\n```\n\n# Caller: demo-shop/src/demo_shop/api/routes/cart.py\n```python\n"
                + _number_lines(cart_route_text, 121, 139)
                + "\n```\n\n# Callee: demo-shop/src/demo_shop/repositories/order_repo.py\n```python\n"
                + _number_lines(order_repo_text, 38, 83)
                + "\n```",
                "--- B5. Data Types, Value Semantics, & Established Contracts (SEPARATING SOURCE EVIDENCE FROM INFERENCE) ---\n"
                "[Directly Established by Supplied Repository Code]\n"
                "- Currency amounts (`subtotal`, `discount_amount`, `discount_value`, `tax_amount`, `total_amount`) use `Decimal` / `Numeric(10, 2)`.\n"
                "- `Coupon.discount_type` is defined as `\"percentage\"` or `\"fixed_amount\"` (`models/coupon.py:22`).\n"
                "- `CouponService.get_and_validate_coupon(code, subtotal)` only verifies existence (HTTP 404), `is_currently_valid()` (HTTP 400), and `subtotal >= coupon.min_purchase_amount` (HTTP 400). It returns the `Coupon` ORM entity unmodified and performs NO discount calculation (`coupon_service.py:28-52`).\n"
                "- `CouponService.calculate_discount(coupon, subtotal)` establishes the repository semantics (`coupon_service.py:54-71`):\n"
                "  * When `discount_type == \"percentage\"`: `(subtotal * coupon.discount_value) / Decimal(\"100.00\")`, bounded by `coupon.max_discount_amount` if present.\n"
                "  * When `discount_type == \"fixed_amount\"`: `min(subtotal, coupon.discount_value)`.\n"
                "- `Order` table constraints (`models/order.py:19-24`) require `subtotal >= 0`, `discount_amount >= 0`, `tax_amount >= 0`, `total_amount >= 0`.\n"
                "[Requires Runtime / Workflow Observation (Not in Static Dependency Code Alone)]\n"
                "- Specific runtime cart items, specific coupon code/fields active during the failing request, and runtime configuration (`settings.bug_mode`, `settings.tax_rate`) are NOT observed in Condition B alone.",
            ])

            supplied_files_lines.update({
                "demo-shop/src/demo_shop/models/coupon.py": list(range(1, 49)),
                "demo-shop/src/demo_shop/schemas/coupon.py": list(range(1, 47)),
                "demo-shop/src/demo_shop/models/cart.py": list(range(15, 25)) + list(range(49, 78)),
                "demo-shop/src/demo_shop/models/order.py": list(range(15, 36)),
                "demo-shop/src/demo_shop/schemas/order.py": list(range(22, 37)),
                "demo-shop/src/demo_shop/services/coupon_service.py": list(range(1, 115)),
                "demo-shop/src/demo_shop/api/routes/checkout.py": list(range(15, 36)),
                "demo-shop/src/demo_shop/api/routes/coupons.py": list(range(31, 49)),
                "demo-shop/src/demo_shop/api/routes/cart.py": list(range(121, 140)),
                "demo-shop/src/demo_shop/repositories/order_repo.py": list(range(38, 84)),
            })
            supplied_symbols.update({
                "Coupon.is_currently_valid",
                "Coupon.discount_type",
                "Coupon.discount_value",
                "Coupon.min_purchase_amount",
                "Coupon.max_discount_amount",
                "Coupon.is_active",
                "CouponService.list_active_coupons",
                "CouponService.get_and_validate_coupon",
                "CouponService.calculate_discount",
                "CouponService.validate_coupon",
                "CouponService.apply_coupon_to_cart",
                "Order.subtotal",
                "Order.discount_amount",
                "Order.tax_amount",
                "Order.total_amount",
                "Cart.applied_coupon_code",
                "CartItem.total_price",
                "CouponValidateRequest",
                "CouponValidationResponse",
                "OrderResponse",
            })
            allowed_refs.extend([
                "models/coupon.py",
                "schemas/coupon.py",
                "models/order.py",
                "models/cart.py",
                "schemas/order.py",
                "services/coupon_service.py",
                "coupon_service.py",
                "routes/checkout.py",
                "routes/coupons.py",
                "routes/cart.py",
                "repositories/order_repo.py",
                "order_repo.py",
                "CouponService.calculate_discount",
                "CouponService.validate_coupon",
                "CouponService.apply_coupon_to_cart",
                "POST /api/v1/coupons/validate",
                "POST /api/v1/cart/apply-coupon",
            ])
            artifacts_summary["dependency_files"] = sorted(supplied_files_lines.keys())

        # --- Condition C: Full ReplaySmith Evidence ---
        if condition == EvidenceCondition.CONDITION_C:
            orig_wf_text, min_wf_text = _extract_cleanroom_workflow(root)
            loc_report_text = _extract_cleanroom_localization_report(root)
            reg_sha, reg_excerpt = _extract_regression_assertions(root)

            necessity_doc = {
                "necessity_report_id": "nec_report_bug001",
                "workflow_id": "4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
                "failure_fingerprint": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
                "failure_category": "BUSINESS_LOGIC_INVARIANT",
                "classifications": {
                    "SETUP_INTERACTIONS": [0, 1, 2],
                    "TRIGGER_INTERACTIONS": [3],
                    "SYMPTOM_INTERACTIONS": [4],
                },
                "trigger_detail": "Step 3: POST /api/v1/cart/apply-coupon body={'code': 'FLAT200'} returned HTTP 200.",
                "symptom_detail": "Step 4: POST /api/v1/checkout returned HTTP 500 (INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL).",
            }

            runtime_obs_doc = {
                "cart_items": [
                    {"product_id": 1, "name": "Mechanical Keyboard", "unit_price": "1000.00", "quantity": 1},
                    {"product_id": 4, "name": "Desk Mat Mousepad", "unit_price": "200.00", "quantity": 1},
                ],
                "cart_subtotal": "1200.00",
                "applied_coupon_entity": {
                    "code": "FLAT200",
                    "discount_type": "fixed_amount",
                    "discount_value": "200.00",
                    "min_purchase_amount": "1000.00",
                    "max_discount_amount": None,
                    "is_active": True,
                },
                "prior_step_validate_response": {
                    "endpoint": "POST /api/v1/coupons/validate",
                    "request": {"code": "FLAT200", "subtotal": "1200.00"},
                    "status": 200,
                    "response_discount_amount": "200.00",
                },
                "checkout_runtime_environment": {
                    "settings.tax_rate": "0.05",
                    "settings.bug_mode": True,
                    "observed_computed_discount_amount": "2400.00",
                    "observed_http_status": 500,
                },
            }

            env_doc = {
                "base_source_revision": source_revision,
                "checkout_service_sha256": checkout_sha,
                "synthesized_regression_test_file": "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
                "synthesized_regression_test_sha256": reg_sha,
                "runtime_stack": "Python 3.13, FastAPI, SQLAlchemy AsyncSession, Decimal Numeric(10, 2)",
            }

            sections.extend([
                "=== CONDITION C: FULL REPLAYSMITH DYNAMIC, NECESSITY, LOCALIZATION, & RUNTIME EVIDENCE ===",
                f"--- C1. Original Captured Workflow (Sanitized) ---\n```json\n{orig_wf_text}\n```",
                f"--- C2. ReplayDD Minimized Workflow (min_wf_demoshop_bug001) ---\n```json\n{min_wf_text}\n```",
                f"--- C3. Failure Signature & Necessity Map (nec_report_bug001) ---\n```json\n{json.dumps(necessity_doc, indent=2)}\n```",
                f"--- C4. Fault Localization Report (loc_98eef7eb6a39) ---\n```json\n{loc_report_text}\n```",
                f"--- C5. Exact Synthesized Regression Assertions ({reg_sha[:12]}...) ---\n```python\n{reg_excerpt}\n```",
                f"--- C6. Observed Runtime Values During Failing Execution ---\n```json\n{json.dumps(runtime_obs_doc, indent=2)}\n```",
                f"--- C7. Source Revision & Environment Metadata ---\n```json\n{json.dumps(env_doc, indent=2)}\n```",
            ])

            supplied_files_lines[
                "storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py"
            ] = list(range(218, 318))
            allowed_refs.extend([
                "4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
                "wf-coupon-001",
                "wf_demoshop_bug001",
                "min_wf_demoshop_bug001",
                "nec_report_bug001",
                "loc_98eef7eb6a39",
                "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
                "flat200",
                "replaydd",
                "necessity map",
                "localization",
                "test_regression_4e25e5bb",
                "synth_a19f00f2eb",
                "runtime values",
                "step 8",
                "step 9",
                "step 3",
                "step 4",
            ])
            artifacts_summary["replaysmith_artifacts"] = [
                "WF-COUPON-001",
                "min_wf_demoshop_bug001",
                "nec_report_bug001",
                "loc_98eef7eb6a39",
                "synth-a19f00f2eb",
            ]

        context_text = "\n\n".join(sections)
        verify_no_ground_truth_leak(context_text)
        if condition in (EvidenceCondition.CONDITION_A_PLUS, EvidenceCondition.CONDITION_A_PLUS_V2):
            verify_a_plus_exclusions(context_text)

        user_prompt = (
            f"Analyze the failing software behavior under Evidence Condition {condition.value} and return ONLY the structured JSON diagnosis schema.\n"
            "Remember: DIAGNOSTIC-ONLY MODE. Do not output patches, unified diffs, or code edits. Clearly cite supplied references and state any missing evidence.\n\n"
            + context_text
        )
        verify_no_ground_truth_leak(user_prompt)
        if condition in (EvidenceCondition.CONDITION_A_PLUS, EvidenceCondition.CONDITION_A_PLUS_V2):
            verify_a_plus_exclusions(user_prompt)

        sys_sha = _sha256_text(cls.SYSTEM_PROMPT)
        user_sha = _sha256_text(user_prompt)
        ctx_sha = _sha256_text(context_text)
        comb_sha = _sha256_text(cls.SYSTEM_PROMPT + "\n---\n" + user_prompt)

        cond_labels = {
            EvidenceCondition.CONDITION_A: "Target-only context",
            EvidenceCondition.CONDITION_A_PLUS: "Compact runtime-grounded evidence",
            EvidenceCondition.CONDITION_A_PLUS_V2: "AST-verified target plus compact runtime-grounded evidence",
            EvidenceCondition.CONDITION_B: "Target plus dependency context",
            EvidenceCondition.CONDITION_C: "Full ReplaySmith evidence",
        }

        cleanroom_ok = extraction_res.ast_preserved if extraction_res is not None else True

        return EvidencePackage(
            condition=condition,
            condition_label=cond_labels[condition],
            source_revision=source_revision,
            system_prompt=cls.SYSTEM_PROMPT,
            user_prompt=user_prompt,
            context_text=context_text,
            system_prompt_sha256=sys_sha,
            user_prompt_sha256=user_sha,
            context_sha256=ctx_sha,
            combined_prompt_sha256=comb_sha,
            estimated_tokens=_estimate_tokens(cls.SYSTEM_PROMPT + "\n" + user_prompt),
            supplied_files_lines=supplied_files_lines,
            supplied_symbols=sorted(supplied_symbols),
            allowed_source_references=allowed_refs,
            cleanroom_verified=cleanroom_ok,
            supplied_artifacts_summary=artifacts_summary,
        )
