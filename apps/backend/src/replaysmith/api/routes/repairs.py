"""REST API endpoints for Automated Program Repair (APR) campaigns."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, Field

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import BadRequestError, EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.models import (
    PatchCandidate,
    PatchValidationResult,
    RepairConfiguration,
    RepairReport,
    RepairRequest,
)
from replaysmith.engine.repair.service import RepairService
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.repairs")

router = APIRouter(prefix="/repairs", tags=["Automated Program Repair"])


class CreateRepairRequestPayload(BaseModel):
    """Payload to initiate a new repair campaign."""
    workflow_id: str = Field(..., description="Target failing workflow ID.")
    minimized_workflow_id: Optional[str] = Field(default=None, description="ReplayDD minimization report ID.")
    necessity_report_id: Optional[str] = Field(default=None, description="Necessity Map analysis report ID.")
    synthesis_id: Optional[str] = Field(default=None, description="Synthesized regression test ID.")
    localization_id: Optional[str] = Field(default=None, description="Fault localization report ID.")
    repository_path: str = Field(default="demo-shop/src", description="Source code repository root.")
    base_source_revision: str = Field(default="main", description="Base git revision hash or branch.")
    target_environment: str = Field(default="in_process_asgi", description="Target execution environment.")
    repair_config: Optional[RepairConfiguration] = Field(default=None, description="Configuration options.")


class GenerateCandidatesPayload(BaseModel):
    """Optional payload when requesting candidate generation."""
    provider_name: Optional[str] = Field(default=None, description="Model provider ('mock', 'openai', etc.).")


def _get_service(request: Request) -> RepairService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return RepairService(artifact_store=store)


@router.post(
    "",
    response_model=APIResponse[RepairRequest],
    status_code=status.HTTP_201_CREATED,
    summary="Create Repair Campaign Request",
    description="Initializes a new Automated Program Repair campaign referencing upstream failure evidence.",
)
async def create_repair_request(
    request: Request,
    payload: CreateRepairRequestPayload,
) -> APIResponse[RepairRequest]:
    """Create a new repair request."""
    cid = get_correlation_id()
    service = _get_service(request)
    req_obj = RepairRequest(
        workflow_id=payload.workflow_id,
        minimized_workflow_id=payload.minimized_workflow_id,
        necessity_report_id=payload.necessity_report_id,
        synthesis_id=payload.synthesis_id,
        localization_id=payload.localization_id,
        repository_path=payload.repository_path,
        base_source_revision=payload.base_source_revision,
        target_environment=payload.target_environment,
        repair_config=payload.repair_config or RepairConfiguration(),
    )
    saved_req = service.create_repair_request(req_obj)
    return APIResponse(
        status="success",
        message=f"Repair campaign request '{saved_req.repair_id}' created successfully.",
        data=saved_req,
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}",
    response_model=APIResponse[RepairRequest],
    status_code=status.HTTP_200_OK,
    summary="Get Repair Campaign Request",
    description="Retrieves a stored repair campaign request by its ID.",
)
async def get_repair_request(
    request: Request,
    repair_id: str,
) -> APIResponse[RepairRequest]:
    """Retrieve repair request details."""
    cid = get_correlation_id()
    service = _get_service(request)
    req_obj = service.get_repair_request(repair_id)
    if not req_obj:
        raise EntityNotFoundError(f"Repair request '{repair_id}' not found.")
    return APIResponse(
        status="success",
        message="Repair request retrieved successfully.",
        data=req_obj,
        correlation_id=cid,
    )


@router.post(
    "/{repair_id}/generate",
    response_model=APIResponse[List[PatchCandidate]],
    status_code=status.HTTP_200_OK,
    summary="Generate Candidate Repair Patches",
    description="Builds evidence context and requests candidate source repairs from the configured provider.",
)
async def generate_candidates(
    request: Request,
    repair_id: str,
    payload: Optional[GenerateCandidatesPayload] = None,
) -> APIResponse[List[PatchCandidate]]:
    """Generate candidate patches for a repair campaign."""
    cid = get_correlation_id()
    service = _get_service(request)
    provider = payload.provider_name if payload else None
    candidates = await service.generate_candidates(repair_id=repair_id, provider_name=provider)
    return APIResponse(
        status="success",
        message=f"Generated {len(candidates)} candidate repair patches.",
        data=candidates,
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}/candidates",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Candidate Patches",
    description="Lists summary descriptors for all candidate patches generated for a repair campaign.",
)
async def list_candidates(
    request: Request,
    repair_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """List candidate patches for a repair."""
    cid = get_correlation_id()
    service = _get_service(request)
    candidates = service.list_candidates(repair_id)
    return APIResponse(
        status="success",
        message=f"Retrieved {len(candidates)} candidate patches.",
        data=candidates,
        correlation_id=cid,
    )


@router.get(
    "/candidates/{candidate_id}",
    response_model=APIResponse[PatchCandidate],
    status_code=status.HTTP_200_OK,
    summary="Get Candidate Patch Details",
    description="Retrieves the complete unified diff and metadata for a specific candidate patch.",
)
async def get_candidate(
    request: Request,
    candidate_id: str,
) -> APIResponse[PatchCandidate]:
    """Retrieve candidate patch details."""
    cid = get_correlation_id()
    service = _get_service(request)
    candidate = service.get_candidate(candidate_id)
    if not candidate:
        raise EntityNotFoundError(f"Patch candidate '{candidate_id}' not found.")
    return APIResponse(
        status="success",
        message="Candidate patch retrieved successfully.",
        data=candidate,
        correlation_id=cid,
    )


@router.post(
    "/candidates/{candidate_id}/validate",
    response_model=APIResponse[PatchValidationResult],
    status_code=status.HTTP_200_OK,
    summary="Validate Candidate Patch",
    description="Executes 5-stage empirical validation (integrity, syntax, regression, existing tests, behavioral) in an isolated workspace.",
)
async def validate_candidate(
    request: Request,
    candidate_id: str,
) -> APIResponse[PatchValidationResult]:
    """Execute multi-stage validation on a candidate patch."""
    cid = get_correlation_id()
    service = _get_service(request)
    val_result = await service.validate_candidate(candidate_id)
    return APIResponse(
        status="success",
        message=f"Validation completed with status '{val_result.validation_status.value}'.",
        data=val_result,
        correlation_id=cid,
    )


@router.get(
    "/candidates/{candidate_id}/validation",
    response_model=APIResponse[PatchValidationResult],
    status_code=status.HTTP_200_OK,
    summary="Get Candidate Validation Results",
    description="Retrieves the empirical validation results and test logs for a candidate patch.",
)
async def get_candidate_validation(
    request: Request,
    candidate_id: str,
) -> APIResponse[PatchValidationResult]:
    """Retrieve validation results for a candidate."""
    cid = get_correlation_id()
    service = _get_service(request)
    val_result = service.get_validation_result(candidate_id)
    if not val_result:
        raise EntityNotFoundError(f"Validation result for candidate '{candidate_id}' not found.")
    return APIResponse(
        status="success",
        message="Validation result retrieved successfully.",
        data=val_result,
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}/report",
    response_model=APIResponse[RepairReport],
    status_code=status.HTTP_200_OK,
    summary="Get Final Repair Report",
    description="Compiles and retrieves the comprehensive repair campaign report with empirical research metrics.",
)
async def get_repair_report(
    request: Request,
    repair_id: str,
) -> APIResponse[RepairReport]:
    """Compile or retrieve the final repair campaign report."""
    cid = get_correlation_id()
    service = _get_service(request)
    report = service.get_repair_report(repair_id)
    if not report:
        report = service.generate_repair_report(repair_id)
    return APIResponse(
        status="success",
        message=f"Repair campaign report compiled: outcome={report.outcome.value}.",
        data=report,
        correlation_id=cid,
    )


class StartAgentPayload(BaseModel):
    """Optional configuration override when launching autonomous repair agent."""
    provider_name: Optional[str] = Field(default=None, description="Model provider ('openai', 'mock', etc.).")


@router.post(
    "/{repair_id}/agent/start",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Start Autonomous Repair Agent",
    description="Launches the autonomous LLM-powered repair agent with bounded iterations, evidence collection, and Docker sandbox execution.",
)
async def start_repair_agent(
    request: Request,
    repair_id: str,
    payload: Optional[StartAgentPayload] = None,
) -> APIResponse[Dict[str, Any]]:
    """Start autonomous repair agent execution."""
    cid = get_correlation_id()
    service = _get_service(request)
    provider = payload.provider_name if payload else None
    state = await service.start_agent_repair(repair_id=repair_id, provider_name=provider)
    return APIResponse(
        status="success",
        message=f"Autonomous repair agent completed with state '{state.lifecycle_state.value}'.",
        data=state.model_dump(mode="json"),
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}/agent/status",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Get Repair Agent Status",
    description="Retrieves current lifecycle state, active iteration, and decision metrics for the repair agent.",
)
async def get_repair_agent_status(
    request: Request,
    repair_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Retrieve repair agent lifecycle status."""
    cid = get_correlation_id()
    service = _get_service(request)
    state = service.get_agent_state(repair_id)
    if not state:
        raise EntityNotFoundError(f"No agent state found for repair '{repair_id}'.")
    return APIResponse(
        status="success",
        message=f"Agent status: {state.lifecycle_state.value}",
        data={
            "repair_id": state.repair_id,
            "lifecycle_state": state.lifecycle_state.value,
            "current_iteration": state.current_iteration,
            "max_iterations": state.max_iterations,
            "final_decision": state.final_decision.value if state.final_decision else None,
            "total_tokens_used": state.total_tokens_used,
            "total_duration_seconds": state.total_duration_seconds,
            "has_accepted_candidate": state.accepted_candidate is not None,
            "failure_reasons": state.failure_reasons,
        },
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}/agent/iterations",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="Get Repair Agent Iterations",
    description="Retrieves iteration history, hypotheses, and tool telemetry for each reasoning cycle.",
)
async def get_repair_agent_iterations(
    request: Request,
    repair_id: str,
) -> APIResponse[List[Dict[str, Any]]]:
    """Retrieve iterations recorded by repair agent."""
    cid = get_correlation_id()
    service = _get_service(request)
    iterations = service.get_agent_iterations(repair_id)
    return APIResponse(
        status="success",
        message=f"Retrieved {len(iterations)} agent iterations.",
        data=[it.model_dump(mode="json") for it in iterations],
        correlation_id=cid,
    )


@router.get(
    "/{repair_id}/agent/trace",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Get Complete Agent Telemetry Trace",
    description="Retrieves end-to-end reasoning trace, tool calls, patch evaluations, and research metrics.",
)
async def get_repair_agent_trace(
    request: Request,
    repair_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Retrieve complete agent telemetry trace."""
    cid = get_correlation_id()
    service = _get_service(request)
    trace = service.get_agent_trace(repair_id)
    return APIResponse(
        status="success",
        message="Agent telemetry trace retrieved successfully.",
        data=trace,
        correlation_id=cid,
    )


@router.post(
    "/{repair_id}/agent/stop",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Stop Repair Agent Execution",
    description="Signals an active autonomous repair agent to stop execution cleanly.",
)
async def stop_repair_agent(
    request: Request,
    repair_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Request clean termination of active repair agent."""
    cid = get_correlation_id()
    service = _get_service(request)
    state = service.stop_agent_repair(repair_id)
    return APIResponse(
        status="success",
        message="Agent stop requested.",
        data=state.model_dump(mode="json"),
        correlation_id=cid,
    )


