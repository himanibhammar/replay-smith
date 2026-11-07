"""API routes for fault localization analysis and report retrieval."""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, Field

from replaysmith.core.config import Settings, get_settings
from replaysmith.core.exceptions import EntityNotFoundError
from replaysmith.core.logging import get_correlation_id
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.models import (
    FaultLocalizationReport,
    LocalizationConfiguration,
    LocalizationEvidenceSummary,
    SuspiciousLocation,
    TestExecutionCoverage,
)
from replaysmith.engine.localization.reporting.report_generator import (
    FaultLocalizationReportGenerator,
)
from replaysmith.engine.localization.service.localization_service import (
    FaultLocalizationService,
)
from replaysmith.schemas.common import APIResponse

logger = logging.getLogger("replaysmith.api.localization")

router = APIRouter(prefix="/localization", tags=["Fault Localization"])


class LocalizationAnalyzeRequest(BaseModel):
    """Request payload for triggering fault localization on a workflow."""
    executions: List[TestExecutionCoverage] = Field(
        default_factory=list,
        description="Collection of passing and failing test execution traces with line coverage.",
    )
    configuration: Optional[LocalizationConfiguration] = Field(
        default=None,
        description="Optional localization configuration parameters.",
    )
    target_failure_hash: Optional[str] = Field(
        default=None,
        description="Target failure fingerprint H*.",
    )
    synthesis_id: Optional[str] = Field(
        default=None,
        description="Synthesized regression test ID.",
    )
    known_defect_info: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Ground truth defect information for benchmark evaluation.",
    )
    comparison_executions: Optional[List[TestExecutionCoverage]] = Field(
        default=None,
        description="Executions from another revision for comparative analysis.",
    )


def _get_service(request: Request) -> FaultLocalizationService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    store = WorkflowArtifactStore(base_dir=Path(settings.workflow_storage_dir))
    return FaultLocalizationService(artifact_store=store)


@router.post(
    "/{workflow_id}/analyze",
    response_model=APIResponse[FaultLocalizationReport],
    status_code=status.HTTP_200_OK,
    summary="Analyze Executions and Localize Fault",
    description="Calculates Ochiai suspiciousness scores across passing and failing execution traces to rank candidate defect statements.",
)
async def analyze_fault(
    request: Request,
    workflow_id: str,
    payload: LocalizationAnalyzeRequest,
) -> APIResponse[FaultLocalizationReport]:
    """Execute fault localization analysis."""
    cid = get_correlation_id()
    service = _get_service(request)

    report = service.analyze_executions(
        executions=payload.executions,
        configuration=payload.configuration,
        workflow_id=workflow_id,
        target_failure_hash=payload.target_failure_hash,
        synthesis_id=payload.synthesis_id,
        known_defect_info=payload.known_defect_info,
        comparison_executions=payload.comparison_executions,
    )

    return APIResponse[FaultLocalizationReport](
        status="success",
        message="Fault localization analysis completed successfully.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "",
    response_model=APIResponse[List[Dict[str, Any]]],
    status_code=status.HTTP_200_OK,
    summary="List Stored Localization Reports",
    description="Retrieves a list of metadata descriptors for all stored fault localization reports.",
)
async def list_localization_reports(
    request: Request,
    workflow_id: Optional[str] = Query(None, description="Filter by workflow ID"),
) -> APIResponse[List[Dict[str, Any]]]:
    """List stored localization reports."""
    cid = get_correlation_id()
    service = _get_service(request)
    reports = service.list_reports(workflow_id=workflow_id)

    return APIResponse[List[Dict[str, Any]]](
        status="success",
        message=f"Found {len(reports)} localization report(s).",
        data=reports,
        correlation_id=cid,
    )


@router.get(
    "/{localization_id}",
    response_model=APIResponse[FaultLocalizationReport],
    status_code=status.HTTP_200_OK,
    summary="Get Fault Localization Report",
    description="Retrieves a full fault localization report artifact by ID.",
)
async def get_localization_report(
    request: Request,
    localization_id: str,
) -> APIResponse[FaultLocalizationReport]:
    """Retrieve full localization report."""
    cid = get_correlation_id()
    service = _get_service(request)
    report = service.get_report(localization_id)
    if report is None:
        raise EntityNotFoundError(f"Fault localization report '{localization_id}' not found.")

    return APIResponse[FaultLocalizationReport](
        status="success",
        message="Fault localization report retrieved successfully.",
        data=report,
        correlation_id=cid,
    )


@router.get(
    "/{localization_id}/report",
    response_model=APIResponse[Dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="Get Formatted Localization Report Markdown",
    description="Retrieves human-readable GitHub Flavored Markdown and summary metrics for the localization report.",
)
async def get_localization_markdown_report(
    request: Request,
    localization_id: str,
) -> APIResponse[Dict[str, Any]]:
    """Retrieve formatted markdown report."""
    cid = get_correlation_id()
    service = _get_service(request)
    report = service.get_report(localization_id)
    if report is None:
        raise EntityNotFoundError(f"Fault localization report '{localization_id}' not found.")

    markdown_content = FaultLocalizationReportGenerator.format_markdown(report)

    data = {
        "localization_id": report.localization_id,
        "workflow_id": report.workflow_id,
        "target_failure_hash": report.target_failure_hash,
        "markdown": markdown_content,
        "quality_grade": report.evidence_summary.quality_grade.value,
        "total_rankings": len(report.rankings),
        "top_1_location": report.top_1_location.model_dump() if report.top_1_location else None,
        "known_defect_evaluation": report.known_defect_evaluation,
    }

    return APIResponse[Dict[str, Any]](
        status="success",
        message="Formatted report retrieved successfully.",
        data=data,
        correlation_id=cid,
    )


@router.get(
    "/{localization_id}/rankings",
    response_model=APIResponse[List[SuspiciousLocation]],
    status_code=status.HTTP_200_OK,
    summary="Get Ranked Suspicious Statements",
    description="Retrieves ordered list of suspicious statements ranked by Ochiai score with explanations and source context.",
)
async def get_localization_rankings(
    request: Request,
    localization_id: str,
) -> APIResponse[List[SuspiciousLocation]]:
    """Retrieve ranked statements."""
    cid = get_correlation_id()
    service = _get_service(request)
    report = service.get_report(localization_id)
    if report is None:
        raise EntityNotFoundError(f"Fault localization report '{localization_id}' not found.")

    return APIResponse[List[SuspiciousLocation]](
        status="success",
        message=f"Retrieved {len(report.rankings)} ranked statements.",
        data=report.rankings,
        correlation_id=cid,
    )


@router.get(
    "/{localization_id}/executions",
    response_model=APIResponse[LocalizationEvidenceSummary],
    status_code=status.HTTP_200_OK,
    summary="Get Localization Evidence Summary",
    description="Retrieves execution audit metrics, diversity score, and revision compatibility summary.",
)
async def get_localization_executions(
    request: Request,
    localization_id: str,
) -> APIResponse[LocalizationEvidenceSummary]:
    """Retrieve evidence summary."""
    cid = get_correlation_id()
    service = _get_service(request)
    report = service.get_report(localization_id)
    if report is None:
        raise EntityNotFoundError(f"Fault localization report '{localization_id}' not found.")

    return APIResponse[LocalizationEvidenceSummary](
        status="success",
        message="Evidence summary retrieved successfully.",
        data=report.evidence_summary,
        correlation_id=cid,
    )

