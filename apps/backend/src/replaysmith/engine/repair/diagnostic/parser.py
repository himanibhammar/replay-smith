"""Strict typed parser and evidence-reference auditor for CODE_UNDERSTANDING_DIAGNOSTIC responses."""

import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, ValidationError

from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticResponse,
    EvidencePackage,
    EvidenceReferenceAudit,
)
from replaysmith.engine.repair.edits import StructuredResponseParser

FORBIDDEN_PATCH_TOP_LEVEL_KEYS: Set[str] = {
    "edit",
    "edits",
    "patch",
    "patches",
    "diff",
    "unified_diff",
    "replacement_source",
    "expected_source_snippet",
    "anchor_source_snippet",
    "operation",
    "operations",
    "shell",
    "shell_command",
    "command",
    "commands",
}

REQUIRED_TOP_LEVEL_KEYS: Tuple[str, ...] = (
    "observed_facts",
    "data_flow_analysis",
    "candidate_root_causes",
    "primary_diagnosis",
    "business_contract_analysis",
    "missing_evidence",
    "decision",
)

_PY_FILE_RE = re.compile(r"([a-zA-Z0-9_./\\-]+\.py)(?::(\d+)(?:-(\d+))?)?")
_LINE_ONLY_RE = re.compile(r"\blines?\s+(\d+)(?:\s*[-–to]+\s*(\d+))?", re.IGNORECASE)
_SYMBOL_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]*\.[a-z_][A-Za-z0-9_]*)\b")
_DIFF_MARKER_RE = re.compile(r"(^|\n)---\s+a/.*\n\+\+\+\s+b/", re.MULTILINE)


class DiagnosticParseResult(BaseModel):
    """Typed result of parsing and validating a raw diagnostic model output."""

    success: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    parsed: Optional[DiagnosticResponse] = None
    raw_json_obj: Optional[Dict[str, Any]] = None


def _contains_forbidden_diff_text(data: Dict[str, Any]) -> Optional[str]:
    """Detect unified-diff or patch payloads embedded inside string fields."""
    serialized = json.dumps(data, ensure_ascii=False)
    if _DIFF_MARKER_RE.search(serialized):
        return "Response contains unified diff headers (`--- a/` / `+++ b/`), which are forbidden in diagnostic mode."
    if "@@ -" in serialized and " +" in serialized and "@@" in serialized:
        return "Response contains unified diff hunk markers (`@@`), which are forbidden in diagnostic mode."
    return None


def _find_invalid_confidence(data: Dict[str, Any]) -> Optional[str]:
    """Inspect confidence values prior to Pydantic validation to surface explicit error codes."""
    checks: List[Tuple[str, Any]] = []
    for idx, item in enumerate(data.get("observed_facts") or []):
        if isinstance(item, dict) and "confidence" in item:
            checks.append((f"observed_facts[{idx}].confidence", item.get("confidence")))
    for idx, item in enumerate(data.get("candidate_root_causes") or []):
        if isinstance(item, dict) and "confidence" in item:
            checks.append((f"candidate_root_causes[{idx}].confidence", item.get("confidence")))
    pd = data.get("primary_diagnosis")
    if isinstance(pd, dict) and "confidence" in pd:
        checks.append(("primary_diagnosis.confidence", pd.get("confidence")))

    for path, val in checks:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return f"Invalid confidence type at '{path}': expected float in [0.0, 1.0], got {type(val).__name__} ({val!r})."
        num = float(val)
        if math.isnan(num) or math.isinf(num) or num < 0.0 or num > 1.0:
            return f"Confidence out of range at '{path}': expected [0.0, 1.0], got {val!r}."
    return None


