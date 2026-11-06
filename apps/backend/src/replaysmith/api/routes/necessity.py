"""API routes for standalone necessity analysis inspection and report retrieval."""

import logging
from pathlib import Path
from typing import Any, Dict, List
from fastapi import APIRouter, Request, Response, status

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.necessity.models.report import NecessityMapReport
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.necessity")

router = APIRouter(prefix="/necessity", tags=["Necessity Analysis"])


@router.get(
    "/{analysis_id}",
    response_model=APIResponse[NecessityMapReport],
    status_code=status.HTTP_200_OK,
    summary="Get Necessity Analysis Report",
    description="Retrieves a stored counterfactual necessity analysis report artifact by analysis ID.",
)
async def get_necessity_report(
    request: Request,
    analysis_id: str,
) -> APIResponse[NecessityMapReport]:
    """Retrieve stored necessity report artifact by ID."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_necessity_report(analysis_id)
    if report is None:
        raise EntityNotFoundError(f"Necessity analysis report '{analysis_id}' not found.")

    return APIResponse[NecessityMapReport](
        status="success",
        message="Necessity report retrieved successfully.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{analysis_id}/report",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Get Necessity Formatted Report Summary",
    description="Retrieves a structured human-readable summary of interaction role classifications.",
)
async def get_necessity_report_summary(
    request: Request,
    analysis_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Retrieve structured summary of necessity classifications."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    report = store.load_necessity_report(analysis_id)
    if report is None:
        raise EntityNotFoundError(f"Necessity analysis report '{analysis_id}' not found.")

    summary_data = {
        "analysis_id": report.analysis_id,
        "workflow_id": report.workflow_id,
        "target_failure_hash": report.target_failure_hash,
        "total_interactions": report.total_interactions,
        "total_experiments": report.total_experiments,
        "role_distribution": report.role_distribution,
        "execution_time_seconds": report.execution_time_seconds,
        "classifications": [c.model_dump(mode="json") for c in report.classifications],
        "summary_narrative": report.summary_narrative,
        "created_at": report.created_at.isoformat(),
    }

    return APIResponse[Dict[str, Any]](
        status="success",
        message="Necessity report summary retrieved successfully.",
        data=summary_data,
        correlation_id=cid,
    )


@router.get(
    "",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Necessity Reports",
    description="Lists summary descriptors of all stored necessity analysis reports.",
)
async def list_all_necessity_reports(
    request: Request,
) -> APIResponse[List[Dict[str, Any]]]:
    """List summary descriptors for all stored necessity reports."""
    cid = get_correlation_id()
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))

    summaries = store.list_necessity_reports()
    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Retrieved {len(summaries)} necessity report(s).",
        data=summaries,
        correlation_id=cid,
    )

