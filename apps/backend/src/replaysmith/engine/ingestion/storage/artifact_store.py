"""Filesystem artifact storage for normalized workflows with path traversal defense."""

import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Union
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow

logger = logging.getLogger("replaysmith.ingestion.storage")

SAFE_WORKFLOW_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_\-]+$")


class WorkflowArtifactStore:
    """Safely persists and retrieves normalized workflow JSON artifacts."""

    def __init__(
        self,
        base_directory: Optional[Union[str, Path]] = None,
        base_dir: Optional[Union[str, Path]] = None,
    ) -> None:
        target = base_dir or base_directory
        if target:
            self.base_dir = Path(target).resolve()
        else:
            # Default to a local workspace storage path
            self.base_dir = Path("./storage/workflows").resolve()

        self.base_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_settings(cls, repo_root: Union[str, Path]) -> "WorkflowArtifactStore":
        """Build a store rooted at the configured workflow storage dir, resolved against ``repo_root``.

        A relative ``workflow_storage_dir`` (default ``./storage/workflows``) is anchored to the
        repository root rather than the process CWD so artifacts cannot land in a stray location.
        """
        from replaysmith.core.config import get_settings

        configured = Path(get_settings().workflow_storage_dir)
        root = configured if configured.is_absolute() else Path(repo_root) / configured
        return cls(base_dir=root)

    @property
    def diagnostic_experiments_dir(self) -> Path:
        """Directory holding diagnostic experiment manifests (``<base>/repair/diagnostic_experiments``)."""
        return (self.base_dir / "repair" / "diagnostic_experiments").resolve()

    def _resolve_safe_path(self, workflow_id: str) -> Path:
        """Enforce strict path traversal defense and alphanumeric naming."""
        clean_id = str(workflow_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid workflow ID: '{workflow_id}'. Must be alphanumeric with hyphens or underscores."
            )

        target = (self.base_dir / f"{clean_id}.json").resolve()
        # Verify target is strictly within base directory
        try:
            target.relative_to(self.base_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for workflow ID '{workflow_id}'.")

        return target

    def save(self, workflow: NormalizedWorkflow) -> Path:
        """Persist normalized workflow to disk using an atomic write pattern."""
        target_path = self._resolve_safe_path(workflow.workflow_id)
        temp_path = target_path.with_suffix(".tmp")

        # Dump to JSON
        workflow_data = workflow.model_dump(mode="json")
        encoded = json.dumps(workflow_data, indent=2, ensure_ascii=False)

        # Write to temporary file first, then atomically replace
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted workflow artifact: %s", target_path)
        return target_path

    def load(self, workflow_id: str) -> NormalizedWorkflow:
        """Read and deserialize a stored normalized workflow artifact; raises FileNotFoundError if not found."""
        target_path = self._resolve_safe_path(workflow_id)
        if not target_path.exists() or not target_path.is_file():
            raise FileNotFoundError(f"Workflow artifact not found for ID '{workflow_id}'.")

        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return NormalizedWorkflow.model_validate(data)

    def get(self, workflow_id: str) -> Optional[NormalizedWorkflow]:
        """Read and deserialize a stored normalized workflow artifact."""
        try:
            return self.load(workflow_id)
        except (FileNotFoundError, ValueError):
            return None

    def exists(self, workflow_id: str) -> bool:
        """Check if a workflow artifact exists on disk."""
        try:
            target_path = self._resolve_safe_path(workflow_id)
            return target_path.exists() and target_path.is_file()
        except ValueError:
            return False

    def export_json(self, workflow_id: str) -> str:
        """Export raw sanitized JSON string for downloading or sharing."""
        target_path = self._resolve_safe_path(workflow_id)
        if not target_path.exists() or not target_path.is_file():
            raise FileNotFoundError(f"Workflow artifact not found for ID '{workflow_id}'.")

        with open(target_path, "r", encoding="utf-8") as f:
            return f.read()

    def list_workflows(self) -> List[Dict[str, Any]]:
        """List summary descriptors for all stored workflow artifacts."""
        summaries: List[Dict[str, Any]] = []
        for file_path in self.base_dir.glob("*.json"):
            if file_path.name.endswith(("_value_graph.json", "_template.json", ".tmp")):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                summaries.append({
                    "workflow_id": data.get("workflow_id"),
                    "name": data.get("name"),
                    "schema_version": data.get("schema_version"),
                    "source_type": data.get("source_type"),
                    "request_count": data.get("request_count", 0),
                    "validation_status": data.get("validation_status"),
                    "ingested_at": data.get("ingested_at"),
                })
            except Exception as exc:
                logger.warning("Failed reading workflow descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("ingested_at") or "", reverse=True)

    def save_value_graph(self, graph: Any) -> Path:
        """Persist workflow value-flow dependency graph artifact to disk."""
        target_path = self._resolve_safe_path(f"{graph.workflow_id}_value_graph")
        temp_path = target_path.with_suffix(".tmp")

        data = graph.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted value graph artifact: %s", target_path)
        return target_path

    def load_value_graph(self, workflow_id: str) -> Optional[Any]:
        """Read and deserialize workflow value-flow dependency graph artifact if present."""
        try:
            target_path = self._resolve_safe_path(f"{workflow_id}_value_graph")
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph
            return WorkflowValueGraph.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading value graph for %s: %s", workflow_id, exc)
            return None

    def save_template(self, template: Any) -> Path:
        """Persist workflow template artifact to disk."""
        target_path = self._resolve_safe_path(f"{template.workflow_id}_template")
        temp_path = target_path.with_suffix(".tmp")

        data = template.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted workflow template artifact: %s", target_path)
        return target_path

    def load_template(self, workflow_id: str) -> Optional[Any]:
        """Read and deserialize workflow template artifact if present."""
        try:
            target_path = self._resolve_safe_path(f"{workflow_id}_template")
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.rebinding.models.template import WorkflowTemplate
            return WorkflowTemplate.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading workflow template for %s: %s", workflow_id, exc)
            return None

    load_workflow_template = load_template
    save_workflow_template = save_template

    def _resolve_safe_replay_path(self, replay_id: str) -> Path:
        """Resolve safe filesystem path for replay report within dedicated replays sub-directory."""
        clean_id = str(replay_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid replay ID: '{replay_id}'. Must be alphanumeric with hyphens or underscores."
            )

        replays_dir = (self.base_dir / "replays").resolve()
        replays_dir.mkdir(parents=True, exist_ok=True)

        target = (replays_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(replays_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for replay ID '{replay_id}'.")

        return target

    def save_replay_report(self, report: Any) -> Path:
        """Persist ReplayReport artifact to disk with atomic write."""
        target_path = self._resolve_safe_replay_path(report.replay_id)
        temp_path = target_path.with_suffix(".tmp")

        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted replay report artifact: %s", target_path)
        return target_path

    def load_replay_report(self, replay_id: str) -> Optional[Any]:
        """Read and deserialize ReplayReport artifact if found."""
        try:
            target_path = self._resolve_safe_replay_path(replay_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.replay.models.report import ReplayReport
            return ReplayReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading replay report %s: %s", replay_id, exc)
            return None

    def list_replay_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored replay reports, optionally filtered by workflow ID."""
        replays_dir = self.base_dir / "replays"
        if not replays_dir.exists():
            return []

        summaries: List[Dict[str, Any]] = []
        for file_path in replays_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                r_wf_id = data.get("workflow_id")
                if workflow_id and r_wf_id != workflow_id:
                    continue

                execution = data.get("execution", {})
                observed_failure = data.get("observed_failure")
                summaries.append({
                    "replay_id": data.get("replay_id"),
                    "workflow_id": r_wf_id,
                    "schema_version": data.get("schema_version"),
                    "status": execution.get("status"),
                    "duration_ms": execution.get("duration_ms"),
                    "interactions_attempted": execution.get("interactions_attempted", 0),
                    "interactions_successful": execution.get("interactions_successful", 0),
                    "interactions_failed": execution.get("interactions_failed", 0),
                    "reproduction_assessment": data.get("reproduction_assessment"),
                    "failure_category": observed_failure.get("failure_category") if observed_failure else None,
                    "created_at": data.get("created_at"),
                })
            except Exception as exc:
                logger.warning("Failed reading replay report descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)


    def _resolve_safe_minimization_path(self, minimization_id: str) -> Path:
        """Resolve safe filesystem path for minimization report within dedicated minimizations sub-directory."""
        clean_id = str(minimization_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid minimization ID: '{minimization_id}'. Must be alphanumeric with hyphens or underscores."
            )

        minimizations_dir = (self.base_dir / "minimizations").resolve()
        minimizations_dir.mkdir(parents=True, exist_ok=True)

        target = (minimizations_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(minimizations_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for minimization ID '{minimization_id}'.")

        return target

    def save_minimization_report(self, report: Any) -> Path:
        """Persist MinimizationReport artifact to disk with atomic write."""
        target_path = self._resolve_safe_minimization_path(report.minimization_id)
        temp_path = target_path.with_suffix(".tmp")

        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted minimization report artifact: %s", target_path)
        return target_path

    def load_minimization_report(self, minimization_id: str) -> Optional[Any]:
        """Read and deserialize MinimizationReport artifact if found."""
        try:
            target_path = self._resolve_safe_minimization_path(minimization_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.minimization.models.report import MinimizationReport
            return MinimizationReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading minimization report %s: %s", minimization_id, exc)
            return None

    def list_minimization_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored minimization reports, optionally filtered by workflow ID."""
        minimizations_dir = self.base_dir / "minimizations"
        if not minimizations_dir.exists():
            return []

        summaries: List[Dict[str, Any]] = []
        for file_path in minimizations_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                m_wf_id = data.get("workflow_id")
                if workflow_id and m_wf_id != workflow_id:
                    continue

                summaries.append({
                    "minimization_id": data.get("minimization_id"),
                    "workflow_id": m_wf_id,
                    "schema_version": data.get("schema_version"),
                    "algorithm": data.get("algorithm"),
                    "target_failure_hash": data.get("target_failure_hash"),
                    "original_interaction_count": data.get("original_interaction_count"),
                    "minimized_interaction_count": data.get("minimized_interaction_count"),
                    "reduction_ratio": data.get("reduction_ratio"),
                    "is_1_minimal": data.get("is_1_minimal"),
                    "total_evaluations": data.get("total_evaluations"),
                    "cached_evaluations": data.get("cached_evaluations"),
                    "invalid_candidates_avoided": data.get("invalid_candidates_avoided"),
                    "total_duration_seconds": data.get("total_duration_seconds"),
                    "created_at": data.get("created_at"),
                })
            except Exception as exc:
                logger.warning("Failed reading minimization report descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    def _resolve_safe_necessity_path(self, analysis_id: str) -> Path:
        """Resolve safe filesystem path for necessity report within dedicated necessity sub-directory."""
        clean_id = str(analysis_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid necessity analysis ID: '{analysis_id}'. Must be alphanumeric with hyphens or underscores."
            )

        necessity_dir = (self.base_dir / "necessity").resolve()
        necessity_dir.mkdir(parents=True, exist_ok=True)

        target = (necessity_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(necessity_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for necessity analysis ID '{analysis_id}'.")

        return target

    def save_necessity_report(self, report: Any) -> Path:
        """Persist NecessityMapReport artifact to disk with atomic write."""
        target_path = self._resolve_safe_necessity_path(report.analysis_id)
        temp_path = target_path.with_suffix(".tmp")

        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted necessity report artifact: %s", target_path)
        return target_path

    def load_necessity_report(self, analysis_id: str) -> Optional[Any]:
        """Read and deserialize NecessityMapReport artifact if found."""
        try:
            target_path = self._resolve_safe_necessity_path(analysis_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.necessity.models.report import NecessityMapReport
            return NecessityMapReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading necessity report %s: %s", analysis_id, exc)
            return None

    def list_necessity_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored necessity reports, optionally filtered by workflow ID."""
        necessity_dir = self.base_dir / "necessity"
        if not necessity_dir.exists():
            return []

        summaries: List[Dict[str, Any]] = []
        for file_path in necessity_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                n_wf_id = data.get("workflow_id")
                if workflow_id and n_wf_id != workflow_id:
                    continue

                summaries.append({
                    "analysis_id": data.get("analysis_id"),
                    "workflow_id": n_wf_id,
                    "target_failure_hash": data.get("target_failure_hash"),
                    "total_interactions": data.get("total_interactions"),
                    "total_experiments": data.get("total_experiments"),
                    "role_distribution": data.get("role_distribution"),
                    "execution_time_seconds": data.get("execution_time_seconds"),
                    "created_at": data.get("created_at"),
                })
            except Exception as exc:
                logger.warning("Failed reading necessity report descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    def _resolve_safe_synthesis_path(self, synthesis_id: str) -> Path:
        """Resolve safe filesystem path for synthesis report within dedicated synthesis sub-directory."""
        clean_id = str(synthesis_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid synthesis ID: '{synthesis_id}'. Must be alphanumeric with hyphens or underscores."
            )

        synthesis_dir = (self.base_dir / "synthesis").resolve()
        synthesis_dir.mkdir(parents=True, exist_ok=True)

        target = (synthesis_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(synthesis_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for synthesis ID '{synthesis_id}'.")

        return target

    def save_synthesis_report(self, report: Any) -> Path:
        """Persist SynthesisReport artifact to disk with atomic write."""
        target_path = self._resolve_safe_synthesis_path(report.synthesis_id)
        temp_path = target_path.with_suffix(".tmp")

        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted synthesis report artifact: %s", target_path)
        return target_path

    def load_synthesis_report(self, synthesis_id: str) -> Optional[Any]:
        """Read and deserialize SynthesisReport artifact if found."""
        try:
            target_path = self._resolve_safe_synthesis_path(synthesis_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.synthesis.models.synthesis_report import SynthesisReport
            return SynthesisReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading synthesis report %s: %s", synthesis_id, exc)
            return None

    def list_synthesis_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored synthesis reports, optionally filtered by workflow ID."""
        synthesis_dir = self.base_dir / "synthesis"
        if not synthesis_dir.exists():
            return []

        summaries: List[Dict[str, Any]] = []
        for file_path in synthesis_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                s_wf_id = data.get("workflow_id")
                if workflow_id and s_wf_id != workflow_id:
                    continue

                summaries.append({
                    "synthesis_id": data.get("synthesis_id", file_path.stem),
                    "workflow_id": s_wf_id,
                    "target_failure_hash": data.get("target_failure_hash"),
                    "created_at": data.get("created_at"),
                    "overall_quality": data.get("quality_metrics", {}).get("overall_quality", "UNKNOWN"),
                    "is_discriminating": data.get("verification", {}).get("is_discriminating") if data.get("verification") else None,
                })
            except Exception as exc:
                logger.warning("Failed reading synthesis report descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    def save_generated_test_file(self, workflow_id: str, synthesis_id: str, code: str) -> Path:
        """Save synthesized Python test script to generated_tests directory."""
        tests_dir = (self.base_dir / "generated_tests").resolve()
        tests_dir.mkdir(parents=True, exist_ok=True)
        clean_wf = str(workflow_id).replace("-", "_")
        clean_synth = str(synthesis_id).replace("-", "_")
        target_path = (tests_dir / f"test_regression_{clean_wf}_{clean_synth}.py").resolve()

        with open(target_path, "w", encoding="utf-8") as f:
            f.write(code)

        logger.info("Persisted generated test script: %s", target_path)
        return target_path

    def load_generated_test_file(self, workflow_id: str, synthesis_id: str) -> Optional[str]:
        """Load synthesized Python test script if found."""
        tests_dir = (self.base_dir / "generated_tests").resolve()
        clean_wf = str(workflow_id).replace("-", "_")
        clean_synth = str(synthesis_id).replace("-", "_")
        target_path = (tests_dir / f"test_regression_{clean_wf}_{clean_synth}.py").resolve()
        if not target_path.exists() or not target_path.is_file():
            return None
        return target_path.read_text(encoding="utf-8")

    def _resolve_safe_localization_path(self, localization_id: str) -> Path:
        """Resolve safe filesystem path for localization report within dedicated localization sub-directory."""
        clean_id = str(localization_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid localization ID: '{localization_id}'. Must be alphanumeric with hyphens or underscores."
            )

        localization_dir = (self.base_dir / "localization").resolve()
        localization_dir.mkdir(parents=True, exist_ok=True)

        target = (localization_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(localization_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for localization ID '{localization_id}'.")

        return target

    def save_localization_report(self, report: Any) -> Path:
        """Persist FaultLocalizationReport artifact to disk with atomic write."""
        target_path = self._resolve_safe_localization_path(report.localization_id)
        temp_path = target_path.with_suffix(".tmp")

        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)

        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(target_path)
        logger.info("Persisted localization report artifact: %s", target_path)
        return target_path

    def load_localization_report(self, localization_id: str) -> Optional[Any]:
        """Read and deserialize FaultLocalizationReport artifact if found."""
        try:
            target_path = self._resolve_safe_localization_path(localization_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.localization.models import FaultLocalizationReport
            return FaultLocalizationReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading localization report %s: %s", localization_id, exc)
            return None

    def list_localization_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored localization reports, optionally filtered by workflow ID."""
        localization_dir = self.base_dir / "localization"
        if not localization_dir.exists():
            return []

        summaries: List[Dict[str, Any]] = []
        for file_path in localization_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                loc_wf_id = data.get("workflow_id")
                if workflow_id and loc_wf_id != workflow_id:
                    continue

                top_1 = data.get("top_1_location")
                top_1_desc = f"{top_1.get('file_path')}:{top_1.get('line_number')}" if top_1 else None

                summaries.append({
                    "localization_id": data.get("localization_id", file_path.stem),
                    "workflow_id": loc_wf_id,
                    "target_failure_hash": data.get("target_failure_hash"),
                    "synthesis_id": data.get("synthesis_id"),
                    "created_at": data.get("created_at"),
                    "quality_grade": data.get("evidence_summary", {}).get("quality_grade", "UNKNOWN"),
                    "total_rankings": len(data.get("rankings", [])),
                    "top_1_location": top_1_desc,
                    "top_1_score": top_1.get("ochiai_score") if top_1 else None,
                })
            except Exception as exc:
                logger.warning("Failed reading localization report descriptor %s: %s", file_path, exc)

        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    # -------------------------------------------------------------------------
    # Automated Program Repair (APR) Artifact Persistence
    # -------------------------------------------------------------------------

    def _resolve_safe_repair_path(self, subfolder: str, item_id: str) -> Path:
        """Enforce path traversal defense for repair artifacts."""
        clean_id = str(item_id).strip()
        if not clean_id or not SAFE_WORKFLOW_ID_PATTERN.match(clean_id):
            raise ValueError(
                f"Invalid repair artifact ID: '{item_id}'. Must be alphanumeric with hyphens or underscores."
            )
        repair_dir = (self.base_dir / "repair" / subfolder).resolve()
        repair_dir.mkdir(parents=True, exist_ok=True)
        target = (repair_dir / f"{clean_id}.json").resolve()
        try:
            target.relative_to(self.base_dir)
        except ValueError:
            raise ValueError(f"Path traversal detected for repair artifact ID '{item_id}'.")
        return target

    def save_repair_request(self, req: Any) -> Path:
        """Persist RepairRequest artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("requests", req.repair_id)
        temp_path = target_path.with_suffix(".tmp")
        data = req.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair request artifact: %s", target_path)
        return target_path

    def load_repair_request(self, repair_id: str) -> Optional[Any]:
        """Load and deserialize RepairRequest artifact."""
        try:
            target_path = self._resolve_safe_repair_path("requests", repair_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.models import RepairRequest
            return RepairRequest.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair request %s: %s", repair_id, exc)
            return None

    def list_repair_requests(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored repair requests."""
        req_dir = self.base_dir / "repair" / "requests"
        if not req_dir.exists():
            return []
        summaries: List[Dict[str, Any]] = []
        for file_path in req_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if workflow_id and data.get("workflow_id") != workflow_id:
                    continue
                summaries.append({
                    "repair_id": data.get("repair_id", file_path.stem),
                    "workflow_id": data.get("workflow_id"),
                    "status": data.get("status"),
                    "created_at": data.get("created_at"),
                    "base_source_revision": data.get("base_source_revision"),
                })
            except Exception as exc:
                logger.warning("Failed reading repair request descriptor %s: %s", file_path, exc)
        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    def save_repair_candidate(self, candidate: Any) -> Path:
        """Persist PatchCandidate artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("candidates", candidate.candidate_id)
        temp_path = target_path.with_suffix(".tmp")
        data = candidate.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair candidate artifact: %s", target_path)
        return target_path

    def load_repair_candidate(self, candidate_id: str) -> Optional[Any]:
        """Load and deserialize PatchCandidate artifact."""
        try:
            target_path = self._resolve_safe_repair_path("candidates", candidate_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.models import PatchCandidate
            return PatchCandidate.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair candidate %s: %s", candidate_id, exc)
            return None

    def list_repair_candidates(self, repair_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored repair candidates."""
        cand_dir = self.base_dir / "repair" / "candidates"
        if not cand_dir.exists():
            return []
        summaries: List[Dict[str, Any]] = []
        for file_path in cand_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if repair_id and data.get("repair_id") != repair_id:
                    continue
                summaries.append({
                    "candidate_id": data.get("candidate_id", file_path.stem),
                    "repair_id": data.get("repair_id"),
                    "validation_status": data.get("validation_status"),
                    "generation_provider": data.get("generation_provider"),
                    "files_changed": data.get("files_changed", []),
                    "lines_added": data.get("lines_added", 0),
                    "lines_removed": data.get("lines_removed", 0),
                    "generation_timestamp": data.get("generation_timestamp"),
                })
            except Exception as exc:
                logger.warning("Failed reading repair candidate descriptor %s: %s", file_path, exc)
        return sorted(summaries, key=lambda s: s.get("generation_timestamp") or "", reverse=True)

    def save_repair_validation(self, validation: Any) -> Path:
        """Persist PatchValidationResult artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("validations", validation.candidate_id)
        temp_path = target_path.with_suffix(".tmp")
        data = validation.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair validation artifact: %s", target_path)
        return target_path

    def load_repair_validation(self, candidate_id: str) -> Optional[Any]:
        """Load and deserialize PatchValidationResult artifact."""
        try:
            target_path = self._resolve_safe_repair_path("validations", candidate_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.models import PatchValidationResult
            return PatchValidationResult.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair validation %s: %s", candidate_id, exc)
            return None

    def save_repair_report(self, report: Any) -> Path:
        """Persist RepairReport artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("reports", report.repair_id)
        temp_path = target_path.with_suffix(".tmp")
        data = report.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair report artifact: %s", target_path)
        return target_path

    def load_repair_report(self, repair_id: str) -> Optional[Any]:
        """Load and deserialize RepairReport artifact."""
        try:
            target_path = self._resolve_safe_repair_path("reports", repair_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.models import RepairReport
            return RepairReport.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair report %s: %s", repair_id, exc)
            return None

    def list_repair_reports(self, workflow_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """List summary descriptors of stored repair reports."""
        rep_dir = self.base_dir / "repair" / "reports"
        if not rep_dir.exists():
            return []
        summaries: List[Dict[str, Any]] = []
        for file_path in rep_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if workflow_id and data.get("workflow_id") != workflow_id:
                    continue
                summaries.append({
                    "repair_id": data.get("repair_id", file_path.stem),
                    "workflow_id": data.get("workflow_id"),
                    "outcome": data.get("outcome"),
                    "candidates_generated": data.get("candidates_generated_count", 0),
                    "candidates_validated": data.get("candidates_validated_count", 0),
                    "accepted_candidate_id": data.get("accepted_candidate_id"),
                    "created_at": data.get("created_at"),
                })
            except Exception as exc:
                logger.warning("Failed reading repair report descriptor %s: %s", file_path, exc)
        return sorted(summaries, key=lambda s: s.get("created_at") or "", reverse=True)

    def save_repair_agent_state(self, state: Any) -> Path:
        """Persist AgentState artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("agent_states", state.repair_id)
        temp_path = target_path.with_suffix(".tmp")
        data = state.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair agent state artifact: %s", target_path)
        return target_path

    def load_repair_agent_state(self, repair_id: str) -> Optional[Any]:
        """Load and deserialize AgentState artifact."""
        try:
            target_path = self._resolve_safe_repair_path("agent_states", repair_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.agent.agent_state import AgentState
            return AgentState.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair agent state %s: %s", repair_id, exc)
            return None

    def save_repair_experiment_manifest(self, manifest: Any) -> Path:
        """Persist ExperimentManifest artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("repair_experiments", manifest.experiment_id)
        temp_path = target_path.with_suffix(".tmp")
        data = manifest.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted repair experiment manifest: %s", target_path)
        return target_path

    def load_repair_experiment_manifest(self, experiment_id: str) -> Optional[Any]:
        """Load and deserialize ExperimentManifest artifact."""
        try:
            target_path = self._resolve_safe_repair_path("repair_experiments", experiment_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.experiments.models import ExperimentManifest
            return ExperimentManifest.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading repair experiment manifest %s: %s", experiment_id, exc)
            return None

    def list_repair_experiment_manifests(self) -> List[Dict[str, Any]]:
        """List summary descriptors of stored repair experiment manifests."""
        exp_dir = self.base_dir / "repair_experiments"
        if not exp_dir.exists():
            return []
        summaries: List[Dict[str, Any]] = []
        for file_path in exp_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                summaries.append({
                    "experiment_id": data.get("experiment_id", file_path.stem),
                    "repair_id": data.get("repair_id"),
                    "experiment_type": data.get("experiment_type"),
                    "provider_name": data.get("provider_name"),
                    "model_identifier": data.get("model_identifier"),
                    "final_outcome": data.get("final_outcome"),
                    "duration_seconds": data.get("duration_seconds"),
                    "timestamp": data.get("timestamp"),
                })
            except Exception as exc:
                logger.warning("Failed reading experiment manifest %s: %s", file_path, exc)
        return sorted(summaries, key=lambda s: s.get("timestamp") or "", reverse=True)

    def save_diagnostic_experiment_manifest(self, manifest: Any) -> Path:
        """Persist DiagnosticExperimentManifest artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("diagnostic_experiments", manifest.experiment_id)
        temp_path = target_path.with_suffix(".tmp")
        data = manifest.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted diagnostic experiment manifest: %s", target_path)
        return target_path

    def load_diagnostic_experiment_manifest(self, experiment_id: str) -> Optional[Any]:
        """Load and deserialize DiagnosticExperimentManifest artifact."""
        try:
            target_path = self._resolve_safe_repair_path("diagnostic_experiments", experiment_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.diagnostic.models import DiagnosticExperimentManifest
            return DiagnosticExperimentManifest.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading diagnostic experiment manifest %s: %s", experiment_id, exc)
            return None

    def list_diagnostic_experiment_manifests(self) -> List[Dict[str, Any]]:
        """List summary descriptors of stored diagnostic experiment manifests."""
        diag_dir = self.diagnostic_experiments_dir
        if not diag_dir.exists():
            return []
        summaries: List[Dict[str, Any]] = []
        for file_path in diag_dir.glob("*.json"):
            if file_path.name.endswith(".tmp"):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("experiment_type") != "CODE_UNDERSTANDING_DIAGNOSTIC":
                    continue
                summaries.append({
                    "experiment_id": data.get("experiment_id", file_path.stem),
                    "condition": data.get("condition"),
                    "attempt_number": data.get("attempt_number"),
                    "model_identifier": data.get("model_identifier"),
                    "outcome": data.get("outcome"),
                    "decision": (data.get("parsed_diagnosis") or {}).get("decision"),
                    "latency_seconds": data.get("latency_seconds"),
                    "timestamp": data.get("timestamp"),
                })
            except Exception as exc:
                logger.warning("Failed reading diagnostic manifest %s: %s", file_path, exc)
        return sorted(summaries, key=lambda s: s.get("timestamp") or "", reverse=True)

    def save_diagnostic_suite_summary(self, summary: Any) -> Path:
        """Persist DiagnosticSuiteSummary artifact atomically to disk."""
        target_path = self._resolve_safe_repair_path("diagnostic_suites", summary.suite_id)
        temp_path = target_path.with_suffix(".tmp")
        data = summary.model_dump(mode="json")
        encoded = json.dumps(data, indent=2, ensure_ascii=False)
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        temp_path.replace(target_path)
        logger.info("Persisted diagnostic suite summary: %s", target_path)
        return target_path

    def load_diagnostic_suite_summary(self, suite_id: str) -> Optional[Any]:
        """Load and deserialize DiagnosticSuiteSummary artifact."""
        try:
            target_path = self._resolve_safe_repair_path("diagnostic_suites", suite_id)
            if not target_path.exists() or not target_path.is_file():
                return None
            with open(target_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            from replaysmith.engine.repair.diagnostic.models import DiagnosticSuiteSummary
            return DiagnosticSuiteSummary.model_validate(data)
        except Exception as exc:
            logger.warning("Failed loading diagnostic suite summary %s: %s", suite_id, exc)
            return None




