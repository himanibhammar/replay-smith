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
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.models.report import MinimizationReport
from replaysmith.engine.minimization.services.minimization_service import MinimizationService
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph
from replaysmith.engine.necessity.models.report import (
    NecessityAnalysisConfiguration,
    NecessityMapReport,
)
from replaysmith.engine.necessity.services.necessity_service import NecessityService
from replaysmith.engine.synthesis.models.synthesis_report import (
    SynthesisConfiguration,
    SynthesisReport,
)
from replaysmith.engine.synthesis.services.synthesis_service import SynthesisService
from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
from replaysmith.engine.replay.detection.reproduction_verifier import (
    ReproductionVerificationResult,
    ReproductionVerifier,
)
from replaysmith.engine.replay.models.configuration import ReplayConfiguration
from replaysmith.engine.replay.models.report import ReplayReport
from replaysmith.schemas.common import APIResponse
from replaysmith.schemas.minimization import WorkflowMinimizeRequest
from replaysmith.schemas.necessity import WorkflowNecessityAnalyzeRequest
from replaysmith.schemas.replay import VerifyReproductionRequest, WorkflowReplayRequest
from replaysmith.schemas.synthesis import WorkflowSynthesizeRequest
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


def _get_orchestrator(settings: Settings) -> ReplayOrchestrator:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return ReplayOrchestrator(artifact_store=store)


def _get_minimization_service(settings: Settings) -> MinimizationService:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    orchestrator = ReplayOrchestrator(artifact_store=store)
    return MinimizationService(artifact_store=store, orchestrator=orchestrator)


def _get_necessity_service(settings: Settings) -> NecessityService:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    orchestrator = ReplayOrchestrator(artifact_store=store)
    return NecessityService(artifact_store=store, orchestrator=orchestrator)


def _get_synthesis_service(settings: Settings) -> SynthesisService:
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return SynthesisService(artifact_store=store)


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


@router.post(
    "/{workflow_id}/replay",
    response_model=APIResponse[ReplayReport],
    status_code=status.HTTP_200_OK,
    summary="Execute Workflow Replay",
    description="Executes a deterministic replay of the workflow against an authorized target environment.",
)
async def replay_workflow(
    request: Request,
    workflow_id: str,
    payload: WorkflowReplayRequest = Body(default_factory=WorkflowReplayRequest),
) -> APIResponse[ReplayReport]:
    """Execute baseline workflow replay against authorized target."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    orchestrator = _get_orchestrator(settings)

    try:
        config = ReplayConfiguration(
            workflow_id=workflow_id,
            authorized_target_origin=payload.authorized_target_origin,
            execution_mode=payload.execution_mode,
            request_timeout_seconds=payload.request_timeout_seconds,
            redirect_policy=payload.redirect_policy,
            inter_request_delay_ms=payload.inter_request_delay_ms,
            state_reset_strategy=payload.state_reset_strategy,
            secret_bindings=payload.secret_bindings,
            execution_seed=payload.execution_seed,
            environment_options=payload.environment_options,
        )
    except ValueError as exc:
        raise BadRequestError(f"Invalid replay configuration: {exc}") from exc

    try:
        report = await orchestrator.replay_by_workflow_id(
            workflow_id=workflow_id,
            config=config,
            bug_mode=payload.bug_mode,
        )
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except PermissionError as exc:
        raise BadRequestError(f"Security policy violation: {exc}") from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    except Exception as exc:
        logger.error("Replay execution failed unexpectedly for workflow %s: %s", workflow_id, exc)
        raise BadRequestError(f"Replay execution failed: {exc}") from exc

    return APIResponse[ReplayReport](
        status="success",
        message=f"Replay execution completed with status '{report.execution.status.value}'.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/replays",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Workflow Replay Reports",
    description="Returns metadata summaries of all prior replay executions for a specific workflow.",
)
async def list_workflow_replays(
    request: Request,
    workflow_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """List prior replay reports for workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    if not store.exists(workflow_id):
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")

    replays = store.list_replay_reports(workflow_id=workflow_id)
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(replays)} replay report(s) for workflow '{workflow_id}'.",
        data=replays,
        correlation_id=cid,
    )


