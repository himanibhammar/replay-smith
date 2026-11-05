"""API routes for workflow ingestion, preview, inspection, and export."""

import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, File, Form, Request, Response, UploadFile, status
from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import BadRequestError, EntityNotFoundError, ValidationException
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.models.metadata import ValidationStatus
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.parsers.har_parser import HAR12Parser
from replaysmith.engine.ingestion.services.ingestion_service import (
    PreviewResult,
    WorkflowIngestionService,
)
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph
from replaysmith.schemas.common import APIResponse
from replaysmith.schemas.workflow import (
    WorkflowDescriptorResponse,
    WorkflowIngestResponse,
    WorkflowValueAnalysisResponse,
)

logger = logging.getLogger("replaysmith.api.workflows")

router = APIRouter(prefix="/workflows", tags=["Workflows"])


def _get_service(settings: Settings) -> WorkflowIngestionService:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return WorkflowIngestionService(store=store)


def _get_analyzer(settings: Settings) -> WorkflowValueAnalyzer:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return WorkflowValueAnalyzer(artifact_store=store)


@router.post(
    "/ingest/har",
    response_model=APIResponse[WorkflowIngestResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Ingest HAR Archive",
    description="Accepts a HAR 1.2 network archive, sanitizes sensitive fields, canonicalizes interactions, and stores the normalized workflow artifact.",
)
async def ingest_har(
    request: Request,
    file: UploadFile = File(..., description="HAR 1.2 or JSON network traffic recording"),
    name: Optional[str] = Form(default=None, description="Descriptive label for the workflow"),
    description: Optional[str] = Form(default=None, description="Optional workflow documentation"),
    tags: Optional[str] = Form(default=None, description="Comma-separated categorization tags"),
) -> APIResponse[WorkflowIngestResponse]:
    """Ingest, redact, normalize, validate, and persist an uploaded HAR file."""
    start_time = time.perf_counter()
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()

    filename = file.filename or ""
    if not (filename.lower().endswith(".har") or filename.lower().endswith(".json")):
        raise BadRequestError(
            f"Invalid file extension for '{filename}'. Uploaded capture must be .har or .json."
        )

    # Validate file size defensively in streaming chunks
    max_bytes = settings.max_har_upload_size_mb * 1024 * 1024
    content_chunks = []
    total_bytes = 0

    while True:
        chunk = await file.read(1024 * 1024)  # 1MB chunks
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise BadRequestError(
                f"File exceeds maximum upload size of {settings.max_har_upload_size_mb} MB."
            )
        content_chunks.append(chunk)

    raw_bytes = b"".join(content_chunks)
    if not raw_bytes:
        raise BadRequestError("Uploaded file is empty.")

    try:
        content_str = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BadRequestError("Uploaded file could not be decoded as UTF-8 text.") from exc

    service = _get_service(settings)
    effective_name = name or Path(filename).stem
    result = service.ingest_har(content_str, name=effective_name, persist=True)

    elapsed_ms = (time.perf_counter() - start_time) * 1000
    logger.info(
        "Ingestion completed: id=%s size=%d bytes interactions=%d status=%s duration=%.2fms correlation_id=%s",
        result.workflow_id,
        total_bytes,
        result.request_count,
        result.validation_status.value,
        elapsed_ms,
        cid,
    )

    if not result.is_successful and not result.workflow:
        # HAR parsing failure
        raise BadRequestError(
            f"HAR parsing failed: {'; '.join(result.errors) if result.errors else 'Invalid traffic structure'}"
        )

    if result.validation_status == ValidationStatus.INVALID:
        raise ValidationException(
            message="Workflow validation failed with fatal integrity errors.",
            detail=result.errors,
        )

    data = WorkflowIngestResponse(
        workflow_id=result.workflow_id,
        name=result.name,
        request_count=result.request_count,
        validation_status=result.validation_status.value,
        target_origin=result.target_origin,
        errors=result.errors,
        warnings=result.warnings,
        info=result.info,
        total_redactions=result.total_redactions,
        artifact_saved=result.artifact_saved,
        artifact_path=result.artifact_path,
    )

    return APIResponse[WorkflowIngestResponse](
        status="success",
        message="Workflow successfully ingested and normalized.",
        data=data,
        correlation_id=cid,
    )


@router.post(
    "/preview",
    response_model=APIResponse[PreviewResult],
    status_code=status.HTTP_200_OK,
    summary="Preview Workflow",
    description="Inspects and computes statistics, validation reports, and dynamic dependency candidates without persisting to storage.",
)
async def preview_workflow(
    request: Request,
    payload: Dict[str, Any] = Body(..., description="HAR 1.2 traffic structure or NormalizedWorkflow JSON"),
) -> APIResponse[PreviewResult]:
    """Parse and inspect traffic or normalized workflow without persisting."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    service = _get_service(settings)

    if "log" in payload or "entries" in payload:
        # Raw HAR payload provided for preview
        ingest_result = service.ingest_har(payload, persist=False)
        if not ingest_result.workflow:
            raise BadRequestError(
                f"Failed to parse HAR preview: {'; '.join(ingest_result.errors)}"
            )
        preview_data = service.preview_workflow(ingest_result.workflow)
    elif "interactions" in payload and "workflow_id" in payload:
        # Pre-normalized workflow payload provided
        try:
            workflow = NormalizedWorkflow.model_validate(payload)
            preview_data = service.preview_workflow(workflow)
        except Exception as exc:
            raise BadRequestError(f"Invalid NormalizedWorkflow schema: {exc}") from exc
    else:
        raise BadRequestError(
            "Unrecognized workflow payload. Must be a HAR log object or NormalizedWorkflow JSON."
        )

    return APIResponse[PreviewResult](
        status="success",
        message="Workflow preview generated successfully.",
        data=preview_data,
        correlation_id=cid,
    )


@router.get(
    "",
    response_model=APIResponse[List[WorkflowDescriptorResponse]],
    status_code=status.HTTP_200_OK,
    summary="List Stored Workflows",
    description="Returns metadata summaries for all workflows currently stored in the artifact repository.",
)
async def list_workflows(
    request: Request,
) -> APIResponse[List[WorkflowDescriptorResponse]]:
    """List descriptors for all stored normalized workflows."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    descriptors = store.list_workflows()

    data = [
        WorkflowDescriptorResponse(
            workflow_id=d["workflow_id"],
            name=d.get("name"),
            created_at=d.get("created_at"),
            request_count=d.get("request_count", 0),
            target_origin=d.get("target_origin"),
            validation_status=d.get("validation_status", "UNKNOWN"),
        )
        for d in descriptors
    ]

    return APIResponse[List[WorkflowDescriptorResponse]](
        status="success",
        message=f"Retrieved {len(data)} workflow descriptor(s).",
        data=data,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}",
    response_model=APIResponse[NormalizedWorkflow],
    status_code=status.HTTP_200_OK,
    summary="Get Normalized Workflow",
    description="Retrieves the full normalized canonical workflow JSON representation by workflow ID.",
)
async def get_workflow(
    request: Request,
    workflow_id: str,
) -> APIResponse[NormalizedWorkflow]:
    """Retrieve a single stored workflow by ID."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    try:
        workflow = store.load(workflow_id)
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except ValueError as exc:
        raise BadRequestError(str(exc))

    return APIResponse[NormalizedWorkflow](
        status="success",
        message="Workflow retrieved successfully.",
        data=workflow,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/export",
    status_code=status.HTTP_200_OK,
    summary="Export Workflow JSON",
    description="Streams the normalized workflow JSON as a downloadable attachment.",
)
async def export_workflow(
    request: Request,
    workflow_id: str,
) -> Response:
    """Export and stream normalized workflow as an attachment."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    try:
        json_data = store.export_json(workflow_id)
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except ValueError as exc:
        raise BadRequestError(str(exc))

    return Response(
        content=json_data,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{workflow_id}.json"',
            "X-Correlation-ID": get_correlation_id() or "",
        },
    )


