"""Context retrieval subsystem aggregating ranked, budgeted evidence and source code."""

import hashlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from replaysmith.engine.repair.models import RepairContext
from replaysmith.engine.repair.repository_intelligence.models import (
    ContextItemType,
    RetrievedContext,
    RetrievedContextItem,
    SymbolDefinition,
    SymbolType,
)
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer

logger = logging.getLogger("replaysmith.repair.intelligence.retriever")


def _estimate_tokens(text: str) -> int:
    """Rough estimation of token count (~4 characters per token)."""
    return max(1, len(text) // 4)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _build_class_skeleton(cls_sym: SymbolDefinition, class_methods: List[SymbolDefinition]) -> str:
    """Return a concise outline of class attributes/methods without duplicating method bodies."""
    cls_lines = cls_sym.source_code.splitlines()
    header = cls_lines[0] if cls_lines else f"class {cls_sym.name}:"
    parts = [header]
    if cls_sym.docstring:
        parts.append(f'    """{cls_sym.docstring}"""')
    for m in class_methods:
        if m.name.endswith(".__init__"):
            parts.append(m.source_code)
        elif m.signature:
            parts.append(f"    {m.signature}  # lines {m.start_line}-{m.end_line}")
    return "\n".join(parts)


class ContextRetriever:
    """Retrieves and budgets repository symbols and upstream failure evidence."""

    def __init__(
        self,
        indexer: RepositoryIndexer,
        token_budget: int = 4000,
    ) -> None:
        self.indexer = indexer
        self.token_budget = token_budget

    def retrieve_context(
        self,
        target_location: str,
        context: Optional[RepairContext] = None,
        source_revision: str = "main",
    ) -> RetrievedContext:
        """Collect, rank, and budget code context and upstream failure evidence."""
        self.indexer.index()
        raw_items: List[RetrievedContextItem] = []

        # Parse target location (e.g., "demo_shop/services/checkout_service.py:134")
        file_part = target_location
        line_num = 1
        if ":" in target_location:
            parts = target_location.split(":")
            file_part = parts[0].strip()
            try:
                line_num = int(parts[1].strip())
            except ValueError:
                line_num = 1

        # 1. Suspicious function & primary file path resolution
        suspicious_sym = self.indexer.find_symbol_at_line(file_part, line_num)
        primary_rel_path = suspicious_sym.file_path if suspicious_sym else file_part
        anchored_contexts: List[Dict[str, Any]] = []
        baseline_snapshots: Dict[str, Dict[str, Any]] = {}

        def _capture_snapshot_for_rel(rel_p: str) -> Optional[Tuple[bytes, str]]:
            full_p = (self.indexer.root_dir / rel_p).resolve()
            if not full_p.exists() or not full_p.is_file():
                return None
            raw_b = full_p.read_bytes()
            norm_s = raw_b.decode("utf-8", errors="replace").replace("\r\n", "\n")
            f_sha = hashlib.sha256(raw_b).hexdigest()
            baseline_snapshots.setdefault(
                rel_p,
                {
                    "file_path": rel_p,
                    "file_sha256": f_sha,
                    "source_revision": source_revision,
                    "snippet_hashes": {},
                },
            )
            return raw_b, norm_s

        # 1a. Exact anchored source snippet around target line
        snap_res = _capture_snapshot_for_rel(primary_rel_path)
        if snap_res is not None:
            _, norm_text = snap_res
            lines_list = norm_text.splitlines()
            sym_start = suspicious_sym.start_line if suspicious_sym else max(1, line_num - 15)
            sym_end = suspicious_sym.end_line if suspicious_sym else min(len(lines_list), line_num + 25)
            anchor_start = max(sym_start, line_num - 12)
            anchor_end = min(sym_end, line_num + 30)
            exact_snippet = "\n".join(lines_list[anchor_start - 1 : anchor_end])
            numbered_snippet = "\n".join(
                f"{ln}: {lines_list[ln - 1]}"
                for ln in range(anchor_start, anchor_end + 1)
                if 1 <= ln <= len(lines_list)
            )
            snip_sha = _sha256_text(exact_snippet)
            file_sha = baseline_snapshots[primary_rel_path]["file_sha256"]
            baseline_snapshots[primary_rel_path]["snippet_hashes"][snip_sha] = exact_snippet

            anchor_entry = {
                "file_path": primary_rel_path,
                "symbol_name": suspicious_sym.name if suspicious_sym else "",
                "start_line": anchor_start,
                "end_line": anchor_end,
                "source_revision": source_revision,
                "file_sha256": file_sha,
                "snippet_sha256": snip_sha,
                "exact_source_snippet": exact_snippet,
                "numbered_source_lines": numbered_snippet,
                "full_function_context": suspicious_sym.source_code if suspicious_sym else "",
            }
            anchored_contexts.append(anchor_entry)

            # 1b. Imports header of primary file
            first_sym_line = min(
                (s.start_line for s in self.indexer._symbols_by_file.get(primary_rel_path, [])),
                default=1,
            )
            if first_sym_line > 1:
                import_lines = [l for l in lines_list[: first_sym_line - 1] if l.strip()]
                if import_lines:
                    import_text = "\n".join(import_lines[:35])
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"imports_{primary_rel_path}",
                            item_type=ContextItemType.IMPORT_CONTEXT,
                            file_path=primary_rel_path,
                            start_line=1,
                            end_line=first_sym_line - 1,
                            content=import_text,
                            relevance_score=0.89,
                            inclusion_reason=f"Top-level imports and dependencies in '{primary_rel_path}'.",
                            estimated_tokens=_estimate_tokens(import_text),
                        )
                    )

        if suspicious_sym:
            raw_items.append(
                RetrievedContextItem(
                    item_id=f"suspicious_fn_{suspicious_sym.name}",
                    item_type=ContextItemType.SUSPICIOUS_FUNCTION,
                    file_path=suspicious_sym.file_path,
                    start_line=suspicious_sym.start_line,
                    end_line=suspicious_sym.end_line,
                    content=suspicious_sym.source_code,
                    relevance_score=1.0,
                    inclusion_reason=f"Directly suspicious symbol enclosing target line {line_num}.",
                    estimated_tokens=_estimate_tokens(suspicious_sym.source_code),
                )
            )

        # 2. Concise containing class outline (avoid duplicating suspicious_sym full body)
        if suspicious_sym and suspicious_sym.parent_symbol:
            parent_classes = self.indexer.find_symbols_by_name(suspicious_sym.parent_symbol)
            for cls_sym in parent_classes:
                if cls_sym.symbol_type == SymbolType.CLASS and cls_sym.file_path == suspicious_sym.file_path:
                    class_methods = [
                        s for s in self.indexer._symbols_by_file.get(cls_sym.file_path, [])
                        if s.parent_symbol == cls_sym.name and s.symbol_type == SymbolType.METHOD
                    ]
                    skeleton = _build_class_skeleton(cls_sym, class_methods)
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"containing_class_{cls_sym.name}",
                            item_type=ContextItemType.CONTAINING_CLASS,
                            file_path=cls_sym.file_path,
                            start_line=cls_sym.start_line,
                            end_line=cls_sym.end_line,
                            content=skeleton,
                            relevance_score=0.68,
                            inclusion_reason=f"Outline of enclosing class '{cls_sym.name}' (attributes and signatures).",
                            estimated_tokens=_estimate_tokens(skeleton),
                        )
                    )
        elif not suspicious_sym:
            classes = self.indexer.find_classes_in_file(file_part)
            for cls_sym in classes[:1]:
                raw_items.append(
                    RetrievedContextItem(
                        item_id=f"file_class_{cls_sym.name}",
                        item_type=ContextItemType.CONTAINING_CLASS,
                        file_path=cls_sym.file_path,
                        start_line=cls_sym.start_line,
                        end_line=cls_sym.end_line,
                        content=cls_sym.source_code,
                        relevance_score=0.85,
                        inclusion_reason=f"Class in target file '{file_part}'.",
                        estimated_tokens=_estimate_tokens(cls_sym.source_code),
                    )
                )

        # 3. Callers
        if suspicious_sym:
            callers = self.indexer.find_callers(suspicious_sym.name)
            for c_rel in callers[:2]:
                for caller_sym in self.indexer.find_symbols_by_name(c_rel.source_symbol):
                    _capture_snapshot_for_rel(caller_sym.file_path)
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"caller_{caller_sym.name}",
                            item_type=ContextItemType.CALLER,
                            file_path=caller_sym.file_path,
                            start_line=caller_sym.start_line,
                            end_line=caller_sym.end_line,
                            content=caller_sym.source_code,
                            relevance_score=0.82,
                            inclusion_reason=f"Caller invoking '{suspicious_sym.name}' at line {c_rel.line_number}.",
                            estimated_tokens=_estimate_tokens(caller_sym.source_code),
                        )
                    )

        # 4. Callees sorted by call-site proximity to target suspicious line
        if suspicious_sym:
            callees = self.indexer.find_callees(suspicious_sym.name)
            sorted_callees = sorted(
                callees,
                key=lambda rel: abs((rel.line_number or line_num) - line_num),
            )
            added_callee_names: Set[str] = set()
            for c_rel in sorted_callees:
                for callee_sym in self.indexer.find_symbols_by_name(c_rel.target_symbol):
                    if callee_sym.name == suspicious_sym.name or callee_sym.name in added_callee_names:
                        continue
                    added_callee_names.add(callee_sym.name)
                    _capture_snapshot_for_rel(callee_sym.file_path)
                    dist = abs((c_rel.line_number or line_num) - line_num)
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"callee_{callee_sym.name}",
                            item_type=ContextItemType.CALLEE,
                            file_path=callee_sym.file_path,
                            start_line=callee_sym.start_line,
                            end_line=callee_sym.end_line,
                            content=callee_sym.source_code,
                            relevance_score=0.92 if dist <= 30 else 0.84,
                            inclusion_reason=(
                                f"Callee '{callee_sym.name}' invoked at line {c_rel.line_number} "
                                f"(distance {dist} lines from target line {line_num})."
                            ),
                            estimated_tokens=_estimate_tokens(callee_sym.source_code),
                        )
                    )
                if len(added_callee_names) >= 4:
                    break

        # 5. Related data models (Cart, Coupon, Order, etc.)
        model_keywords = ["coupon", "order", "cart", "discount", "item"]
        for sym in self.indexer.symbols:
            if sym.symbol_type == SymbolType.CLASS and any(k in sym.name.lower() for k in model_keywords):
                if "model" in sym.file_path.lower() or "schema" in sym.file_path.lower():
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"model_{sym.name}",
                            item_type=ContextItemType.RELATED_MODEL,
                            file_path=sym.file_path,
                            start_line=sym.start_line,
                            end_line=sym.end_line,
                            content=sym.source_code,
                            relevance_score=0.75,
                            inclusion_reason=f"Data model '{sym.name}' relevant to transaction calculation.",
                            estimated_tokens=_estimate_tokens(sym.source_code),
                        )
                    )
                    if len([i for i in raw_items if i.item_type == ContextItemType.RELATED_MODEL]) >= 3:
                        break

        # 6. Related tests
        if suspicious_sym:
            related_tests = self.indexer.find_related_tests(suspicious_sym.name)
            for t_sym in related_tests[:2]:
                raw_items.append(
                    RetrievedContextItem(
                        item_id=f"test_{t_sym.name}",
                        item_type=ContextItemType.RELATED_TEST,
                        file_path=t_sym.file_path,
                        start_line=t_sym.start_line,
                        end_line=t_sym.end_line,
                        content=t_sym.source_code,
                        relevance_score=0.7,
                        inclusion_reason=f"Existing test exercising '{suspicious_sym.name}'.",
                        estimated_tokens=_estimate_tokens(t_sym.source_code),
                    )
                )

        # 7. Dependency Information (pyproject.toml or requirements.txt)
        pyproj_path = self.indexer.root_dir / "pyproject.toml"
        if not pyproj_path.exists():
            pyproj_path = self.indexer.root_dir.parent / "pyproject.toml"
        if pyproj_path.exists():
            try:
                with open(pyproj_path, "r", encoding="utf-8") as f:
                    dep_text = f.read(1500)
                raw_items.append(
                    RetrievedContextItem(
                        item_id="project_dependencies",
                        item_type=ContextItemType.DEPENDENCY_INFO,
                        file_path="pyproject.toml",
                        start_line=1,
                        end_line=30,
                        content=dep_text,
                        relevance_score=0.6,
                        inclusion_reason="Repository packaging and dependency definitions.",
                        estimated_tokens=_estimate_tokens(dep_text),
                    )
                )
            except Exception:
                pass

        # 8. Upstream ReplaySmith Failure Evidence
        if context:
            evidence_summary = (
                f"FAILURE TELEMETRY:\n"
                f"- Fingerprint: {context.failure_fingerprint}\n"
                f"- Category: {context.failure_category}\n"
                f"- Trigger Interactions: {context.trigger_interactions}\n"
                f"- Symptom Interactions: {context.symptom_interactions}\n"
                f"- Localization Grade: {context.discrimination_grade}\n"
                f"- Top Suspicious Locations: {context.suspicious_locations[:3]}"
            )
            raw_items.append(
                RetrievedContextItem(
                    item_id="upstream_failure_evidence",
                    item_type=ContextItemType.FAILURE_EVIDENCE,
                    file_path="replaysmith_context.json",
                    content=evidence_summary,
                    relevance_score=0.95,
                    inclusion_reason="ReplayDD minimization, Necessity Map, and Fault Localization evidence.",
                    estimated_tokens=_estimate_tokens(evidence_summary),
                )
            )

            # 9. Upstream Invariant Assertions
            invariants = getattr(context, "test_assertions", []) or getattr(context, "synthesized_invariants", [])
            if invariants:
                test_hash = getattr(context, "synthesized_test_hash", "") or getattr(context, "regression_test_hash", "")
                inv_summary = (
                    f"BUSINESS INVARIANTS FROM SYNTHESIS:\n"
                    f"- Expected Invariants: {invariants}\n"
                    f"- Exact Regression Artifact Hash: {test_hash}"
                )
                raw_items.append(
                    RetrievedContextItem(
                        item_id="upstream_business_invariants",
                        item_type=ContextItemType.UPSTREAM_INVARIANT,
                        file_path="regression_test_invariants.py",
                        content=inv_summary,
                        relevance_score=0.98,
                        inclusion_reason="Mandatory financial business invariants verified by synthesized regression test.",
                        estimated_tokens=_estimate_tokens(inv_summary),
                    )
                )

        # 10. Deduplication & Token Budget Management
        deduped_items: List[RetrievedContextItem] = []
        seen_ranges: Set[Tuple[str, Optional[int], Optional[int], ContextItemType]] = set()

        sorted_candidates = sorted(raw_items, key=lambda x: x.relevance_score, reverse=True)

        current_tokens = 0
        truncated = False
        omitted_reasons: List[str] = []

        for item in sorted_candidates:
            rng_key = (item.file_path, item.start_line, item.end_line, item.item_type)
            if rng_key in seen_ranges:
                continue

            seen_ranges.add(rng_key)

            if current_tokens + item.estimated_tokens <= self.token_budget:
                deduped_items.append(item)
                current_tokens += item.estimated_tokens
            else:
                truncated = True
                omitted_reasons.append(f"{item.item_type.value} ({item.item_id})")

        truncation_warn = None
        if truncated:
            truncation_warn = (
                f"Context budget ({self.token_budget} tokens) reached. "
                f"Omitted {len(omitted_reasons)} lower-priority items: {', '.join(omitted_reasons[:5])}."
            )

        return RetrievedContext(
            target_location=target_location,
            items=deduped_items,
            total_estimated_tokens=current_tokens,
            token_budget=self.token_budget,
            truncated=truncated,
            truncation_warning=truncation_warn,
            source_revision=source_revision,
            indexed_symbols_count=len(self.indexer.symbols),
            indexed_relationships_count=len(self.indexer.relationships),
            anchored_contexts=anchored_contexts,
            baseline_snapshots=baseline_snapshots,
        )

