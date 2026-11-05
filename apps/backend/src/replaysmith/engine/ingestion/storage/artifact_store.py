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
