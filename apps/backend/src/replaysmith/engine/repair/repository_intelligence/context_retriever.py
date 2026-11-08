"""Context retrieval subsystem aggregating ranked, budgeted evidence and source code."""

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

        # 1. Suspicious function
        suspicious_sym = self.indexer.find_symbol_at_line(file_part, line_num)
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

        # 2. Complete containing class
        if suspicious_sym and suspicious_sym.parent_symbol:
            parent_classes = self.indexer.find_symbols_by_name(suspicious_sym.parent_symbol)
            for cls_sym in parent_classes:
                if cls_sym.symbol_type == SymbolType.CLASS and cls_sym.file_path == suspicious_sym.file_path:
                    # Provide class outline / definition
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"containing_class_{cls_sym.name}",
                            item_type=ContextItemType.CONTAINING_CLASS,
                            file_path=cls_sym.file_path,
                            start_line=cls_sym.start_line,
                            end_line=cls_sym.end_line,
                            content=cls_sym.source_code,
                            relevance_score=0.9,
                            inclusion_reason=f"Enclosing class '{cls_sym.name}' providing state and method context.",
                            estimated_tokens=_estimate_tokens(cls_sym.source_code),
                        )
                    )
        elif not suspicious_sym:
            # Fallback: grab classes in the target file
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
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"caller_{caller_sym.name}",
                            item_type=ContextItemType.CALLER,
                            file_path=caller_sym.file_path,
                            start_line=caller_sym.start_line,
                            end_line=caller_sym.end_line,
                            content=caller_sym.source_code,
                            relevance_score=0.8,
                            inclusion_reason=f"Caller invoking '{suspicious_sym.name}' at line {c_rel.line_number}.",
                            estimated_tokens=_estimate_tokens(caller_sym.source_code),
                        )
                    )

        # 4. Callees
        if suspicious_sym:
            callees = self.indexer.find_callees(suspicious_sym.name)
            for c_rel in callees[:3]:
                for callee_sym in self.indexer.find_symbols_by_name(c_rel.target_symbol):
                    raw_items.append(
                        RetrievedContextItem(
                            item_id=f"callee_{callee_sym.name}",
                            item_type=ContextItemType.CALLEE,
                            file_path=callee_sym.file_path,
                            start_line=callee_sym.start_line,
                            end_line=callee_sym.end_line,
                            content=callee_sym.source_code,
                            relevance_score=0.8,
                            inclusion_reason=f"Callee '{callee_sym.name}' invoked within '{suspicious_sym.name}'.",
                            estimated_tokens=_estimate_tokens(callee_sym.source_code),
                        )
                    )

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
        # Remove exact or overlapping line ranges
        deduped_items: List[RetrievedContextItem] = []
        seen_ranges: Set[Tuple[str, Optional[int], Optional[int]]] = set()

        # Sort candidate items by relevance score descending
        sorted_candidates = sorted(raw_items, key=lambda x: x.relevance_score, reverse=True)

        current_tokens = 0
        truncated = False
        omitted_reasons: List[str] = []

        for item in sorted_candidates:
            rng_key = (item.file_path, item.start_line, item.end_line)
            if rng_key in seen_ranges:
                continue

            # Check if this item is completely contained within an already added larger symbol in the same file
            # e.g., if containing class is already included, we don't necessarily drop suspicious function,
            # but we avoid identical duplicates.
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
        )