@router.post(
    "/{workflow_id}/verify-reproduction",
    response_model=APIResponse[ReproductionVerificationResult],
    status_code=status.HTTP_200_OK,
    summary="Verify Defect Reproduction",
    description="Executes a controlled multi-run experiment comparing buggy and fixed application modes to verify defect reproducibility.",
)
async def verify_defect_reproduction(
    request: Request,
    workflow_id: str,
    payload: VerifyReproductionRequest = Body(default_factory=VerifyReproductionRequest),
) -> APIResponse[ReproductionVerificationResult]:
    """Execute multi-run controlled failure reproduction verification."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    orchestrator = _get_orchestrator(settings)

    # Load template or synthesize
    template = store.load_template(workflow_id)
    if not template:
        try:
            analyzer = _get_analyzer(settings)
            _, template = analyzer.analyze_by_id(workflow_id, persist=True)
        except FileNotFoundError:
            raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
        except ValueError as exc:
            raise BadRequestError(str(exc))

    try:
        config = ReplayConfiguration(
            workflow_id=workflow_id,
            authorized_target_origin=payload.authorized_target_origin,
            execution_mode=payload.execution_mode,
            request_timeout_seconds=payload.request_timeout_seconds,
            secret_bindings=payload.secret_bindings,
        )
    except ValueError as exc:
        raise BadRequestError(f"Invalid verification configuration: {exc}") from exc

    verifier = ReproductionVerifier(orchestrator=orchestrator)
    try:
        result = await verifier.verify_reproduction(
            workflow=template,
            config=config,
            repetitions=payload.repetitions,
        )
    except PermissionError as exc:
        raise BadRequestError(f"Security policy violation: {exc}") from exc
    except Exception as exc:
        logger.error("Reproduction verification failed for workflow %s: %s", workflow_id, exc)
        raise BadRequestError(f"Reproduction verification failed: {exc}") from exc

    return APIResponse[ReproductionVerificationResult](
        status="success",
        message=f"Reproduction verification completed: {result.verification_status}.",
        data=result,
        correlation_id=cid,
    )


@router.post(
    "/{workflow_id}/minimize",
    response_model=APIResponse[MinimizationReport],
    status_code=status.HTTP_200_OK,
    summary="Minimize Failing Workflow",
    description="Minimizes a failing workflow trace to a minimal reproduction subset using ReplayDD or ddmin.",
)
async def minimize_workflow(
    request: Request,
    workflow_id: str,
    payload: WorkflowMinimizeRequest,
) -> APIResponse[MinimizationReport]:
    """Execute ReplayDD or ddmin minimization on a failing workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    service = _get_minimization_service(settings)

    try:
        config = MinimizationConfiguration(
            workflow_id=workflow_id,
            authorized_target_origin=payload.authorized_target_origin,
            target_failure_hash=payload.target_failure_hash,
            target_interaction_id=payload.target_interaction_id,
            algorithm=payload.algorithm,
            initial_partitions=payload.initial_partitions,
            min_partition_size=payload.min_partition_size,
            max_evaluations=payload.max_evaluations,
            max_duration_seconds=payload.max_duration_seconds,
            candidate_timeout_seconds=payload.candidate_timeout_seconds,
            dependency_grouping_enabled=payload.dependency_grouping_enabled,
            probability_ranking_enabled=payload.probability_ranking_enabled,
            verify_1_minimality=payload.verify_1_minimality,
            cache_evaluations=payload.cache_evaluations,
            state_reset_strategy=payload.state_reset_strategy,
            execution_seed=payload.execution_seed,
            secret_bindings=payload.secret_bindings,
            custom_parameters=payload.custom_parameters,
        )
    except ValueError as exc:
        raise BadRequestError(f"Invalid minimization configuration: {exc}") from exc

    try:
        report = await service.run_minimization(config=config, persist_report=True)
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except PermissionError as exc:
        raise BadRequestError(f"Security policy violation: {exc}") from exc
    except Exception as exc:
        logger.error("Workflow minimization failed for %s: %s", workflow_id, exc)
        raise BadRequestError(f"Workflow minimization failed: {exc}") from exc

    return APIResponse[MinimizationReport](
        status="success",
        message=(
            f"Minimization completed using '{config.algorithm}': reduced from "
            f"{report.original_interaction_count} to {report.minimized_interaction_count} interactions "
            f"({report.reduction_ratio * 100:.1f}% reduction, 1-minimal: {report.is_1_minimal})."
        ),
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/minimizations",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Workflow Minimizations",
    description="Returns metadata summaries of all prior minimization executions for a specific workflow.",
)
async def list_workflow_minimizations(
    request: Request,
    workflow_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """List prior minimization reports for a workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    if not store.exists(workflow_id):
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")

    minimizations = store.list_minimization_reports(workflow_id=workflow_id)
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(minimizations)} minimization report(s) for workflow '{workflow_id}'.",
        data=minimizations,
        correlation_id=cid,
    )


@router.post(
    "/{workflow_id}/necessity/analyze",
    response_model=APIResponse[NecessityMapReport],
    status_code=status.HTTP_200_OK,
    summary="Analyze Workflow Necessity Map",
    description="Classifies the causal and functional roles of interactions in a workflow using counterfactual experiments.",
)
async def analyze_workflow_necessity(
    request: Request,
    workflow_id: str,
    payload: WorkflowNecessityAnalyzeRequest,
) -> APIResponse[NecessityMapReport]:
    """Execute counterfactual necessity analysis on a failing workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    service = _get_necessity_service(settings)

    config = NecessityAnalysisConfiguration(
        enable_deletion=payload.enable_deletion,
        enable_substitution=payload.enable_substitution,
        enable_state_injection=payload.enable_state_injection,
        enable_trigger_isolation=payload.enable_trigger_isolation,
        enable_symptom_isolation=payload.enable_symptom_isolation,
        max_experiments_per_interaction=payload.max_experiments_per_interaction,
        execution_timeout_seconds=payload.execution_timeout_seconds,
        secret_bindings=payload.secret_bindings,
        custom_state_injections=payload.custom_state_injections,
        custom_input_mutations=payload.custom_input_mutations,
    )

    try:
        report = await service.run_analysis(
            workflow_id=workflow_id,
            target_failure_hash=payload.target_failure_hash,
            config=config,
            candidate_interaction_ids=payload.candidate_interaction_ids,
            authorized_target_origin=payload.authorized_target_origin,
            persist_report=True,
        )
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except Exception as exc:
        logger.error("Necessity analysis failed for %s: %s", workflow_id, exc)
        raise BadRequestError(f"Necessity analysis failed: {exc}") from exc

    return APIResponse[NecessityMapReport](
        status="success",
        message=(
            f"Necessity analysis completed: analyzed {report.total_interactions} interactions across "
            f"{report.total_experiments} counterfactual experiments."
        ),
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/necessity",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Workflow Necessity Analyses",
    description="Returns metadata summaries of all prior necessity analyses for a specific workflow.",
)
async def list_workflow_necessity_analyses(
    request: Request,
    workflow_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """List prior necessity analysis reports for a workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    if not store.exists(workflow_id):
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")

    analyses = store.list_necessity_reports(workflow_id=workflow_id)
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(analyses)} necessity analysis report(s) for workflow '{workflow_id}'.",
        data=analyses,
        correlation_id=cid,
    )


@router.post(
    "/{workflow_id}/synthesize",
    response_model=APIResponse[SynthesisReport],
    status_code=status.HTTP_200_OK,
    summary="Synthesize Regression Test",
    description="Transforms a workflow, failure fingerprint, and necessity classifications into an executable pytest test.",
)
async def synthesize_workflow_regression_test(
    request: Request,
    workflow_id: str,
    payload: WorkflowSynthesizeRequest,
) -> APIResponse[SynthesisReport]:
    """Synthesize standalone regression test for workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    if not store.exists(workflow_id):
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")

    service = _get_synthesis_service(settings)

    config = SynthesisConfiguration(
        test_framework=payload.test_framework,
        output_async=payload.output_async,
        enable_verification=payload.enable_verification,
        verification_repetitions=payload.verification_repetitions,
        explicit_user_assertions=payload.explicit_user_assertions,
    )

    try:
        report = await service.synthesize_regression_test(
            workflow_id=workflow_id,
            target_failure_hash=payload.target_failure_hash,
            config=config,
            minimization_id=payload.minimization_id,
            necessity_id=payload.necessity_id,
            candidate_interaction_ids=payload.candidate_interaction_ids,
            authorized_target_origin=payload.authorized_target_origin,
            persist_report=True,
        )
    except FileNotFoundError:
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")
    except (BadRequestError, EntityNotFoundError):
        raise
    except Exception as exc:
        logger.error("Regression test synthesis failed for %s: %s", workflow_id, exc)
        raise BadRequestError(f"Regression test synthesis failed: {exc}") from exc

    return APIResponse[SynthesisReport](
        status="success",
        message=(
            f"Regression test synthesis completed: generated {len(report.test_case.steps)} steps and "
            f"{len(report.test_case.assertions)} assertions (Quality: {report.quality_metrics.overall_quality})."
        ),
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{workflow_id}/syntheses",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Workflow Regression Test Syntheses",
    description="Returns metadata summaries of all prior synthesized regression tests for a specific workflow.",
)
async def list_workflow_syntheses(
    request: Request,
    workflow_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """List prior synthesis reports for a workflow."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    if not store.exists(workflow_id):
        raise EntityNotFoundError(f"Workflow '{workflow_id}' not found.")

    syntheses = store.list_synthesis_reports(workflow_id=workflow_id)
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(syntheses)} synthesis report(s) for workflow '{workflow_id}'.",
        data=syntheses,
        correlation_id=cid,
    )



