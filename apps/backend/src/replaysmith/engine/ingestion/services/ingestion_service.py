"""Orchestration service coordinating parsing, redaction, normalization, validation, and storage."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import uuid
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.metadata import ValidationStatus, WorkflowSourceType
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.normalizers.workflow_normalizer import WorkflowNormalizer
from replaysmith.engine.ingestion.parsers.base import BaseTrafficParser
from replaysmith.engine.ingestion.parsers.har_parser import HAR12Parser
from replaysmith.engine.ingestion.security.redaction import SensitiveDataRedactor
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.ingestion.validators.workflow_validator import (
    ValidationReport,
    WorkflowValidator,
)

logger = logging.getLogger("replaysmith.ingestion.service")


class IngestionResult(BaseModel):
    """Result returned after ingesting and normalizing a network capture."""

    workflow_id: str
    name: Optional[str] = None
    is_successful: bool
    validation_status: ValidationStatus
    request_count: int = 0
    target_origin: Optional[str] = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    info: List[str] = Field(default_factory=list)
    total_redactions: int = 0
    artifact_saved: bool = False
    artifact_path: Optional[str] = None
    workflow: Optional[NormalizedWorkflow] = None


class WorkflowStats(BaseModel):
    """High-level breakdown of methods, domains, and statuses in a workflow."""

    methods: Dict[str, int] = Field(default_factory=dict)
    status_codes: Dict[int, int] = Field(default_factory=dict)
    hosts: Dict[str, int] = Field(default_factory=dict)
    total_requests: int = 0
    total_redactions: int = 0
    is_executable: bool = False
    dependency_candidates: List[Dict[str, Any]] = Field(default_factory=list)


class PreviewResult(BaseModel):
    """Evaluation summary returned by the workflow preview inspector."""

    workflow_id: str
    name: Optional[str] = None
    schema_version: str
    source_type: str
    target_origin: Optional[str] = None
    validation: ValidationReport
    stats: WorkflowStats


class WorkflowIngestionService:
    """Coordinates the end-to-end transformation of raw traffic into normalized workflows."""

    def __init__(
        self,
        parser: Optional[BaseTrafficParser] = None,
        redactor: Optional[SensitiveDataRedactor] = None,
        store: Optional[WorkflowArtifactStore] = None,
    ) -> None:
        self.parser = parser or HAR12Parser()
        self.redactor = redactor or SensitiveDataRedactor()
        self.store = store or WorkflowArtifactStore()

    def ingest_har(
        self,
        source: Union[str, bytes, Dict[str, Any]],
        name: Optional[str] = None,
        persist: bool = True,
    ) -> IngestionResult:
        """Parse raw HAR content, redact secrets, normalize entities, validate integrity, and persist."""
        workflow_id = str(uuid.uuid4())
        logger.info("Beginning HAR ingestion for workflow_id: %s (name: %s)", workflow_id, name)

        # 1. Parse Traffic
        parse_result = self.parser.parse(source)
        if not parse_result.is_successful:
            logger.warning("HAR parsing failed for %s: %s", workflow_id, parse_result.errors)
            return IngestionResult(
                workflow_id=workflow_id,
                name=name,
                is_successful=False,
                validation_status=ValidationStatus.INVALID,
                errors=parse_result.errors,
                warnings=parse_result.warnings,
            )

        # 2. Cryptographic Sensitive Data Redaction
        redacted_interactions, redaction_summary = self.redactor.redact_interactions(
            parse_result.interactions
        )

        # 3. Normalization
        workflow = WorkflowNormalizer.normalize_workflow(
            workflow_id=workflow_id,
            interactions=redacted_interactions,
            source_type=WorkflowSourceType.HAR_UPLOAD,
            metadata=parse_result.metadata,
            target_origin=parse_result.target_origin,
            name=name,
        )
        workflow.redaction_summary = redaction_summary
        workflow.warnings.extend(parse_result.warnings)

        # 4. Workflow Validation
        validation_report = WorkflowValidator.validate(workflow)
        workflow.validation_status = validation_report.status
        workflow.errors = list(validation_report.errors)
        # Deduplicate warnings
        combined_warnings = list(dict.fromkeys(workflow.warnings + validation_report.warnings))
        workflow.warnings = combined_warnings

        # 5. Safe Artifact Persistence
        artifact_path: Optional[Path] = None
        saved = False
        if persist and workflow.is_executable():
            try:
                artifact_path = self.store.save(workflow)
                saved = True
            except Exception as exc:
                logger.error("Failed to persist workflow %s: %s", workflow_id, exc, exc_info=True)
                workflow.warnings.append(f"Persistence warning: {exc}")

        return IngestionResult(
            workflow_id=workflow.workflow_id,
            name=workflow.name,
            is_successful=workflow.is_executable(),
            validation_status=workflow.validation_status,
            request_count=workflow.request_count,
            target_origin=workflow.target_origin,
            errors=workflow.errors,
            warnings=workflow.warnings,
            info=validation_report.info,
            total_redactions=redaction_summary.total_redactions,
            artifact_saved=saved,
            artifact_path=str(artifact_path) if artifact_path else None,
            workflow=workflow,
        )

    def preview_workflow(self, workflow_input: Union[Dict[str, Any], NormalizedWorkflow]) -> PreviewResult:
        """Inspect and generate statistics for a workflow without mutating state."""
        if isinstance(workflow_input, NormalizedWorkflow):
            wf = workflow_input
        else:
            wf = NormalizedWorkflow.model_validate(workflow_input)

        validation_report = WorkflowValidator.validate(wf)

        # Compile stats and detect candidate dynamic dependencies
        methods: Dict[str, int] = {}
        status_codes: Dict[int, int] = {}
        hosts: Dict[str, int] = {}
        dependency_candidates: List[Dict[str, Any]] = []
        seen_values: Dict[str, Dict[str, Any]] = {}

        for inter in wf.interactions:
            m = inter.request.method
            methods[m] = methods.get(m, 0) + 1

            h = inter.request.host
            hosts[h] = hosts.get(h, 0) + 1

            if inter.response:
                sc = inter.response.status_code
                status_codes[sc] = status_codes.get(sc, 0) + 1

            # Check if this request references previously seen dynamic values
            req = inter.request
            for h_item in req.headers:
                for val, src in seen_values.items():
                    if val in h_item.value:
                        dependency_candidates.append({
                            "source_interaction": src["sequence_number"],
                            "source_key": src["key"],
                            "target_interaction": inter.sequence_index,
                            "target_location": f"header:{h_item.name}",
                        })
            for val, src in seen_values.items():
                if val in req.normalized_url:
                    dependency_candidates.append({
                        "source_interaction": src["sequence_number"],
                        "source_key": src["key"],
                        "target_interaction": inter.sequence_index,
                        "target_location": "url",
                    })

            # Check response body for candidate dynamic values to track for future steps
            if inter.response and inter.response.body and inter.response.body.json_payload:
                def extract_candidates(obj: Any, prefix: str = "") -> None:
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            extract_candidates(v, f"{prefix}.{k}" if prefix else k)
                    elif isinstance(obj, list):
                        for idx, v in enumerate(obj):
                            extract_candidates(v, f"{prefix}[{idx}]")
                    elif isinstance(obj, (str, int)) and not isinstance(obj, bool):
                        sval = str(obj).strip()
                        if len(sval) >= 4:
                            if sval.lower() not in {"true", "false", "null", "none", "ok", "success", "error"}:
                                if sval not in seen_values:
                                    seen_values[sval] = {
                                        "sequence_number": inter.sequence_index,
                                        "key": prefix,
                                    }

                extract_candidates(inter.response.body.json_payload)

        stats = WorkflowStats(
            methods=methods,
            status_codes=status_codes,
            hosts=hosts,
            total_requests=wf.request_count,
            total_redactions=wf.redaction_summary.total_redactions,
            is_executable=wf.is_executable(),
            dependency_candidates=dependency_candidates,
        )

        return PreviewResult(
            workflow_id=wf.workflow_id,
            name=wf.name,
            schema_version=wf.schema_version,
            source_type=wf.source_type.value,
            target_origin=wf.target_origin,
            validation=validation_report,
            stats=stats,
        )
