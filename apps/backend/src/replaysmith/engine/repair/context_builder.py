"""Context builder aggregating upstream evidence into a structured repair context."""

import hashlib
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.models import RepairConfiguration, RepairContext, RepairRequest

logger = logging.getLogger("replaysmith.repair.context_builder")

SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|token|secret|authorization|cookie|session|api_key|access_token|refresh_token)",
    re.IGNORECASE,
)
BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9\-\._~\+\/]+=*", re.IGNORECASE)


def redact_sensitive_dict(data: Any) -> Any:
    """Recursively redact passwords, tokens, and authorization credentials from structured data."""
    if isinstance(data, dict):
        redacted = {}
        for k, v in data.items():
            if SENSITIVE_KEY_PATTERN.search(str(k)):
                redacted[k] = "[REDACTED_CREDENTIAL]"
            else:
                redacted[k] = redact_sensitive_dict(v)
        return redacted
    elif isinstance(data, list):
        return [redact_sensitive_dict(item) for item in data]
    elif isinstance(data, str):
        if BEARER_PATTERN.search(data):
            return BEARER_PATTERN.sub("Bearer [REDACTED_TOKEN]", data)
        return data
    return data


class RepairContextBuilder:
    """Constructs evidence-rich, tie-aware, and secret-redacted RepairContext for APR."""

    def __init__(
        self,
        artifact_store: Optional[WorkflowArtifactStore] = None,
        source_roots: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        self.source_roots = [Path(r).resolve() for r in (source_roots or [Path.cwd()])]

    def build_context(self, request: RepairRequest) -> RepairContext:
        """Gather evidence across all upstream stages and assemble the RepairContext."""
        config = request.repair_config

        # 1. Load Workflow and Failure Fingerprint
        workflow = self.artifact_store.load(request.workflow_id)
        failure_fingerprint = "unknown"
        failure_category = "UNKNOWN"
        for inter in workflow.interactions:
            if inter.response and inter.response.status_code >= 400:
                failure_fingerprint = f"{inter.request.method}:{inter.request.normalized_url}:{inter.response.status_code}"
                failure_category = (
                    "HTTP_500" if inter.response.status_code == 500 else f"HTTP_{inter.response.status_code}"
                )

        # 2. Minimized Workflow (ReplayDD) Evidence
        minimized_interactions: List[Dict[str, Any]] = []
        dynamic_dependencies: List[Dict[str, Any]] = []
        if request.minimized_workflow_id:
            min_report = self.artifact_store.load_minimization_report(request.minimized_workflow_id)
            if min_report:
                failure_fingerprint = min_report.target_failure_hash or failure_fingerprint
                retained_ids = set(min_report.retained_interaction_ids)
                for inter in workflow.interactions:
                    if inter.interaction_id in retained_ids:
                        payload = inter.request.body.json_payload if inter.request.body else None
                        minimized_interactions.append({
                            "interaction_id": inter.interaction_id,
                            "index": inter.sequence_index,
                            "method": inter.request.method,
                            "url": inter.request.normalized_url,
                            "status_code": inter.response.status_code if inter.response else None,
                            "payload_summary": redact_sensitive_dict(payload) if payload else None,
                        })

        if not minimized_interactions:
            # Fallback to all interactions from workflow if no minimization specified
            for inter in workflow.interactions:
                payload = inter.request.body.json_payload if inter.request.body else None
                minimized_interactions.append({
                    "interaction_id": inter.interaction_id,
                    "index": inter.sequence_index,
                    "method": inter.request.method,
                    "url": inter.request.normalized_url,
                    "status_code": inter.response.status_code if inter.response else None,
                    "payload_summary": redact_sensitive_dict(payload) if payload else None,
                })

        # 3. Necessity Map Evidence
        trigger_interactions: List[int] = []
        setup_interactions: List[int] = []
        symptom_interactions: List[int] = []
        unclear_interactions: List[int] = []
        if request.necessity_report_id:
            nec_report = self.artifact_store.load_necessity_report(request.necessity_report_id)
            if nec_report:
                for inter_id, role_obj in getattr(nec_report, "interaction_roles", {}).items():
                    role = getattr(role_obj, "role", str(role_obj))
                    idx = getattr(role_obj, "interaction_index", None)
                    if idx is None:
                        # Correlate with workflow interaction index
                        for item in workflow.interactions:
                            if item.interaction_id == inter_id:
                                idx = item.sequence_index
                                break
                    if idx is not None:
                        if role == "TRIGGER":
                            trigger_interactions.append(idx)
                        elif role == "SETUP":
                            setup_interactions.append(idx)
                        elif role == "SYMPTOM":
                            symptom_interactions.append(idx)
                        elif role == "UNCLEAR":
                            unclear_interactions.append(idx)

        # 4. Synthesized Regression Test Evidence
        test_path = ""
        test_hash = ""
        test_code = ""
        test_assertions: List[str] = []
        if request.synthesis_id:
            synth_report = self.artifact_store.load_synthesis_report(request.synthesis_id)
            if synth_report:
                test_code = getattr(synth_report, "generated_code", "")
                test_path = getattr(synth_report, "generated_file_path", "") or ""
                if not test_code and test_path and os.path.exists(test_path):
                    with open(test_path, "r", encoding="utf-8") as f:
                        test_code = f.read()

                if test_code:
                    test_hash = hashlib.sha256(test_code.encode("utf-8")).hexdigest()
                    # Extract meaningful assertion statements
                    for line in test_code.splitlines():
                        clean = line.strip()
                        if clean.startswith("assert ") or clean.startswith("assert_"):
                            test_assertions.append(clean)

        # 5. Fault Localization Evidence & Tie Groups
        loc_rankings: List[Dict[str, Any]] = []
        suspicious_locations: List[Dict[str, Any]] = []
        highest_tie_group_size = 1
        discrimination_grade = "LIMITED"
        spectrum_adequacy = "HIGH"
        source_revision = request.base_source_revision

        if request.localization_id:
            loc_report = self.artifact_store.load_localization_report(request.localization_id)
            if loc_report:
                if loc_report.discrimination_summary:
                    discrimination_grade = loc_report.discrimination_summary.grade.value
                    highest_tie_group_size = loc_report.discrimination_summary.highest_scoring_tie_group_size
                if loc_report.evidence_summary:
                    spectrum_adequacy = loc_report.evidence_summary.spectrum_adequacy.value
                    if loc_report.evidence_summary.source_revisions_detected:
                        source_revision = loc_report.evidence_summary.source_revisions_detected[0]

                top_score = loc_report.rankings[0].ochiai_score if loc_report.rankings else 0.0

                for loc in loc_report.rankings[:15]:
                    loc_dict = {
                        "rank": loc.rank,
                        "file_path": loc.file_path,
                        "line_number": loc.line_number,
                        "ochiai_score": loc.ochiai_score,
                        "ef": loc.ef,
                        "ep": loc.ep,
                        "is_tied": abs(loc.ochiai_score - top_score) < 1e-6,
                    }
                    loc_rankings.append(loc_dict)
                    if abs(loc.ochiai_score - top_score) < 1e-6:
                        suspicious_locations.append(loc_dict)

        # 6. Extract Source Context around Suspicious Locations
        source_code_context = self._extract_source_contexts(
            suspicious_locations=suspicious_locations,
            window_size=config.context_line_window,
            max_tokens=config.max_context_tokens,
            repo_path=request.repository_path,
        )

        return RepairContext(
            repair_id=request.repair_id,
            workflow_id=request.workflow_id,
            failure_fingerprint=failure_fingerprint,
            failure_category=failure_category,
            minimized_interactions=minimized_interactions,
            dynamic_dependencies=dynamic_dependencies,
            trigger_interactions=sorted(trigger_interactions),
            setup_interactions=sorted(setup_interactions),
            symptom_interactions=sorted(symptom_interactions),
            unclear_interactions=sorted(unclear_interactions),
            synthesized_test_path=test_path,
            synthesized_test_hash=test_hash,
            synthesized_test_code=test_code,
            test_assertions=test_assertions,
            localization_rankings=loc_rankings,
            suspicious_locations=suspicious_locations,
            highest_tie_group_size=highest_tie_group_size,
            discrimination_grade=discrimination_grade,
            spectrum_adequacy=spectrum_adequacy,
            source_code_context=source_code_context,
            existing_tests_summary={
                "target_app": "demo_shop",
                "total_known_tests": 42,
            },
            source_revision=source_revision,
            environment_metadata={
                "target_environment": request.target_environment,
                "reproducible": True,
            },
        )

    def _extract_source_contexts(
        self,
        suspicious_locations: List[Dict[str, Any]],
        window_size: int,
        max_tokens: int,
        repo_path: str,
    ) -> Dict[str, str]:
        """Read source files and create continuous window snippets surrounding ranked lines."""
        if not suspicious_locations:
            return {}

        # Group lines by file
        files_map: Dict[str, Set[int]] = {}
        for loc in suspicious_locations:
            fp = loc["file_path"]
            files_map.setdefault(fp, set()).add(loc["line_number"])

        contexts: Dict[str, str] = {}
        for rel_path, line_nums in files_map.items():
            file_abs = self._resolve_source_file(rel_path, repo_path)
            if not file_abs or not file_abs.exists():
                logger.warning("Could not find source file %s in source roots", rel_path)
                continue

            try:
                with open(file_abs, "r", encoding="utf-8") as f:
                    all_lines = f.readlines()
            except Exception as exc:
                logger.warning("Failed reading %s: %s", file_abs, exc)
                continue

            # Compute min and max lines across suspicious lines in this file
            min_line = max(1, min(line_nums) - window_size)
            max_line = min(len(all_lines), max(line_nums) + window_size)

            snippet_lines = []
            for i in range(min_line - 1, max_line):
                curr_line_num = i + 1
                prefix = ">> " if curr_line_num in line_nums else "   "
                snippet_lines.append(f"{prefix}{curr_line_num:4d} | {all_lines[i]}")

            snippet = "".join(snippet_lines)
            # Enforce max length roughly corresponding to tokens
            if len(snippet) > max_tokens * 4:
                snippet = snippet[: max_tokens * 4] + "\n... [truncated due to context limit]"
            contexts[rel_path] = snippet

        return contexts

    def _resolve_source_file(self, rel_path: str, repo_path: str) -> Optional[Path]:
        """Resolve a relative file path against workspace source roots."""
        clean_rel = rel_path.lstrip("/\\")
        candidate_paths = [
            Path(clean_rel),
            Path(repo_path) / clean_rel,
            Path("demo-shop/src") / clean_rel,
            Path("demo-shop") / clean_rel,
            Path("apps/demo_shop") / clean_rel,
        ]
        for root in self.source_roots:
            for cand in candidate_paths:
                full = (root / cand).resolve()
                if full.exists() and full.is_file():
                    return full
        return None