class DiagnosticResponseParser:
    """Strictly extracts and validates DiagnosticResponse without patching or fixing invalid output."""

    @classmethod
    def parse(
        cls,
        raw_content: Optional[str] = None,
        structured_data: Optional[Dict[str, Any]] = None,
    ) -> DiagnosticParseResult:
        """Parse and validate model response into DiagnosticResponse."""
        data: Optional[Dict[str, Any]] = None

        # Reject raw non-JSON diff replies immediately before JSON stripping
        if raw_content and _DIFF_MARKER_RE.search(raw_content):
            return DiagnosticParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message="Model output contains unified diff headers; patches are forbidden in diagnostic mode.",
            )

        if isinstance(structured_data, dict) and "raw_json" not in structured_data:
            data = structured_data
        elif raw_content is not None:
            text_stripped = raw_content.strip()
            if not text_stripped:
                return DiagnosticParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message="Model returned an empty response.",
                )
            cleaned = StructuredResponseParser._strip_markdown_fences(text_stripped)
            try:
                loaded = json.loads(cleaned)
                if isinstance(loaded, dict):
                    data = loaded
                else:
                    return DiagnosticParseResult(
                        success=False,
                        error_code="MALFORMED_JSON",
                        error_message=f"Expected a JSON object, got {type(loaded).__name__}.",
                    )
            except json.JSONDecodeError as exc:
                return DiagnosticParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message=f"Invalid JSON in diagnostic response: {exc}",
                )
        else:
            return DiagnosticParseResult(
                success=False,
                error_code="MALFORMED_JSON",
                error_message="No raw content or structured JSON object supplied.",
            )

        # Check forbidden edit / patch keys anywhere at top level
        forbidden_present = sorted(set(data.keys()) & FORBIDDEN_PATCH_TOP_LEVEL_KEYS)
        if forbidden_present:
            return DiagnosticParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=f"Forbidden patch/edit field(s) present: {forbidden_present}",
                raw_json_obj=data,
            )

        diff_err = _contains_forbidden_diff_text(data)
        if diff_err:
            return DiagnosticParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=diff_err,
                raw_json_obj=data,
            )

        missing = [k for k in REQUIRED_TOP_LEVEL_KEYS if k not in data]
        if missing:
            return DiagnosticParseResult(
                success=False,
                error_code="MISSING_REQUIRED_FIELDS",
                error_message=f"Missing required diagnostic field(s): {missing}",
                raw_json_obj=data,
            )

        conf_err = _find_invalid_confidence(data)
        if conf_err:
            return DiagnosticParseResult(
                success=False,
                error_code="INVALID_CONFIDENCE",
                error_message=conf_err,
                raw_json_obj=data,
            )

        try:
            parsed = DiagnosticResponse.model_validate(data)
        except ValidationError as exc:
            err_msg = str(exc)
            lower_msg = err_msg.lower()
            if "field required" in lower_msg or "missing" in lower_msg:
                code = "MISSING_REQUIRED_FIELDS"
            elif "confidence" in lower_msg:
                code = "INVALID_CONFIDENCE"
            elif "extra inputs are not permitted" in lower_msg:
                code = "UNEXPECTED_EXTRA_FIELDS"
            else:
                code = "SCHEMA_VALIDATION_FAILED"
            return DiagnosticParseResult(
                success=False,
                error_code=code,
                error_message=err_msg[:800],
                raw_json_obj=data,
            )

        return DiagnosticParseResult(
            success=True,
            parsed=parsed,
            raw_json_obj=data,
        )


def _match_supplied_file(cited_file: str, supplied_map: Dict[str, Set[int]]) -> Optional[str]:
    """Match a cited file path or basename against supplied files in an EvidencePackage."""
    norm = cited_file.replace("\\", "/").lstrip("./").strip()
    if norm in supplied_map:
        return norm
    for k in supplied_map:
        if k.endswith("/" + norm) or norm.endswith("/" + k) or k.split("/")[-1] == norm.split("/")[-1] and "/" not in norm:
            return k
    return None


