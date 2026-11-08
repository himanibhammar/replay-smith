"""Repository indexer building a fast in-memory code symbol and relationship graph."""

import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from replaysmith.engine.repair.repository_intelligence.ast_analyzer import PythonASTAnalyzer
from replaysmith.engine.repair.repository_intelligence.models import (
    ProvenanceType,
    RelationshipType,
    SymbolDefinition,
    SymbolRelationship,
    SymbolType,
)

logger = logging.getLogger("replaysmith.repair.intelligence.indexer")

EXCLUDED_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    ".eggs",
}


class RepositoryIndexer:
    """Indexes Python source files in a repository to build symbol and relation maps."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.symbols: List[SymbolDefinition] = []
        self.relationships: List[SymbolRelationship] = []
        self._symbols_by_file: Dict[str, List[SymbolDefinition]] = {}
        self._symbols_by_name: Dict[str, List[SymbolDefinition]] = {}
        self._is_indexed = False

    def index(self, force: bool = False) -> None:
        """Scan repository and extract symbols and structural relationships."""
        if self._is_indexed and not force:
            return

        self.symbols.clear()
        self.relationships.clear()
        self._symbols_by_file.clear()
        self._symbols_by_name.clear()

        if not self.root_dir.exists():
            logger.warning("Repository root dir does not exist: %s", self.root_dir)
            self._is_indexed = True
            return

        for root, dirs, files in os.walk(self.root_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDED_DIRS]
            for file_name in files:
                if not file_name.endswith(".py"):
                    continue

                full_path = Path(root) / file_name
                try:
                    rel_path = str(full_path.relative_to(self.root_dir)).replace("\\", "/")
                except ValueError:
                    rel_path = str(full_path).replace("\\", "/")

                try:
                    with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                        source_code = f.read()

                    analyzer = PythonASTAnalyzer(file_path=rel_path, source_code=source_code)
                    if not analyzer.is_valid():
                        continue

                    file_symbols = analyzer.extract_symbols()
                    file_rels = analyzer.extract_relationships(file_symbols)

                    self.symbols.extend(file_symbols)
                    self.relationships.extend(file_rels)

                    self._symbols_by_file[rel_path] = file_symbols
                    for sym in file_symbols:
                        self._symbols_by_name.setdefault(sym.name, []).append(sym)
                        # Also register short name if qualified
                        if "." in sym.name:
                            short_name = sym.name.split(".")[-1]
                            self._symbols_by_name.setdefault(short_name, []).append(sym)

                except Exception as exc:
                    logger.warning("Error indexing file %s: %s", full_path, exc)

        self._is_indexed = True
        logger.info(
            "Indexed repository %s: %d symbols, %d relationships across %d files.",
            self.root_dir.name,
            len(self.symbols),
            len(self.relationships),
            len(self._symbols_by_file),
        )

    def find_symbol_at_line(self, file_path: str, line_number: int) -> Optional[SymbolDefinition]:
        """Find the innermost symbol containing the specified line number."""
        self.index()
        norm_path = file_path.replace("\\", "/").lstrip("/")

        # Try exact match or relative suffix match
        matching_file_syms: List[SymbolDefinition] = []
        for f_path, syms in self._symbols_by_file.items():
            if f_path == norm_path or norm_path.endswith(f_path) or f_path.endswith(norm_path):
                matching_file_syms = syms
                break

        enclosing = [
            s for s in matching_file_syms
            if s.start_line <= line_number <= s.end_line
        ]
        if not enclosing:
            return None

        # Return innermost symbol (smallest line range)
        return min(enclosing, key=lambda s: s.end_line - s.start_line)

    def find_symbols_by_name(self, name: str) -> List[SymbolDefinition]:
        """Look up symbols matching the given local or qualified name."""
        self.index()
        return self._symbols_by_name.get(name, [])

    def find_classes_in_file(self, file_path: str) -> List[SymbolDefinition]:
        """Return all class definitions in a file."""
        self.index()
        norm_path = file_path.replace("\\", "/").lstrip("/")
        for f_path, syms in self._symbols_by_file.items():
            if f_path == norm_path or norm_path.endswith(f_path) or f_path.endswith(norm_path):
                return [s for s in syms if s.symbol_type == SymbolType.CLASS]
        return []

    def find_callers(self, target_symbol_name: str) -> List[SymbolRelationship]:
        """Find all functions/methods statically calling target symbol."""
        self.index()
        clean_target = target_symbol_name.split(".")[-1]
        return [
            r for r in self.relationships
            if r.relationship_type == RelationshipType.CALLS and (
                r.target_symbol == target_symbol_name or r.target_symbol == clean_target
            )
        ]

    def find_callees(self, source_symbol_name: str) -> List[SymbolRelationship]:
        """Find all symbols called by source symbol."""
        self.index()
        return [
            r for r in self.relationships
            if r.relationship_type == RelationshipType.CALLS and r.source_symbol == source_symbol_name
        ]

    def find_related_tests(self, symbol_name: str) -> List[SymbolDefinition]:
        """Find test functions that call or exercise the target symbol."""
        self.index()
        clean_name = symbol_name.split(".")[-1]
        test_callers: Set[str] = set()

        for r in self.relationships:
            if r.relationship_type in (RelationshipType.CALLS, RelationshipType.EXERCISES_TEST):
                if r.target_symbol in (symbol_name, clean_name):
                    test_callers.add(r.source_symbol)

        results: List[SymbolDefinition] = []
        for caller_name in test_callers:
            for sym in self.find_symbols_by_name(caller_name):
                if sym.symbol_type == SymbolType.TEST:
                    results.append(sym)

        # Fallback: find any test files containing symbol name
        if not results:
            for sym in self.symbols:
                if sym.symbol_type == SymbolType.TEST and clean_name.lower() in sym.source_code.lower():
                    results.append(sym)

        return results[:5]

