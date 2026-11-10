"""Python AST analysis extracting symbols, signatures, calls, and imports."""

import ast
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from replaysmith.engine.repair.repository_intelligence.models import (
    ProvenanceType,
    RelationshipType,
    SymbolDefinition,
    SymbolRelationship,
    SymbolType,
)

logger = logging.getLogger("replaysmith.repair.intelligence.ast")


class PythonASTAnalyzer:
    """Extracts symbols and static structural relationships from Python source code."""

    def __init__(self, file_path: str, source_code: str) -> None:
        self.file_path = file_path.replace("\\", "/")
        self.source_code = source_code
        self.lines = source_code.splitlines()
        self._tree: Optional[ast.AST] = None
        try:
            self._tree = ast.parse(source_code, filename=self.file_path)
        except SyntaxError as exc:
            logger.warning("SyntaxError parsing %s: %s", self.file_path, exc)

    def is_valid(self) -> bool:
        """Return True if the source was parsed successfully."""
        return self._tree is not None

    def extract_symbols(self) -> List[SymbolDefinition]:
        """Extract all function, method, and class definitions with line boundaries."""
        if not self._tree:
            return []

        symbols: List[SymbolDefinition] = []

        class SymbolVisitor(ast.NodeVisitor):
            def __init__(self, outer: "PythonASTAnalyzer") -> None:
                self.outer = outer
                self.current_class: Optional[str] = None

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                start_l = node.lineno
                end_l = getattr(node, "end_lineno", node.lineno)
                code_snippet = "\n".join(self.outer.lines[start_l - 1:end_l])
                doc = ast.get_docstring(node)
                decs = [ast.unparse(d) for d in node.decorator_list]

                # Extract base classes
                bases = [ast.unparse(b) for b in node.bases]

                class_sym = SymbolDefinition(
                    name=node.name,
                    symbol_type=SymbolType.CLASS,
                    file_path=self.outer.file_path,
                    start_line=start_l,
                    end_line=end_l,
                    signature=f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}",
                    docstring=doc,
                    decorators=decs,
                    parent_symbol=None,
                    calls=bases,
                    source_code=code_snippet,
                )
                symbols.append(class_sym)

                prev_class = self.current_class
                self.current_class = node.name
                self.generic_visit(node)
                self.current_class = prev_class

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self._record_func(node, is_async=False)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self._record_func(node, is_async=True)

            def _record_func(self, node: Any, is_async: bool) -> None:
                start_l = node.lineno
                end_l = getattr(node, "end_lineno", node.lineno)
                code_snippet = "\n".join(self.outer.lines[start_l - 1:end_l])
                doc = ast.get_docstring(node)
                decs = [ast.unparse(d) for d in node.decorator_list]

                # Extract calls inside function
                called_names: List[str] = []
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        if isinstance(sub.func, ast.Name):
                            called_names.append(sub.func.id)
                        elif isinstance(sub.func, ast.Attribute):
                            called_names.append(sub.func.attr)

                # Signature
                args_str = ast.unparse(node.args) if hasattr(ast, "unparse") else "..."
                ret_str = f" -> {ast.unparse(node.returns)}" if getattr(node, "returns", None) else ""
                async_prefix = "async " if is_async else ""
                full_sig = f"{async_prefix}def {node.name}({args_str}){ret_str}"

                # Is this a test function?
                is_test = node.name.startswith("test_") or "test" in self.outer.file_path.lower()
                sym_type = SymbolType.TEST if is_test else (
                    SymbolType.METHOD if self.current_class else SymbolType.FUNCTION
                )

                func_sym = SymbolDefinition(
                    name=f"{self.current_class}.{node.name}" if self.current_class else node.name,
                    symbol_type=sym_type,
                    file_path=self.outer.file_path,
                    start_line=start_l,
                    end_line=end_l,
                    signature=full_sig,
                    docstring=doc,
                    decorators=decs,
                    parent_symbol=self.current_class,
                    calls=sorted(list(set(called_names))),
                    source_code=code_snippet,
                )
                symbols.append(func_sym)
                self.generic_visit(node)

        visitor = SymbolVisitor(self)
        visitor.visit(self._tree)
        return symbols

    def extract_relationships(self, symbols: List[SymbolDefinition]) -> List[SymbolRelationship]:
        """Infer static structural call, import, and test relationships."""
        if not self._tree:
            return []

        relationships: List[SymbolRelationship] = []

        # 1. Imports
        for node in ast.walk(self._tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    relationships.append(
                        SymbolRelationship(
                            source_symbol=self.file_path,
                            target_symbol=alias.name,
                            relationship_type=RelationshipType.IMPORTS,
                            provenance=ProvenanceType.STATIC_AST,
                            file_path=self.file_path,
                            line_number=node.lineno,
                        )
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for alias in node.names:
                    full_target = f"{mod}.{alias.name}" if mod else alias.name
                    relationships.append(
                        SymbolRelationship(
                            source_symbol=self.file_path,
                            target_symbol=full_target,
                            relationship_type=RelationshipType.IMPORTS,
                            provenance=ProvenanceType.STATIC_AST,
                            file_path=self.file_path,
                            line_number=node.lineno,
                        )
                    )

        # 2. Symbol Calls and Exercises with exact call-site line numbers
        func_line_map: Dict[Tuple[str, str], int] = {}
        for node in ast.walk(self._tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Resolve symbol scope matching _record_func
                s_start = node.lineno
                s_end = getattr(node, "end_lineno", s_start)
                owner = next(
                    (
                        s for s in symbols
                        if s.start_line == s_start and s.end_line == s_end and s.symbol_type != SymbolType.CLASS
                    ),
                    None,
                )
                if not owner:
                    continue
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        cname = None
                        if isinstance(sub.func, ast.Name):
                            cname = sub.func.id
                        elif isinstance(sub.func, ast.Attribute):
                            cname = sub.func.attr
                        if cname:
                            key = (owner.name, cname)
                            call_ln = getattr(sub, "lineno", owner.start_line)
                            if key not in func_line_map:
                                func_line_map[key] = call_ln

        for sym in symbols:
            for call_name in sym.calls:
                rel_type = (
                    RelationshipType.EXERCISES_TEST
                    if sym.symbol_type == SymbolType.TEST
                    else RelationshipType.CALLS
                )
                relationships.append(
                    SymbolRelationship(
                        source_symbol=sym.name,
                        target_symbol=call_name,
                        relationship_type=rel_type,
                        provenance=ProvenanceType.STATIC_AST,
                        file_path=self.file_path,
                        line_number=func_line_map.get((sym.name, call_name), sym.start_line),
                    )
                )

        return relationships

