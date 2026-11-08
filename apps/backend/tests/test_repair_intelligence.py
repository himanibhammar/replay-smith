"""Unit tests for repository intelligence, AST analysis, symbol indexing, and context retrieval."""

from pathlib import Path
import pytest

from replaysmith.engine.repair.models import RepairContext
from replaysmith.engine.repair.repository_intelligence.ast_analyzer import PythonASTAnalyzer
from replaysmith.engine.repair.repository_intelligence.context_retriever import ContextRetriever
from replaysmith.engine.repair.repository_intelligence.models import (
    ContextItemType,
    ProvenanceType,
    RelationshipType,
    SymbolType,
)
from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer

SAMPLE_SOURCE = """
import math
from typing import List, Optional

class PaymentProcessor:
    def __init__(self, mode: str = "card"):
        self.mode = mode

    def process(self, amount: float) -> bool:
        if amount <= 0:
            return False
        return self._charge(amount)

    def _charge(self, amount: float) -> bool:
        return True

def standalone_helper(x: int) -> int:
    return x * 2

def test_payment():
    proc = PaymentProcessor()
    assert proc.process(100.0) is True
"""


def test_ast_analyzer_symbol_extraction():
    analyzer = PythonASTAnalyzer("payment.py", SAMPLE_SOURCE)
    assert analyzer.is_valid()

    symbols = analyzer.extract_symbols()
    sym_names = [s.name for s in symbols]

    assert "PaymentProcessor" in sym_names
    assert "PaymentProcessor.__init__" in sym_names
    assert "PaymentProcessor.process" in sym_names
    assert "PaymentProcessor._charge" in sym_names
    assert "standalone_helper" in sym_names
    assert "test_payment" in sym_names

    # Verify signature extraction
    proc_sym = next(s for s in symbols if s.name == "PaymentProcessor.process")
    assert "def process" in proc_sym.signature
    assert proc_sym.parent_symbol == "PaymentProcessor"
    assert proc_sym.symbol_type == SymbolType.METHOD

    test_sym = next(s for s in symbols if s.name == "test_payment")
    assert test_sym.symbol_type == SymbolType.TEST


def test_ast_analyzer_relationship_extraction():
    analyzer = PythonASTAnalyzer("payment.py", SAMPLE_SOURCE)
    symbols = analyzer.extract_symbols()
    relationships = analyzer.extract_relationships(symbols)

    assert any(r.relationship_type == RelationshipType.IMPORTS and "math" in r.target_symbol for r in relationships)
    assert all(r.provenance == ProvenanceType.STATIC_AST for r in relationships)


def test_repository_indexer(tmp_path: Path):
    file1 = tmp_path / "module_a.py"
    file1.write_text(SAMPLE_SOURCE, encoding="utf-8")

    indexer = RepositoryIndexer(tmp_path)
    indexer.index()

    assert len(indexer.symbols) >= 5
    assert len(indexer.relationships) >= 2

    # Line lookup: line 10 is inside PaymentProcessor.process
    sym = indexer.find_symbol_at_line("module_a.py", 10)
    assert sym is not None
    assert sym.name == "PaymentProcessor.process"

    # Callers of _charge
    callers = indexer.find_callers("PaymentProcessor._charge")
    assert any("process" in c.source_symbol for c in callers)


def test_context_retriever_budget_management(tmp_path: Path):
    file1 = tmp_path / "service.py"
    file1.write_text(SAMPLE_SOURCE, encoding="utf-8")

    indexer = RepositoryIndexer(tmp_path)
    retriever = ContextRetriever(indexer, token_budget=500)

    ctx_obj = RepairContext(
        repair_id="rep_test_001",
        workflow_id="wf_test",
        failure_fingerprint="HTTP_500_CHECKOUT",
        failure_category="BUSINESS_LOGIC",
        trigger_interactions=[2],
        symptom_interactions=[4],
        test_assertions=["discount <= 200"],
        synthesized_test_path="test_regression.py",
        synthesized_test_hash="abc123hash",
        synthesized_test_code="def test_regression(): pass",
    )

    result = retriever.retrieve_context("service.py:10", context=ctx_obj)

    assert len(result.items) > 0
    assert result.total_estimated_tokens <= 500
    assert any(i.item_type == ContextItemType.SUSPICIOUS_FUNCTION for i in result.items)
    assert all(i.inclusion_reason for i in result.items)


def test_context_retriever_on_demoshop():
    demo_shop_path = Path("demo-shop")
    if not demo_shop_path.exists():
        pytest.skip("demo-shop directory not found")

    indexer = RepositoryIndexer(demo_shop_path)
    retriever = ContextRetriever(indexer, token_budget=4000)

    ctx_obj = RepairContext(
        repair_id="rep_ds_001",
        workflow_id="wf_ds",
        failure_fingerprint="CHECKOUT_DISCOUNT_MISMATCH",
        failure_category="FINANCIAL_INVARIANT",
        trigger_interactions=[3],
        symptom_interactions=[5],
        test_assertions=["discount_amount == 200"],
        synthesized_test_path="storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py",
        synthesized_test_hash="f0a0cd6c808aa839604edb394ca9096bfd90d6970dfd6d090a1c133984776f67",
        synthesized_test_code="def test_regression(): pass",
    )

    result = retriever.retrieve_context(
        "src/demo_shop/services/checkout_service.py:134",
        context=ctx_obj,
    )

    assert len(result.items) >= 3
    assert result.total_estimated_tokens <= 4000
    item_types = [i.item_type for i in result.items]
    assert ContextItemType.SUSPICIOUS_FUNCTION in item_types
    assert ContextItemType.UPSTREAM_INVARIANT in item_types

