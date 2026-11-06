"""API routes for standalone minimization report inspection and artifact retrieval."""

import logging
from pathlib import Path
from typing import Any, Dict, List
from fastapi import APIRouter, Request, status

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.minimization.models.report import MinimizationReport
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.minimizations")

router = APIRouter(prefix="/minimizations", tags=["Minimizations"])


@router.get(
    "/{minimization_id}",
    response_model=APIResponse[MinimizationReport],
    status_code=status.HTTP_200_OK,
    summary="Get Minimization Report",
    description="Retrieves a stored minimization report artifact by minimization ID.",
)
async def get_minimization_report(
    request: Request,
    minimization_id: str,
) -> APIResponse[MinimizationReport]:
    """Retrieve stored minimization report artifact by ID."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_minimization_report(minimization_id)
    if report is None:
        raise EntityNotFoundError(f"Minimization report '{minimization_id}' not found.")

    return APIResponse[MinimizationReport](
        status="success",
        message="Minimization report retrieved successfully.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{minimization_id}/workflow",
    response_model=APIResponse[WorkflowTemplate],
    status_code=status.HTTP_200_OK,
    summary="Get Minimized Workflow Artifact",
    description="Retrieves the final runnable minimized workflow template produced by this minimization run.",
)
async def get_minimized_workflow(
    request: Request,
    minimization_id: str,
) -> APIResponse[WorkflowTemplate]:
    """Retrieve the minimized workflow template artifact from a minimization run."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_minimization_report(minimization_id)
    if report is None:
        raise EntityNotFoundError(f"Minimization report '{minimization_id}' not found.")

    if not report.final_candidate or not report.final_candidate.templated_workflow:
        raise EntityNotFoundError(
            f"No runnable minimized workflow template found for minimization '{minimization_id}'."
        )

    return APIResponse[WorkflowTemplate](
        status="success",
        message="Minimized workflow template retrieved successfully.",
        data=report.final_candidate.templated_workflow,
        correlation_id=cid,
    )


@router.get(
    "",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Minimization Reports",
    description="Lists summary descriptors of all stored minimization reports.",
)
async def list_all_minimizations(
    request: Request,
) -> APIResponse[List[Dict[str, Any]]]:
    """List summary descriptors for all stored minimization reports."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    summaries = store.list_minimization_reports()
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(summaries)} minimization report(s).",
        data=summaries,
        correlation_id=cid,
    )