class EvidenceReferenceValidator:
    """Checks whether references cited by a diagnosis were actually supplied in the EvidencePackage."""

    @classmethod
    def audit(
        cls,
        response: DiagnosticResponse,
        evidence_package: EvidencePackage,
    ) -> EvidenceReferenceAudit:
        supplied_lines: Dict[str, Set[int]] = {
            k: set(v) for k, v in evidence_package.supplied_files_lines.items()
        }
        supplied_symbols: Set[str] = set(evidence_package.supplied_symbols)
        allowed_lower = [r.lower() for r in evidence_package.allowed_source_references]

        # Track file->lines map including all suffix keys for robust lookup
        valid_refs: List[str] = []
        invented_refs: List[str] = []
        unsupported_claims: List[str] = []
        total_checked = 0

        references_to_check: List[Tuple[str, str]] = []
        for idx, fact in enumerate(response.observed_facts):
            references_to_check.append((f"observed_facts[{idx}]", fact.source_reference))
        references_to_check.append(("primary_diagnosis.location", response.primary_diagnosis.location))
        for idx, cause in enumerate(response.candidate_root_causes):
            references_to_check.append((f"candidate_root_causes[{idx}].location", cause.location))

        for label, ref_text in references_to_check:
            total_checked += 1
            ref_clean = ref_text.strip()
            ref_lower = ref_clean.lower()

            # 1. Extract explicit python file references (+ optional line / span)
            py_matches = _PY_FILE_RE.findall(ref_clean)
            matched_any_file = False
            local_invented = False

            for py_path, l1_str, l2_str in py_matches:
                matched_key = _match_supplied_file(py_path, supplied_lines)
                if matched_key is None:
                    invented_refs.append(f"{label}: cites file '{py_path}' not present in {evidence_package.condition.value}")
                    local_invented = True
                else:
                    matched_any_file = True
                    if l1_str:
                        l1 = int(l1_str)
                        l2 = int(l2_str) if l2_str else l1
                        allowed_set = supplied_lines[matched_key]
                        # If none of the cited range lines were supplied in this condition, flag it
                        if allowed_set and not any(ln in allowed_set for ln in range(min(l1, l2), max(l1, l2) + 1)):
                            invented_refs.append(
                                f"{label}: cites unsupplied/omitted line(s) {l1}"
                                + (f"-{l2}" if l2_str else "")
                                + f" in '{matched_key}'"
                            )
                            local_invented = True

            # 2. Extract standalone symbol references like Class.method
            sym_matches = _SYMBOL_RE.findall(ref_clean)
            for sym in sym_matches:
                # Ignore standard-library / FastAPI scalar attribute expressions
                if sym.startswith(("settings.", "coupon.", "cart.", "item.", "order.", "product.", "req.", "data_")):
                    continue
                cls_part = sym.split(".", 1)[0]
                if cls_part in {"Decimal", "HTTP", "APIResponse", "CONDITION_A", "CONDITION_A_PLUS", "CONDITION_A_PLUS_V2", "CONDITION_B", "CONDITION_C"}:
                    continue
                if re.match(r"^[A-Z]\d+$", cls_part):
                    continue
                if sym not in supplied_symbols:
                    invented_refs.append(
                        f"{label}: cites symbol '{sym}' not in supplied {evidence_package.condition.value} symbols"
                    )
                    local_invented = True

            # 3. Line-only citations without file path when fact references line N
            if not py_matches:
                line_only = _LINE_ONLY_RE.findall(ref_clean)
                if line_only:
                    all_supplied_nums: Set[int] = set().union(*supplied_lines.values()) if supplied_lines else set()
                    for l1s, l2s in line_only:
                        a, b = int(l1s), int(l2s) if l2s else int(l1s)
                        if all_supplied_nums and not any(ln in all_supplied_nums for ln in range(min(a, b), max(a, b) + 1)):
                            invented_refs.append(f"{label}: cites line {l1s}{'-' + l2s if l2s else ''} not present in supplied code")
                            local_invented = True
                        else:
                            matched_any_file = True

            # 4. Check non-file references (HTTP payload, invariant, workflow/localization/regression artifact refs)
            if not local_invented:
                if matched_any_file or sym_matches and all(s in supplied_symbols for s in sym_matches):
                    valid_refs.append(f"{label}: {ref_clean}")
                elif any(token in ref_lower for token in allowed_lower):
                    valid_refs.append(f"{label}: {ref_clean}")
                else:
                    invented_refs.append(f"{label}: ungrounded or unverifiable reference '{ref_clean}'")
                    unsupported_claims.append(f"{label} lacks verifiable source_reference in {evidence_package.condition.value}: '{ref_clean}'")

        # 5. Semantic unsupported claim checks on observed_facts and candidate_root_causes
        if evidence_package.condition.value in ("CONDITION_A", "CONDITION_A_PLUS", "CONDITION_A_PLUS_V2"):
            # In Condition A and A+, CouponService method bodies / calculate_discount were NOT supplied
            for idx, fact in enumerate(response.observed_facts):
                fl = fact.fact.lower()
                if "calculate_discount" in fl and "calculate_discount" not in evidence_package.context_text.lower():
                    unsupported_claims.append(
                        f"observed_facts[{idx}] references 'calculate_discount' which was not supplied in {evidence_package.condition.value}."
                    )

        for idx, fact in enumerate(response.observed_facts):
            fl = fact.fact.lower()
            if "get_and_validate_coupon" in fl and ("computes discount" in fl or "calculates discount" in fl or "returns discount_amount" in fl):
                unsupported_claims.append(
                    f"observed_facts[{idx}] falsely claims CouponService.get_and_validate_coupon computes or returns discount_amount."
                )

        # Count substantive contradicting evidence entries across candidate_root_causes
        contradicting_count = sum(len(c.contradicting_evidence) for c in response.candidate_root_causes)

        return EvidenceReferenceAudit(
            total_references_checked=total_checked,
            valid_references=valid_refs,
            invented_references=invented_refs,
            unsupported_claims=unsupported_claims,
            contradicting_evidence_count=contradicting_count,
            all_references_grounded=(len(invented_refs) == 0 and len(unsupported_claims) == 0),
        )