@router.post(
    "/{workflow_id}/analyze/values",
    response_model=APIResponse[WorkflowValueAnalysisResponse],
    status_code=status.HTTP_200_OK,
    summary="Analyze Workflow Dynamic Values",
    description="Extracts candidate values from requests and responses, infers producer-consumer dependencies, and persists value graph and templated workflow artifacts.",
)
async def analyze_workflow_values(
    request: Request,
    workflow_id: str,
) -> APIResponse[WorkflowValueAnalysisResponse]:
    """Execute dynamic value extraction and producer-consumer correlation on a stored workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    analyzer = _get_analyzer(settings)

    try:
        graph, template = analyzer.analyze_by_id(workflow_id=workflow_id, persist=True)
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except ValueError as exc:
        raise BadRequestError(str(exc))

    stats = graph.statistics
    data = WorkflowValueAnalysisResponse(
        workflow_id=graph.workflow_id,
        schema_version=graph.schema_version,
        total_extracted_values=stats.get("total_extracted_values", 0),
        produced_values_count=stats.get("produced_values_count", 0),
        consumed_values_count=stats.get("consumed_values_count", 0),
        total_dependencies=stats.get("total_dependencies", 0),
        confirmed_dependencies=stats.get("confirmed_dependencies", 0),
        ambiguous_candidates=stats.get("ambiguous_candidates", 0),
        protected_credentials=stats.get("protected_credentials", 0),
        unresolved_consumers=stats.get("unresolved_consumers", 0),
        total_placeholders=template.total_placeholders,
        statistics=stats,
        diagnostics=graph.diagnostics,
    )

    return APIResponse[WorkflowValueAnalysisResponse](
        status="success",
        message="Workflow dynamic value analysis completed successfully.",
        data=data,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/value-graph",
    response_model=APIResponse[WorkflowValueGraph],
    status_code=status.HTTP_200_OK,
    summary="Get Workflow Value Graph",
    description="Retrieves the synthesized value dependency graph for a workflow.",
)
async def get_value_graph(
    request: Request,
    workflow_id: str,
) -> APIResponse[WorkflowValueGraph]:
    """Retrieve stored value graph for a workflow, executing analysis if not yet generated."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    analyzer = _get_analyzer(settings)

    graph = analyzer.get_value_graph(workflow_id)
    if graph is None:
        try:
            graph, _ = analyzer.analyze_by_id(workflow_id=workflow_id, persist=True)
        except FileNotFoundError:
            raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
        except ValueError as exc:
            raise BadRequestError(str(exc))

    return APIResponse[WorkflowValueGraph](
        status="success",
        message="Workflow value graph retrieved successfully.",
        data=graph,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/template",
    response_model=APIResponse[WorkflowTemplate],
    status_code=status.HTTP_200_OK,
    summary="Get Templated Workflow",
    description="Retrieves the templated workflow with dynamic values replaced by safe parameter rebinding placeholders.",
)
async def get_workflow_template(
    request: Request,
    workflow_id: str,
) -> APIResponse[WorkflowTemplate]:
    """Retrieve stored templated workflow, executing analysis if not yet generated."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    analyzer = _get_analyzer(settings)

    template = analyzer.get_template(workflow_id)
    if template is None:
        try:
            _, template = analyzer.analyze_by_id(workflow_id=workflow_id, persist=True)
        except FileNotFoundError:
            raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
        except ValueError as exc:
            raise BadRequestError(str(exc))

    return APIResponse[WorkflowTemplate](
        status="success",
        message="Workflow template retrieved successfully.",
        data=template,
        correlation_id=cid,
    )
