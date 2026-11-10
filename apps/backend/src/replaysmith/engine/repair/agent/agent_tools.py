"""Controlled, constrained tools for autonomous repair agent repository investigation and testing."""

import ast
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from replaysmith.engine.repair.diff_validator import DiffValidator
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    PatchValidationResult,
    RepairConfiguration,
    RepairContext,
)
from replaysmith.engine.repair.sandbox.docker_sandbox import DockerExecutionSandbox
from replaysmith.engine.repair.workspace import IsolatedWorkspace

logger = logging.getLogger("replaysmith.repair.tools")

PROHIBITED_READ_NAMES = {".env", "id_rsa", ".git"}


class ToolSecurityError(PermissionError):
    """Raised when an agent tool attempts an unauthorized or unsafe action."""
    pass


class AgentToolRegistry:
    """Provides secure, sandboxed tools for the autonomous LLM repair agent."""

    def __init__(
        self,
        workspace_path: Path,
        context: RepairContext,
        isolated_workspace: IsolatedWorkspace,
        sandbox: Optional[DockerExecutionSandbox] = None,
        config: Optional[RepairConfiguration] = None,
    ) -> None:
        self.workspace_path = workspace_path.resolve()
        self.context = context
        self.workspace = isolated_workspace
        self.sandbox = sandbox or DockerExecutionSandbox()
        self.config = config or RepairConfiguration()

        self.last_candidate: Optional[PatchCandidate] = None
        self.last_validation_result: Optional[PatchValidationResult] = None
        self.last_test_output: Dict[str, Any] = {}

    def _resolve_safe_path(self, relative_path: str) -> Path:
        """Resolve path and verify it remains strictly within authorized workspace root."""
        clean_rel = relative_path.strip().lstrip("/\\")
        if ".." in clean_rel:
            raise ToolSecurityError(f"Path traversal detected: {clean_rel}")

        target = (self.workspace_path / clean_rel).resolve()
        try:
            target.relative_to(self.workspace_path)
        except ValueError:
            raise ToolSecurityError(f"Path resolves outside authorized workspace: {clean_rel}")

        for prohibited in PROHIBITED_READ_NAMES:
            if prohibited in target.name.lower():
                raise ToolSecurityError(f"Access to prohibited file '{prohibited}' is blocked.")

        if not target.exists():
            # Fallback: check inside base source directory name
            base_name = self.workspace.base_source_dir.name
            candidate_path = (self.workspace_path / base_name / clean_rel).resolve()
            if candidate_path.exists():
                return candidate_path

        return target

    # =========================================================================
    # REPOSITORY INVESTIGATION TOOLS
    # =========================================================================

    def list_source_files(self, directory: str = "") -> List[str]:
        """List files in workspace directory relative to workspace root."""
        target_dir = self._resolve_safe_path(directory)
        if not target_dir.is_dir():
            return []

        results = []
        for root, dirs, files in os.walk(target_dir):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".pytest_cache", ".venv")]
            for f in files:
                full_path = Path(root) / f
                rel_path = full_path.relative_to(self.workspace_path)
                results.append(str(rel_path).replace("\\", "/"))
        return sorted(results)[:100]

    def read_source_file(
        self,
        file_path: str,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> str:
        """Read source file lines with line numbers (max 200 lines per call)."""
        target = self._resolve_safe_path(file_path)
        if not target.is_file():
            # Check relative to demo-shop/ or src/
            for alt in [self.workspace_path / "src" / file_path, self.workspace_path / "demo-shop" / file_path]:
                if alt.is_file():
                    target = alt
                    break

        if not target.is_file():
            return f"ERROR: File not found: {file_path}"

        try:
            with open(target, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except Exception as exc:
            return f"ERROR reading file: {exc}"

        total_lines = len(lines)
        s_line = max(1, start_line or 1)
        e_line = min(total_lines, end_line or min(total_lines, s_line + 199))

        output_lines = [f"File: {file_path} (Lines {s_line}-{e_line} of {total_lines})"]
        for idx in range(s_line - 1, e_line):
            output_lines.append(f"{idx + 1:4d} | {lines[idx].rstrip()}")

        return "\n".join(output_lines)

    def search_source_code(self, query: str, file_pattern: str = "*.py") -> List[Dict[str, Any]]:
        """Search for literal string or identifier in workspace source files."""
        if len(query.strip()) < 2:
            return []

        matches = []
        for path in self.workspace_path.rglob(file_pattern):
            if any(p in path.parts for p in (".git", "__pycache__", ".pytest_cache")):
                continue
            if not path.is_file():
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line_no, line in enumerate(f, 1):
                        if query.lower() in line.lower():
                            matches.append({
                                "file": str(path.relative_to(self.workspace_path)).replace("\\", "/"),
                                "line_number": line_no,
                                "snippet": line.strip()[:150],
                            })
                            if len(matches) >= 30:
                                return matches
            except Exception:
                continue
        return matches

    def inspect_function(self, file_path: str, function_name: str) -> str:
        """Parse source file using AST and return exact function implementation."""
        target = self._resolve_safe_path(file_path)
        if not target.is_file():
            return f"ERROR: File '{file_path}' not found."

        try:
            with open(target, "r", encoding="utf-8") as f:
                code = f.read()
            tree = ast.parse(code, filename=str(target))
        except Exception as exc:
            return f"ERROR parsing AST: {exc}"

        code_lines = code.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name == function_name:
                    start_lineno = node.lineno
                    end_lineno = getattr(node, "end_lineno", start_lineno + len(node.body))
                    func_lines = code_lines[start_lineno - 1:end_lineno]
                    numbered = [f"{start_lineno + i:4d} | {l}" for i, l in enumerate(func_lines)]
                    return f"Function '{function_name}' ({file_path}:{start_lineno}-{end_lineno}):\n" + "\n".join(numbered)

        return f"Function '{function_name}' not found in {file_path}."

    def inspect_related_tests(self, file_path: str) -> List[str]:
        """Find existing tests covering or referencing the target component."""
        stem = Path(file_path).stem
        tests = []
        for tpath in self.workspace_path.rglob("test_*.py"):
            try:
                with open(tpath, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                if stem in content or Path(file_path).name in content:
                    tests.append(str(tpath.relative_to(self.workspace_path)).replace("\\", "/"))
            except Exception:
                pass
        return sorted(tests)

    def inspect_dependency_information(self) -> Dict[str, Any]:
        """Return dynamic dependencies, volatile parameters, and value propagation graph."""
        return {
            "dynamic_dependencies": self.context.dynamic_dependencies[:20],
            "total_dependencies_count": len(self.context.dynamic_dependencies),
            "environment_metadata": self.context.environment_metadata,
        }

    # =========================================================================
    # EVIDENCE INVESTIGATION TOOLS
    # =========================================================================

    def get_failure_evidence(self) -> Dict[str, Any]:
        """Return structural failure fingerprint and error category."""
        return {
            "repair_id": self.context.repair_id,
            "workflow_id": self.context.workflow_id,
            "failure_fingerprint": self.context.failure_fingerprint,
            "failure_category": self.context.failure_category,
            "trigger_step_indices": self.context.trigger_interactions,
            "symptom_step_indices": self.context.symptom_interactions,
        }

    def get_minimized_workflow(self) -> Dict[str, Any]:
        """Return ReplayDD minimized interaction sequence."""
        return {
            "retained_interactions_count": len(self.context.minimized_interactions),
            "interactions": [
                {
                    "sequence_index": inter.get("sequence_index"),
                    "method": inter.get("method") or inter.get("request", {}).get("method"),
                    "path": inter.get("path") or inter.get("request", {}).get("path"),
                    "status_code": inter.get("status_code") or inter.get("response", {}).get("status_code"),
                }
                for inter in self.context.minimized_interactions
            ],
        }

    def get_necessity_map(self) -> Dict[str, Any]:
        """Return Necessity Map interaction classifications."""
        return {
            "trigger_interactions": self.context.trigger_interactions,
            "setup_interactions": self.context.setup_interactions,
            "noise_interactions": getattr(self.context, "noise_interactions", []),
            "symptom_interactions": self.context.symptom_interactions,
            "unclear_interactions": self.context.unclear_interactions,
            "caution": "Do not confuse symptom interactions with root-cause triggers.",
        }

    def get_regression_test(self) -> Dict[str, Any]:
        """Return synthesized regression test path, SHA-256 hash, and key assertions."""
        return {
            "test_path": self.context.synthesized_test_path,
            "test_sha256": self.context.synthesized_test_hash,
            "planned_assertions": self.context.test_assertions,
            "rules": [
                "The synthesized regression test artifact is immutable.",
                "Modifying this test or any assertions will immediately reject the candidate.",
            ],
        }

    def get_localization_report(self) -> Dict[str, Any]:
        """Return fault localization rankings, tie group information, and evidence grades."""
        caution = None
        if self.context.highest_tie_group_size > 1:
            caution = (
                f"Top suspicious score is shared by {self.context.highest_tie_group_size} co-executed statements. "
                "The spectrum cannot discriminate between them. You MUST inspect the full suspicious basic block."
            )

        return {
            "suspicious_locations": self.context.suspicious_locations[:10],
            "highest_tie_group_size": self.context.highest_tie_group_size,
            "localization_discrimination_grade": self.context.discrimination_grade,
            "spectrum_adequacy_grade": self.context.spectrum_adequacy,
            "caution": caution,
        }

    def retrieve_repository_context(self, target_location: str, token_budget: int = 4000) -> Dict[str, Any]:
        """Retrieve indexed symbols, containing classes, callers, callees, models, and invariants."""
        from replaysmith.engine.repair.repository_intelligence.context_retriever import ContextRetriever
        from replaysmith.engine.repair.repository_intelligence.repository_indexer import RepositoryIndexer

        indexer = RepositoryIndexer(self.workspace_path)
        retriever = ContextRetriever(indexer, token_budget=token_budget)
        retrieved = retriever.retrieve_context(target_location, context=self.context)
        return retrieved.model_dump(mode="json")

    # =========================================================================
    # REPAIR ACTION TOOLS
    # =========================================================================

    def propose_patch(self, description: str, hypothesis: str, unified_diff: str) -> Dict[str, Any]:
        """Propose a candidate patch and validate its diff structure and safety boundaries."""
        val_res = DiffValidator.validate_diff(
            unified_diff,
            synthesized_test_path=self.context.synthesized_test_path,
        )

        cand = PatchCandidate(
            repair_id=self.context.repair_id,
            candidate_description=description,
            hypothesis=hypothesis,
            unified_diff=unified_diff,
            files_changed=val_res.files_changed,
            lines_added=val_res.lines_added,
            lines_removed=val_res.lines_removed,
            generation_provider="llm_agent",
            model_metadata={"mode": "agent_action"},
            source_revision=self.context.source_revision,
            validation_status=CandidateValidationStatus.GENERATED if val_res.is_valid else CandidateValidationStatus.REJECTED,
            rejection_reason=val_res.rejection_reason,
        )
        self.last_candidate = cand

        return {
            "candidate_id": cand.candidate_id,
            "is_valid_diff": val_res.is_valid,
            "rejection_reason": val_res.rejection_reason,
            "files_changed": val_res.files_changed,
            "lines_added": val_res.lines_added,
            "lines_removed": val_res.lines_removed,
            "patch_sha256": hashlib.sha256(unified_diff.encode("utf-8")).hexdigest(),
        }

    def propose_structured_edits(
        self,
        description: str,
        hypothesis: str,
        edits: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Validate structured edit operations, materialize a deterministic unified diff, and stage candidate."""
        from replaysmith.engine.repair.edits import PatchMaterializer, StructuredEdit

        try:
            validated_edits = [StructuredEdit.model_validate(e) for e in (edits or [])]
        except Exception as exc:
            return {"is_valid_diff": False, "error_code": "SCHEMA_VALIDATION_FAILED", "rejection_reason": str(exc)}

        mat = PatchMaterializer.materialize(
            edits=validated_edits,
            workspace_root=self.workspace_path,
            synthesized_test_path=self.context.synthesized_test_path,
        )
        if not mat.success:
            return {
                "is_valid_diff": False,
                "error_code": mat.error_code,
                "rejection_reason": mat.error_message,
            }

        cand = PatchCandidate(
            repair_id=self.context.repair_id,
            candidate_description=description,
            hypothesis=hypothesis,
            unified_diff=mat.unified_diff,
            files_changed=mat.files_changed,
            lines_added=mat.lines_added,
            lines_removed=mat.lines_removed,
            structured_edits=[e.model_dump(mode="json") for e in validated_edits],
            structured_edits_sha256=mat.structured_edits_sha256,
            edit_audit_records=[r.model_dump(mode="json") for r in mat.audit_records],
            generation_provider="llm_agent_structured",
            source_revision=self.context.source_revision,
        )
        self.last_candidate = cand
        return {
            "candidate_id": cand.candidate_id,
            "is_valid_diff": True,
            "files_changed": mat.files_changed,
            "lines_added": mat.lines_added,
            "lines_removed": mat.lines_removed,
            "patch_sha256": mat.diff_sha256,
            "structured_edits_sha256": mat.structured_edits_sha256,
            "round_trip_verified": mat.round_trip_verified,
        }

    def apply_patch(self, candidate_id: Optional[str] = None) -> Dict[str, Any]:
        """Apply the active patch candidate in the isolated workspace."""
        cand = self.last_candidate
        if not cand:
            return {"applied": False, "error": "No patch candidate has been proposed yet."}

        try:
            info = self.workspace.apply_patch(cand)
            return {"applied": True, "files_modified": info.get("applied_files", [])}
        except Exception as exc:
            return {"applied": False, "error": f"Failed to apply patch: {exc}"}

    async def run_regression_test(self) -> Dict[str, Any]:
        """Execute the exact synthesized regression test in the restricted Docker sandbox (no host fallback)."""
        if not self.last_candidate:
            return {"passed": False, "error": "No patch candidate proposed."}

        test_file = Path(self.context.synthesized_test_path)
        try:
            result = await self.sandbox.run_regression_in_sandbox(
                workspace_path=self.workspace_path,
                test_file_path=test_file,
                timeout_seconds=self.config.timeout_seconds,
                bug_mode=True,
            )
        except Exception as exc:
            result = {
                "passed": False,
                "error": str(exc),
                "sandbox_status": "UNAVAILABLE" if "SANDBOX_UNAVAILABLE" in str(exc) else "ERROR",
            }
        self.last_test_output = result
        return result

    async def run_existing_tests(self) -> Dict[str, Any]:
        """Execute pre-existing application tests inside air-gapped (--network none) Docker sandbox."""
        test_dir = self.workspace_path / "demo-shop" / "tests"
        if not test_dir.exists():
            test_dir = self.workspace_path / "tests"
        if not test_dir.exists():
            return {"passed": True, "passed_count": 0, "failed_count": 0, "note": "No existing tests found"}

        try:
            return await self.sandbox.run_existing_suite_in_sandbox(
                workspace_path=self.workspace_path,
                tests_dir=test_dir,
                timeout_seconds=self.config.timeout_seconds * 2,
                bug_mode=False,
            )
        except Exception as exc:
            return {
                "passed": False,
                "error": str(exc),
                "sandbox_status": "UNAVAILABLE" if "SANDBOX_UNAVAILABLE" in str(exc) else "ERROR",
            }

    def inspect_test_failure(self) -> Dict[str, Any]:
        """Provide detailed diagnostics and failure reasons from the last test execution."""
        return self.last_test_output or {"status": "No test runs executed yet."}

    def inspect_current_diff(self) -> str:
        """Inspect unified diff of modifications currently applied to the isolated workspace."""
        if not self.last_candidate:
            return "No modifications currently applied."
        return self.last_candidate.unified_diff

    # =========================================================================
    # TOOL SCHEMAS FOR OPENAI / LLM FUNCTION CALLING
    # =========================================================================

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        """Return JSON Schema tool definitions for LLM tool calling."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_source_files",
                    "description": "List files in the target repository directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "directory": {"type": "string", "description": "Relative directory path (e.g. 'src')."}
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_source_file",
                    "description": "Read content of a source file with line numbers.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Relative path to file."},
                            "start_line": {"type": "integer", "description": "1-based starting line number."},
                            "end_line": {"type": "integer", "description": "1-based ending line number."},
                        },
                        "required": ["file_path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_source_code",
                    "description": "Search for a string query in repository source files.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Search string or identifier."},
                            "file_pattern": {"type": "string", "description": "Glob pattern (default '*.py')."},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_function",
                    "description": "Extract the AST implementation of a specific function in a file.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "File path."},
                            "function_name": {"type": "string", "description": "Function identifier to inspect."},
                        },
                        "required": ["file_path", "function_name"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_related_tests",
                    "description": "Find existing test files that import or test a component.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "file_path": {"type": "string", "description": "Component file path."},
                        },
                        "required": ["file_path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_dependency_information",
                    "description": "Retrieve dynamic value rebinding dependencies and data flow.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_failure_evidence",
                    "description": "Retrieve the structural failure fingerprint and error category.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_minimized_workflow",
                    "description": "Retrieve the ReplayDD minimized sequence of requests.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_necessity_map",
                    "description": "Retrieve Necessity Map interaction roles (Trigger, Setup, Symptom).",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_regression_test",
                    "description": "Inspect the synthesized regression test and expected business invariants.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_localization_report",
                    "description": "Inspect Ochiai fault localization rankings and tie group sizes.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "retrieve_repository_context",
                    "description": "Retrieve indexed symbols, containing classes, callers, callees, models, and invariants for a suspicious code location.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "target_location": {
                                "type": "string",
                                "description": "Suspicious file and line (e.g. 'demo_shop/services/checkout_service.py:134').",
                            },
                            "token_budget": {
                                "type": "integer",
                                "description": "Maximum token budget for context (default 4000).",
                            },
                        },
                        "required": ["target_location"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_structured_edits",
                    "description": "Propose exact structured source-edit operations (replace_exact, insert_after_exact, delete_exact); ReplaySmith validates anchors and generates the unified diff.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "description": {"type": "string", "description": "High-level summary of proposed fix."},
                            "hypothesis": {"type": "string", "description": "Root-cause hypothesis justifying the edits."},
                            "edits": {
                                "type": "array",
                                "items": {"type": "object"},
                                "description": "List of structured source edit operations.",
                            },
                        },
                        "required": ["description", "hypothesis", "edits"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_patch",
                    "description": "Propose a unified diff patch to repair the defect.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "description": {"type": "string", "description": "High-level description of proposed fix."},
                            "hypothesis": {"type": "string", "description": "Root-cause hypothesis justifying the fix."},
                            "unified_diff": {"type": "string", "description": "Standard unified diff text."},
                        },
                        "required": ["description", "hypothesis", "unified_diff"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "apply_patch",
                    "description": "Apply the currently proposed patch to the isolated candidate workspace.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_regression_test",
                    "description": "Run the exact synthesized regression test inside the Docker sandbox.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_existing_tests",
                    "description": "Run existing application tests in the Docker sandbox to verify zero regressions.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_test_failure",
                    "description": "Inspect failure diagnostics and traceback from the last test run.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_current_diff",
                    "description": "View the unified diff currently applied in the candidate workspace.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
        ]
